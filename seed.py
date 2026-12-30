"""
seed.py - Creates the `student_records` database and inserts starter sample data.
Safe to run multiple times (will not duplicate existing rows).

Usage:
    python seed.py
"""

from datetime import datetime, timedelta
import pymysql
from sqlalchemy import inspect, text

from app import DEFAULT_STUDENT_PASSWORD_PREFIX, MYSQL_DB, MYSQL_HOST, MYSQL_PASSWORD, MYSQL_PORT, MYSQL_USER, app
from academics import current_term
from helpers import set_block_count
from models import ActivityLog, ClassOffering, Enrollment, Block, Major, Program, Student, Subject, User, YearLevel, db


def setup_mysql_database():
    """Creates the `student_records` database in MySQL if it does not exist."""
    if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("mysql"):
        return

    conn = pymysql.connect(host=MYSQL_HOST, port=MYSQL_PORT, user=MYSQL_USER, password=MYSQL_PASSWORD, charset="utf8mb4")
    try:
        with conn.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DB}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
        conn.commit()
    finally:
        conn.close()


def upgrade_blocks():
    """
    Older databases had one list of blocks shared by every program. This gives each program its
    own copy and moves its students and classes to that copy. It does nothing on newer databases.
    """
    if db.engine.dialect.name != "mysql":
        return
    columns = {c["name"]: c for c in inspect(db.engine).get_columns("sections")}
    with db.engine.begin() as conn:
        if "program_id" not in columns:
            conn.execute(text("ALTER TABLE sections ADD COLUMN program_id INT NULL"))
        if "major_id" not in columns:
            conn.execute(text("ALTER TABLE sections ADD COLUMN major_id INT NULL"))
        for index in inspect(conn).get_indexes("sections"):
            if index["unique"] and index["column_names"] == ["name"]:
                conn.execute(text(f"ALTER TABLE sections DROP INDEX `{index['name']}`"))

    with db.engine.begin() as conn:
        shared = conn.execute(text("SELECT id, name, is_active FROM sections WHERE program_id IS NULL ORDER BY name")).all()
        program_ids = conn.execute(text("SELECT id FROM programs ORDER BY id")).scalars().all()
        for program_id in program_ids:
            for old_id, name, is_active in shared:
                new_id = conn.execute(
                    text("INSERT INTO sections (name, is_active, program_id) VALUES (:n, :a, :p)"),
                    {"n": name, "a": is_active, "p": program_id},
                ).lastrowid
                for table in ("students", "classes"):
                    conn.execute(
                        text(f"UPDATE {table} SET section_id = :new WHERE section_id = :old AND program_id = :p"),
                        {"new": new_id, "old": old_id, "p": program_id},
                    )
        conn.execute(text("DELETE FROM sections WHERE program_id IS NULL"))

    with db.engine.begin() as conn:
        linked = {fk["constrained_columns"][0] for fk in inspect(conn).get_foreign_keys("sections")}
        if "program_id" not in linked:
            conn.execute(text("ALTER TABLE sections MODIFY program_id INT NOT NULL"))
            conn.execute(text("ALTER TABLE sections ADD FOREIGN KEY (program_id) REFERENCES programs (id)"))
        if "major_id" not in linked:
            conn.execute(text("ALTER TABLE sections ADD FOREIGN KEY (major_id) REFERENCES majors (id)"))


def seed_all():
    setup_mysql_database()
    with app.app_context():
        db.create_all()
        upgrade_blocks()
        is_new = Program.query.count() == 0

        # 1. Programs
        programs = {}
        for code, name in [
            ("BSIT", "BS in Information Technology"),
            ("BSCS", "BS in Computer Science"),
            ("BSIS", "BS in Information Systems"),
        ]:
            prog = Program.query.filter_by(code=code).first()
            if not prog:
                prog = Program(code=code, name=name, is_active=True)
                db.session.add(prog)
                db.session.flush()
            programs[code] = prog

        # 2. Year Levels
        years = {}
        for num, label in [(1, "1st Year"), (2, "2nd Year"), (3, "3rd Year"), (4, "4th Year")]:
            yl = YearLevel.query.filter_by(level_number=num).first()
            if not yl:
                yl = YearLevel(level_number=num, label=label, is_active=True)
                db.session.add(yl)
                db.session.flush()
            years[num] = yl

        # 3. Blocks. Each program has its own number of blocks, and some have majors with their own blocks.
        # Older copies of the database used names like "Section A"
        for old in Block.query.filter(Block.name.like("Section %")).all():
            new_name = old.name.replace("Section ", "Block ", 1)
            if not Block.query.filter_by(name=new_name, program_id=old.program_id, major_id=old.major_id).first():
                old.name = new_name
        db.session.flush()

        for code, count in [("BSIT", 3), ("BSCS", 2), ("BSIS", 3)]:
            if not Block.query.filter_by(program_id=programs[code].id).first():
                set_block_count(programs[code], None, count)
        if is_new:
            for name, count in [("Web Development", 2), ("Network Administration", 1)]:
                major = Major(program_id=programs["BSIT"].id, name=name)
                db.session.add(major)
                db.session.flush()
                set_block_count(programs["BSIT"], major, count)
        db.session.flush()

        def block_of(code, name):
            blocks = Block.query.filter_by(program_id=programs[code].id).order_by(Block.major_id, Block.name)
            return blocks.filter_by(name=name).first() or blocks.first()

        # 4. Admin & Staff Accounts
        staff = {}
        for username, email, full_name, role, password in [
            ("admin", "admin@school.edu", "System Administrator", "Admin", "Admin@2026"),
            ("staff1", "staff@school.edu", "Maria Santos", "Staff", "Staff@2026"),
            ("staff2", "staff2@school.edu", "Ramon Garcia", "Staff", "Staff@2026"),
        ]:
            user = User.query.filter_by(username=username).first()
            if not user:
                user = User(username=username, email=email, full_name=full_name, role=role, is_active=True)
                user.set_password(password)
                db.session.add(user)
                db.session.flush()
            staff[username] = user

        # 5. Small Sample Student Dataset (8 students)
        sample_students = [
            ("2026-0001", "Mark", "Villanueva", "mark.villanueva@school.edu", "09171234001", "123 Rizal St., Sample City", "BSIT", 4, "Block A", "Enrolled"),
            ("2026-0002", "Angela", "Bautista", "angela.bautista@school.edu", "09171234002", "45 Mabini Ave., Sample City", "BSIT", 3, "Block A", "Enrolled"),
            ("2026-0003", "Christian", "Fernandez", "christian.fernandez@school.edu", "09171234003", "78 Bonifacio St., Sample Town", "BSIT", 2, "Block B", "Irregular"),
            ("2026-0004", "Jasmine", "Aquino", "jasmine.aquino@school.edu", "09171234004", "14 Luna Rd., Sample City", "BSCS", 4, "Block A", "Enrolled"),
            ("2026-0005", "Kevin", "Navarro", "kevin.navarro@school.edu", "09171234005", "90 Del Pilar St., Sample Town", "BSCS", 1, "Block B", "Enrolled"),
            ("2026-0006", "Princess", "Soriano", "princess.soriano@school.edu", "09171234006", "22 Burgos St., Sample City", "BSIS", 3, "Block C", "Enrolled"),
            ("2026-0007", "Gabriel", "Dela Cruz", "gabriel.delacruz@school.edu", "09171234007", "56 Quezon Blvd., Sample City", "BSIS", 4, "Block A", "Graduated"),
            ("2026-0008", "Hannah", "Quinto", "hannah.quinto@school.edu", "09171234008", "8 Aguinaldo St., Sample Town", "BSIT", 2, "Block C", "Archived"),
        ]

        now = datetime.now()
        added = 0
        for idx, (sno, fname, lname, email, contact, addr, pcode, ynum, sname, status) in enumerate(sample_students):
            if Student.query.filter_by(student_no=sno).first():
                continue

            student_user = User(username=sno, email=email, full_name=f"{fname} {lname}", role="Student", is_active=True)
            student_user.set_password(f"{DEFAULT_STUDENT_PASSWORD_PREFIX}{sno}")
            db.session.add(student_user)
            db.session.flush()

            is_archived = status == "Archived"
            db.session.add(Student(
                student_no=sno,
                user_id=student_user.id,
                first_name=fname,
                last_name=lname,
                email=email,
                contact_number=contact,
                address=addr,
                program_id=programs[pcode].id,
                year_level_id=years[ynum].id,
                block_id=block_of(pcode, sname).id,
                status=status,
                previous_status="Enrolled" if is_archived else None,
                is_archived=is_archived,
                archived_at=(now - timedelta(days=1)) if is_archived else None,
                archived_by=staff["staff1"].id if is_archived else None,
                created_by=staff["staff1"].id,
                updated_by=staff["admin"].id if idx == 0 else staff["staff1"].id,
                created_at=now - timedelta(days=10 - idx),
                updated_at=now - timedelta(days=max(0, 5 - idx)),
            ))
            added += 1

        # 6. Starter Activity Logs
        if ActivityLog.query.count() == 0:
            db.session.add_all([
                ActivityLog(user_id=staff["admin"].id, action="SYSTEM_INIT", details="Initialized Student Records System database.", created_at=now - timedelta(days=10)),
                ActivityLog(user_id=staff["staff1"].id, action="CREATE_STUDENT", details="Added starter batch of student records (2026-0001 to 2026-0008).", created_at=now - timedelta(days=3)),
                ActivityLog(user_id=staff["staff1"].id, action="ARCHIVE_STUDENT", details="Archived student 2026-0008 (Hannah Quinto).", created_at=now - timedelta(days=1)),
            ])

        # 7. Subjects, classes, enrollments and sample grades
        subjects = {}
        for code, title, units in [
            ("IT 302", "Information Management", 3),
            ("IT 401", "Special Topics on Web and Mobile 2", 3),
            ("GE 101", "Ethics", 3),
        ]:
            subject = Subject.query.filter_by(code=code).first()
            if not subject:
                subject = Subject(code=code, title=title, units=units)
                db.session.add(subject)
                db.session.flush()
            subjects[code] = subject

        if ClassOffering.query.count() == 0:
            this_term = current_term()
            start = int(this_term[0][:4])
            last_year = f"{start - 1}-{start}"
            # subject, staff, year, school year, semester, submitted?, {student: grade}
            for code, teacher, year, school_year, semester, submitted, grades in [
                ("IT 302", "staff1", 3, last_year, "2nd Semester", True, {"2026-0001": 1.50, "2026-0002": 2.00, "2026-0004": 2.75}),
                ("IT 401", "staff1", 4, *this_term, False, {"2026-0001": 1.50, "2026-0002": None, "2026-0004": None}),
                ("GE 101", "staff2", 4, *this_term, False, {"2026-0001": None, "2026-0003": None}),
            ]:
                offering = ClassOffering(
                    subject_id=subjects[code].id, program_id=programs["BSIT"].id, year_level_id=years[year].id,
                    block_id=block_of("BSIT", "Block A").id, teacher_id=staff[teacher].id, school_year=school_year,
                    semester=semester, submitted_at=now if submitted else None,
                )
                db.session.add(offering)
                db.session.flush()
                for sno, grade in grades.items():
                    student = Student.query.filter_by(student_no=sno).first()
                    db.session.add(Enrollment(class_id=offering.id, student_id=student.id, grade=grade))

        db.session.commit()
        print(f"=== Seed Complete ({MYSQL_DB}) ===")
        print(f"Programs: {Program.query.count()} | Year Levels: {YearLevel.query.count()} | Majors: {Major.query.count()} | Blocks: {Block.query.count()}")
        print(f"Users: {User.query.count()} | Students: {Student.query.count()} (newly added: {added}) | Logs: {ActivityLog.query.count()}")
        print(f"Subjects: {Subject.query.count()} | Classes: {ClassOffering.query.count()} | Enrollments: {Enrollment.query.count()}")
        print("\nDemo Accounts:")
        print("  Admin   : admin     / Admin@2026")
        print("  Staff   : staff1    / Staff@2026  (also staff2)")
        print("  Student : 2026-0001 / Student@2026-0001")


if __name__ == "__main__":
    seed_all()
