"""SQLAlchemy ORM models following the CareerBridge BRAC EER Inheritance & Weak Entity schema."""

from datetime import date, datetime, timezone
from decimal import Decimal
import enum

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    """Return timezone-naive UTC timestamp compatible with MySQL DATETIME."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UserRole(str, enum.Enum):
    STUDENT = "STUDENT"
    COMPANY = "COMPANY"
    ADMIN = "ADMIN"


class UserStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    PENDING = "PENDING"
    SUSPENDED = "SUSPENDED"


class OpportunityType(str, enum.Enum):
    INTERNSHIP = "INTERNSHIP"
    FULL_TIME = "FULL_TIME"
    PART_TIME = "PART_TIME"


class OpportunityStatus(str, enum.Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class ApplicationStatus(str, enum.Enum):
    PENDING = "PENDING"
    SHORTLISTED = "SHORTLISTED"
    INTERVIEW_SCHEDULED = "INTERVIEW_SCHEDULED"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"


class InterviewFormat(str, enum.Enum):
    ONLINE = "ONLINE"
    ON_CAMPUS = "ON_CAMPUS"


class ConfirmationStatus(str, enum.Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    RESCHEDULE_REQUESTED = "RESCHEDULE_REQUESTED"


class User(Base):
    """Superclass entity for authentication, role assignment, and account status."""

    __tablename__ = "user"
    __table_args__ = {"mysql_engine": "InnoDB"}

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, native_enum=False, length=20), nullable=False)
    status: Mapped[UserStatus] = mapped_column(
        Enum(UserStatus, native_enum=False, length=20),
        nullable=False,
        default=UserStatus.ACTIVE,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    student: Mapped["Student | None"] = relationship(
        "Student",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    company: Mapped["Company | None"] = relationship(
        "Company",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    admin: Mapped["Admin | None"] = relationship(
        "Admin",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    notifications: Mapped[list["Notification"]] = relationship(
        "Notification",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Notification.created_at.desc()",
    )


class Student(Base):
    """Subclass entity for BRAC University students."""

    __tablename__ = "student"
    __table_args__ = {"mysql_engine": "InnoDB"}

    student_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("user.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    brac_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    department: Mapped[str] = mapped_column(String(100), nullable=False)
    cgpa: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False, default=Decimal("0.00"))
    experience_years: Mapped[Decimal] = mapped_column(Numeric(3, 1), nullable=False, default=Decimal("0.0"))
    skills: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="student")
    applications: Mapped[list["Application"]] = relationship(
        "Application",
        back_populates="student",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Company(Base):
    """Subclass entity for recruiting organizations."""

    __tablename__ = "company"
    __table_args__ = {"mysql_engine": "InnoDB"}

    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("user.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    company_name: Mapped[str] = mapped_column(String(180), nullable=False)
    industry: Mapped[str] = mapped_column(String(120), nullable=False)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    user: Mapped["User"] = relationship("User", back_populates="company")
    opportunities: Mapped[list["Opportunity"]] = relationship(
        "Opportunity",
        back_populates="company",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Opportunity.created_at.desc()",
    )


class Admin(Base):
    """Subclass entity for platform administrators."""

    __tablename__ = "admin"
    __table_args__ = {"mysql_engine": "InnoDB"}

    admin_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("user.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    admin_level: Mapped[str] = mapped_column(String(60), nullable=False, default="SYSTEM_ADMIN")

    user: Mapped["User"] = relationship("User", back_populates="admin")


class Opportunity(Base):
    """Job, internship, or part-time posting created by a verified company."""

    __tablename__ = "opportunity"
    __table_args__ = {"mysql_engine": "InnoDB"}

    opportunity_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company.company_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    type: Mapped[OpportunityType] = mapped_column(
        Enum(OpportunityType, native_enum=False, length=20),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    min_cgpa: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False, default=Decimal("0.00"))
    required_exp: Mapped[Decimal] = mapped_column(Numeric(3, 1), nullable=False, default=Decimal("0.0"))
    required_skills: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    deadline: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[OpportunityStatus] = mapped_column(
        Enum(OpportunityStatus, native_enum=False, length=20),
        nullable=False,
        default=OpportunityStatus.OPEN,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    company: Mapped["Company"] = relationship("Company", back_populates="opportunities")
    applications: Mapped[list["Application"]] = relationship(
        "Application",
        back_populates="opportunity",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Application(Base):
    """Student application to an opportunity with duplicate-prevention constraint."""

    __tablename__ = "application"
    __table_args__ = (
        UniqueConstraint("student_id", "opportunity_id", name="uq_student_opportunity"),
        {"mysql_engine": "InnoDB"},
    )

    application_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("student.student_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("opportunity.opportunity_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, native_enum=False, length=30),
        nullable=False,
        default=ApplicationStatus.PENDING,
    )
    applied_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    student: Mapped["Student"] = relationship("Student", back_populates="applications")
    opportunity: Mapped["Opportunity"] = relationship("Opportunity", back_populates="applications")
    eligibility_review: Mapped["EligibilityReview | None"] = relationship(
        "EligibilityReview",
        back_populates="application",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    interview: Mapped["Interview | None"] = relationship(
        "Interview",
        back_populates="application",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class EligibilityReview(Base):
    """Weak entity dependent on Application storing automated matching & probability scores."""

    __tablename__ = "eligibility_review"
    __table_args__ = {"mysql_engine": "InnoDB"}

    review_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("application.application_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    cgpa_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    skill_match_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    exp_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    probability_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    remarks: Mapped[str] = mapped_column(Text, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    application: Mapped["Application"] = relationship("Application", back_populates="eligibility_review")


class Interview(Base):
    """Scheduled interview linked 1-to-1 to an Application."""

    __tablename__ = "interview"
    __table_args__ = {"mysql_engine": "InnoDB"}

    interview_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("application.application_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    interview_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    time_slot: Mapped[str] = mapped_column(String(40), nullable=False)
    format: Mapped[InterviewFormat] = mapped_column(
        Enum(InterviewFormat, native_enum=False, length=20),
        nullable=False,
    )
    location_or_link: Mapped[str] = mapped_column(String(255), nullable=False)
    confirmation_status: Mapped[ConfirmationStatus] = mapped_column(
        Enum(ConfirmationStatus, native_enum=False, length=30),
        nullable=False,
        default=ConfirmationStatus.PENDING,
    )

    application: Mapped["Application"] = relationship("Application", back_populates="interview")


class Notification(Base):
    """In-app notification record persisted per user."""

    __tablename__ = "notification"
    __table_args__ = {"mysql_engine": "InnoDB"}

    notification_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("user.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    user: Mapped["User"] = relationship("User", back_populates="notifications")
