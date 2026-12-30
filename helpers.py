"""
helpers.py - Shared Utility Functions
Contains login/role checks, activity logging, search filtering, and CSV export.
"""

import csv
import io
import re
from functools import wraps
from string import ascii_uppercase
from flask import abort, flash, redirect, session, url_for
from sqlalchemy import or_
from sqlalchemy.orm import joinedload
from wtforms import SelectChoice

from models import ActivityLog, Block, ClassOffering, Enrollment, Major, Program, Student, User, YearLevel, db

# Safe allow-list for dynamic sorting (prevents SQL injection)
STUDENT_SORT_OPTIONS = {
    "date_desc": (Student.created_at.desc(),),
    "date_asc": (Student.created_at.asc(),),
    "name_asc": (Student.last_name.asc(), Student.first_name.asc()),
    "name_desc": (Student.last_name.desc(), Student.first_name.desc()),
    "id_asc": (Student.student_no.asc(),),
    "id_desc": (Student.student_no.desc(),),
}


def clean_text(value):
    """Removes extra spaces from user text inputs."""
    return re.sub(r"\s+", " ", (value or "").strip())


def get_current_user():
    """Returns the signed-in User only if they still exist and are active."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    return user if user and user.is_active else None


def login_required(view_func):
    """Blocks unauthenticated or deactivated users."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if get_current_user() is None:
            session.clear()
            flash("Please sign in to continue.", "warning")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)
    return wrapped


def role_required(*allowed_roles):
    """Enforces Role-Based Access Control (Admin / Staff / Student)."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if user is None:
                session.clear()
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("login"))
            if user.role not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


def log_activity(user_id, action, details):
    """Adds an audit trail entry (saved when caller commits)."""
    db.session.add(ActivityLog(user_id=user_id, action=action, details=details))


def all_blocks():
    """Every block, ordered by program, major (no major first), then name."""
    return (
        Block.query.options(joinedload(Block.program), joinedload(Block.major))
        .join(Program, Block.program_id == Program.id)
        .outerjoin(Major, Block.major_id == Major.id)
        .order_by(Program.code.asc(), Major.name.asc(), Block.name.asc())
        .all()
    )


def set_block_count(program, major, count):
    """
    Gives a program (or one of its majors) this many blocks, named Block A, Block B and so on.
    Extra blocks are removed from the end. Returns the ones that cannot be removed because
    students are still in them; the caller then cancels the change.
    """
    blocks = Block.query.filter_by(program_id=program.id, major_id=major.id if major else None).order_by(Block.name.asc()).all()
    active = [b for b in blocks if b.is_active]
    by_name = {b.name: b for b in blocks}

    for letter in ascii_uppercase:
        if len(active) >= count:
            break
        name = f"Block {letter}"
        block = by_name.get(name)
        if block and block.is_active:
            continue
        if block:
            block.is_active = True
        else:
            block = Block(name=name, program_id=program.id, major_id=major.id if major else None, is_active=True)
            db.session.add(block)
        active.append(block)

    occupied = []
    for block in active[count:]:
        if block.students.filter_by(is_archived=False).count():
            occupied.append(block)
        elif block.students.count() or ClassOffering.query.filter_by(block_id=block.id).count():
            block.is_active = False  # archived students or classes still refer to it
        else:
            db.session.delete(block)
    return occupied


def populate_student_choices(form, student=None):
    """Loads active dropdown options (keeps current values when editing)."""
    programs = Program.query.filter(
        or_(Program.is_active.is_(True), Program.id == (student.program_id if student else -1))
    ).order_by(Program.code.asc()).all()
    years = YearLevel.query.filter(
        or_(YearLevel.is_active.is_(True), YearLevel.id == (student.year_level_id if student else -1))
    ).order_by(YearLevel.level_number.asc()).all()
    blocks = [b for b in all_blocks() if b.is_active or (student and b.id == student.block_id)]

    form.program_id.choices = [SelectChoice(p.id, f"{p.code} - {p.name}") for p in programs]
    form.year_level_id.choices = [SelectChoice(y.id, y.label) for y in years]
    form.major_id.choices = [SelectChoice(0, "No major")] + [
        SelectChoice(m.id, m.name, {"data-program": m.program_id}) for m in Major.query.order_by(Major.name.asc())
    ]
    # app.js uses the data values to show only the blocks of the chosen program and major
    form.block_id.choices = [SelectChoice(0, "Select block")] + [
        SelectChoice(b.id, b.name, {"data-program": b.program_id, "data-major": b.major_id or 0}, b.group_label) for b in blocks
    ]
    if not student:  # start with nothing selected, so these must be chosen
        form.program_id.choices.insert(0, SelectChoice(0, "Select a program"))
        form.year_level_id.choices.insert(0, SelectChoice(0, "Select year"))


def only_own_students(query, user):
    """Admins see every student. Staff see only students enrolled in the classes they handle."""
    if user.role == "Admin":
        return query
    my_ids = db.session.query(Enrollment.student_id).join(ClassOffering).filter(ClassOffering.teacher_id == user.id)
    return query.filter(Student.id.in_(my_ids))


def get_student_or_403(student_id):
    """Loads a student. Staff may only open students enrolled in their classes."""
    student = db.session.get(Student, student_id) or abort(404)
    if not only_own_students(Student.query.filter_by(id=student.id), get_current_user()).first():
        abort(403)
    return student


def build_student_query(args, archived=False):
    """Shared search/filter/sort query used by both /students and /students/export."""
    query = (
        Student.query.options(
            joinedload(Student.program),
            joinedload(Student.year_level),
            joinedload(Student.block).joinedload(Block.major),
            joinedload(Student.creator),
            joinedload(Student.archiver),
        )
        .join(Program, Student.program_id == Program.id)
        .join(Block, Student.block_id == Block.id)
        .outerjoin(Major, Block.major_id == Major.id)
        .filter(Student.is_archived.is_(archived))
    )

    q = clean_text(args.get("q", ""))
    if q:
        term = f"%{q}%"
        query = query.filter(
            or_(
                Student.student_no.ilike(term),
                Student.first_name.ilike(term),
                Student.last_name.ilike(term),
                Student.email.ilike(term),
                Student.address.ilike(term),
                Block.name.ilike(term),
                Major.name.ilike(term),
                Program.code.ilike(term),
            )
        )

    program_id = args.get("program_id", type=int)
    if program_id:
        query = query.filter(Student.program_id == program_id)

    year_level_id = args.get("year_level_id", type=int)
    if year_level_id:
        query = query.filter(Student.year_level_id == year_level_id)

    major_id = args.get("major_id", type=int)
    if major_id:
        query = query.filter(Block.major_id == major_id)

    block_id = args.get("block_id", type=int)
    if block_id:
        query = query.filter(Student.block_id == block_id)

    status = args.get("status", "").strip()
    if not archived and status in ("Enrolled", "Irregular", "Graduated"):
        query = query.filter(Student.status == status)

    query = only_own_students(query, get_current_user())

    sort_key = args.get("sort", "date_desc")
    order_cols = STUDENT_SORT_OPTIONS.get(sort_key, STUDENT_SORT_OPTIONS["date_desc"])
    if archived and sort_key == "date_desc":
        return query.order_by(Student.archived_at.desc(), Student.id.desc())
    return query.order_by(*order_cols, Student.id.desc())


def safe_csv_cell(value):
    """Prevents spreadsheet formula injection in exported CSV files."""
    text = "" if value is None else str(value)
    return f"'{text}" if text and text[0] in ("=", "+", "-", "@", "\t", "\r") else text


def build_students_csv(students):
    """Converts a list of Student objects into a UTF-8 CSV string."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Student ID", "Last Name", "First Name", "Email", "Contact", "Address", "Program", "Major", "Year Level", "Block", "Status", "Date Added"])
    for s in students:
        writer.writerow([
            safe_csv_cell(s.student_no),
            safe_csv_cell(s.last_name),
            safe_csv_cell(s.first_name),
            safe_csv_cell(s.email),
            safe_csv_cell(s.contact_number),
            safe_csv_cell(s.address),
            safe_csv_cell(s.program.code if s.program else ""),
            safe_csv_cell(s.block.major.name if s.block and s.block.major else ""),
            safe_csv_cell(s.year_level.label if s.year_level else ""),
            safe_csv_cell(s.block.name if s.block else ""),
            safe_csv_cell(s.status),
            s.created_at.strftime("%Y-%m-%d %H:%M") if s.created_at else "",
        ])
    return output.getvalue()
