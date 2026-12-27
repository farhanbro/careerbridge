# CareerBridge BRAC

A full-stack university recruitment, internship, and career-matching web platform built for **BRAC University** using **Python 3.11+**, **FastAPI**, **Jinja2**, **Direct Parameterized SQL via PyMySQL (No ORM)**, **FPDF2**, and **Vanilla JavaScript**.

## Project Structure

```text
careerbridge-brac-py/
├── schema.sql                  # Pure MySQL DDL schema (all 9 tables, FKs, ENUMs, CHECKs, UNIQUE)
├── setup_db.py                 # Executes schema.sql & seeds demo rows via raw PyMySQL INSERTs
├── run.py                      # Uvicorn server launcher (http://127.0.0.1:8000)
├── requirements.txt
├── .env.example
└── app/
    ├── __init__.py
    ├── config.py               # Environment & MySQL/SMTP configuration
    ├── database.py             # Direct PyMySQL DictCursor connection & parameterized query helpers
    ├── enums.py                # Domain Enums & UTC helper
    ├── dependencies.py         # SQL JOIN session loader & @require_role RBAC guard
    ├── main.py                 # FastAPI app, SessionMiddleware & routers
    ├── security.py             # Bcrypt hashing, CSRF protection & flash msgs
    ├── templating.py           # Jinja2 renderer with global navbar/notif SQL count
    ├── routers/
    │   ├── auth.py             # /auth/login, /auth/register, /auth/logout (raw SQL)
    │   ├── student.py          # /student/* dashboard, apply, resume, PDF CV (raw SQL)
    │   ├── company.py          # /company/* CRUD, applicants, JOIN conflict check (raw SQL)
    │   ├── admin.py            # /admin/dashboard verification & moderation (raw SQL)
    │   └── api.py              # /api/notifications, /api/notifications/read (raw SQL)
    ├── services/
    │   ├── matching_engine.py  # Eligibility, weighted probability & UPSERT review SQL
    │   ├── notifier.py         # In-app notification INSERT SQL + smtplib email sender
    │   └── pdf_resume.py       # Standardized BRAC CV generator (fpdf2)
    ├── templates/              # Server-rendered Jinja2 HTML5 views
    └── static/
        ├── css/style.css       # BRAC-inspired navy/blue responsive UI
        └── js/main.js          # Tag skills, async fetch(), live filters
```

## Database Layer (Pure Raw SQL — Zero ORM)

- **Zero ORM / Zero SQLAlchemy**: `requirements.txt` has no `sqlalchemy` dependency and `app/models.py` is removed completely.
- **DDL Schema**: All 9 InnoDB tables (`user`, `student`, `company`, `admin`, `opportunity`, `application`, `eligibility_review`, `interview`, `notification`) live in [`schema.sql`](schema.sql) with `PRIMARY KEY`, `FOREIGN KEY ... ON DELETE CASCADE`, `UNIQUE(student_id, opportunity_id)`, `ENUM`, `CHECK`, and composite indexes.
- **Parameterized SQL Queries**:
  - [`app/database.py`](app/database.py): `get_db_connection()`, `get_db()`, `fetch_one()`, `fetch_all()`, and `execute_sql()` using `pymysql.cursors.DictCursor` (`Record` wrapper).
  - [`app/dependencies.py`](app/dependencies.py): `LEFT JOIN` across `user`, `student`, `company`, and `admin` per request.
  - [`app/routers/*.py`](app/routers) & [`app/services/*.py`](app/services): Explicit `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `JOIN`, and `COUNT(*)` statements with `%s` placeholders, explicit `conn.commit()`, and `conn.rollback()` on errors.

## Setup & Execution

1. **Create a virtual environment & install dependencies** (Python 3.11+):
   ```powershell
   cd careerbridge-brac-py
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure environment variables**:
   ```powershell
   copy .env.example .env
   ```
   Edit `.env` with your MySQL credentials (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME=careerbridge_brac`).

3. **Initialize MySQL database & seed demo data**:
   ```powershell
   python setup_db.py
   ```
   *(Pass `--reset` to drop tables and re-seed fresh demo records from `schema.sql`.)*

4. **Start the application**:
   ```powershell
   python run.py
   ```
   Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

## Seeded Demo Accounts (Password: `Password123!`)

| Role | Email | Notes |
| --- | --- | --- |
| **Admin** | `admin@bracu.ac.bd` | OCSAR System Admin |
| **Verified Company** | `talent@bracbank.com` | BRAC Bank PLC (`is_verified = 1`) |
| **Pending Company** | `hr@apexnext.io` | ApexNext Technologies (`is_verified = 0`) |
| **Student 1** | `araf.rahman@g.bracu.ac.bd` | CSE, CGPA 3.82, 1.5 yrs exp |
| **Student 2** | `tasnim.hossain@g.bracu.ac.bd` | CSE, CGPA 3.58, 0.5 yrs exp |
| **Student 3** | `farhan.kabir@g.bracu.ac.bd` | BBA, CGPA 3.35, 1.0 yrs exp |
