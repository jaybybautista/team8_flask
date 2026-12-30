"""
models.py - SQLAlchemy Database Models
Each class represents one normalized table in MySQL (`student_records`).
Using SQLAlchemy ORM protects against SQL injection with parameterized queries.
"""

from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


class User(db.Model):
    """Login accounts for Admin, Staff, and Student users."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="Student", index=True)  # Admin, Staff, Student
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    student_profile = db.relationship("Student", back_populates="user_account", uselist=False, foreign_keys="Student.user_id")

    def set_password(self, plain_password):
        self.password_hash = generate_password_hash(plain_password)

    def check_password(self, plain_password):
        return check_password_hash(self.password_hash, plain_password)


class Program(db.Model):
    """Programs / Courses (e.g., BSIT, BSCS, BSIS)."""

    __tablename__ = "programs"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    students = db.relationship("Student", back_populates="program", lazy="dynamic")
    majors = db.relationship("Major", back_populates="program", order_by="Major.name")
    blocks = db.relationship("Block", back_populates="program", order_by="Block.name")


class Major(db.Model):
    """Majors under a program (e.g., Web Development under BSIT). Some programs have none."""

    __tablename__ = "majors"
    __table_args__ = (db.UniqueConstraint("program_id", "name", name="uq_major_program_name"),)

    id = db.Column(db.Integer, primary_key=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)

    program = db.relationship("Program", back_populates="majors")
    blocks = db.relationship("Block", back_populates="major", order_by="Block.name")


class YearLevel(db.Model):
    """Year Levels (1st Year - 4th Year)."""

    __tablename__ = "year_levels"

    id = db.Column(db.Integer, primary_key=True)
    level_number = db.Column(db.Integer, unique=True, nullable=False)
    label = db.Column(db.String(30), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    students = db.relationship("Student", back_populates="year_level", lazy="dynamic")


class Block(db.Model):
    """
    Blocks (e.g., Block A). Each block belongs to one program, and to one major if it has one.
    So BSIT can have three blocks while its Web Development major has two of its own.
    """

    __tablename__ = "sections"  # original table name, kept so existing databases still work

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(30), nullable=False)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), nullable=False)
    major_id = db.Column(db.Integer, db.ForeignKey("majors.id"), nullable=True)  # empty = no major
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    program = db.relationship("Program", back_populates="blocks")
    major = db.relationship("Major", back_populates="blocks")
    students = db.relationship("Student", back_populates="block", lazy="dynamic")

    @property
    def label(self):
        return f"{self.major.name}, {self.name}" if self.major else self.name

    @property
    def group_label(self):
        return f"{self.program.code}, {self.major.name}" if self.major else self.program.code


class Student(db.Model):
    """Student records with soft-delete archiving and audit metadata."""

    __tablename__ = "students"
    __table_args__ = (
        db.Index("idx_students_name", "last_name", "first_name"),
        db.Index("idx_students_status_archived", "status", "is_archived"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_no = db.Column(db.String(30), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=True)

    first_name = db.Column(db.String(60), nullable=False, index=True)
    last_name = db.Column(db.String(60), nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    contact_number = db.Column(db.String(25), nullable=False)
    address = db.Column(db.String(255), nullable=False)

    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), nullable=False, index=True)
    year_level_id = db.Column(db.Integer, db.ForeignKey("year_levels.id"), nullable=False, index=True)
    block_id = db.Column("section_id", db.Integer, db.ForeignKey("sections.id"), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, default="Enrolled", index=True)  # Enrolled, Irregular, Graduated, Archived
    previous_status = db.Column(db.String(20), nullable=True)

    # Soft delete / archive fields
    is_archived = db.Column(db.Boolean, nullable=False, default=False, index=True)
    archived_at = db.Column(db.DateTime, nullable=True)
    archived_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    # Audit tracking
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    user_account = db.relationship("User", back_populates="student_profile", foreign_keys=[user_id])
    program = db.relationship("Program", back_populates="students")
    year_level = db.relationship("YearLevel", back_populates="students")
    block = db.relationship("Block", back_populates="students")
    creator = db.relationship("User", foreign_keys=[created_by])
    updater = db.relationship("User", foreign_keys=[updated_by])
    archiver = db.relationship("User", foreign_keys=[archived_by])

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def major_id(self):
        return self.block.major_id or 0  # the major follows from the block

    @property
    def block_label(self):
        return f"{self.program.code} {self.year_level.label}, {self.block.label}"

    @property
    def formal_name(self):
        return f"{self.last_name}, {self.first_name}".strip()


class Subject(db.Model):
    """Subjects offered by the school (e.g., IT 401)."""

    __tablename__ = "subjects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)
    units = db.Column(db.Integer, nullable=False, default=3)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class ClassOffering(db.Model):
    """A subject taught by one staff member to one block in one term."""

    __tablename__ = "classes"
    __table_args__ = (
        db.UniqueConstraint(
            "subject_id", "program_id", "year_level_id", "section_id", "school_year", "semester", name="uq_class_term"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), nullable=False)
    year_level_id = db.Column(db.Integer, db.ForeignKey("year_levels.id"), nullable=False)
    block_id = db.Column("section_id", db.Integer, db.ForeignKey("sections.id"), nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    school_year = db.Column(db.String(9), nullable=False)  # 2026-2027
    semester = db.Column(db.String(20), nullable=False)
    submitted_at = db.Column(db.DateTime, nullable=True)  # set = grades are locked and visible to students
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    subject = db.relationship("Subject")
    program = db.relationship("Program")
    year_level = db.relationship("YearLevel")
    block = db.relationship("Block")
    teacher = db.relationship("User")
    enrollments = db.relationship("Enrollment", back_populates="offering")

    @property
    def is_submitted(self):
        return self.submitted_at is not None

    @property
    def major_id(self):
        return self.block.major_id or 0

    @property
    def block_label(self):
        return f"{self.program.code} {self.year_level.label}, {self.block.label}"

    @property
    def term(self):
        return f"{self.semester}, {self.school_year}"

    @property
    def name(self):
        return f"{self.subject.code} ({self.block_label}, {self.term})"

    @property
    def graded_count(self):
        return sum(1 for e in self.enrollments if e.is_graded)


# Grades run from 1.00 (highest) to 5.00 (failed). This is the lowest grade that still passes.
PASSING_GRADE = 3


class Enrollment(db.Model):
    """One student in one class, together with the student's grade."""

    __tablename__ = "enrollments"
    __table_args__ = (db.UniqueConstraint("class_id", "student_id", name="uq_enrollment"),)

    MARKS = {"INC": "Incomplete", "DRP": "Dropped"}

    id = db.Column(db.Integer, primary_key=True)
    class_id = db.Column(db.Integer, db.ForeignKey("classes.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False, index=True)
    grade = db.Column(db.Numeric(3, 2), nullable=True)  # typed by staff, 1.00 (highest) to 5.00 (failed)
    mark = db.Column(db.String(3), nullable=True)  # INC or DRP, used instead of a number
    graded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    graded_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    offering = db.relationship("ClassOffering", back_populates="enrollments")
    student = db.relationship("Student")

    @property
    def is_graded(self):
        return self.mark is not None or self.grade is not None

    @property
    def grade_text(self):
        """The grade as staff type it: 1.25, INC, DRP, or blank."""
        return self.mark or ("" if self.grade is None else f"{self.grade:.2f}")

    @property
    def remarks(self):
        if self.mark:
            return self.MARKS[self.mark]
        if self.grade is None:
            return ""
        return "Passed" if self.grade <= PASSING_GRADE else "Failed"


class ActivityLog(db.Model):
    """Audit trail of logins, logouts, and record changes."""

    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(50), nullable=False, index=True)
    details = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)

    user = db.relationship("User", foreign_keys=[user_id])
