# Student Records System (Information Management System)

**Team 8 — Elective 4 (Special Topics on Web and Mobile 2)**

A simple, secure, web-based **Student Records System** built with **Python Flask**, **Flask-SQLAlchemy (MySQL)**, **Flask-WTF**, and **Bootstrap 5**. Every requirement from our project proposal is implemented in a clean, beginner-friendly structure that our team can easily read, explain, and present.

---

## Features by Role

- **Admin**: Full access — manage users & roles, activate/deactivate accounts (cannot lock out or demote self), configure Programs, Majors, Blocks & Year Levels (each program and major has its own number of blocks), restore archived student records, and view filterable Activity Logs.
- **Classes & Grades**: Admin adds subjects and classes and assigns staff. Staff enroll students and grade only their own classes. Submitted grades are locked and shown to students; only an Admin can reopen them.
- **Staff**: Limited to their own subjects and the students enrolled in them — dashboard overview, add/view/edit/archive those student records, auto-create Student Portal login accounts, search/filter/sort/paginate, export filtered CSV lists, and update own profile & password.
- **Student**: Read-only access — view own submitted grades and GWA per term, view own academic summary & full record only (protected against viewing other students' records), and change own password.

---

## Security & Optimization

- **Password Hashing**: Salted hashes via `werkzeug.security` (never plaintext)
- **SQL Injection Protection**: SQLAlchemy ORM parameterized queries + allow-listed sorting
- **CSRF Protection**: Flask-WTF tokens on every `POST` form (including logout, archive, restore, and toggles)
- **RBAC & IDOR Protection**: `@role_required(...)` checks role + live DB `is_active` status on every request
- **CSV Injection Protection**: Neutralizes exported cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r`
- **Database Optimization**: Normalized 3NF schema (10 tables), foreign keys, unique constraints, indexes, SQL `GROUP BY`, `joinedload()`, and pagination

---

## Tech Stack

- **Backend**: Python 3.12+, Flask, Flask-SQLAlchemy, PyMySQL, Flask-WTF, WTForms, email-validator
- **Database**: MySQL (XAMPP — database name: `student_records`)
- **Frontend**: Jinja2 Templates, Bootstrap 5.3.2 CDN, Poppins (Google Fonts), single custom stylesheet (`static/style.css`)

---

## Project Structure

```text
Endterm_Project/
├── .gitignore
├── README.md
├── requirements.txt
├── app.py              # Config, error handlers, & all Flask routes
├── academics.py        # Subjects, classes, enrollment, & grades routes
├── models.py           # 9 normalized SQLAlchemy ORM models
├── forms.py            # Flask-WTF form classes & validators
├── helpers.py          # RBAC decorators, logger, search query, CSV export
├── seed.py             # Creates `student_records` DB + small sample dataset
├── static/
│   ├── app.js          # Confirmation dialog, password toggle, phone tables, print
│   └── style.css       # Formal blue Bootstrap 5 theme
└── templates/          # Jinja2 HTML templates (`_macros.html` and `_alerts.html` hold shared UI)
```

---

## Setup Guide

1. **Create & activate virtual environment** (Windows PowerShell):
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
2. **Install dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```
3. **Start MySQL in XAMPP Control Panel** (port `3306`).
4. **Create database & load sample data** (safe to re-run — no duplicates; re-run after pulling updates to add new tables and columns):
   ```powershell
   python seed.py
   ```
5. **Run the Flask app**:
   ```powershell
   python app.py
   ```
6. Open **`http://127.0.0.1:5000`**.

> Optional environment variables if your MySQL credentials differ: `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DB`, `SECRET_KEY`.

---

## Demo Accounts

| Role | Username | Password |
|---|---|---|
| **Admin** | `admin` | `Admin@2026` |
| **Staff** | `staff1` | `Staff@2026` |
| **Staff** | `staff2` | `Staff@2026` |
| **Student** | `2026-0001` | `Student@2026-0001` |

Newly added students automatically receive a Student login account with username `<Student ID>` and temporary password `Student@<Student ID>`.

---

## Quick Presentation Demo Flow

1. **Admin (`admin`)**: Show Dashboard KPIs, Students per Program, Recent Activity.
2. **Add Student**: Create `2026-0009` and point out the auto-created Student login credentials.
3. **Search / Filter / Sort / Export CSV**: Filter by `BSIT`, sort by Name, export filtered CSV.
4. **Archive as Staff (`staff1`)**: Archive a student and show Restore is restricted to Admin.
5. **Restore & Logs as Admin (`admin`)**: Restore the archived record and open **Logs** to show the audit trail.
6. **Student (`2026-0001`)**: Show read-only own record and visit `/students` to confirm **403 Access Denied**.
