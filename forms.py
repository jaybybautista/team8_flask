"""
forms.py - Flask-WTF Forms & Input Validators
Every form automatically includes CSRF protection via {{ form.hidden_tag() }}.
"""

import re
from flask_wtf import FlaskForm
from wtforms import (
    IntegerField,
    PasswordField,
    SelectChoice,
    SelectField,
    StringField,
    SubmitField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    NumberRange,
    Optional,
    Regexp,
    ValidationError,
)

from models import Block, db


def strong_password(form, field):
    """Requires uppercase, lowercase, and at least one digit."""
    pw = field.data or ""
    if not pw:
        return
    if not re.search(r"[A-Z]", pw) or not re.search(r"[a-z]", pw) or not re.search(r"[0-9]", pw):
        raise ValidationError("Password must include uppercase, lowercase, and a number.")


class ActionForm(FlaskForm):
    """Empty CSRF-only form for POST buttons (logout, archive, restore, toggle)."""
    pass


class LoginForm(FlaskForm):
    username = StringField("Username or Email", validators=[DataRequired(), Length(max=120)])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Sign In")


class ProfileForm(FlaskForm):
    full_name = StringField("Full Name", validators=[DataRequired(), Length(min=3, max=120)])
    email = StringField("Email Address", validators=[DataRequired(), Email(), Length(max=120)])
    submit = SubmitField("Save Profile")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Current Password", validators=[DataRequired()])
    new_password = PasswordField("New Password", validators=[DataRequired(), Length(min=8, max=128), strong_password])
    confirm_password = PasswordField("Confirm New Password", validators=[DataRequired(), EqualTo("new_password", message="Passwords must match.")])
    submit = SubmitField("Update Password")


class UserForm(FlaskForm):
    """Used for both creating and editing user accounts."""
    username = StringField(
        "Username",
        validators=[
            DataRequired(),
            Length(min=3, max=50),
            Regexp(r"^[A-Za-z0-9._-]+$", message="Letters, numbers, dots, underscores, or hyphens only."),
        ],
    )
    full_name = StringField("Full Name", validators=[DataRequired(), Length(min=3, max=120)])
    email = StringField("Email Address", validators=[DataRequired(), Email(), Length(max=120)])
    role = SelectField(
        "Role",
        choices=[
            SelectChoice("Staff", "Staff"),
            SelectChoice("Admin", "Admin"),
            SelectChoice("Student", "Student"),
        ],
        validators=[DataRequired()],
    )
    password = PasswordField("Password", validators=[Optional(), Length(min=8, max=128), strong_password])
    confirm_password = PasswordField("Confirm Password", validators=[Optional(), EqualTo("password", message="Passwords must match.")])
    submit = SubmitField("Save Account")


class BlockCheck:
    """Makes sure the chosen block belongs to the chosen program and major."""

    def validate_block_id(self, field):
        block = db.session.get(Block, field.data)
        if block and self.program_id.data and (block.program_id, block.major_id or 0) != (self.program_id.data, self.major_id.data):
            raise ValidationError("Choose a block under the selected program and major.")


class StudentForm(BlockCheck, FlaskForm):
    student_no = StringField(
        "Student ID Number",
        validators=[
            DataRequired(),
            Length(min=4, max=30),
            Regexp(r"^[A-Za-z0-9-]+$", message="Use letters, numbers, and hyphens only (e.g., 2026-0009)."),
        ],
    )
    first_name = StringField("First Name", validators=[DataRequired(), Length(min=2, max=60)])
    last_name = StringField("Last Name", validators=[DataRequired(), Length(min=2, max=60)])
    email = StringField("Email Address", validators=[DataRequired(), Email(), Length(max=120)])
    contact_number = StringField(
        "Contact Number",
        validators=[DataRequired(), Length(min=7, max=25), Regexp(r"^[0-9+\-\s()]{7,25}$", message="Invalid phone number.")],
    )
    address = StringField("Address", validators=[DataRequired(), Length(min=5, max=255)])
    program_id = SelectField("Program / Course", coerce=int, validators=[DataRequired()])
    major_id = SelectField("Major", coerce=int, default=0)
    year_level_id = SelectField("Year Level", coerce=int, validators=[DataRequired()])
    block_id = SelectField("Block", coerce=int, validators=[DataRequired()])
    status = SelectField(
        "Status",
        choices=[
            SelectChoice("Enrolled", "Enrolled"),
            SelectChoice("Irregular", "Irregular"),
            SelectChoice("Graduated", "Graduated"),
        ],
        validators=[DataRequired()],
    )
    class_id = SelectField("Enroll in Class", coerce=int, validators=[DataRequired()])  # staff only, when adding
    submit = SubmitField("Save Student")


class ProgramForm(FlaskForm):
    code = StringField(
        "Program Code",
        validators=[DataRequired(), Length(min=2, max=20), Regexp(r"^[A-Za-z0-9-]+$", message="Letters, numbers, or hyphens only.")],
    )
    name = StringField("Program Name", validators=[DataRequired(), Length(min=5, max=150)])
    submit = SubmitField("Save Program")


class YearLevelForm(FlaskForm):
    level_number = IntegerField("Level #", validators=[DataRequired(), NumberRange(min=1, max=6)])
    label = StringField("Label", validators=[DataRequired(), Length(min=3, max=30)])
    submit = SubmitField("Add Year Level")


class SubjectForm(FlaskForm):
    code = StringField(
        "Subject Code",
        validators=[DataRequired(), Length(min=2, max=20), Regexp(r"^[A-Za-z0-9 -]+$", message="Letters, numbers, spaces, or hyphens only.")],
    )
    title = StringField("Subject Title", validators=[DataRequired(), Length(min=3, max=150)])
    units = IntegerField("Units", validators=[DataRequired(), NumberRange(min=1, max=12)])
    submit = SubmitField("Save Subject")


class ClassForm(BlockCheck, FlaskForm):
    subject_id = SelectField("Subject", coerce=int, validators=[DataRequired()])
    teacher_id = SelectField("Assigned Staff", coerce=int, validators=[DataRequired()])
    program_id = SelectField("Program / Course", coerce=int, validators=[DataRequired()])
    major_id = SelectField("Major", coerce=int, default=0)
    year_level_id = SelectField("Year Level", coerce=int, validators=[DataRequired()])
    block_id = SelectField("Block", coerce=int, validators=[DataRequired()])
    school_year = StringField("School Year", validators=[DataRequired()])
    semester = SelectField("Semester", validators=[DataRequired()])
    submit = SubmitField("Save Class")

    def validate_school_year(self, field):
        match = re.fullmatch(r"(\d{4})-(\d{4})", (field.data or "").strip())
        if not match or int(match[2]) != int(match[1]) + 1:
            raise ValidationError("Use two consecutive years, such as 2026-2027.")
        field.data = match[0]
