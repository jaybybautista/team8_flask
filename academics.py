"""
academics.py - Subjects, Classes, Enrollment & Grades

Who can do what:
    Admin   : manage subjects and classes, assign staff, enroll students, view and reopen grades
    Staff   : enroll students and give grades in their OWN classes only
    Student : view their own grades once the class grades are submitted
"""

import csv
import io
import re
from datetime import datetime
from decimal import Decimal

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from sqlalchemy import or_
from sqlalchemy.orm import joinedload, selectinload
from wtforms import SelectChoice

from forms import ClassForm, SubjectForm
from helpers import all_blocks, clean_text, get_current_user, log_activity, populate_student_choices, role_required, safe_csv_cell
from models import Block, ClassOffering, Enrollment, Student, Subject, User, db

academics = Blueprint("academics", __name__)

CLASSES_PER_PAGE = 10
MAX_NAME_MATCHES = 10
SEMESTERS = ("1st Semester", "2nd Semester", "Summer")
GRADE_PATTERN = re.compile(r"^[1-5](\.\d{1,2})?$")


# =====================================================================
# SHARED HELPERS
# =====================================================================
def current_term():
    """Returns (school_year, semester) for today. School years start in August."""
    today = datetime.now()
    if today.month >= 8:
        return f"{today.year}-{today.year + 1}", SEMESTERS[0]
    return f"{today.year - 1}-{today.year}", SEMESTERS[1] if today.month <= 5 else SEMESTERS[2]


def class_query():
    return ClassOffering.query.options(
        joinedload(ClassOffering.subject),
        joinedload(ClassOffering.program),
        joinedload(ClassOffering.year_level),
        joinedload(ClassOffering.block).joinedload(Block.major),
        joinedload(ClassOffering.teacher),
        selectinload(ClassOffering.enrollments),
    )


def get_class_or_403(class_id):
    """Loads a class. Staff may only open classes assigned to them."""
    user = get_current_user()
    offering = class_query().filter(ClassOffering.id == class_id).first_or_404()
    if user.role != "Admin" and offering.teacher_id != user.id:
        abort(403)
    return offering


def open_classes_for(user, limit=5):
    """Classes whose grades are not submitted yet (used on the dashboard)."""
    query = class_query().filter(ClassOffering.submitted_at.is_(None))
    if user.role != "Admin":
        query = query.filter(ClassOffering.teacher_id == user.id)
    return query.order_by(ClassOffering.school_year.desc(), ClassOffering.id.desc()).limit(limit).all()


def build_grade_report(student, teacher_id=None):
    """Groups a student's enrollments by term, newest first, with the weighted average (GWA)."""
    query = (
        Enrollment.query.join(ClassOffering)
        .options(
            joinedload(Enrollment.offering).joinedload(ClassOffering.subject),
            joinedload(Enrollment.offering).joinedload(ClassOffering.teacher),
        )
        .filter(Enrollment.student_id == student.id)
    )
    if teacher_id:
        query = query.filter(ClassOffering.teacher_id == teacher_id)

    terms = {}
    for enrollment in query.all():
        offering = enrollment.offering
        terms.setdefault((offering.school_year, SEMESTERS.index(offering.semester)), []).append(enrollment)

    report = []
    for key in sorted(terms, reverse=True):
        rows = sorted(terms[key], key=lambda e: e.offering.subject.code)
        counted = [e for e in rows if e.offering.is_submitted and e.grade is not None]
        units = sum(e.offering.subject.units for e in counted)
        points = sum(e.grade * e.offering.subject.units for e in counted)
        report.append({
            "label": rows[0].offering.term,
            "rows": rows,
            "gwa": (points / units).quantize(Decimal("0.01")) if units else None,
            "is_complete": all(e.offering.is_submitted for e in rows),
        })
    return report


def enrollable_students():
    return Student.query.filter(Student.is_archived.is_(False), Student.status.in_(["Enrolled", "Irregular"]))


def ids_taking_subject(offering):
    """Students already taking this subject in the same term, in this or any other class."""
    rows = (
        db.session.query(Enrollment.student_id)
        .join(ClassOffering)
        .filter(
            ClassOffering.subject_id == offering.subject_id,
            ClassOffering.school_year == offering.school_year,
            ClassOffering.semester == offering.semester,
        )
    )
    return {row[0] for row in rows}


def back_to_class(offering):
    return redirect(url_for("academics.view_class", class_id=offering.id))


def blocked_if_submitted(offering):
    """Returns a redirect when the class is locked, otherwise None."""
    if offering.is_submitted:
        flash("Grades for this class are already submitted. An admin must reopen it first.", "warning")
        return back_to_class(offering)
    return None


# =====================================================================
# SUBJECTS (ADMIN ONLY)
# =====================================================================
@academics.route("/subjects", methods=["GET", "POST"])
@role_required("Admin")
def list_subjects():
    admin = get_current_user()
    form = SubjectForm()
    if form.validate_on_submit():
        code = clean_text(form.code.data).upper()
        if Subject.query.filter_by(code=code).first():
            form.code.errors.append(f"Subject '{code}' already exists.")
        else:
            db.session.add(Subject(code=code, title=clean_text(form.title.data), units=form.units.data))
            log_activity(admin.id, "CREATE_SUBJECT", f"Added subject '{code}'.")
            db.session.commit()
            flash(f"Subject '{code}' added.", "success")
            return redirect(url_for("academics.list_subjects"))
    return render_template("subjects.html", form=form, subjects=Subject.query.order_by(Subject.code.asc()).all())


@academics.route("/subjects/<int:subject_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def edit_subject(subject_id):
    admin = get_current_user()
    subject = db.session.get(Subject, subject_id) or abort(404)
    form = SubjectForm(obj=subject)
    if form.validate_on_submit():
        code = clean_text(form.code.data).upper()
        if Subject.query.filter(Subject.code == code, Subject.id != subject.id).first():
            form.code.errors.append(f"Subject '{code}' already exists.")
        else:
            subject.code, subject.title, subject.units = code, clean_text(form.title.data), form.units.data
            log_activity(admin.id, "UPDATE_SUBJECT", f"Updated subject '{code}'.")
            db.session.commit()
            flash(f"Subject '{code}' updated.", "success")
            return redirect(url_for("academics.list_subjects"))
    return render_template("subject_edit.html", form=form, subject=subject)


@academics.route("/subjects/<int:subject_id>/toggle", methods=["POST"])
@role_required("Admin")
def toggle_subject(subject_id):
    admin = get_current_user()
    subject = db.session.get(Subject, subject_id) or abort(404)
    subject.is_active = not subject.is_active
    state = "activated" if subject.is_active else "deactivated"
    log_activity(admin.id, "UPDATE_SUBJECT", f"Subject '{subject.code}' {state}.")
    db.session.commit()
    flash(f"Subject '{subject.code}' {state}.", "success")
    return redirect(url_for("academics.list_subjects"))


# =====================================================================
# CLASSES
# =====================================================================
@academics.route("/classes")
@role_required("Admin", "Staff")
def list_classes():
    user = get_current_user()
    filters = {
        "q": clean_text(request.args.get("q", "")),
        "term": request.args.get("term", ""),
        "block_id": request.args.get("block_id", type=int),
        "state": request.args.get("state", ""),
    }
    query = class_query().join(Subject).join(User, ClassOffering.teacher_id == User.id)
    terms = db.session.query(ClassOffering.school_year, ClassOffering.semester).distinct()
    if user.role != "Admin":
        query = query.filter(ClassOffering.teacher_id == user.id)
        terms = terms.filter(ClassOffering.teacher_id == user.id)

    if filters["q"]:
        like = f"%{filters['q']}%"
        query = query.filter(or_(Subject.code.ilike(like), Subject.title.ilike(like), User.full_name.ilike(like)))
    if "|" in filters["term"]:
        school_year, semester = filters["term"].split("|", 1)
        query = query.filter(ClassOffering.school_year == school_year, ClassOffering.semester == semester)
    if filters["block_id"]:
        query = query.filter(ClassOffering.block_id == filters["block_id"])
    if filters["state"] == "open":
        query = query.filter(ClassOffering.submitted_at.is_(None))
    elif filters["state"] == "submitted":
        query = query.filter(ClassOffering.submitted_at.isnot(None))

    pagination = query.order_by(
        ClassOffering.school_year.desc(), ClassOffering.semester.desc(), Subject.code.asc(), ClassOffering.id.asc()
    ).paginate(page=request.args.get("page", 1, type=int), per_page=CLASSES_PER_PAGE, error_out=False)
    return render_template(
        "classes.html",
        classes=pagination.items,
        pagination=pagination,
        filters=filters,
        terms=sorted((tuple(t) for t in terms), reverse=True),
        blocks=all_blocks(),
    )


def fill_class_choices(form, offering=None):
    subjects = Subject.query.filter(
        or_(Subject.is_active.is_(True), Subject.id == (offering.subject_id if offering else -1))
    ).order_by(Subject.code.asc())
    teachers = User.query.filter(
        or_(
            (User.role == "Staff") & User.is_active.is_(True),
            User.id == (offering.teacher_id if offering else -1),
        )
    ).order_by(User.full_name.asc())
    form.subject_id.choices = [SelectChoice(s.id, f"{s.code} - {s.title}") for s in subjects]
    form.teacher_id.choices = [SelectChoice(t.id, t.full_name) for t in teachers]
    form.semester.choices = [SelectChoice(s, s) for s in SEMESTERS]
    populate_student_choices(form, student=offering)  # program, year level and block


CLASS_KEY_FIELDS = ("subject_id", "program_id", "year_level_id", "block_id", "school_year", "semester")


def duplicate_class(form, exclude_id=None):
    query = ClassOffering.query.filter_by(**{name: form[name].data for name in CLASS_KEY_FIELDS})
    return query.filter(ClassOffering.id != (exclude_id or -1)).first()


@academics.route("/classes/add", methods=["GET", "POST"])
@role_required("Admin")
def add_class():
    admin = get_current_user()
    form = ClassForm()
    fill_class_choices(form)
    if request.method == "GET":
        form.school_year.data, form.semester.data = current_term()
    if form.validate_on_submit():
        if duplicate_class(form):
            form.subject_id.errors.append("This class already exists for the same block and term.")
        else:
            offering = ClassOffering(teacher_id=form.teacher_id.data, **{n: form[n].data for n in CLASS_KEY_FIELDS})
            db.session.add(offering)
            db.session.flush()
            log_activity(admin.id, "CREATE_CLASS", f"Added class {offering.name} for {offering.teacher.full_name}.")
            db.session.commit()
            flash("Class added. You can now enroll students.", "success")
            return back_to_class(offering)
    return render_template("class_form.html", form=form, title="Add Class", offering=None)


@academics.route("/classes/<int:class_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def edit_class(class_id):
    admin = get_current_user()
    offering = get_class_or_403(class_id)
    form = ClassForm(obj=offering)
    fill_class_choices(form, offering)
    # Once students are enrolled, only the assigned staff may change
    teacher_only = bool(offering.enrollments)
    if teacher_only:
        for name in (*CLASS_KEY_FIELDS, "major_id"):
            del form[name]
    if form.validate_on_submit():
        if not teacher_only and duplicate_class(form, offering.id):
            form.subject_id.errors.append("This class already exists for the same block and term.")
        else:
            offering.teacher_id = form.teacher_id.data
            if not teacher_only:
                for name in CLASS_KEY_FIELDS:
                    setattr(offering, name, form[name].data)
            db.session.flush()
            db.session.refresh(offering)
            log_activity(admin.id, "UPDATE_CLASS", f"Updated class {offering.name}, assigned to {offering.teacher.full_name}.")
            db.session.commit()
            flash("Class updated.", "success")
            return back_to_class(offering)
    return render_template("class_form.html", form=form, title="Edit Class", offering=offering)


@academics.route("/classes/<int:class_id>/delete", methods=["POST"])
@role_required("Admin")
def delete_class(class_id):
    admin = get_current_user()
    offering = get_class_or_403(class_id)
    if offering.enrollments:
        flash("A class with enrolled students cannot be deleted.", "warning")
        return back_to_class(offering)
    log_activity(admin.id, "DELETE_CLASS", f"Deleted empty class {offering.name}.")
    db.session.delete(offering)
    db.session.commit()
    flash("Class deleted.", "success")
    return redirect(url_for("academics.list_classes"))


def match_names(students, text):
    """Students whose name contains every typed word, in any order (e.g., "aquino jas")."""
    words = text.replace(",", " ").lower().split()
    if len("".join(words)) < 2:  # one letter would list almost everyone
        return []
    return [s for s in students if all(w in s.full_name.lower() for w in words)]


def render_class(offering, entered=None, errors=None):
    user = get_current_user()
    enrollments = (
        Enrollment.query.options(joinedload(Enrollment.student).joinedload(Student.program))
        .join(Student)
        .filter(Enrollment.class_id == offering.id)
        .order_by(Student.last_name.asc(), Student.first_name.asc())
        .all()
    )
    taken = ids_taking_subject(offering)
    available = [] if offering.is_submitted else [
        s for s in enrollable_students().order_by(Student.last_name.asc(), Student.first_name.asc()) if s.id not in taken
    ]
    in_block = [
        s for s in available
        if (s.program_id, s.year_level_id, s.block_id) == (offering.program_id, offering.year_level_id, offering.block_id)
    ]
    find = clean_text(request.args.get("find", ""))
    matches = match_names(available, find)
    return render_template(
        "class_detail.html",
        find=find,
        matches=matches[:MAX_NAME_MATCHES],
        more_matches=len(matches) > MAX_NAME_MATCHES,
        offering=offering,
        enrollments=enrollments,
        available=available if user.role == "Admin" else [],  # staff search instead, so other students are not listed
        in_block=in_block,
        can_grade=offering.teacher_id == user.id and user.role == "Staff" and not offering.is_submitted,
        entered=entered or {},
        errors=errors or {},
    )


@academics.route("/classes/<int:class_id>")
@role_required("Admin", "Staff")
def view_class(class_id):
    return render_class(get_class_or_403(class_id))


# =====================================================================
# ENROLLMENT
# =====================================================================
@academics.route("/classes/<int:class_id>/enroll", methods=["POST"])
@role_required("Admin", "Staff")
def enroll_students(class_id):
    """Enrolls one student by ID number, or everyone in the class block. A name shows the matching students."""
    user = get_current_user()
    offering = get_class_or_403(class_id)
    blocked = blocked_if_submitted(offering)
    if blocked:
        return blocked

    query = enrollable_students()
    if request.form.get("whole_block"):
        students = query.filter_by(
            program_id=offering.program_id, year_level_id=offering.year_level_id, block_id=offering.block_id
        ).all()
    else:
        typed = clean_text(request.form.get("student_no", ""))
        students = query.filter(Student.student_no == typed.upper()).all()
        if not students:
            taken = ids_taking_subject(offering)
            if match_names([s for s in query if s.id not in taken], typed):
                return redirect(url_for("academics.view_class", class_id=offering.id, find=typed))
            flash(f"No active student matches '{typed}', or the student is already taking this subject." if len(typed) > 1
                  else "Type a Student ID, or at least two letters of a name.", "warning")
            return back_to_class(offering)

    taken = ids_taking_subject(offering)
    new = [s for s in students if s.id not in taken]
    if not new:
        flash("No one was added. The student is already taking this subject this term." if students
              else "There are no students to enroll in this block.", "warning")
        return back_to_class(offering)

    db.session.add_all([Enrollment(class_id=offering.id, student_id=s.id) for s in new])
    log_activity(user.id, "ENROLL_STUDENT", f"Enrolled {', '.join(s.student_no for s in new)} in {offering.name}.")
    db.session.commit()
    flash(f"{len(new)} student{'' if len(new) == 1 else 's'} enrolled.", "success")
    return back_to_class(offering)


@academics.route("/classes/<int:class_id>/remove/<int:enrollment_id>", methods=["POST"])
@role_required("Admin", "Staff")
def remove_enrollment(class_id, enrollment_id):
    user = get_current_user()
    offering = get_class_or_403(class_id)
    enrollment = Enrollment.query.filter_by(id=enrollment_id, class_id=offering.id).first_or_404()
    blocked = blocked_if_submitted(offering)
    if blocked:
        return blocked
    if enrollment.is_graded:
        flash("This student already has a grade. Type DRP as the grade if the student dropped the class.", "warning")
        return back_to_class(offering)
    log_activity(user.id, "REMOVE_ENROLLMENT", f"Removed {enrollment.student.student_no} from {offering.name}.")
    db.session.delete(enrollment)
    db.session.commit()
    flash("Student removed from the class.", "success")
    return back_to_class(offering)


# =====================================================================
# GRADES
# =====================================================================
def read_grade(text):
    """Returns (grade, mark, error) from what staff typed. Blank means not graded yet."""
    text = (text or "").strip().upper()
    if not text:
        return None, None, None
    if text in Enrollment.MARKS:
        return None, text, None
    if not GRADE_PATTERN.match(text) or Decimal(text) > 5:
        return None, None, "Enter 1.00 to 5.00, INC, or DRP"
    return Decimal(text), None, None


@academics.route("/classes/<int:class_id>/grades", methods=["POST"])
@role_required("Staff")
def save_grades(class_id):
    """Saves a draft, or saves and submits. Nothing is saved if any grade is invalid."""
    user = get_current_user()
    offering = get_class_or_403(class_id)
    blocked = blocked_if_submitted(offering)
    if blocked:
        return blocked

    entered, errors, changes = {}, {}, []
    for e in offering.enrollments:
        name = f"grade-{e.id}"
        if name not in request.form:
            continue  # enrolled after this page was opened
        entered[name] = request.form[name]
        grade, mark, error = read_grade(entered[name])
        if error:
            errors[name] = error
        elif (e.grade, e.mark) != (grade, mark):
            changes.append((e, grade, mark))

    if errors:
        flash("Nothing was saved. Correct the highlighted grades and try again.", "danger")
        return render_class(offering, entered, errors)

    for e, grade, mark in changes:
        e.grade, e.mark = grade, mark
        e.graded_by, e.graded_at = user.id, datetime.now()
    if changes:
        log_activity(user.id, "UPDATE_GRADES", f"Updated grades of {', '.join(c[0].student.student_no for c in changes)} in {offering.name}.")

    if request.form.get("action") == "submit":
        missing = sum(1 for e in offering.enrollments if not e.is_graded)
        if not offering.enrollments or missing:
            db.session.commit()
            flash(f"Draft saved, but not submitted. {missing} student{' still needs' if missing == 1 else 's still need'} a grade."
                  if missing else "Enroll students before submitting grades.", "warning")
            return back_to_class(offering)
        offering.submitted_at = datetime.now()
        log_activity(user.id, "SUBMIT_GRADES", f"Submitted grades for {offering.name}.")
        flash("Grades submitted. Students can now view them.", "success")
    else:
        flash("Draft saved. Students cannot see these grades until you submit them.", "success")
    db.session.commit()
    return back_to_class(offering)


@academics.route("/classes/<int:class_id>/reopen", methods=["POST"])
@role_required("Admin")
def reopen_grades(class_id):
    admin = get_current_user()
    offering = get_class_or_403(class_id)
    if offering.is_submitted:
        offering.submitted_at = None
        log_activity(admin.id, "REOPEN_GRADES", f"Reopened grades for {offering.name}.")
        db.session.commit()
        flash("Class reopened. Its grades are hidden from students until submitted again.", "success")
    return back_to_class(offering)


@academics.route("/classes/<int:class_id>/export")
@role_required("Admin", "Staff")
def export_grades(class_id):
    user = get_current_user()
    offering = get_class_or_403(class_id)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Student ID", "Last Name", "First Name", "Grade", "Remarks"])
    for e in sorted(offering.enrollments, key=lambda e: (e.student.last_name, e.student.first_name)):
        writer.writerow([
            safe_csv_cell(e.student.student_no), safe_csv_cell(e.student.last_name), safe_csv_cell(e.student.first_name),
            e.grade_text, e.remarks,
        ])
    log_activity(user.id, "EXPORT_GRADES", f"Exported the grade sheet of {offering.name}.")
    db.session.commit()
    filename = re.sub(r"[^A-Za-z0-9]+", "_", f"grades_{offering.subject.code}_{offering.block_label}")
    return Response(output.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={filename}.csv"})


@academics.route("/my-grades")
@role_required("Student")
def my_grades():
    student = Student.query.filter_by(user_id=get_current_user().id).first()
    return render_template("my_grades.html", student=student, report=build_grade_report(student) if student else [])
