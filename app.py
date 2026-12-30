"""
app.py - Main Flask Application & Routes
Student Records System (Information Management System)

Run locally:
    1. Start MySQL in XAMPP Control Panel
    2. python seed.py   (first time only)
    3. python app.py
"""

import mimetypes
import os
from datetime import datetime, timedelta
from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from wtforms import SelectChoice

from academics import academics, build_grade_report, open_classes_for
from forms import (
    ActionForm,
    ChangePasswordForm,
    LoginForm,
    ProfileForm,
    ProgramForm,
    StudentForm,
    UserForm,
    YearLevelForm,
)
from helpers import (
    all_blocks,
    build_student_query,
    build_students_csv,
    clean_text,
    get_current_user,
    get_student_or_403,
    log_activity,
    login_required,
    only_own_students,
    populate_student_choices,
    role_required,
    set_block_count,
)
from models import ActivityLog, Block, ClassOffering, Enrollment, Major, Program, Student, User, YearLevel, db

# =====================================================================
# CONFIGURATION (XAMPP MySQL defaults)
# =====================================================================
SYSTEM_NAME = "Student Records System"
ITEMS_PER_PAGE = 5
PAGE_SIZES = (5, 10, 25, 50)
DEFAULT_STUDENT_PASSWORD_PREFIX = "Student@"

MYSQL_HOST = os.environ.get("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.environ.get("MYSQL_PORT", "3306"))
MYSQL_USER = os.environ.get("MYSQL_USER", "root")
MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
MYSQL_DB = os.environ.get("MYSQL_DB", "student_records")

# Some Windows PCs label .js files as text/plain, which browsers refuse to run
mimetypes.add_type("text/javascript", ".js")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "student-records-secret-key-2026")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL") or (
    f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DB}?charset=utf8mb4"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=30)

if app.config["SQLALCHEMY_DATABASE_URI"].startswith("mysql"):
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True, "pool_recycle": 280}

db.init_app(app)
csrf = CSRFProtect(app)
app.register_blueprint(academics)


# =====================================================================
# GLOBAL TEMPLATE VARIABLES, SECURITY HEADERS & ERROR HANDLERS
# =====================================================================
@app.context_processor
def inject_globals():
    return {
        "current_user": get_current_user(),
        "action_form": ActionForm(),
        "system_name": SYSTEM_NAME,
        "current_year": datetime.now().year,
        "today": datetime.now().strftime("%A, %B %d, %Y"),
    }


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


def render_error(code, title, message):
    return render_template("error.html", code=code, title=title, message=message), code


@app.errorhandler(400)
def bad_request(e):
    return render_error(400, "Bad Request", "Your request or CSRF token is invalid or expired.")


@app.errorhandler(403)
def forbidden(e):
    return render_error(403, "Access Denied", "You do not have permission to view this page.")


@app.errorhandler(404)
def not_found(e):
    return render_error(404, "Page Not Found", "The page or record you requested does not exist.")


@app.errorhandler(500)
def server_error(e):
    db.session.rollback()
    return render_error(500, "Server Error", "Something went wrong. No incomplete changes were saved.")


# =====================================================================
# 1. AUTHENTICATION & PROFILE
# =====================================================================
@app.route("/")
def home():
    return redirect(url_for("dashboard") if get_current_user() else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user():
        return redirect(url_for("dashboard"))

    form = LoginForm()
    if form.validate_on_submit():
        identifier = clean_text(form.username.data)
        user = User.query.filter(
            or_(User.username == identifier, User.email == identifier.lower())
        ).first()

        if not user or not user.check_password(form.password.data):
            flash("Invalid username/email or password.", "danger")
            return render_template("login.html", form=form)

        if not user.is_active:
            flash("This account is deactivated. Contact the administrator.", "warning")
            return render_template("login.html", form=form)

        session.clear()
        session["user_id"] = user.id
        session["role"] = user.role
        session.permanent = True

        log_activity(user.id, "LOGIN", f"'{user.username}' ({user.role}) signed in.")
        db.session.commit()
        flash(f"Welcome back, {user.full_name}!", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", form=form)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    user = get_current_user()
    if user:
        log_activity(user.id, "LOGOUT", f"'{user.username}' signed out.")
        db.session.commit()
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("login"))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = get_current_user()
    profile_form = ProfileForm(prefix="profile")
    password_form = ChangePasswordForm(prefix="pw")

    # Handle profile update (Admin & Staff only)
    if profile_form.submit.data and user.role in ("Admin", "Staff"):
        if profile_form.validate_on_submit():
            new_email = clean_text(profile_form.email.data).lower()
            if User.query.filter(User.email == new_email, User.id != user.id).first():
                profile_form.email.errors.append("Email is already in use.")
            else:
                user.full_name = clean_text(profile_form.full_name.data)
                user.email = new_email
                log_activity(user.id, "UPDATE_PROFILE", f"Updated profile for '{user.username}'.")
                db.session.commit()
                flash("Profile updated.", "success")
                return redirect(url_for("profile"))

    # Handle password change (all roles)
    if password_form.submit.data and password_form.validate_on_submit():
        if not user.check_password(password_form.current_password.data):
            password_form.current_password.errors.append("Current password is incorrect.")
        else:
            user.set_password(password_form.new_password.data)
            log_activity(user.id, "CHANGE_PASSWORD", f"'{user.username}' changed their password.")
            db.session.commit()
            flash("Password updated successfully.", "success")
            return redirect(url_for("profile"))

    if request.method == "GET":
        profile_form.full_name.data = user.full_name
        profile_form.email.data = user.email

    return render_template("profile.html", user=user, profile_form=profile_form, password_form=password_form)


# =====================================================================
# 2. DASHBOARD
# =====================================================================
@app.route("/dashboard")
@login_required
def dashboard():
    user = get_current_user()

    if user.role == "Student":
        student = Student.query.options(
            joinedload(Student.program),
            joinedload(Student.year_level),
            joinedload(Student.block),
        ).filter_by(user_id=user.id).first()
        return render_template("dashboard.html", student=student)

    # Staff see figures and lists for their own students only
    students = only_own_students(Student.query, user)
    total_enrolled = students.filter(Student.is_archived.is_(False), Student.status.in_(["Enrolled", "Irregular"])).count()
    total_programs = Program.query.filter_by(is_active=True).count()
    total_archived = students.filter(or_(Student.is_archived.is_(True), Student.status == "Graduated")).count()
    total_users = User.query.count()
    total_classes = ClassOffering.query.filter_by(teacher_id=user.id).count()

    program_stats = (
        db.session.query(Program.id, Program.code, Program.name, func.count(Student.id).label("count"))
        .outerjoin(Student, (Student.program_id == Program.id) & Student.is_archived.is_(False) & Student.id.in_(students.with_entities(Student.id)))
        .filter(Program.is_active.is_(True))
        .group_by(Program.id, Program.code, Program.name)
        .order_by(Program.code.asc())
        .all()
    )

    recent_added = (
        students.options(joinedload(Student.program))
        .filter_by(is_archived=False)
        .order_by(Student.created_at.desc(), Student.id.desc())
        .limit(5)
        .all()
    )
    recent_updated = (
        students.options(joinedload(Student.program))
        .filter_by(is_archived=False)
        .order_by(Student.updated_at.desc(), Student.id.desc())
        .limit(5)
        .all()
    )
    logs = ActivityLog.query if user.role == "Admin" else ActivityLog.query.filter_by(user_id=user.id)
    recent_logs = (
        logs.options(joinedload(ActivityLog.user))
        .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
        .limit(5)
        .all()
    )

    return render_template(
        "dashboard.html",
        total_enrolled=total_enrolled,
        total_programs=total_programs,
        total_archived=total_archived,
        total_users=total_users,
        total_classes=total_classes,
        program_stats=program_stats,
        recent_added=recent_added,
        recent_updated=recent_updated,
        recent_logs=recent_logs,
        open_classes=open_classes_for(user),
    )


# =====================================================================
# 3. STUDENT RECORDS MANAGEMENT
# =====================================================================
@app.route("/my-record")
@role_required("Student")
def my_record():
    user = get_current_user()
    student = Student.query.options(
        joinedload(Student.program),
        joinedload(Student.year_level),
        joinedload(Student.block),
    ).filter_by(user_id=user.id).first()
    return render_template("student_detail.html", student=student, is_student_view=True)


@app.route("/students")
@role_required("Admin", "Staff")
def list_students():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", ITEMS_PER_PAGE, type=int)
    if per_page not in PAGE_SIZES:
        per_page = ITEMS_PER_PAGE
    pagination = build_student_query(request.args, archived=False).paginate(
        page=page, per_page=per_page, error_out=False
    )
    filters = {
        "q": clean_text(request.args.get("q", "")),
        "program_id": request.args.get("program_id", type=int),
        "year_level_id": request.args.get("year_level_id", type=int),
        "major_id": request.args.get("major_id", type=int),
        "block_id": request.args.get("block_id", type=int),
        "status": request.args.get("status", ""),
        "sort": request.args.get("sort", "date_desc"),
        "per_page": per_page,
    }
    return render_template(
        "students.html",
        students=pagination.items,
        pagination=pagination,
        programs=Program.query.order_by(Program.code.asc()).all(),
        years=YearLevel.query.order_by(YearLevel.level_number.asc()).all(),
        majors=Major.query.order_by(Major.name.asc()).all(),
        blocks=all_blocks(),
        page_sizes=PAGE_SIZES,
        filters=filters,
    )


@app.route("/students/bulk", methods=["POST"])
@role_required("Admin", "Staff")
def bulk_update_students():
    """Applies one change to all ticked students. The change looks like 'status:Irregular' or 'block:2'."""
    user = get_current_user()
    back = redirect(url_for("list_students"))
    students = only_own_students(Student.query, user).filter(
        Student.id.in_(request.form.getlist("student_ids", type=int)), Student.is_archived.is_(False)
    ).all()
    kind, _, value = request.form.get("change", "").partition(":")
    if not students or not kind:
        flash("Tick at least one student and choose a change.", "warning")
        return back

    if kind == "archive":
        for s in students:
            archive_record(s, user)
        done = "archived"
    elif kind == "status" and value in ("Enrolled", "Irregular", "Graduated"):
        for s in students:
            s.status, s.updated_by = value, user.id
        done = f"set to {value}"
    elif kind in ("year", "block") and value.isdigit():
        target = db.session.get(YearLevel if kind == "year" else Block, int(value))
        if not target or not target.is_active:
            abort(400)
        others = [s.student_no for s in students if kind == "block" and s.program_id != target.program_id]
        if others:
            flash(f"{target.name} is for {target.group_label}. Not in that program: {', '.join(others)}. No student was moved.", "warning")
            return back
        for s in students:
            setattr(s, "year_level_id" if kind == "year" else "block_id", target.id)
            s.updated_by = user.id
        done = f"moved to {target.label}"
    else:
        abort(400)

    log_activity(user.id, "BULK_UPDATE", f"{', '.join(s.student_no for s in students)} {done}.")
    db.session.commit()
    flash(f"{len(students)} student{'' if len(students) == 1 else 's'} {done}.", "success")
    return back


def archive_record(student, user):
    """Marks a student as archived (saved when caller commits)."""
    student.previous_status = student.status
    student.status = "Archived"
    student.is_archived = True
    student.archived_at = datetime.now()
    student.archived_by = user.id
    student.updated_by = user.id


@app.route("/students/export")
@role_required("Admin", "Staff")
def export_students():
    user = get_current_user()
    students = build_student_query(request.args, archived=False).all()
    log_activity(user.id, "EXPORT_CSV", f"Exported {len(students)} student record(s) to CSV.")
    db.session.commit()
    return Response(
        build_students_csv(students),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=student_records.csv"},
    )


@app.route("/students/add", methods=["GET", "POST"])
@role_required("Admin", "Staff")
def add_student():
    user = get_current_user()
    form = StudentForm()
    populate_student_choices(form)
    if user.role == "Admin":
        del form.class_id
    else:
        # Staff only see students in their classes, so a new student goes straight into one of them
        my_classes = open_classes_for(user, limit=None)
        if not my_classes:
            flash("You need a class that is still open for grading before you can add a student. Ask an admin to assign one.", "warning")
            return redirect(url_for("list_students"))
        form.class_id.choices = [SelectChoice(0, "Select a class")] + [
            SelectChoice(c.id, f"{c.subject.code}, {c.block_label}, {c.term}") for c in my_classes
        ]

    if form.validate_on_submit():
        student_no = clean_text(form.student_no.data).upper()
        first_name = clean_text(form.first_name.data)
        last_name = clean_text(form.last_name.data)
        email = clean_text(form.email.data).lower()

        has_error = False
        if Student.query.filter_by(student_no=student_no).first() or User.query.filter_by(username=student_no).first():
            form.student_no.errors.append("Student ID is already in use.")
            has_error = True
        if Student.query.filter_by(email=email).first() or User.query.filter_by(email=email).first():
            form.email.errors.append("Email address is already registered.")
            has_error = True

        if not has_error:
            temp_password = f"{DEFAULT_STUDENT_PASSWORD_PREFIX}{student_no}"
            try:
                # Auto-create linked Student login account
                student_user = User(username=student_no, email=email, full_name=f"{first_name} {last_name}", role="Student", is_active=True)
                student_user.set_password(temp_password)
                db.session.add(student_user)
                db.session.flush()

                student = Student(
                    student_no=student_no,
                    user_id=student_user.id,
                    first_name=first_name,
                    last_name=last_name,
                    email=email,
                    contact_number=clean_text(form.contact_number.data),
                    address=clean_text(form.address.data),
                    program_id=form.program_id.data,
                    year_level_id=form.year_level_id.data,
                    block_id=form.block_id.data,
                    status=form.status.data,
                    created_by=user.id,
                    updated_by=user.id,
                )
                db.session.add(student)
                db.session.flush()
                if form.class_id:
                    db.session.add(Enrollment(class_id=form.class_id.data, student_id=student.id))

                log_activity(user.id, "CREATE_STUDENT", f"Added student {student_no} ({student.full_name}) and created login account.")
                db.session.commit()
                flash(f"Student added! Login — Username: {student_no} | Temp Password: {temp_password}", "success")
                return redirect(url_for("view_student", student_id=student.id))
            except IntegrityError:
                db.session.rollback()
                flash("Duplicate Student ID or email detected.", "danger")

    return render_template("student_form.html", form=form, title="Add Student", is_edit=False)


@app.route("/students/<int:student_id>")
@role_required("Admin", "Staff")
def view_student(student_id):
    get_student_or_403(student_id)
    student = Student.query.options(
        joinedload(Student.program),
        joinedload(Student.year_level),
        joinedload(Student.block),
        joinedload(Student.user_account),
        joinedload(Student.creator),
        joinedload(Student.updater),
        joinedload(Student.archiver),
    ).filter_by(id=student_id).first_or_404()
    # Admin sees every subject. Staff see only the subjects they teach.
    user = get_current_user()
    report = build_grade_report(student, teacher_id=None if user.role == "Admin" else user.id)
    return render_template("student_detail.html", student=student, is_student_view=False, report=report)


@app.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@role_required("Admin", "Staff")
def edit_student(student_id):
    user = get_current_user()
    student = get_student_or_403(student_id)
    if student.is_archived:
        flash("Restore this archived record before editing.", "warning")
        return redirect(url_for("view_student", student_id=student.id))

    form = StudentForm()
    del form.class_id
    populate_student_choices(form, student=student)

    if form.validate_on_submit():
        student_no = clean_text(form.student_no.data).upper()
        first_name = clean_text(form.first_name.data)
        last_name = clean_text(form.last_name.data)
        email = clean_text(form.email.data).lower()

        has_error = False
        if (
            Student.query.filter(Student.student_no == student_no, Student.id != student.id).first()
            or User.query.filter(User.username == student_no, User.id != (student.user_id or -1)).first()
        ):
            form.student_no.errors.append("Student ID is already in use.")
            has_error = True
        if (
            Student.query.filter(Student.email == email, Student.id != student.id).first()
            or User.query.filter(User.email == email, User.id != (student.user_id or -1)).first()
        ):
            form.email.errors.append("Email address is already registered.")
            has_error = True

        if not has_error:
            student.student_no = student_no
            student.first_name = first_name
            student.last_name = last_name
            student.email = email
            student.contact_number = clean_text(form.contact_number.data)
            student.address = clean_text(form.address.data)
            student.program_id = form.program_id.data
            student.year_level_id = form.year_level_id.data
            student.block_id = form.block_id.data
            student.status = form.status.data
            student.updated_by = user.id

            if student.user_account:
                student.user_account.username = student_no
                student.user_account.email = email
                student.user_account.full_name = student.full_name

            log_activity(user.id, "UPDATE_STUDENT", f"Updated student {student_no} ({student.full_name}).")
            try:
                db.session.commit()
                flash("Student record updated.", "success")
                return redirect(url_for("view_student", student_id=student.id))
            except IntegrityError:
                db.session.rollback()
                flash("Duplicate Student ID or email detected.", "danger")
    elif request.method == "GET":
        form.student_no.data = student.student_no
        form.first_name.data = student.first_name
        form.last_name.data = student.last_name
        form.email.data = student.email
        form.contact_number.data = student.contact_number
        form.address.data = student.address
        form.program_id.data = student.program_id
        form.year_level_id.data = student.year_level_id
        form.major_id.data = student.major_id
        form.block_id.data = student.block_id
        form.status.data = student.status

    return render_template("student_form.html", form=form, title="Edit Student", is_edit=True, student=student)


@app.route("/students/<int:student_id>/archive", methods=["POST"])
@role_required("Admin", "Staff")
def archive_student(student_id):
    user = get_current_user()
    student = get_student_or_403(student_id)
    if not student.is_archived:
        archive_record(student, user)
        log_activity(user.id, "ARCHIVE_STUDENT", f"Archived student {student.student_no} ({student.full_name}).")
        db.session.commit()
        flash(f"Student {student.student_no} archived.", "success")
    return redirect(url_for("list_students"))


@app.route("/students/archived")
@role_required("Admin", "Staff")
def archived_students():
    page = request.args.get("page", 1, type=int)
    pagination = build_student_query(request.args, archived=True).paginate(
        page=page, per_page=ITEMS_PER_PAGE, error_out=False
    )
    filters = {"q": clean_text(request.args.get("q", "")), "block_id": request.args.get("block_id", type=int)}
    return render_template(
        "archived.html",
        students=pagination.items,
        pagination=pagination,
        blocks=all_blocks(),
        filters=filters,
    )


@app.route("/students/<int:student_id>/restore", methods=["POST"])
@role_required("Admin")
def restore_student(student_id):
    user = get_current_user()
    student = db.session.get(Student, student_id)
    if not student:
        abort(404)
    if student.is_archived:
        restored = student.previous_status or "Enrolled"
        student.status = restored
        student.previous_status = None
        student.is_archived = False
        student.archived_at = None
        student.archived_by = None
        student.updated_by = user.id
        log_activity(user.id, "RESTORE_STUDENT", f"Restored student {student.student_no} as {restored}.")
        db.session.commit()
        flash(f"Student {student.student_no} restored as {restored}.", "success")
    return redirect(url_for("archived_students"))


# =====================================================================
# 4. USER MANAGEMENT (ADMIN ONLY)
# =====================================================================
@app.route("/users")
@role_required("Admin")
def list_users():
    page = request.args.get("page", 1, type=int)
    q = clean_text(request.args.get("q", ""))
    role = request.args.get("role", "").strip()

    query = User.query
    if q:
        term = f"%{q}%"
        query = query.filter(or_(User.username.ilike(term), User.full_name.ilike(term), User.email.ilike(term)))
    if role in ("Admin", "Staff", "Student"):
        query = query.filter(User.role == role)

    pagination = query.order_by(User.role.asc(), User.full_name.asc()).paginate(
        page=page, per_page=ITEMS_PER_PAGE, error_out=False
    )
    return render_template("users.html", users=pagination.items, pagination=pagination, filters={"q": q, "role": role})


@app.route("/users/add", methods=["GET", "POST"])
@role_required("Admin")
def add_user():
    admin = get_current_user()
    form = UserForm()
    if form.validate_on_submit():
        username = clean_text(form.username.data)
        email = clean_text(form.email.data).lower()

        if not form.password.data:
            form.password.errors.append("Password is required for new accounts.")
        if User.query.filter_by(username=username).first():
            form.username.errors.append("Username is already taken.")
        if User.query.filter_by(email=email).first():
            form.email.errors.append("Email address is already registered.")

        if not form.errors:
            new_user = User(username=username, email=email, full_name=clean_text(form.full_name.data), role=form.role.data, is_active=True)
            new_user.set_password(form.password.data)
            db.session.add(new_user)
            log_activity(admin.id, "CREATE_USER", f"Created {new_user.role} account '{username}'.")
            db.session.commit()
            flash(f"User '{username}' created.", "success")
            return redirect(url_for("list_users"))

    return render_template("user_form.html", form=form, title="Add User Account", is_edit=False)


@app.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def edit_user(user_id):
    admin = get_current_user()
    target = db.session.get(User, user_id)
    if not target:
        abort(404)

    form = UserForm()
    if form.validate_on_submit():
        username = clean_text(form.username.data)
        email = clean_text(form.email.data).lower()

        if User.query.filter(User.username == username, User.id != target.id).first():
            form.username.errors.append("Username is already taken.")
        if User.query.filter(User.email == email, User.id != target.id).first():
            form.email.errors.append("Email address is already registered.")
        if target.id == admin.id and form.role.data != "Admin":
            form.role.errors.append("You cannot remove your own Admin role.")

        if not form.errors:
            target.username = username
            target.email = email
            target.full_name = clean_text(form.full_name.data)
            target.role = form.role.data
            if form.password.data:
                target.set_password(form.password.data)
            log_activity(admin.id, "UPDATE_USER", f"Updated user '{username}' ({target.role}).")
            db.session.commit()
            flash(f"User '{username}' updated.", "success")
            return redirect(url_for("list_users"))
    elif request.method == "GET":
        form.username.data = target.username
        form.full_name.data = target.full_name
        form.email.data = target.email
        form.role.data = target.role

    return render_template("user_form.html", form=form, title=f"Edit User — {target.username}", is_edit=True)


@app.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required("Admin")
def toggle_user(user_id):
    admin = get_current_user()
    target = db.session.get(User, user_id)
    if not target:
        abort(404)
    if target.id == admin.id:
        flash("You cannot deactivate your own Admin account.", "warning")
        return redirect(url_for("list_users"))

    target.is_active = not target.is_active
    state = "activated" if target.is_active else "deactivated"
    log_activity(admin.id, "ACTIVATE_USER" if target.is_active else "DEACTIVATE_USER", f"Account '{target.username}' {state}.")
    db.session.commit()
    flash(f"Account '{target.username}' {state}.", "success")
    return redirect(url_for("list_users"))


# =====================================================================
# 5. SYSTEM SETTINGS — PROGRAMS, MAJORS, BLOCKS & YEAR LEVELS (ADMIN ONLY)
# =====================================================================
@app.route("/settings", methods=["GET", "POST"])
@role_required("Admin")
def settings():
    admin = get_current_user()
    program_form = ProgramForm(prefix="prog")
    year_form = YearLevelForm(prefix="year")

    if program_form.submit.data and program_form.validate_on_submit():
        code = clean_text(program_form.code.data).upper()
        if Program.query.filter_by(code=code).first():
            program_form.code.errors.append(f"Program '{code}' already exists.")
        else:
            program = Program(code=code, name=clean_text(program_form.name.data), is_active=True)
            db.session.add(program)
            db.session.flush()
            set_block_count(program, None, 1)
            log_activity(admin.id, "CREATE_PROGRAM", f"Added program '{code}'.")
            db.session.commit()
            flash(f"Program '{code}' added with one block. Set its majors and number of blocks below.", "success")
            return redirect(url_for("edit_program", program_id=program.id))

    if year_form.submit.data and year_form.validate_on_submit():
        label = clean_text(year_form.label.data)
        if YearLevel.query.filter(or_(YearLevel.level_number == year_form.level_number.data, YearLevel.label == label)).first():
            year_form.label.errors.append("Year level already exists.")
        else:
            db.session.add(YearLevel(level_number=year_form.level_number.data, label=label, is_active=True))
            log_activity(admin.id, "CREATE_YEAR_LEVEL", f"Added year level '{label}'.")
            db.session.commit()
            flash(f"Year Level '{label}' added.", "success")
            return redirect(url_for("settings"))

    return render_template(
        "settings.html",
        program_form=program_form,
        year_form=year_form,
        programs=Program.query.order_by(Program.code.asc()).all(),
        years=YearLevel.query.order_by(YearLevel.level_number.asc()).all(),
    )


@app.route("/settings/programs/<int:program_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def edit_program(program_id):
    admin = get_current_user()
    program = db.session.get(Program, program_id)
    if not program:
        abort(404)

    form = ProgramForm()
    if form.validate_on_submit():
        code = clean_text(form.code.data).upper()
        if Program.query.filter(Program.code == code, Program.id != program.id).first():
            form.code.errors.append(f"Program '{code}' already exists.")
        else:
            program.code = code
            program.name = clean_text(form.name.data)
            log_activity(admin.id, "UPDATE_PROGRAM", f"Updated program '{code}'.")
            db.session.commit()
            flash(f"Program '{code}' updated.", "success")
            return redirect(url_for("edit_program", program_id=program.id))
    elif request.method == "GET":
        form.code.data = program.code
        form.name.data = program.name

    # One row for students without a major, then one row per major
    rows = []
    for major in [None, *program.majors]:
        blocks = [b for b in program.blocks if b.major_id == (major.id if major else None) and b.is_active]
        students = Student.query.join(Block, Student.block_id == Block.id).filter(
            Block.program_id == program.id, Block.major_id == (major.id if major else None), Student.is_archived.is_(False)
        ).count()
        rows.append({"major": major, "blocks": blocks, "students": students})
    return render_template("program_edit.html", form=form, program=program, rows=rows)


def read_major_and_count(program, major=None):
    """Reads the major name and number of blocks. Returns (name, count, error)."""
    name = clean_text(request.form.get("name", ""))
    count = request.form.get("count", type=int)
    if count is None or not 0 <= count <= 26:
        return name, count, "The number of blocks must be from 0 to 26."
    if not 2 <= len(name) <= 100:
        return name, count, "The major name must have 2 to 100 characters."
    if any(m.name.lower() == name.lower() and m is not major for m in program.majors):
        return name, count, f"{program.code} already has a major named '{name}'."
    return name, count, None


@app.route("/settings/programs/<int:program_id>/majors", methods=["POST"])
@role_required("Admin")
def add_major(program_id):
    admin = get_current_user()
    program = db.session.get(Program, program_id) or abort(404)
    name, count, error = read_major_and_count(program)
    if error:
        flash(error, "warning")
    else:
        major = Major(program_id=program.id, name=name)
        db.session.add(major)
        db.session.flush()
        set_block_count(program, major, count)
        log_activity(admin.id, "CREATE_MAJOR", f"Added major '{name}' to {program.code} with {count} block(s).")
        db.session.commit()
        flash(f"Major '{name}' added with {count} block{'' if count == 1 else 's'}.", "success")
    return redirect(url_for("edit_program", program_id=program.id))


@app.route("/settings/programs/<int:program_id>/blocks", methods=["POST"])
@role_required("Admin")
def save_blocks(program_id):
    """Saves one row: the number of blocks, and the name if the row is a major."""
    admin = get_current_user()
    program = db.session.get(Program, program_id) or abort(404)
    back = redirect(url_for("edit_program", program_id=program.id))
    major = None
    if request.form.get("major_id"):
        major = Major.query.filter_by(id=request.form.get("major_id", type=int), program_id=program.id).first_or_404()

    if major:
        name, count, error = read_major_and_count(program, major)
    else:
        name, count = "No major", request.form.get("count", type=int)
        error = None if count is not None and 0 <= count <= 26 else "The number of blocks must be from 0 to 26."
    if error:
        flash(error, "warning")
        return back

    occupied = set_block_count(program, major, count)
    if occupied:
        names = ", ".join(sorted(b.name for b in occupied))
        db.session.rollback()
        flash(f"Not saved. {names} still has students. Move them to another block first.", "warning")
        return back
    if major:
        major.name = name
    log_activity(admin.id, "UPDATE_BLOCKS", f"{program.code}, {name}: {count} block(s).")
    db.session.commit()
    flash(f"{name}: {count} block{'' if count == 1 else 's'} saved.", "success")
    return back


@app.route("/settings/majors/<int:major_id>/delete", methods=["POST"])
@role_required("Admin")
def delete_major(major_id):
    admin = get_current_user()
    major = db.session.get(Major, major_id) or abort(404)
    program, name = major.program, major.name
    set_block_count(program, major, 0)
    db.session.flush()
    if Block.query.filter_by(major_id=major.id).count():  # blocks with students or classes are kept
        db.session.rollback()
        flash(f"'{name}' cannot be removed because students or classes are still using it.", "warning")
    else:
        db.session.delete(major)
        log_activity(admin.id, "DELETE_MAJOR", f"Removed major '{name}' from {program.code}.")
        db.session.commit()
        flash(f"Major '{name}' removed.", "success")
    return redirect(url_for("edit_program", program_id=program.id))


@app.route("/settings/programs/<int:program_id>/toggle", methods=["POST"])
@role_required("Admin")
def toggle_program(program_id):
    admin = get_current_user()
    program = db.session.get(Program, program_id)
    if not program:
        abort(404)
    program.is_active = not program.is_active
    state = "activated" if program.is_active else "deactivated"
    log_activity(admin.id, "UPDATE_PROGRAM", f"Program '{program.code}' {state}.")
    db.session.commit()
    flash(f"Program '{program.code}' {state}.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/years/<int:year_id>/toggle", methods=["POST"])
@role_required("Admin")
def toggle_year(year_id):
    admin = get_current_user()
    yl = db.session.get(YearLevel, year_id)
    if not yl:
        abort(404)
    yl.is_active = not yl.is_active
    state = "activated" if yl.is_active else "deactivated"
    log_activity(admin.id, "UPDATE_YEAR_LEVEL", f"Year Level '{yl.label}' {state}.")
    db.session.commit()
    flash(f"Year Level '{yl.label}' {state}.", "success")
    return redirect(url_for("settings"))


# =====================================================================
# 6. ACTIVITY LOGS (ADMIN ONLY)
# =====================================================================
@app.route("/logs")
@role_required("Admin")
def activity_logs():
    page = request.args.get("page", 1, type=int)
    q = clean_text(request.args.get("q", ""))
    action = request.args.get("action", "").strip()
    user_id = request.args.get("user_id", type=int)

    query = ActivityLog.query.options(joinedload(ActivityLog.user))
    if q:
        query = query.filter(ActivityLog.details.ilike(f"%{q}%"))
    if action:
        query = query.filter(ActivityLog.action == action)
    if user_id:
        query = query.filter(ActivityLog.user_id == user_id)

    pagination = query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).paginate(
        page=page, per_page=10, error_out=False
    )
    actions = [row[0] for row in db.session.query(ActivityLog.action).distinct().order_by(ActivityLog.action.asc()).all()]

    return render_template(
        "logs.html",
        logs=pagination.items,
        pagination=pagination,
        actions=actions,
        users=User.query.order_by(User.full_name.asc()).all(),
        filters={"q": q, "action": action, "user_id": user_id},
    )


if __name__ == "__main__":
    app.run(debug=True)
