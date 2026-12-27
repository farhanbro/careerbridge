"""Database initializer and demo data seeder for CareerBridge BRAC (pure PyMySQL, no ORM)."""

import argparse
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import re

from app.config import get_settings
from app.database import Record, execute_sql, fetch_one, get_db_connection
from app.enums import (
    ApplicationStatus,
    ConfirmationStatus,
    InterviewFormat,
    OpportunityStatus,
    OpportunityType,
    UserRole,
    UserStatus,
    utc_now,
)
from app.security import hash_password
from app.services.matching_engine import upsert_eligibility_review

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

DROP_TABLES_SQL = [
    "DROP TABLE IF EXISTS message",
    "DROP TABLE IF EXISTS notification",
    "DROP TABLE IF EXISTS interview",
    "DROP TABLE IF EXISTS eligibility_review",
    "DROP TABLE IF EXISTS application",
    "DROP TABLE IF EXISTS opportunity",
    "DROP TABLE IF EXISTS admin",
    "DROP TABLE IF EXISTS company",
    "DROP TABLE IF EXISTS student",
    "DROP TABLE IF EXISTS `user`",
]


def ensure_database_exists() -> None:
    """Create the MySQL database if it does not already exist."""
    settings = get_settings()
    if not re.fullmatch(r"[A-Za-z0-9_]+", settings.DB_NAME):
        raise ValueError(f"Unsafe database name: {settings.DB_NAME}")

    try:
        conn = get_db_connection(use_db=True)
        conn.close()
        return
    except Exception:
        pass

    conn = get_db_connection(use_db=False)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.DB_NAME}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        conn.commit()
    finally:
        conn.close()


def apply_schema(conn, reset: bool = False) -> None:
    """Execute DDL statements from schema.sql directly via PyMySQL."""
    sql_text = SCHEMA_PATH.read_text(encoding="utf-8")
    # Strip single-line SQL comments before splitting statements
    lines = [line for line in sql_text.splitlines() if not line.lstrip().startswith("--")]
    statements = [stmt.strip() for stmt in "\n".join(lines).split(";") if stmt.strip()]

    with conn.cursor() as cursor:
        if reset:
            for drop_stmt in DROP_TABLES_SQL:
                cursor.execute(drop_stmt)
        for stmt in statements:
            cursor.execute(stmt)
    conn.commit()


def seed_demo_data(reset: bool = False) -> None:
    """Create tables from schema.sql and seed 1 Admin, 2 Companies, 3 Students, and 4 Opportunities."""
    ensure_database_exists()

    conn = get_db_connection(use_db=True)
    try:
        apply_schema(conn, reset=reset)

        existing = fetch_one(
            conn,
            "SELECT user_id FROM `user` WHERE email = %s LIMIT 1",
            ("admin@bracu.ac.bd",),
        )
        if existing is not None:
            print("Database already initialized and seeded. Use --reset to recreate demo data.")
            return

        now = utc_now()
        demo_pw_hash = hash_password("Password123!")

        # 1. Admin (1)
        admin_user_id = execute_sql(
            conn,
            "INSERT INTO `user` (email, password_hash, role, status, created_at) VALUES (%s, %s, %s, %s, %s)",
            ("admin@bracu.ac.bd", demo_pw_hash, UserRole.ADMIN.value, UserStatus.ACTIVE.value, now),
        )
        execute_sql(
            conn,
            "INSERT INTO admin (admin_id, full_name, admin_level) VALUES (%s, %s, %s)",
            (admin_user_id, "Dr. Tariq Hasan (OCSAR)", "SYSTEM_ADMIN"),
        )

        # 2. Companies (1 Verified, 1 Pending)
        verified_company_id = execute_sql(
            conn,
            "INSERT INTO `user` (email, password_hash, role, status, created_at) VALUES (%s, %s, %s, %s, %s)",
            ("talent@bracbank.com", demo_pw_hash, UserRole.COMPANY.value, UserStatus.ACTIVE.value, now),
        )
        execute_sql(
            conn,
            """
            INSERT INTO company (company_id, company_name, industry, website, description, is_verified)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                verified_company_id,
                "BRAC Bank PLC",
                "Banking & FinTech",
                "https://www.bracbank.com",
                "Technology & Digital Banking division hiring BRAC University graduates and interns.",
                1,
            ),
        )

        pending_company_id = execute_sql(
            conn,
            "INSERT INTO `user` (email, password_hash, role, status, created_at) VALUES (%s, %s, %s, %s, %s)",
            ("hr@apexnext.io", demo_pw_hash, UserRole.COMPANY.value, UserStatus.PENDING.value, now),
        )
        execute_sql(
            conn,
            """
            INSERT INTO company (company_id, company_name, industry, website, description, is_verified)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                pending_company_id,
                "ApexNext Technologies",
                "Cloud & AI Software",
                "https://apexnext.io",
                "Emerging cloud engineering studio awaiting OCSAR verification.",
                0,
            ),
        )

        # 3. Students (3)
        student_specs = [
            {
                "email": "araf.rahman@g.bracu.ac.bd",
                "brac_id": "22101101",
                "full_name": "Araf Rahman",
                "department": "CSE",
                "cgpa": Decimal("3.82"),
                "experience_years": Decimal("1.5"),
                "skills": ["Python", "FastAPI", "SQL", "Docker", "Git"],
                "phone": "+880 1711-001101",
                "bio": "Final-year CSE student focused on backend APIs, relational databases, and scalable cloud systems.",
            },
            {
                "email": "tasnim.hossain@g.bracu.ac.bd",
                "brac_id": "22101428",
                "full_name": "Tasnim Hossain",
                "department": "CSE",
                "cgpa": Decimal("3.58"),
                "experience_years": Decimal("0.5"),
                "skills": ["Python", "React", "JavaScript", "SQL", "HTML5"],
                "phone": "+880 1711-001428",
                "bio": "Undergraduate developer passionate about full-stack web apps, UI engineering, and product analytics.",
            },
            {
                "email": "farhan.kabir@g.bracu.ac.bd",
                "brac_id": "21304077",
                "full_name": "Farhan Kabir",
                "department": "BBA",
                "cgpa": Decimal("3.35"),
                "experience_years": Decimal("1.0"),
                "skills": ["Excel", "SQL", "Power BI", "Financial Modeling"],
                "phone": "+880 1711-004077",
                "bio": "Finance & Analytics major experienced in corporate KPI dashboards and FinTech operations.",
            },
        ]

        students: list[Record] = []
        for spec in student_specs:
            student_user_id = execute_sql(
                conn,
                "INSERT INTO `user` (email, password_hash, role, status, created_at) VALUES (%s, %s, %s, %s, %s)",
                (spec["email"], demo_pw_hash, UserRole.STUDENT.value, UserStatus.ACTIVE.value, now),
            )
            execute_sql(
                conn,
                """
                INSERT INTO student
                    (student_id, brac_id, full_name, department, cgpa, experience_years, skills, phone, bio)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    student_user_id,
                    spec["brac_id"],
                    spec["full_name"],
                    spec["department"],
                    spec["cgpa"],
                    spec["experience_years"],
                    json.dumps(spec["skills"]),
                    spec["phone"],
                    spec["bio"],
                ),
            )
            students.append(
                Record(
                    student_id=student_user_id,
                    brac_id=spec["brac_id"],
                    full_name=spec["full_name"],
                    department=spec["department"],
                    cgpa=spec["cgpa"],
                    experience_years=spec["experience_years"],
                    skills=spec["skills"],
                )
            )

        # 4. Opportunities (4)
        today = date.today()
        opp_specs = [
            {
                "title": "Software Engineering Intern (Backend)",
                "type": OpportunityType.INTERNSHIP.value,
                "description": "Build microservices and internal banking APIs with FastAPI, MySQL, and Docker alongside senior engineers.",
                "min_cgpa": Decimal("3.20"),
                "required_exp": Decimal("0.5"),
                "required_skills": ["Python", "FastAPI", "SQL", "Docker", "Git"],
                "deadline": today + timedelta(days=25),
                "status": OpportunityStatus.OPEN.value,
            },
            {
                "title": "Junior Full-Stack Developer",
                "type": OpportunityType.FULL_TIME.value,
                "description": "Develop digital banking customer portals using Python APIs, modern JavaScript, and relational databases.",
                "min_cgpa": Decimal("3.30"),
                "required_exp": Decimal("1.0"),
                "required_skills": ["Python", "JavaScript", "React", "SQL", "REST API"],
                "deadline": today + timedelta(days=35),
                "status": OpportunityStatus.OPEN.value,
            },
            {
                "title": "FinTech Business & Data Analyst",
                "type": OpportunityType.FULL_TIME.value,
                "description": "Analyze transaction funnels, build executive Power BI dashboards, and support product strategy.",
                "min_cgpa": Decimal("3.00"),
                "required_exp": Decimal("0.5"),
                "required_skills": ["SQL", "Excel", "Power BI", "Python"],
                "deadline": today + timedelta(days=20),
                "status": OpportunityStatus.OPEN.value,
            },
            {
                "title": "Campus Tech Research Assistant",
                "type": OpportunityType.PART_TIME.value,
                "description": "Assist digital innovation lab with automated testing, data pipelines, and technical documentation.",
                "min_cgpa": Decimal("3.50"),
                "required_exp": Decimal("0.0"),
                "required_skills": ["Python", "Git", "SQL"],
                "deadline": today + timedelta(days=18),
                "status": OpportunityStatus.OPEN.value,
            },
        ]

        opportunities: list[Record] = []
        for spec in opp_specs:
            opp_id = execute_sql(
                conn,
                """
                INSERT INTO opportunity
                    (company_id, title, type, description, min_cgpa, required_exp,
                     required_skills, deadline, status, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    verified_company_id,
                    spec["title"],
                    spec["type"],
                    spec["description"],
                    spec["min_cgpa"],
                    spec["required_exp"],
                    json.dumps(spec["required_skills"]),
                    spec["deadline"],
                    spec["status"],
                    now,
                ),
            )
            opportunities.append(
                Record(
                    opportunity_id=opp_id,
                    title=spec["title"],
                    min_cgpa=spec["min_cgpa"],
                    required_exp=spec["required_exp"],
                    required_skills=spec["required_skills"],
                )
            )

        # Sample applications, weak-entity eligibility reviews, interview, and notifications
        app1_id = execute_sql(
            conn,
            "INSERT INTO application (student_id, opportunity_id, status, applied_at) VALUES (%s, %s, %s, %s)",
            (
                students[0]["student_id"],
                opportunities[0]["opportunity_id"],
                ApplicationStatus.INTERVIEW_SCHEDULED.value,
                now,
            ),
        )
        upsert_eligibility_review(conn, app1_id, students[0], opportunities[0])

        execute_sql(
            conn,
            """
            INSERT INTO interview
                (application_id, interview_date, time_slot, format, location_or_link, confirmation_status)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                app1_id,
                today + timedelta(days=4),
                "10:00 AM - 10:30 AM",
                InterviewFormat.ON_CAMPUS.value,
                "BRACU Merul Badda Campus - UB40502",
                ConfirmationStatus.PENDING.value,
            ),
        )

        app2_id = execute_sql(
            conn,
            "INSERT INTO application (student_id, opportunity_id, status, applied_at) VALUES (%s, %s, %s, %s)",
            (
                students[2]["student_id"],
                opportunities[2]["opportunity_id"],
                ApplicationStatus.ACCEPTED.value,
                now,
            ),
        )
        upsert_eligibility_review(conn, app2_id, students[2], opportunities[2])

        execute_sql(
            conn,
            "INSERT INTO notification (user_id, title, message, is_read, created_at) VALUES (%s, %s, %s, 0, %s)",
            (
                students[0]["student_id"],
                "Interview Scheduled: Software Engineering Intern (Backend)",
                "BRAC Bank PLC scheduled an ON CAMPUS interview at BRACU Merul Badda Campus - UB40502.",
                now,
            ),
        )
        execute_sql(
            conn,
            "INSERT INTO notification (user_id, title, message, is_read, created_at) VALUES (%s, %s, %s, 0, %s)",
            (
                admin_user_id,
                "Pending Company Verification",
                "ApexNext Technologies registered and is awaiting Admin verification.",
                now,
            ),
        )

        # Sample chat messages between Student (Araf Rahman) and Verified Company (BRAC Bank PLC)
        sample_messages = [
            (
                verified_company_id,
                students[0]["student_id"],
                "Hi Araf! Your backend profile looks great. Feel free to ask anything before your interview.",
                1,
            ),
            (
                students[0]["student_id"],
                verified_company_id,
                "Thank you! Should I bring a printed copy of my BRAC University CV to Room UB40502?",
                1,
            ),
            (
                verified_company_id,
                students[0]["student_id"],
                "Yes, please bring one copy and arrive 10 minutes early. See you soon!",
                0,
            ),
        ]
        for sender_id, receiver_id, body_text, is_read_flag in sample_messages:
            execute_sql(
                conn,
                "INSERT INTO message (sender_id, receiver_id, body, is_read) VALUES (%s, %s, %s, %s)",
                (sender_id, receiver_id, body_text, is_read_flag),
            )

        conn.commit()
        print("CareerBridge BRAC database created from schema.sql and seeded via direct SQL!")
        print("Demo password for all accounts: Password123!")
        print(" - Admin: admin@bracu.ac.bd")
        print(" - Verified Company: talent@bracbank.com")
        print(" - Pending Company: hr@apexnext.io")
        print(" - Students: araf.rahman@g.bracu.ac.bd, tasnim.hossain@g.bracu.ac.bd, farhan.kabir@g.bracu.ac.bd")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize CareerBridge BRAC MySQL database.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop existing tables and recreate fresh demo data.",
    )
    args = parser.parse_args()
    seed_demo_data(reset=args.reset)
