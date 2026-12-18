# CareerBridge BRAC — Faculty Presentation & Viva Study Guide

Keep this guide open during your presentation. Every file path, route, function name, line range, table name, and seeded credential below is verified directly against the `careerbridge-brac-py/` codebase.

---

## 1. High-Level Architecture Map

### Folder-by-Folder Breakdown

```text
careerbridge-brac-py/
├── run.py                          # Uvicorn dev server launcher (http://127.0.0.1:8000)
├── setup_db.py                     # MySQL DB creator (ensure_database_exists) & demo seeder (seed_demo_data)
├── requirements.txt                # Python 3.11+ dependencies (FastAPI, SQLAlchemy, PyMySQL, Passlib, FPDF2)
├── .env / .env.example             # DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME, SECRET_KEY, SMTP_*
└── app/
    ├── __init__.py
    ├── main.py                     # FastAPI app instance, SessionMiddleware, StaticFiles mount, exception handlers, router registration
    ├── config.py                   # Pydantic BaseSettings (Settings.database_url, server_url, smtp_configured)
    ├── database.py                 # SQLAlchemy engine, SessionLocal, DeclarativeBase (Base), get_db() dependency
    ├── models.py                   # 9 MySQL InnoDB ORM models (EER Inheritance + Weak Entity + constraints)
    ├── security.py                 # Bcrypt hashing (hash_password, verify_password), CSRF tokens, flash messages
    ├── dependencies.py             # Session auth (get_current_user_optional, get_current_user) & @require_role RBAC decorator
    ├── templating.py               # Jinja2Templates setup + render_template() injecting csrf_token, flashes, unread_count
    ├── routers/                    # Backend route controllers (HTTP + JSON)
    │   ├── auth.py                 # /auth/login, /auth/register, /auth/logout
    │   ├── student.py              # /student/dashboard, /opportunities, /apply, /applications, /interviews, /resume, /resume/pdf
    │   ├── company.py              # /company/dashboard, /opportunities (CRUD), /applicants, /interviews/schedule
    │   ├── admin.py                # /admin/dashboard, company verify/revoke, user suspend/activate, job moderation
    │   └── api.py                  # /api/health, /api/notifications, /api/notifications/read
    ├── services/                   # Business logic & external integrations
    │   ├── matching_engine.py      # evaluate_match(), upsert_eligibility_review(), recalculate_student_reviews()
    │   ├── notifier.py             # create_notification(), send_email_notification() via smtplib, event triggers
    │   └── pdf_resume.py           # BracResumePDF & generate_student_resume_pdf() using fpdf2
    ├── templates/                  # Server-rendered HTML5 Jinja2 views
    │   ├── base.html               # Shared navbar, role links, CSRF meta tag, notification bell dropdown, flash alerts
    │   ├── auth/                   # login.html, register.html
    │   ├── student/                # dashboard.html, opportunities.html, applications.html, interviews.html, resume.html
    │   ├── company/                # dashboard.html, opportunities.html, applicants.html, interviews.html
    │   └── admin/                  # dashboard.html
    └── static/                     # Frontend CSS3 & Vanilla JS
        ├── css/style.css           # BRAC navy/blue responsive dashboard styling, badges, tag pills, modals, toasts
        └── js/main.js              # Tag skill widget, async fetch() handlers, live search, validation, demo login
```

### How a Request Travels (Browser → Database → Back)

```text
Browser (Jinja2 HTML Form or Vanilla JS fetch() with X-CSRF-Token)
   │
   ▼
1. FastAPI ASGI + SessionMiddleware (app/main.py)
   - Reads & verifies signed `careerbridge_session` cookie (itsdangerous).
   │
   ▼
2. Router Endpoint + Dependencies (app/routers/*.py + app/dependencies.py)
   - `get_db()` opens a per-request SQLAlchemy `Session` (app/database.py).
   - `get_current_user()` loads `User` + joined `student`/`company`/`admin` profile from MySQL.
   - `@require_role("STUDENT" | "COMPANY" | "ADMIN")` blocks unauthorized roles with HTTP 403.
   - `verify_csrf_token()` validates form `csrf_token` or `X-CSRF-Token` header via `hmac.compare_digest`.
   │
   ▼
3. Domain Services (app/services/*.py)
   - `matching_engine.py` computes CGPA/experience/skill eligibility & weighted probability.
   - `notifier.py` writes `notification` rows and triggers `smtplib` email (or logs fallback).
   - `pdf_resume.py` generates binary PDF bytes in memory via `fpdf2`.
   │
   ▼
4. SQLAlchemy ORM → PyMySQL → MySQL 8+ (`careerbridge_brac` InnoDB tables)
   - Parameterized prepared statements (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `JOIN`) execute safely and commit.
   │
   ▼
5. Response Back to Browser
   - Either `render_template()` returns server-rendered HTML (`Jinja2Templates`)
   - Or `RedirectResponse(..., status_code=303)` (Post/Redirect/Get pattern)
   - Or `JSONResponse` (for async `fetch()` calls like One-Click Apply, stage changes, notifications)
   - Or `Response(media_type="application/pdf")` for CV download.
```

---

## 2. Feature-by-Feature Code Mapping (All 9 Core Features)

### Feature 1: User Registration, Login, Session & RBAC (`USER`, `STUDENT`, `COMPANY`, `ADMIN`)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/auth/login.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/auth/login.html): Login form `#login-form` (`POST /auth/login`) and One-Click Demo Login buttons (`[data-demo-email]`, handled in `initAuthForms()` at [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L438-L449)).
  - [app/templates/auth/register.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/auth/register.html): Role-switching registration form `#register-form` (`#register-role` toggles `#student-fields`, `#company-fields`, `#admin-fields` + client-side validation in [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L369-L435)).
  - [app/templates/base.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/base.html#L57-L60): Logout form (`POST /auth/logout`).
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /auth/login` → `login_page()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L32-L46))
  - `POST /auth/login` → `login_submit()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L49-L93))
  - `GET /auth/register` → `register_page()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L96-L109))
  - `POST /auth/register` → `register_submit()` with `BaseRegisterSchema` Pydantic validation ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L112-L266))
  - `POST /auth/logout` → `logout()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L269-L277))
  - Security & RBAC: `hash_password()`, `verify_password()`, `verify_csrf_token()` ([app/security.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/security.py#L11-L41)); `get_current_user_optional()`, `get_current_user()`, `require_role()` ([app/dependencies.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/dependencies.py#L32-L136)); `SessionMiddleware` ([app/main.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/main.py#L31-L38)).
- **Database Table(s) & Key SQL/ORM Operation**:
  - Tables: `user` (superclass), `student` (`student_id -> user.user_id ON DELETE CASCADE`), `company` (`company_id -> user.user_id ON DELETE CASCADE`), `admin` (`admin_id -> user.user_id ON DELETE CASCADE`) in [app/models.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/models.py#L72-L190).
  - Operations: `SELECT` on `user` by unique `email` (`db.query(User).filter(User.email == clean_email).first()`); uniqueness check on `student.brac_id`; `INSERT` into `user` (`db.flush()` to get generated `user_id`), followed by `INSERT` into the matching subclass table (`student`, `company` with `is_verified=False`, or `admin`). On every protected request, `get_current_user_optional` runs a `LEFT OUTER JOIN` (`joinedload`) loading `User` + subclass profile and rejects `SUSPENDED` accounts.
- **How to Explain It in 2 Sentences**:
  > "We modeled authentication using EER superclass-subclass inheritance where `user` holds shared credentials, roles, and statuses, while `student`, `company`, and `admin` store role-specific attributes linked by `ON DELETE CASCADE` primary/foreign keys. Passwords are hashed with bcrypt, forms are protected by session-bound CSRF tokens, and every protected route enforces access with our `@require_role(...)` decorator and signed `SessionMiddleware` cookies."

---

### Feature 2: Opportunity Posting & Management (CRUD + Search/Filter)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/company/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/opportunities.html):
    - **Create**: "Post New Opportunity" form (`POST /company/opportunities`) with tag-based `[data-skill-input]` widget ([app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L34-L112)); hidden for unverified companies (`not company.is_verified`).
    - **Read + Filter**: Filter bar (`GET /company/opportunities` with `q`, `status_filter`, `opp_type`) + instant client-side live search (`data-live-search=".company-opp-row"` in [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L355-L366)).
    - **Update**: "Edit" button (`[data-edit-opp]`) opens `#edit-opp-modal` (`POST /company/opportunities/{id}/edit`), plus "Close / Reopen" button (`POST /company/opportunities/{id}/toggle-status`).
    - **Delete**: "Delete" button (`POST /company/opportunities/{id}/delete`).
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html): Student search & filter bar (`q`, `opp_type`, `eligible_only=1`) + live card filtering (`data-live-search=".opp-card"`).
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /company/opportunities` → `opportunities_page()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L134-L176))
  - `POST /company/opportunities` → `create_opportunity()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L179-L251))
  - `POST /company/opportunities/{opportunity_id}/edit` → `edit_opportunity()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L254-L318))
  - `POST /company/opportunities/{opportunity_id}/toggle-status` → `toggle_opportunity_status()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L321-L361))
  - `POST /company/opportunities/{opportunity_id}/delete` → `delete_opportunity()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L364-L391))
  - `GET /student/opportunities` → `opportunities_list()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L152-L225))
- **Database Table(s) & Key SQL/ORM Operation**:
  - Tables: `opportunity` (`company_id -> company.company_id ON DELETE CASCADE`, JSON `required_skills`), `company`, `application`, `eligibility_review`.
  - Operations: `INSERT` into `opportunity` (only if `company.is_verified` is True) followed by matching-student notifications; `SELECT` filtered by `company_id`, `status`, `type`; `UPDATE` on `opportunity` automatically re-runs `upsert_eligibility_review()` for existing applicants; `DELETE` cascades to dependent `application` and `eligibility_review` rows. Student browsing joins `opportunity` with `company` filtering `Opportunity.status == 'OPEN'` and `Company.is_verified == True`.
- **How to Explain It in 2 Sentences**:
  > "Verified recruiters have full Create, Read, Update, and Delete control over job and internship postings, including tag-based required skills, minimum CGPA, experience thresholds, and deadlines. Whenever a recruiter edits an opportunity's criteria, the backend automatically recalculates all existing applicants' eligibility reviews, while students can live-search and filter only verified `OPEN` postings."

---

### Feature 3: Application Management & Duplicate Prevention

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html#L82-L90) & [app/templates/student/dashboard.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/dashboard.html#L88-L96): "One-Click Apply" button (`[data-apply-btn]`, handled asynchronously via `fetch('/student/apply')` in `initApplyButtons()` at [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L221-L258)). Already-applied roles render a disabled `Applied (...)` button.
  - [app/templates/student/applications.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/applications.html): Student's application list with stage badges and review breakdowns.
  - [app/templates/company/applicants.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/applicants.html#L57-L61): Recruiter stage dropdown (`[data-stage-select]`) triggering `fetch('/company/applicants/{id}/status')` in `initStageSelectors()` ([app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L261-L296)).
- **Backend File(s) & Exact Function/Route Name**:
  - `POST /student/apply` → `apply_opportunity()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L228-L334))
  - `GET /student/applications` → `applications_list()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L337-L368))
  - `GET /company/applicants` → `applicants_page()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L394-L470))
  - `POST /company/applicants/{application_id}/status` → `update_applicant_status()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L473-L537))
- **Database Table(s) & Key SQL/ORM Operation**:
  - Table: `application` with `UniqueConstraint("student_id", "opportunity_id", name="uq_student_opportunity")` ([app/models.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/models.py#L231-L276)).
  - Operations: Before inserting, `apply_opportunity` verifies the opportunity is `OPEN` and the company is verified, checks for an existing `(student_id, opportunity_id)` row, and catches SQLAlchemy `IntegrityError` (HTTP `409 Conflict`) if two requests race. Recruiter stage updates verify ownership via `JOIN opportunity` (`Opportunity.company_id == company.company_id`), `UPDATE application.status`, and notify the student.
- **How to Explain It in 2 Sentences**:
  > "Students apply with a single async `fetch()` click, while duplicate applications are blocked at three layers: a disabled button in the UI, a pre-insert check in Python, and a MySQL `UNIQUE(student_id, opportunity_id)` constraint. Recruiters can transition candidates across `PENDING`, `SHORTLISTED`, `INTERVIEW_SCHEDULED`, `ACCEPTED`, and `REJECTED` in real time without page reloads."

---

### Feature 4: Eligibility & Matching Analysis (CGPA, Experience, Skill Overlap)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html#L47-L60) & [app/templates/student/dashboard.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/dashboard.html#L65-L76): Color-coded PASS/FAIL criteria badges (`CGPA >= min_cgpa`, `Exp >= required_exp`, `Skills matched/total`).
  - [app/templates/company/applicants.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/applicants.html#L65-L79): Recruiter review panel showing the exact same PASS/FAIL criteria badges and matched vs. missing skills per applicant.
- **Backend File(s) & Exact Function/Route Name**:
  - `parse_skills_input()` & `evaluate_match(student, opportunity)` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L11-L112))
  - Called by `dashboard()`, `opportunities_list()`, `applications_list()`, `resume_builder()` in [app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py), `applicants_page()` in [app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L442), and `notify_matching_students_for_opportunity()` in [app/services/notifier.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/notifier.py#L91).
- **Database Table(s) & Key SQL/ORM Operation**:
  - Tables: `student` (`cgpa`, `experience_years`, JSON `skills`), `opportunity` (`min_cgpa`, `required_exp`, JSON `required_skills`).
  - Operations: Queries load `Student` and `Opportunity` objects (`JOIN company` to filter verified open roles), and Python evaluates `student.cgpa >= opportunity.min_cgpa`, `student.experience_years >= opportunity.required_exp`, and case-insensitive set intersection (`student_skills ∩ required_skills`; `skills_pass` requires `>= 50%` overlap when skills are specified).
- **How to Explain It in 2 Sentences**:
  > "Our `evaluate_match()` function in `matching_engine.py` compares each student's CGPA, experience years, and case-insensitive skill set against an opportunity's minimum thresholds. It returns structured PASS/FAIL flags and matched/missing skill lists that render directly on both student opportunity cards and the recruiter's applicant review panel."

---

### Feature 5: Review & Weighted Probability Score (`ELIGIBILITY_REVIEW` Weak Entity)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/applications.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/applications.html#L25-L49): Displays the persisted 4-card breakdown (`Shortlist Probability`, `Skill Match (40%)`, `CGPA Score (35%)`, `Experience Score (25%)`) and automated evaluation remarks.
  - [app/templates/company/applicants.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/applicants.html#L76-L93) & [app/templates/admin/dashboard.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/admin/dashboard.html#L179-L216): Sorts applicants by `probability_score` descending and shows remarks.
- **Backend File(s) & Exact Function/Route Name**:
  - `evaluate_match()` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L61-L112)):
    - `skill_match_pct = (len(matched_skills) / len(required_skills)) * 100` (or `100.0` if no skills mandated)
    - `cgpa_score = min((student_cgpa / 4.0) * 100.0, 100.0)`
    - `exp_score = min((student_exp / req_exp) * 100.0, 100.0)` (or `100.0` if `req_exp == 0`)
    - `probability_score = min(0.40 * skill_match_pct + 0.35 * cgpa_score + 0.25 * exp_score, 100.0)`
  - `upsert_eligibility_review()` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L115-L144)) — called inside `apply_opportunity()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L314)) and `edit_opportunity()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L314)).
  - `recalculate_student_reviews()` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L147-L164)) — called inside `update_resume_profile()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L556)).
- **Database Table(s) & Key SQL/ORM Operation**:
  - Table: `eligibility_review` (`application_id -> application.application_id UNIQUE ON DELETE CASCADE`) in [app/models.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/models.py#L278-L299).
  - Operations: `INSERT` or `UPDATE` (`upsert_eligibility_review`) storing `cgpa_score`, `skill_match_pct`, `exp_score`, `probability_score`, `remarks`, and `evaluated_at` whenever a student applies, updates their profile, or a recruiter edits an opportunity.
- **How to Explain It in 2 Sentences**:
  > "`ELIGIBILITY_REVIEW` is a weak entity uniquely dependent on `APPLICATION` via `ON DELETE CASCADE`, storing each application's computed score snapshot and auto-generated remarks. The probability formula weights Skill Match at 40%, normalized CGPA out of 4.0 at 35%, and Experience ratio at 25%, and it automatically recalculates whenever the student updates their profile or the recruiter updates the job."

---

### Feature 6: Admin Dashboard & Control Panel (Company Verification, Moderation, Analytics)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/admin/dashboard.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/admin/dashboard.html):
    - 4 Metric Cards (`Total Students`, `Verified Companies`, `Active Jobs`, `Placement Rate`).
    - `#companies-panel`: Searchable company queue with `Verify Company` / `Revoke` buttons (`POST /admin/companies/{id}/verify`).
    - `#users-panel`: Searchable users table with `Suspend` / `Activate` buttons (`POST /admin/users/{id}/status`).
    - `#opportunities-panel`: Moderation table with `Close` / `Reopen` (`POST /admin/opportunities/{id}/status`) and `Delete` (`POST /admin/opportunities/{id}/delete`).
    - `#audit-panel`: Searchable audit log of latest 100 applications and probability scores.
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /admin/dashboard` → `dashboard()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L26-L109))
  - `POST /admin/companies/{company_id}/verify` → `verify_company()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L112-L162))
  - `POST /admin/users/{user_id}/status` → `toggle_user_status()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L165-L192))
  - `POST /admin/opportunities/{opportunity_id}/status` → `moderate_opportunity_status()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L195-L221))
  - `POST /admin/opportunities/{opportunity_id}/delete` → `delete_opportunity_admin()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L224-L243))
- **Database Table(s) & Key SQL/ORM Operation**:
  - Tables: `student`, `company`, `opportunity`, `application`, `user`, `eligibility_review`, `notification`.
  - Operations: Aggregate `COUNT(*)` queries for metrics (`Placement Rate = accepted_applications / total_applications * 100`); `UPDATE company SET is_verified = ...` and `UPDATE user SET status = 'ACTIVE'` when verifying; `UPDATE user SET status = 'SUSPENDED' | 'ACTIVE'` (protecting against self-suspension); `UPDATE` / `DELETE` on `opportunity`; and `SELECT ... JOIN ... ORDER BY applied_at DESC LIMIT 100` for the audit panel.
- **How to Explain It in 2 Sentences**:
  > "The Admin Control Panel aggregates live MySQL counts for students, verified companies, open jobs, and the overall placement rate into a single `@require_role('ADMIN')` console. Administrators can approve pending companies (which notifies the recruiter and unlocks posting), suspend or reactivate users, moderate job postings, and audit every application's probability score."

---

### Feature 7: Automated Email & In-App Notification System (`NOTIFICATION` + `smtplib`)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/base.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/base.html#L43-L55): Navbar notification bell `#notif-bell-btn`, unread count badge `#notif-badge`, dropdown `#notif-dropdown`, and "Mark all read" button `#notif-mark-all`.
  - [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L115-L218): `initNotifications()` asynchronously calls `GET /api/notifications` on dropdown open and `POST /api/notifications/read` when clicking an unread item or "Mark all read".
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /api/notifications` → `list_notifications()` ([app/routers/api.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/api.py#L21-L58))
  - `POST /api/notifications/read` → `mark_notifications_read()` ([app/routers/api.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/api.py#L61-L102))
  - Notification service functions in [app/services/notifier.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/notifier.py):
    - `send_email_notification()` (lines 25–53): Uses `smtplib.SMTP` + `EmailMessage` when `settings.smtp_configured` is True, or logs `[SMTP FALLBACK]` cleanly when SMTP credentials are omitted.
    - `create_notification()` (lines 56–76)
    - `notify_matching_students_for_opportunity()` (lines 79–106) — triggered in `create_opportunity()`
    - `notify_application_status_change()` (lines 109–135) — triggered in `update_applicant_status()` & `schedule_interview()`
    - `notify_interview_scheduled()` (lines 138–162) — triggered in `schedule_interview()`
    - `notify_interview_confirmation()` (lines 165–187) — triggered in `respond_interview()`
- **Database Table(s) & Key SQL/ORM Operation**:
  - Table: `notification` (`user_id -> user.user_id ON DELETE CASCADE`, `is_read BOOLEAN DEFAULT FALSE`) ([app/models.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/models.py#L330-L348)).
  - Operations: `INSERT` into `notification` on matching job creation, application stage change, interview scheduling, interview confirmation, and company verification; `SELECT ... WHERE user_id = ? ORDER BY created_at DESC LIMIT 20` and `COUNT` of `is_read = False`; bulk/single `UPDATE notification SET is_read = TRUE`.
- **How to Explain It in 2 Sentences**:
  > "Whenever a matching opportunity is posted, an application stage changes, or an interview is scheduled or confirmed, `notifier.py` persists an in-app record in the `notification` table and dispatches an email via Python's `smtplib` (falling back to structured logging if SMTP credentials are omitted). In the navbar, `main.js` fetches `/api/notifications` asynchronously so users see unread counts and can mark alerts read without reloading the page."

---

### Feature 8: Interview Scheduling & Conflict Detection (`INTERVIEW`)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/company/interviews.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/interviews.html): Recruiter scheduling form (`[data-interview-form]`) picking shortlisted candidate, date, time slot, format (`ONLINE` / `ON_CAMPUS`), and link/BRAC room number; submitted via `fetch('/company/interviews/schedule')` in [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L488-L525) to show conflict errors inline.
  - [app/templates/student/interviews.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/interviews.html): Student interview cards with `Confirm Attendance` (`CONFIRMED`) and `Request Reschedule` (`RESCHEDULE_REQUESTED`) buttons (`[data-interview-respond]` in [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L313-L352)).
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /company/interviews` & `GET /company/interviews/schedule` → `interviews_page()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L540-L594))
  - `POST /company/interviews/schedule` → `schedule_interview()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L597-L747))
  - `GET /student/interviews` → `interviews_list()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L371-L397))
  - `POST /student/interviews/{interview_id}/respond` → `respond_interview()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L400-L466))
- **Database Table(s) & Key SQL/ORM Operation**:
  - Table: `interview` (`application_id -> application.application_id UNIQUE ON DELETE CASCADE`) ([app/models.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/models.py#L301-L328)).
  - Operations: Before inserting/updating, `schedule_interview()` runs a `JOIN` across `interview -> application -> opportunity` filtering `interview_date == interview_dt`, `time_slot == time_slot`, `application_id != current`, `application.status != 'REJECTED'`, and `OR(Application.student_id == student_id, Opportunity.company_id == company_id)`. If any row matches, it aborts with HTTP `409 Conflict`. Otherwise it inserts/updates `interview`, sets `application.status = 'INTERVIEW_SCHEDULED'`, and notifies the student.
- **How to Explain It in 2 Sentences**:
  > "Recruiters schedule `ONLINE` or `ON_CAMPUS` interviews for shortlisted candidates, and before saving, the backend executes a multi-table `JOIN` conflict check ensuring neither the student nor the company is already booked for that date and time slot. Once scheduled, the student receives a notification and can asynchronously confirm attendance or request a reschedule."

---

### Feature 9: Resume Builder (PDF Export) & Skill Gap Recommendations

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/resume.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/resume.html):
    - Profile & tag-based skill editor form (`POST /student/resume`).
    - `Generate PDF Resume (BRAC CV)` / `Download PDF CV` buttons (`GET /student/resume/pdf`).
    - "Skill Gap Recommendations" panel displaying top missing high-impact skills across all open jobs and per-opportunity missing skills.
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html#L69-L77): Displays "Missing High-Impact Skills (Skill Gap)" directly below each opportunity's match score.
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /student/resume` → `resume_builder()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L469-L510)) — aggregates `missing_skills` with `collections.Counter` across open verified jobs.
  - `POST /student/resume` → `update_resume_profile()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L513-L564)) — saves profile & runs `recalculate_student_reviews()`.
  - `GET /student/resume/pdf` → `download_resume_pdf()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L567-L590))
  - `BracResumePDF` & `generate_student_resume_pdf()` ([app/services/pdf_resume.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/pdf_resume.py#L27-L159))
- **Database Table(s) & Key SQL/ORM Operation**:
  - Tables: `student`, `opportunity`, `company`, `application`, `eligibility_review`.
  - Operations: `UPDATE student` on profile edit followed by `SELECT application` + `UPSERT eligibility_review` for every existing application of that student; `SELECT student JOIN user` to populate the BRAC PDF CV (`BRAC_CV_<brac_id>.pdf`).
- **How to Explain It in 2 Sentences**:
  > "Our skill gap engine computes the set difference `opportunity.required_skills - student.skills` to highlight high-impact missing skills right below each match score and ranks the most in-demand gaps on the Resume page. On the same page, students can update their CGPA, experience, or skill tags—automatically recalculating all past `ELIGIBILITY_REVIEW` scores—and export a standardized BRAC University PDF CV generated on the fly with `fpdf2`."

---

## 3. Step-by-Step 5-Minute Live Demo Script

**Before you start presenting:**
- Make sure MySQL is running and launch `python run.py` inside `careerbridge-brac-py/`.
- Open Chrome to `http://127.0.0.1:8000` (redirects to `/auth/login`).
- Keep all seeded demo accounts handy — **every seeded account uses password `Password123!`**:
  - **Admin:** `admin@bracu.ac.bd` / `Password123!`
  - **Verified Company (BRAC Bank PLC):** `talent@bracbank.com` / `Password123!`
  - **Pending Company (ApexNext Technologies):** `hr@apexnext.io` / `Password123!` *(optional to show pending state)*
  - **Student 1 (Araf Rahman, CSE, CGPA 3.82, 1.5 yrs):** `araf.rahman@g.bracu.ac.bd` / `Password123!`
  - **Student 2 (Tasnim Hossain, CSE, CGPA 3.58, 0.5 yrs):** `tasnim.hossain@g.bracu.ac.bd` / `Password123!`
  - **Student 3 (Farhan Kabir, BBA, CGPA 3.35, 1.0 yrs):** `farhan.kabir@g.bracu.ac.bd` / `Password123!`

---

### Step 1 (~1.5 mins): Log In as Admin → Verify Pending Company & Show Analytics

1. On `/auth/login`, point out the **One-Click Demo Logins** panel and click **Admin — OCSAR System Admin** (`admin@bracu.ac.bd`).
2. You land on `/admin/dashboard`:
   - Highlight the **4 metric cards** at the top: `Total Students (3)`, `Verified Companies (1, 1 pending approval)`, `Active Jobs (4)`, and `Placement Rate` (`1 accepted of 2 apps = 50.0%`).
   - Scroll to **Company Verification Queue**: point out `ApexNext Technologies` (`PENDING`). Click **Verify Company** — show the flash confirmation and note that `ApexNext Technologies` is now `VERIFIED` (`is_verified = True`) and received an in-app notification.
   - Briefly show the live search inputs on **User Accounts Moderation**, **Opportunities Moderation**, and the **Applications & Eligibility Audit Log** (showing Araf's and Farhan's probability scores).
3. Click **Logout** in the top-right navbar.

---

### Step 2 (~1.5 mins): Log In as Company → Post Opportunity & Review Applicants

1. On `/auth/login`, click **Verified Company — BRAC Bank PLC** (`talent@bracbank.com`).
2. You land on `/company/dashboard`: point out open postings, applicant counts, and top-ranked candidates.
3. Click **Opportunities** (`/company/opportunities`):
   - In **Post New Opportunity**, enter e.g.:
     - Title: `Cloud & API Associate`
     - Type: `INTERNSHIP`
     - Min CGPA: `3.25`, Required Exp: `0.5`, Deadline: any future date
     - Required Skills (tag input): type `Python`, press Enter, type `FastAPI`, press Enter, type `Docker`, press Enter
     - Description: `Support backend microservices and cloud deployments.`
   - Click **Publish Opportunity** → point out the flash banner: *"Opportunity 'Cloud & API Associate' created! Notified matching student(s)."*
4. Click **Applicants** (`/company/applicants`):
   - Point out candidates ranked by **Shortlist Probability**, with PASS/FAIL badges for CGPA, Experience, and Skills, plus the `ELIGIBILITY_REVIEW` remarks.
   - Change a candidate's stage dropdown (or show `Software Engineering Intern (Backend)`) via async `fetch()` and point out the instant toast notification + badge update without a page reload.
5. Click **Interviews** (`/company/interviews`):
   - Point out the seeded interview for `Araf Rahman` on `10:00 AM - 10:30 AM`.
   - *(Optional quick wow moment)*: Try scheduling another candidate at the **exact same date and `10:00 AM - 10:30 AM` slot** to demonstrate the **409 Conflict Check** preventing recruiter double-booking.
6. Click **Logout**.

---

### Step 3 (~2 mins): Log In as Student → Notifications, Match & Skill Gaps, Apply, PDF CV, Confirm Interview

1. On `/auth/login`, click **Student 1 — Araf Rahman (CSE, 3.82)** (`araf.rahman@g.bracu.ac.bd`).
2. On `/student/dashboard`:
   - Click the **Notification Bell** in the top navbar → show the live async dropdown (`GET /api/notifications`) containing both the scheduled interview alert and the newly posted `Cloud & API Associate` match alert! Click an unread notification to mark it read (`POST /api/notifications/read`).
3. Click **Opportunities** (`/student/opportunities`):
   - Point out the **Shortlist Probability %** bar, **CGPA / Exp / Skills PASS/FAIL badges**, and **Missing High-Impact Skills** box (e.g., `REST API` or `React` on *Junior Full-Stack Developer*).
   - Click **One-Click Apply** on `Cloud & API Associate` → show the instant async update (`Applied (...% Match)`). Click or reload to note duplicate application prevention.
4. Click **Resume & Skill Gaps** (`/student/resume`):
   - Show the **Skill Gap Recommendations** summary on the right and the tag-based skill editor on the left.
   - Click **Generate PDF Resume (BRAC CV)** → opens/downloads `BRAC_CV_22101101.pdf` formatted with BRAC navy branding, CGPA, skills, and bio.
5. Click **Interviews** (`/student/interviews`):
   - Click **Confirm Attendance** on the scheduled BRAC Bank interview → badge updates asynchronously to `CONFIRMED` and notifies the recruiter.

---

## 4. Likely Faculty Viva Questions & Answers

### Q1: How did you implement the EER Superclass/Subclass inheritance in MySQL and SQLAlchemy?
**Answer:** In `app/models.py`, `User` (`user` table) acts as the superclass storing `user_id` (PK), unique `email`, `password_hash`, `role`, `status`, and `created_at`. The subclasses `Student` (`student_id`), `Company` (`company_id`), and `Admin` (`admin_id`) each use their primary key simultaneously as a `ForeignKey("user.user_id", ondelete="CASCADE")`. This guarantees a 1-to-1 specialization hierarchy with zero orphaned subclass rows when a parent `User` is deleted.

### Q2: Why is `ELIGIBILITY_REVIEW` modeled as a weak entity?
**Answer:** An eligibility review cannot exist independently of a student's application—it evaluates a specific `(student, opportunity)` submission. In `app/models.py` (`EligibilityReview`), `application_id` has `ForeignKey("application.application_id", ondelete="CASCADE")` with `unique=True`, and `Application.eligibility_review` has `cascade="all, delete-orphan"`. Deleting an `Application` automatically deletes its `EligibilityReview`.

### Q3: How does your weighted probability formula work, and when is it persisted?
**Answer:** In `app/services/matching_engine.py` (`evaluate_match()`), we compute:
- `skill_match_pct = (|student_skills ∩ required_skills| / |required_skills|) * 100` (100% if none required)
- `cgpa_score = min((student.cgpa / 4.0) * 100, 100)`
- `exp_score = min((student.experience_years / required_exp) * 100, 100)` (100% if `required_exp == 0`)
- `probability_score = min(0.40 * skill_match_pct + 0.35 * cgpa_score + 0.25 * exp_score, 100)`

`upsert_eligibility_review()` persists these scores and auto-generated remarks to `eligibility_review` when a student applies (`POST /student/apply`), when a student updates their profile (`POST /student/resume` via `recalculate_student_reviews()`), and when a company edits a job (`POST /company/opportunities/{id}/edit`).

### Q4: How do you prevent duplicate applications for the same job?
**Answer:** Three layers enforce uniqueness:
1. **UI Layer:** `opportunities_list()` checks `applied_map` and renders a disabled `Applied (...)` button (`app/templates/student/opportunities.html`).
2. **Application Layer:** `apply_opportunity()` (`app/routers/student.py`) queries `Application` for `(student_id, opportunity_id)` before inserting and returns HTTP `409`.
3. **Database Layer:** `Application.__table_args__` defines `UniqueConstraint("student_id", "opportunity_id", name="uq_student_opportunity")`, and `apply_opportunity()` catches `IntegrityError` if concurrent requests collide.

### Q5: How does interview conflict detection prevent double-booking?
**Answer:** In `schedule_interview()` (`app/routers/company.py`), before inserting or updating an `Interview`, we query `Interview` joined with `Application` and `Opportunity` filtering for the same `interview_date` and `time_slot`, excluding the current `application_id` and `REJECTED` applications, with `or_(Application.student_id == application.student_id, Opportunity.company_id == company.company_id)`. If any conflict row is returned, the server rejects the request with HTTP `409 Conflict` and tells the recruiter which side (student or company) is already booked.

### Q6: How do you prevent SQL Injection, CSRF attacks, and insecure password storage?
**Answer:**
- **SQL Injection:** All queries go through SQLAlchemy ORM (`app/models.py`, `app/routers/*.py`), which binds parameters via PyMySQL prepared statements; `setup_db.py` also validates `DB_NAME` against `^[A-Za-z0-9_]+$` before running `CREATE DATABASE`.
- **CSRF Protection:** `get_or_create_csrf_token()` stores a 32-byte URL-safe random token in the signed session (`app/security.py`), injects it into every form and `<meta name="csrf-token">`, and `verify_csrf_token()` validates every `POST` request using constant-time `hmac.compare_digest()`.
- **Password Hashing:** `app/security.py` uses `passlib` (`CryptContext(schemes=["bcrypt"])`) so plain-text passwords are never stored or logged.

### Q7: How does Role-Based Access Control (RBAC) work in FastAPI?
**Answer:** In `app/dependencies.py`, `get_current_user()` reads `user_id` from the signed `SessionMiddleware` cookie (`careerbridge_session`), loads the `User` from MySQL, and blocks `SUSPENDED` accounts. On top of that, our custom `@require_role("STUDENT" | "COMPANY" | "ADMIN")` decorator wraps route handlers, checks `user.role`, and raises HTTP `403 Forbidden` if a user tries to access another role's endpoints (and `company.py` additionally checks `Opportunity.company_id == company.company_id` to prevent cross-company IDOR).

### Q8: How do notifications work if no SMTP email server is configured?
**Answer:** In `app/services/notifier.py`, `create_notification()` always persists an in-app row into the MySQL `notification` table first so the navbar bell (`/api/notifications`) works regardless of email settings. Then `send_email_notification()` checks `settings.smtp_configured` (`app/config.py`): if `SMTP_HOST`, `SMTP_USER`, and `SMTP_PASSWORD` are set in `.env`, it sends via `smtplib.SMTP` with TLS; otherwise it logs a clean `[SMTP FALLBACK]` message without crashing the request.

### Q9: How is the standardized BRAC CV PDF generated?
**Answer:** `generate_student_resume_pdf()` in `app/services/pdf_resume.py` uses `fpdf2` (`BracResumePDF` subclassing `FPDF`) to draw a BRAC-navy header banner, academic snapshot box (CGPA, experience, department), profile summary, education, skills, and footer directly in memory, returning raw PDF bytes streamed with `Content-Disposition: attachment; filename="BRAC_CV_<brac_id>.pdf"` from `GET /student/resume/pdf`.

### Q10: What happens when a new company registers—can it immediately post jobs?
**Answer:** No. In `register_submit()` (`app/routers/auth.py`), `COMPANY` accounts are created with `UserStatus.PENDING` and `Company.is_verified = False`. In `app/routers/company.py` (`create_opportunity()`), the backend checks `if not company.is_verified:` and rejects posting, and `app/templates/company/opportunities.html` hides the creation form until an Admin clicks **Verify Company** in `/admin/dashboard` (`verify_company()` in `app/routers/admin.py`).
