"""
helpers.py - Shared Utility Functions
Contains login/role checks, activity logging, search filtering, and CSV export.
"""

import csv
import io
import re
from functools import wraps
from flask import abort, flash, redirect, session, url_for
from sqlalchemy import or_
from sqlalchemy.orm import joinedload
from wtforms import SelectChoice

from models import ActivityLog, ClassOffering, Enrollment, Program, Section, Student, User, YearLevel, db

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


def populate_student_choices(form, student=None):
    """Loads active dropdown options (keeps current values when editing)."""
    programs = Program.query.filter(
        or_(Program.is_active.is_(True), Program.id == (student.program_id if student else -1))
    ).order_by(Program.code.asc()).all()
    years = YearLevel.query.filter(
        or_(YearLevel.is_active.is_(True), YearLevel.id == (student.year_level_id if student else -1))
    ).order_by(YearLevel.level_number.asc()).all()
    sections = Section.query.filter(
        or_(Section.is_active.is_(True), Section.id == (student.section_id if student else -1))
    ).order_by(Section.name.asc()).all()

    form.program_id.choices = [SelectChoice(p.id, f"{p.code} - {p.name}") for p in programs]
    form.year_level_id.choices = [SelectChoice(y.id, y.label) for y in years]
    form.section_id.choices = [SelectChoice(s.id, s.name) for s in sections]


def build_student_query(args, archived=False):
    """Shared search/filter/sort query used by both /students and /students/export."""
    query = (
        Student.query.options(
            joinedload(Student.program),
            joinedload(Student.year_level),
            joinedload(Student.section),
            joinedload(Student.creator),
            joinedload(Student.archiver),
        )
        .join(Program, Student.program_id == Program.id)
        .join(Section, Student.section_id == Section.id)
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
                Section.name.ilike(term),
                Program.code.ilike(term),
            )
        )

    program_id = args.get("program_id", type=int)
    if program_id:
        query = query.filter(Student.program_id == program_id)

    year_level_id = args.get("year_level_id", type=int)
    if year_level_id:
        query = query.filter(Student.year_level_id == year_level_id)

    status = args.get("status", "").strip()
    if not archived and status in ("Enrolled", "Irregular", "Graduated"):
        query = query.filter(Student.status == status)

    # Staff only: limit the list to students in the classes they handle
    user = get_current_user()
    if args.get("mine") and user and user.role == "Staff":
        my_ids = db.session.query(Enrollment.student_id).join(ClassOffering).filter(ClassOffering.teacher_id == user.id)
        query = query.filter(Student.id.in_(my_ids))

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
    writer.writerow(["Student ID", "Last Name", "First Name", "Email", "Contact", "Address", "Program", "Year Level", "Section", "Status", "Date Added"])
    for s in students:
        writer.writerow([
            safe_csv_cell(s.student_no),
            safe_csv_cell(s.last_name),
            safe_csv_cell(s.first_name),
            safe_csv_cell(s.email),
            safe_csv_cell(s.contact_number),
            safe_csv_cell(s.address),
            safe_csv_cell(s.program.code if s.program else ""),
            safe_csv_cell(s.year_level.label if s.year_level else ""),
            safe_csv_cell(s.section.name if s.section else ""),
            safe_csv_cell(s.status),
            s.created_at.strftime("%Y-%m-%d %H:%M") if s.created_at else "",
        ])
    return output.getvalue()
