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


class YearLevel(db.Model):
    """Year Levels (1st Year - 4th Year)."""

    __tablename__ = "year_levels"

    id = db.Column(db.Integer, primary_key=True)
    level_number = db.Column(db.Integer, unique=True, nullable=False)
    label = db.Column(db.String(30), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    students = db.relationship("Student", back_populates="year_level", lazy="dynamic")


class Section(db.Model):
    """Class sections (e.g., Section A, Section B, Section C)."""

    __tablename__ = "sections"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(30), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    students = db.relationship("Student", back_populates="section", lazy="dynamic")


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
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id"), nullable=False, index=True)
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
    section = db.relationship("Section", back_populates="students")
    creator = db.relationship("User", foreign_keys=[created_by])
    updater = db.relationship("User", foreign_keys=[updated_by])
    archiver = db.relationship("User", foreign_keys=[archived_by])

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def formal_name(self):
        return f"{self.last_name}, {self.first_name}".strip()


class ActivityLog(db.Model):
    """Audit trail of logins, logouts, and record changes."""

    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(50), nullable=False, index=True)
    details = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)

    user = db.relationship("User", foreign_keys=[user_id])
