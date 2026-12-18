# CareerBridge BRAC

A full-stack university recruitment, internship, and career-matching web platform built for **BRAC University** using **Python 3.11+**, **FastAPI**, **Jinja2**, **SQLAlchemy ORM + PyMySQL (MySQL 8+)**, **FPDF2**, and **Vanilla JavaScript**.

## Project Structure

```text
careerbridge-brac-py/
├── app/
│   ├── __init__.py
│   ├── config.py               # Environment & MySQL/SMTP configuration
│   ├── database.py             # SQLAlchemy engine & session dependency
│   ├── dependencies.py         # Session auth & @require_role RBAC guard
│   ├── main.py                 # FastAPI app, SessionMiddleware & routers
│   ├── models.py               # EER Inheritance + Weak Entity ORM schema
│   ├── security.py             # Bcrypt hashing, CSRF protection & flash msgs
│   ├── templating.py           # Jinja2 renderer with global navbar/notif data
│   ├── routers/
│   │   ├── auth.py             # /auth/login, /auth/register, /auth/logout
│   │   ├── student.py          # /student/* dashboard, apply, resume, PDF CV
│   │   ├── company.py          # /company/* CRUD, applicants, interviews
│   │   ├── admin.py            # /admin/dashboard verification & moderation
│   │   └── api.py              # /api/notifications, /api/notifications/read
│   ├── services/
│   │   ├── matching_engine.py  # Eligibility & weighted probability engine
│   │   ├── notifier.py         # In-app Notification + smtplib email sender
│   │   └── pdf_resume.py       # Standardized BRAC CV generator (fpdf2)
│   ├── templates/              # Server-rendered Jinja2 HTML5 views
│   └── static/
│       ├── css/style.css       # BRAC-inspired navy/blue responsive UI
│       └── js/main.js          # Tag skills, async fetch(), live filters
├── requirements.txt
├── .env.example
├── setup_db.py
└── run.py
```

## Database Schema (EER Inheritance & Weak Entity)

- **USER** (`user_id`, `email`, `password_hash`, `role`, `status`, `created_at`)
- **STUDENT** (`student_id -> USER.user_id ON DELETE CASCADE`, `brac_id`, `full_name`, `department`, `cgpa`, `experience_years`, `skills` JSON, `phone`, `bio`)
- **COMPANY** (`company_id -> USER.user_id ON DELETE CASCADE`, `company_name`, `industry`, `website`, `description`, `is_verified`)
- **ADMIN** (`admin_id -> USER.user_id ON DELETE CASCADE`, `full_name`, `admin_level`)
- **OPPORTUNITY** (`opportunity_id`, `company_id`, `title`, `type`, `description`, `min_cgpa`, `required_exp`, `required_skills` JSON, `deadline`, `status`, `created_at`)
- **APPLICATION** (`application_id`, `student_id`, `opportunity_id`, `status`, `applied_at`, `UNIQUE(student_id, opportunity_id)`)
- **ELIGIBILITY_REVIEW** (`review_id`, `application_id UNIQUE ON DELETE CASCADE`, `cgpa_score`, `skill_match_pct`, `exp_score`, `probability_score`, `remarks`, `evaluated_at`)
- **INTERVIEW** (`interview_id`, `application_id UNIQUE ON DELETE CASCADE`, `interview_date`, `time_slot`, `format`, `location_or_link`, `confirmation_status`)
- **NOTIFICATION** (`notification_id`, `user_id`, `title`, `message`, `is_read`, `created_at`)

## Setup & Execution

1. **Create a virtual environment & install dependencies** (Python 3.11+):
   ```bash
   cd careerbridge-brac-py
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   # source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables**:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` with your MySQL credentials (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME=careerbridge_brac`). SMTP credentials are optional—when omitted, email notifications log cleanly to the console while in-app notifications still persist to MySQL.

3. **Initialize MySQL database & seed demo data**:
   ```bash
   python setup_db.py
   ```
   *(Pass `--reset` to drop and re-seed fresh demo records.)*

4. **Start the application**:
   ```bash
   python run.py
   ```
   Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

## Seeded Demo Accounts (Password: `Password123!`)

| Role | Email | Notes |
| --- | --- | --- |
| **Admin** | `admin@bracu.ac.bd` | OCSAR System Admin |
| **Verified Company** | `talent@bracbank.com` | BRAC Bank PLC (`is_verified = True`) |
| **Pending Company** | `hr@apexnext.io` | ApexNext Technologies (`is_verified = False`) |
| **Student 1** | `araf.rahman@g.bracu.ac.bd` | CSE, CGPA 3.82, 1.5 yrs exp |
| **Student 2** | `tasnim.hossain@g.bracu.ac.bd` | CSE, CGPA 3.58, 0.5 yrs exp |
| **Student 3** | `farhan.kabir@g.bracu.ac.bd` | BBA, CGPA 3.35, 1.0 yrs exp |

One-click demo login buttons are available directly on `/auth/login`.
