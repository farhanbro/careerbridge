# CareerBridge BRAC — Faculty Presentation & Viva Study Guide (Pure SQL / No ORM)

Keep this guide open during your presentation. Every file path, route, function name, SQL table, and seeded credential below matches the refactored **direct PyMySQL raw SQL** codebase in `careerbridge-brac-py/` (zero ORM, zero `sqlalchemy` imports).

---

## 1. High-Level Architecture Map

### Folder-by-Folder Breakdown

```text
careerbridge-brac-py/
├── schema.sql                      # Pure MySQL DDL schema (all 9 tables, PK/FK ON DELETE CASCADE, UNIQUE, ENUM, CHECK, indexes)
├── setup_db.py                     # Executes schema.sql via PyMySQL & seeds demo data with parameterized INSERT SQL
├── run.py                          # Uvicorn dev server launcher (http://127.0.0.1:8000)
├── requirements.txt                # Python 3.11+ dependencies (FastAPI, PyMySQL, Passlib, FPDF2 — no sqlalchemy)
├── .env / .env.example             # DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME, SECRET_KEY, SMTP_*
└── app/
    ├── __init__.py
    ├── main.py                     # FastAPI app instance, SessionMiddleware, StaticFiles mount, exception handlers, routers
    ├── config.py                   # Pydantic BaseSettings (DB_* & SMTP_* settings)
    ├── database.py                 # Direct PyMySQL DictCursor helpers: get_db_connection(), get_db(), fetch_one(), fetch_all(), execute_sql()
    ├── enums.py                    # Pure Python Enums (UserRole, UserStatus, OpportunityType, ApplicationStatus, etc.)
    ├── security.py                 # Bcrypt hashing (hash_password, verify_password), CSRF tokens, flash messages
    ├── dependencies.py             # SQL JOIN user loader (get_current_user_optional, get_current_user) & @require_role RBAC
    ├── templating.py               # Jinja2Templates + render_template() injecting csrf_token, flashes, unread SQL count
    ├── routers/                    # Backend route controllers executing parameterized %s SQL queries
    │   ├── auth.py                 # /auth/login, /auth/register, /auth/logout
    │   ├── student.py              # /student/dashboard, /opportunities, /apply, /applications, /interviews, /resume, /resume/pdf
    │   ├── company.py              # /company/dashboard, /opportunities (CRUD), /applicants, /interviews/schedule
    │   ├── admin.py                # /admin/dashboard, company verify/revoke, user suspend/activate, job moderation
    │   └── api.py                  # /api/health, /api/notifications, /api/notifications/read
    ├── services/                   # Business logic & external integrations
    │   ├── matching_engine.py      # evaluate_match(), upsert_eligibility_review(), recalculate_student_reviews()
    │   ├── notifier.py             # create_notification() INSERT SQL, send_email_notification() via smtplib, triggers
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

### How a Request Travels (Browser → Raw SQL / MySQL → Back)

```text
Browser (Jinja2 HTML Form or Vanilla JS fetch() with X-CSRF-Token)
   │
   ▼
1. FastAPI ASGI + SessionMiddleware (app/main.py)
   - Reads & verifies signed `careerbridge_session` cookie (itsdangerous).
   │
   ▼
2. Router Endpoint + Dependencies (app/routers/*.py + app/dependencies.py)
   - `get_db()` opens a per-request PyMySQL `Connection` using `RecordDictCursor` (app/database.py).
   - `get_current_user()` runs a `LEFT JOIN` across `user`, `student`, `company`, and `admin`.
   - `@require_role("STUDENT" | "COMPANY" | "ADMIN")` blocks unauthorized roles with HTTP 403.
   - `verify_csrf_token()` validates form `csrf_token` or `X-CSRF-Token` header via `hmac.compare_digest`.
   │
   ▼
3. Domain Services & Direct Parameterized SQL (app/services/*.py + app/database.py)
   - Every query uses `fetch_one()`, `fetch_all()`, or `execute_sql()` with `%s` placeholders.
   - Writes run inside a transaction with explicit `db.commit()` and `db.rollback()` on errors.
   │
   ▼
4. Response Back to Browser
   - Either `render_template()` returns server-rendered HTML (`Jinja2Templates`)
   - Or `RedirectResponse(..., status_code=303)` (Post/Redirect/Get pattern)
   - Or `JSONResponse` (for async `fetch()` calls like One-Click Apply, stage changes, notifications)
   - Or `Response(media_type="application/pdf")` for CV download.
```

---

## 2. Feature-by-Feature Code Mapping (All 9 Core Features)

### Feature 1: User Registration, Login, Session & RBAC (`user`, `student`, `company`, `admin`)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/auth/login.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/auth/login.html): `#login-form` (`POST /auth/login`) and One-Click Demo Login buttons (`[data-demo-email]` in `initAuthForms()` at [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L437-L449)).
  - [app/templates/auth/register.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/auth/register.html): `#register-form` (`#register-role` toggles `#student-fields`, `#company-fields`, `#admin-fields` + client validation in [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L368-L435)).
  - [app/templates/base.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/base.html#L57-L60): Logout form (`POST /auth/logout`).
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /auth/login` → `login_page()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L31-L45))
  - `POST /auth/login` → `login_submit()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L48-L96))
  - `GET /auth/register` → `register_page()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L99-L112))
  - `POST /auth/register` → `register_submit()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L115-L300))
  - `POST /auth/logout` → `logout()` ([app/routers/auth.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/auth.py#L303-L311))
  - Security & RBAC: `hash_password()`, `verify_password()`, `verify_csrf_token()` ([app/security.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/security.py#L11-L41)); `get_current_user_optional()`, `get_current_user()`, `require_role()` ([app/dependencies.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/dependencies.py#L32-L169)).
- **Database Table(s) & Key SQL Operation**:
  - Tables in [schema.sql](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/schema.sql): `user`, `student` (`FOREIGN KEY (student_id) REFERENCES user(user_id) ON DELETE CASCADE`), `company` (`ON DELETE CASCADE`), `admin` (`ON DELETE CASCADE`).
  - SQL: `SELECT user_id, email, password_hash, role, status FROM \`user\` WHERE email = %s LIMIT 1`; `INSERT INTO \`user\`` followed by `INSERT INTO student` / `company` (`is_verified = 0`) / `admin` inside a transaction (`db.commit()` / `db.rollback()`). `get_current_user_optional()` executes a 4-table `LEFT JOIN` on every request.
- **How to Explain It in 2 Sentences**:
  > "We modeled authentication in `schema.sql` using EER superclass-subclass inheritance where `user` holds shared login and status fields, while `student`, `company`, and `admin` store role-specific attributes linked by `ON DELETE CASCADE` foreign keys. All auth queries run as parameterized PyMySQL `SELECT` and `INSERT` statements, passwords use bcrypt, and every protected route enforces access with our `@require_role(...)` decorator and signed session cookies."

---

### Feature 2: Opportunity Posting & Management (CRUD + Search/Filter)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/company/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/opportunities.html): Create form (`POST /company/opportunities`) with tag-based `[data-skill-input]`; filter bar + live search (`data-live-search=".company-opp-row"`); Edit modal (`[data-edit-opp]` → `POST /company/opportunities/{id}/edit`); Toggle Status (`POST .../toggle-status`); Delete (`POST .../delete`).
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html): Search/type/`eligible_only` filters + live card search.
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /company/opportunities` → `opportunities_page()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L161-L228))
  - `POST /company/opportunities` → `create_opportunity()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L231-L316))
  - `POST /company/opportunities/{opportunity_id}/edit` → `edit_opportunity()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L319-L420))
  - `POST /company/opportunities/{opportunity_id}/toggle-status` → `toggle_opportunity_status()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L423-L469))
  - `POST /company/opportunities/{opportunity_id}/delete` → `delete_opportunity()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L472-L505))
  - `GET /student/opportunities` → `opportunities_list()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L229-L296))
- **Database Table(s) & Key SQL Operation**:
  - Tables: `opportunity`, `company`, `application`, `eligibility_review`.
  - SQL: `INSERT INTO opportunity (...) VALUES (%s, ...)`; `SELECT ... LEFT JOIN application ... GROUP BY o.opportunity_id`; `UPDATE opportunity SET ... WHERE opportunity_id = %s AND company_id = %s` (then `upsert_eligibility_review` for all existing applicants); `DELETE FROM opportunity WHERE opportunity_id = %s AND company_id = %s` (cascading to applications).
- **How to Explain It in 2 Sentences**:
  > "Verified recruiters perform full CRUD on postings through parameterized `INSERT`, `SELECT ... GROUP BY`, `UPDATE`, and `DELETE` queries scoped to `company_id = %s`. Editing an opportunity's CGPA, experience, or skill tags automatically re-runs `upsert_eligibility_review()` for every existing applicant via direct SQL."

---

### Feature 3: Application Management & Duplicate Prevention

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html#L82-L90) & [app/templates/student/dashboard.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/dashboard.html#L94-L100): `[data-apply-btn]` triggers `fetch('/student/apply')` in `initApplyButtons()` ([app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L221-L258)).
  - [app/templates/company/applicants.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/applicants.html#L57-L61): `[data-stage-select]` triggers `fetch('/company/applicants/{id}/status')` in `initStageSelectors()` ([app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L261-L296)).
- **Backend File(s) & Exact Function/Route Name**:
  - `POST /student/apply` → `apply_opportunity()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L299-L413))
  - `GET /student/applications` → `applications_list()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L416-L435))
  - `GET /company/applicants` → `applicants_page()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L508-L629))
  - `POST /company/applicants/{application_id}/status` → `update_applicant_status()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L632-L707))
- **Database Table(s) & Key SQL Operation**:
  - Table: `application` with `UNIQUE KEY uq_student_opportunity (student_id, opportunity_id)` ([schema.sql](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/schema.sql#L91)).
  - SQL: Checks `SELECT application_id FROM application WHERE student_id = %s AND opportunity_id = %s`, runs `INSERT INTO application (...)`, and catches `pymysql.err.IntegrityError` (with `db.rollback()`) returning HTTP `409`. Stage updates run `UPDATE application SET status = %s WHERE application_id = %s` after ownership verification via `INNER JOIN opportunity`.
- **How to Explain It in 2 Sentences**:
  > "Students submit one-click async applications while duplicates are blocked in the UI, via a pre-insert `SELECT` check, and at the MySQL level by `UNIQUE KEY uq_student_opportunity` with `pymysql.err.IntegrityError` rollback handling. Recruiters update candidate stages (`PENDING` to `ACCEPTED`/`REJECTED`) asynchronously via parameterized `UPDATE` queries."

---

### Feature 4: Eligibility & Matching Analysis (CGPA, Experience, Skill Overlap)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html#L47-L60) & [app/templates/company/applicants.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/applicants.html#L65-L79): PASS/FAIL criteria badges for CGPA, experience, and skill overlap.
- **Backend File(s) & Exact Function/Route Name**:
  - `parse_skills_input()` & `evaluate_match(student, opportunity)` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L12-L113)).
- **Database Table(s) & Key SQL Operation**:
  - Tables: `student` (`cgpa`, `experience_years`, JSON `skills`), `opportunity` (`min_cgpa`, `required_exp`, JSON `required_skills`).
  - SQL: `SELECT ... FROM opportunity o INNER JOIN company c ON c.company_id = o.company_id WHERE o.status = 'OPEN' AND c.is_verified = 1`, decoded via `parse_json_list()`.
- **How to Explain It in 2 Sentences**:
  > "After fetching student and verified-open opportunity records via direct SQL `INNER JOIN`s, `evaluate_match()` checks `student.cgpa >= opportunity.min_cgpa`, `student.experience_years >= opportunity.required_exp`, and case-insensitive skill intersection. Both student job cards and recruiter review panels render identical PASS/FAIL badges from this evaluation."

---

### Feature 5: Review & Weighted Probability Score (`eligibility_review` Weak Entity)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/applications.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/applications.html#L25-L49): 4-card breakdown (`Shortlist Probability`, `Skill Match 40%`, `CGPA 35%`, `Experience 25%`) + remarks.
  - [app/templates/company/applicants.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/applicants.html#L76-L93): Ranked candidate list sorted by `probability_score DESC`.
- **Backend File(s) & Exact Function/Route Name**:
  - `evaluate_match()` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L62-L68)): `0.40 * skill_match_pct + 0.35 * cgpa_score + 0.25 * exp_score` (capped at `100.0`).
  - `upsert_eligibility_review()` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L116-L194))
  - `recalculate_student_reviews()` ([app/services/matching_engine.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/matching_engine.py#L197-L220))
- **Database Table(s) & Key SQL Operation**:
  - Table: `eligibility_review` (`application_id INT NOT NULL UNIQUE`, `FOREIGN KEY (application_id) REFERENCES application(application_id) ON DELETE CASCADE`) in [schema.sql](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/schema.sql#L102-L113).
  - SQL: `SELECT review_id FROM eligibility_review WHERE application_id = %s` followed by `INSERT INTO eligibility_review (...)` or `UPDATE eligibility_review SET ... WHERE application_id = %s`.
- **How to Explain It in 2 Sentences**:
  > "`eligibility_review` is a weak entity keyed 1-to-1 to `application` with `ON DELETE CASCADE`, persisting `cgpa_score`, `skill_match_pct`, `exp_score`, `probability_score`, and remarks via raw `INSERT`/`UPDATE` SQL. Scores are automatically recalculated whenever a student edits their profile or a recruiter edits an opportunity."

---

### Feature 6: Admin Dashboard & Control Panel

- **Frontend File(s) & UI Trigger**:
  - [app/templates/admin/dashboard.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/admin/dashboard.html): 4 analytics metric cards + searchable panels for Company Verification (`Verify Company` / `Revoke`), User Moderation (`Suspend` / `Activate`), Opportunity Moderation (`Close` / `Reopen` / `Delete`), and Application Audit Log.
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /admin/dashboard` → `dashboard()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L22-L194))
  - `POST /admin/companies/{company_id}/verify` → `verify_company()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L197-L263))
  - `POST /admin/users/{user_id}/status` → `toggle_user_status()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L266-L304))
  - `POST /admin/opportunities/{opportunity_id}/status` → `moderate_opportunity_status()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L307-L341))
  - `POST /admin/opportunities/{opportunity_id}/delete` → `delete_opportunity_admin()` ([app/routers/admin.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/admin.py#L344-L374))
- **Database Table(s) & Key SQL Operation**:
  - Tables: `student`, `company`, `opportunity`, `application`, `user`, `eligibility_review`, `notification`.
  - SQL: Subquery `SELECT COUNT(*)` dashboard aggregates (`Placement Rate`), `GROUP BY` posting/application counts, `UPDATE company SET is_verified = 1`, `UPDATE \`user\` SET status = %s`, `DELETE FROM opportunity`, and 4-table `JOIN` audit query (`LIMIT 100`).
- **How to Explain It in 2 Sentences**:
  > "Protected by `@require_role('ADMIN')`, the Admin Control Panel computes live MySQL `COUNT(*)` analytics and lists companies, users, jobs, and audited applications using explicit `JOIN` and `GROUP BY` queries. Admins verify pending companies, suspend or activate users, and moderate job postings in transactional SQL updates."

---

### Feature 7: Automated Email & In-App Notification System (`notification` + `smtplib`)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/base.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/base.html#L43-L55): Navbar bell `#notif-bell-btn`, badge `#notif-badge`, dropdown `#notif-dropdown`, and `#notif-mark-all`.
  - [app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L115-L218): `initNotifications()` calls `GET /api/notifications` and `POST /api/notifications/read`.
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /api/notifications` → `list_notifications()` ([app/routers/api.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/api.py#L20-L60))
  - `POST /api/notifications/read` → `mark_notifications_read()` ([app/routers/api.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/api.py#L63-L114))
  - [app/services/notifier.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/notifier.py): `send_email_notification()`, `create_notification()`, `notify_matching_students_for_opportunity()`, `notify_application_status_change()`, `notify_interview_scheduled()`, `notify_interview_confirmation()`.
- **Database Table(s) & Key SQL Operation**:
  - Table: `notification` (`user_id -> user.user_id ON DELETE CASCADE`).
  - SQL: `INSERT INTO notification (user_id, title, message, is_read, created_at) VALUES (%s, %s, %s, 0, %s)`, `SELECT ... WHERE user_id = %s ORDER BY created_at DESC LIMIT 20`, `SELECT COUNT(*) ... WHERE is_read = 0`, and `UPDATE notification SET is_read = 1`.
- **How to Explain It in 2 Sentences**:
  > "On matching job posts, stage updates, or interview events, `notifier.py` inserts an in-app record into the `notification` table via parameterized `INSERT` SQL and dispatches an email with `smtplib` (falling back to clean console logging when SMTP credentials are omitted). The navbar bell fetches `/api/notifications` asynchronously and marks items read via `UPDATE notification SET is_read = 1`."

---

### Feature 8: Interview Scheduling & Conflict Detection (`interview`)

- **Frontend File(s) & UI Trigger**:
  - [app/templates/company/interviews.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/company/interviews.html): `[data-interview-form]` submits asynchronously to `/company/interviews/schedule` ([app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L488-L525)).
  - [app/templates/student/interviews.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/interviews.html): `[data-interview-respond]` buttons (`CONFIRMED` / `RESCHEDULE_REQUESTED`) call `/student/interviews/{id}/respond` ([app/static/js/main.js](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/static/js/main.js#L313-L352)).
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /company/interviews` & `GET /company/interviews/schedule` → `interviews_page()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L710-L796))
  - `POST /company/interviews/schedule` → `schedule_interview()` ([app/routers/company.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/company.py#L799-L971))
  - `GET /student/interviews` → `interviews_list()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L438-L479))
  - `POST /student/interviews/{interview_id}/respond` → `respond_interview()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L482-L561))
- **Database Table(s) & Key SQL Operation**:
  - Table: `interview` (`application_id INT NOT NULL UNIQUE`, `INDEX idx_interview_date_slot (interview_date, time_slot)`).
  - SQL: Multi-table `INNER JOIN` conflict query checking `iv.interview_date = %s AND iv.time_slot = %s AND iv.application_id <> %s AND a.status <> 'REJECTED' AND (a.student_id = %s OR o.company_id = %s)`; returns HTTP `409 Conflict` if any row matches, otherwise inserts/updates `interview` and updates `application.status = 'INTERVIEW_SCHEDULED'`.
- **How to Explain It in 2 Sentences**:
  > "Before saving a scheduled interview, `schedule_interview()` executes a parameterized `INNER JOIN` query across `interview`, `application`, and `opportunity` to verify neither the student nor the company has another active booking on that date and time slot. Once booked, the student is notified and can confirm or request a reschedule asynchronously."

---

### Feature 9: Resume Builder (PDF Export) & Skill Gap Recommendations

- **Frontend File(s) & UI Trigger**:
  - [app/templates/student/resume.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/resume.html): Profile/skill-tag editor (`POST /student/resume`), `Generate PDF Resume (BRAC CV)` (`GET /student/resume/pdf`), and aggregated Skill Gap Recommendations.
  - [app/templates/student/opportunities.html](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/templates/student/opportunities.html#L69-L77): Per-opportunity "Missing High-Impact Skills (Skill Gap)".
- **Backend File(s) & Exact Function/Route Name**:
  - `GET /student/resume` → `resume_builder()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L564-L605))
  - `POST /student/resume` → `update_resume_profile()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L608-L678))
  - `GET /student/resume/pdf` → `download_resume_pdf()` ([app/routers/student.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/routers/student.py#L681-L709))
  - `BracResumePDF` & `generate_student_resume_pdf()` ([app/services/pdf_resume.py](file:///c:/Users/ASUS/Desktop/project%20cse%20370/careerbridge-brac-py/app/services/pdf_resume.py#L27-L159))
- **Database Table(s) & Key SQL Operation**:
  - Tables: `student`, `opportunity`, `company`, `application`, `eligibility_review`.
  - SQL: `UPDATE student SET full_name = %s, department = %s, cgpa = %s, experience_years = %s, skills = %s, phone = %s, bio = %s WHERE student_id = %s`, followed by `recalculate_student_reviews()` updating `eligibility_review`. `download_resume_pdf()` runs `SELECT ... FROM student s INNER JOIN user u ON u.user_id = s.student_id`.
- **How to Explain It in 2 Sentences**:
  > "The skill gap engine computes `opportunity.required_skills - student.skills` to surface missing high-impact skills under each role and rank the top missing skills across open jobs. Updating the student's resume runs a parameterized `UPDATE student` query, recalculates all `eligibility_review` rows, and lets students export a BRAC-branded PDF CV built with `fpdf2`."

---

## 3. Step-by-Step 5-Minute Live Demo Script

**Before you start presenting:**
- Ensure MySQL is running and launch `python run.py` inside `careerbridge-brac-py/`.
- Open Chrome to `http://127.0.0.1:8000` (redirects to `/auth/login`).
- **All seeded demo accounts use password `Password123!`:**
  - **Admin:** `admin@bracu.ac.bd` / `Password123!`
  - **Verified Company (BRAC Bank PLC):** `talent@bracbank.com` / `Password123!`
  - **Pending Company (ApexNext Technologies):** `hr@apexnext.io` / `Password123!`
  - **Student 1 (Araf Rahman, CSE, CGPA 3.82, 1.5 yrs):** `araf.rahman@g.bracu.ac.bd` / `Password123!`
  - **Student 2 (Tasnim Hossain, CSE, CGPA 3.58, 0.5 yrs):** `tasnim.hossain@g.bracu.ac.bd` / `Password123!`
  - **Student 3 (Farhan Kabir, BBA, CGPA 3.35, 1.0 yrs):** `farhan.kabir@g.bracu.ac.bd` / `Password123!`

### Step 1 (~1.5 mins): Admin → Verify Pending Company & Show Analytics
1. Click **Admin — OCSAR System Admin** (`admin@bracu.ac.bd`) on `/auth/login`.
2. On `/admin/dashboard`, point out the 4 live SQL aggregate cards (`Total Students: 3`, `Verified Companies: 1`, `Active Jobs: 4`, `Placement Rate: 50.0%`).
3. In **Company Verification Queue**, click **Verify Company** next to `ApexNext Technologies` (`PENDING` → `VERIFIED`, `is_verified = 1`).
4. Briefly demonstrate live search on the audit log and click **Logout**.

### Step 2 (~1.5 mins): Company → Post Opportunity & Review Applicants
1. Click **Verified Company — BRAC Bank PLC** (`talent@bracbank.com`).
2. Go to **Opportunities** (`/company/opportunities`), create a new role (e.g., `Cloud & API Associate`, Min CGPA `3.25`, Exp `0.5`, skills `Python, FastAPI, Docker`), and click **Publish Opportunity**.
3. Go to **Applicants** (`/company/applicants`), show candidates ranked by `probability_score`, and update a stage dropdown asynchronously (`fetch()` toast + badge update).
4. Go to **Interviews** (`/company/interviews`) and note Araf Rahman's `10:00 AM - 10:30 AM` booking (optionally demonstrate the `409` conflict check if booking a second student at that exact date/slot), then **Logout**.

### Step 3 (~2 mins): Student → Notifications, Match & Skill Gaps, Apply, PDF CV, Confirm Interview
1. Click **Student 1 — Araf Rahman** (`araf.rahman@g.bracu.ac.bd`).
2. Click the **Notification Bell** (`GET /api/notifications`) to show the interview alert and new matching job alert, and click an item to mark it read (`POST /api/notifications/read`).
3. Visit **Opportunities** (`/student/opportunities`), point out PASS/FAIL badges, weighted probability bar, and **Missing High-Impact Skills**, then click **One-Click Apply** on `Cloud & API Associate`.
4. Visit **Resume & Skill Gaps** (`/student/resume`) and click **Generate PDF Resume (BRAC CV)** (`BRAC_CV_22101101.pdf`).
5. Visit **Interviews** (`/student/interviews`) and click **Confirm Attendance** (`CONFIRMED`).

---

## 4. Likely Faculty Viva Questions & Answers

### Q1: Why did you use direct PyMySQL SQL instead of an ORM like SQLAlchemy?
**Answer:** Using `pymysql` directly with `DictCursor` (`app/database.py`) keeps every SQL query (`CREATE TABLE`, `JOIN`, `GROUP BY`, `INSERT`, `UPDATE`, `DELETE`, `COUNT(*)`) explicit and transparent in `schema.sql`, `setup_db.py`, `app/routers/*.py`, and `app/services/*.py`, with zero ORM overhead and zero `sqlalchemy` dependency in `requirements.txt`.

### Q2: How did you implement the EER Superclass/Subclass inheritance in `schema.sql`?
**Answer:** In `schema.sql`, `user` is the superclass storing `user_id` (PK), unique `email`, `password_hash`, `role`, `status`, and `created_at`. The subclasses `student` (`student_id`), `company` (`company_id`), and `admin` (`admin_id`) each define their primary key as a `FOREIGN KEY` referencing `user(user_id) ON DELETE CASCADE`, guaranteeing 1-to-1 specialization and automatic cleanup.

### Q3: Why is `eligibility_review` modeled as a weak entity?
**Answer:** An eligibility review cannot exist without a parent `application`. In `schema.sql`, `eligibility_review.application_id` is `INT NOT NULL UNIQUE` with `FOREIGN KEY (application_id) REFERENCES application(application_id) ON DELETE CASCADE`, so deleting an application automatically removes its review.

### Q4: How does the weighted probability formula work and stay synchronized?
**Answer:** In `app/services/matching_engine.py` (`evaluate_match()`):
- `skill_match_pct = (|student_skills ∩ required_skills| / |required_skills|) * 100`
- `cgpa_score = min((student.cgpa / 4.0) * 100, 100)`
- `exp_score = min((student.experience_years / required_exp) * 100, 100)`
- `probability_score = min(0.40 * skill_match_pct + 0.35 * cgpa_score + 0.25 * exp_score, 100)`

`upsert_eligibility_review()` runs `INSERT` or `UPDATE` on `eligibility_review` on application (`POST /student/apply`), on student profile edit (`POST /student/resume`), and on job edit (`POST /company/opportunities/{id}/edit`).

### Q5: How do you prevent SQL injection without an ORM?
**Answer:** Every single query in `app/database.py` (`fetch_one`, `fetch_all`, `execute_sql`), `app/dependencies.py`, `app/routers/*.py`, and `app/services/*.py` passes user inputs separately in a parameter tuple using PyMySQL's `%s` placeholders—never string formatting or f-strings. In `setup_db.py`, `DB_NAME` is also strictly validated against `^[A-Za-z0-9_]+$`.

### Q6: How do you prevent duplicate applications for the same opportunity?
**Answer:** Three layers enforce it: (1) the UI disables the apply button when `applied_map` contains the opportunity, (2) `apply_opportunity()` runs a `SELECT application_id` check before inserting, and (3) `schema.sql` enforces `UNIQUE KEY uq_student_opportunity (student_id, opportunity_id)`, with `pymysql.err.IntegrityError` caught and rolled back as HTTP `409 Conflict`.

### Q7: How does interview conflict detection prevent double-booking?
**Answer:** In `schedule_interview()` (`app/routers/company.py`), before saving, a raw SQL query joins `interview`, `application`, and `opportunity` checking `iv.interview_date = %s AND iv.time_slot = %s AND iv.application_id <> %s AND a.status <> 'REJECTED' AND (a.student_id = %s OR o.company_id = %s)`. Any match aborts with HTTP `409 Conflict`.

### Q8: How are CSRF attacks and passwords handled?
**Answer:** `app/security.py` generates a 32-byte URL-safe `csrf_token` stored in the signed `SessionMiddleware` cookie (`itsdangerous`) and checks every `POST` request with constant-time `hmac.compare_digest()`. Passwords are hashed using `passlib` bcrypt (`hash_password()` / `verify_password()`).

### Q9: How does `@require_role` enforce Role-Based Access Control (RBAC)?
**Answer:** `get_current_user()` (`app/dependencies.py`) runs a 4-table `LEFT JOIN` to load the active user and rejects `SUSPENDED` accounts. Then `@require_role("STUDENT" | "COMPANY" | "ADMIN")` verifies `user.role` and returns HTTP `403 Forbidden` on mismatch; company endpoints also include `AND company_id = %s` in every SQL `WHERE` clause to prevent cross-company access.

### Q10: How do notifications work when SMTP credentials are not provided?
**Answer:** `create_notification()` (`app/services/notifier.py`) always runs `INSERT INTO notification` first so the in-app navbar bell (`/api/notifications`) works offline. Then `send_email_notification()` checks `settings.smtp_configured`; if configured, it sends via `smtplib.SMTP` with TLS, otherwise it logs `[SMTP FALLBACK]` cleanly.
