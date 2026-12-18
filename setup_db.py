"""Database initializer and demo data seeder for CareerBridge BRAC."""

import argparse
from datetime import date, timedelta
from decimal import Decimal
import re

from sqlalchemy import create_engine, text

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.models import (
    Admin,
    Application,
    ApplicationStatus,
    Company,
    ConfirmationStatus,
    Interview,
    InterviewFormat,
    Notification,
    Opportunity,
    OpportunityStatus,
    OpportunityType,
    Student,
    User,
    UserRole,
    UserStatus,
)
from app.security import hash_password
from app.services.matching_engine import upsert_eligibility_review


def ensure_database_exists() -> None:
    """Create the MySQL database if it does not already exist."""
    settings = get_settings()
    if not re.fullmatch(r"[A-Za-z0-9_]+", settings.DB_NAME):
        raise ValueError(f"Unsafe database name: {settings.DB_NAME}")

    server_engine = create_engine(settings.server_url, future=True)
    with server_engine.connect() as conn:
        conn.execute(
            text(
                f"CREATE DATABASE IF NOT EXISTS `{settings.DB_NAME}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        )
        conn.commit()
    server_engine.dispose()


def seed_demo_data(reset: bool = False) -> None:
    """Create tables and seed 1 Admin, 2 Companies, 3 Students, and 4 Opportunities."""
    ensure_database_exists()

    if reset:
        Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        if db.query(User).filter(User.email == "admin@bracu.ac.bd").first():
            print("Database already initialized and seeded. Use --reset to recreate demo data.")
            return

        demo_pw_hash = hash_password("Password123!")

        # 1. Admin (1)
        admin_user = User(
            email="admin@bracu.ac.bd",
            password_hash=demo_pw_hash,
            role=UserRole.ADMIN,
            status=UserStatus.ACTIVE,
        )
        db.add(admin_user)
        db.flush()
        db.add(
            Admin(
                admin_id=admin_user.user_id,
                full_name="Dr. Tariq Hasan (OCSAR)",
                admin_level="SYSTEM_ADMIN",
            )
        )

        # 2. Companies (1 Verified, 1 Pending)
        verified_user = User(
            email="talent@bracbank.com",
            password_hash=demo_pw_hash,
            role=UserRole.COMPANY,
            status=UserStatus.ACTIVE,
        )
        db.add(verified_user)
        db.flush()
        verified_company = Company(
            company_id=verified_user.user_id,
            company_name="BRAC Bank PLC",
            industry="Banking & FinTech",
            website="https://www.bracbank.com",
            description="Technology & Digital Banking division hiring BRAC University graduates and interns.",
            is_verified=True,
        )
        db.add(verified_company)

        pending_user = User(
            email="hr@apexnext.io",
            password_hash=demo_pw_hash,
            role=UserRole.COMPANY,
            status=UserStatus.PENDING,
        )
        db.add(pending_user)
        db.flush()
        pending_company = Company(
            company_id=pending_user.user_id,
            company_name="ApexNext Technologies",
            industry="Cloud & AI Software",
            website="https://apexnext.io",
            description="Emerging cloud engineering studio awaiting OCSAR verification.",
            is_verified=False,
        )
        db.add(pending_company)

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

        students: list[Student] = []
        for spec in student_specs:
            u = User(
                email=spec["email"],
                password_hash=demo_pw_hash,
                role=UserRole.STUDENT,
                status=UserStatus.ACTIVE,
            )
            db.add(u)
            db.flush()
            st = Student(
                student_id=u.user_id,
                brac_id=spec["brac_id"],
                full_name=spec["full_name"],
                department=spec["department"],
                cgpa=spec["cgpa"],
                experience_years=spec["experience_years"],
                skills=spec["skills"],
                phone=spec["phone"],
                bio=spec["bio"],
            )
            st.user = u
            db.add(st)
            students.append(st)

        db.flush()

        # 4. Opportunities (4)
        today = date.today()
        opp_specs = [
            {
                "title": "Software Engineering Intern (Backend)",
                "type": OpportunityType.INTERNSHIP,
                "description": "Build microservices and internal banking APIs with FastAPI, MySQL, and Docker alongside senior engineers.",
                "min_cgpa": Decimal("3.20"),
                "required_exp": Decimal("0.5"),
                "required_skills": ["Python", "FastAPI", "SQL", "Docker", "Git"],
                "deadline": today + timedelta(days=25),
                "status": OpportunityStatus.OPEN,
            },
            {
                "title": "Junior Full-Stack Developer",
                "type": OpportunityType.FULL_TIME,
                "description": "Develop digital banking customer portals using Python APIs, modern JavaScript, and relational databases.",
                "min_cgpa": Decimal("3.30"),
                "required_exp": Decimal("1.0"),
                "required_skills": ["Python", "JavaScript", "React", "SQL", "REST API"],
                "deadline": today + timedelta(days=35),
                "status": OpportunityStatus.OPEN,
            },
            {
                "title": "FinTech Business & Data Analyst",
                "type": OpportunityType.FULL_TIME,
                "description": "Analyze transaction funnels, build executive Power BI dashboards, and support product strategy.",
                "min_cgpa": Decimal("3.00"),
                "required_exp": Decimal("0.5"),
                "required_skills": ["SQL", "Excel", "Power BI", "Python"],
                "deadline": today + timedelta(days=20),
                "status": OpportunityStatus.OPEN,
            },
            {
                "title": "Campus Tech Research Assistant",
                "type": OpportunityType.PART_TIME,
                "description": "Assist digital innovation lab with automated testing, data pipelines, and technical documentation.",
                "min_cgpa": Decimal("3.50"),
                "required_exp": Decimal("0.0"),
                "required_skills": ["Python", "Git", "SQL"],
                "deadline": today + timedelta(days=18),
                "status": OpportunityStatus.OPEN,
            },
        ]

        opportunities: list[Opportunity] = []
        for spec in opp_specs:
            opp = Opportunity(
                company_id=verified_company.company_id,
                title=spec["title"],
                type=spec["type"],
                description=spec["description"],
                min_cgpa=spec["min_cgpa"],
                required_exp=spec["required_exp"],
                required_skills=spec["required_skills"],
                deadline=spec["deadline"],
                status=spec["status"],
            )
            opp.company = verified_company
            db.add(opp)
            opportunities.append(opp)

        db.flush()

        # Seed sample applications, reviews, interview, and notifications
        app1 = Application(
            student_id=students[0].student_id,
            opportunity_id=opportunities[0].opportunity_id,
            status=ApplicationStatus.INTERVIEW_SCHEDULED,
        )
        db.add(app1)
        db.flush()
        app1.student = students[0]
        app1.opportunity = opportunities[0]
        upsert_eligibility_review(db, app1)

        db.add(
            Interview(
                application_id=app1.application_id,
                interview_date=today + timedelta(days=4),
                time_slot="10:00 AM - 10:30 AM",
                format=InterviewFormat.ON_CAMPUS,
                location_or_link="BRACU Merul Badda Campus - UB40502",
                confirmation_status=ConfirmationStatus.PENDING,
            )
        )

        app2 = Application(
            student_id=students[2].student_id,
            opportunity_id=opportunities[2].opportunity_id,
            status=ApplicationStatus.ACCEPTED,
        )
        db.add(app2)
        db.flush()
        app2.student = students[2]
        app2.opportunity = opportunities[2]
        upsert_eligibility_review(db, app2)

        db.add_all(
            [
                Notification(
                    user_id=students[0].student_id,
                    title="Interview Scheduled: Software Engineering Intern (Backend)",
                    message="BRAC Bank PLC scheduled an ON CAMPUS interview at BRACU Merul Badda Campus - UB40502.",
                    is_read=False,
                ),
                Notification(
                    user_id=admin_user.user_id,
                    title="Pending Company Verification",
                    message="ApexNext Technologies registered and is awaiting Admin verification.",
                    is_read=False,
                ),
            ]
        )

        db.commit()
        print("CareerBridge BRAC database created and seeded successfully!")
        print("Demo password for all accounts: Password123!")
        print(" - Admin: admin@bracu.ac.bd")
        print(" - Verified Company: talent@bracbank.com")
        print(" - Pending Company: hr@apexnext.io")
        print(" - Students: araf.rahman@g.bracu.ac.bd, tasnim.hossain@g.bracu.ac.bd, farhan.kabir@g.bracu.ac.bd")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize CareerBridge BRAC MySQL database.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop existing tables and recreate fresh demo data.",
    )
    args = parser.parse_args()
    seed_demo_data(reset=args.reset)
