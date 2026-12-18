"""In-app notification persistence and optional SMTP email delivery."""

from email.message import EmailMessage
import logging
import smtplib

from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.models import (
    Application,
    Interview,
    Notification,
    Opportunity,
    Student,
    User,
    UserRole,
    UserStatus,
)
from app.services.matching_engine import evaluate_match

logger = logging.getLogger("careerbridge.notifier")


def send_email_notification(recipient_email: str, subject: str, body: str) -> bool:
    """Send an email via smtplib when configured, else log gracefully and return False."""
    settings = get_settings()
    if not settings.smtp_configured:
        logger.info(
            "[SMTP FALLBACK] To=%s | Subject=%s | Body=%s",
            recipient_email,
            subject,
            body.replace("\n", " "),
        )
        return False

    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = recipient_email
    msg["Subject"] = f"[CareerBridge BRAC] {subject}"
    msg.set_content(body)

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=5) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info("Sent email notification to %s (%s)", recipient_email, subject)
        return True
    except Exception as exc:
        logger.warning("SMTP delivery failed for %s: %s", recipient_email, exc)
        return False


def create_notification(
    db: Session,
    user_id: int,
    title: str,
    message: str,
    recipient_email: str | None = None,
    send_email: bool = True,
) -> Notification:
    """Persist an in-app Notification row and optionally dispatch an email."""
    notif = Notification(
        user_id=user_id,
        title=title[:180],
        message=message,
        is_read=False,
    )
    db.add(notif)
    db.flush()

    if send_email and recipient_email:
        send_email_notification(recipient_email, title, message)
    return notif


def notify_matching_students_for_opportunity(db: Session, opportunity: Opportunity) -> int:
    """Notify active students whose profile matches a newly opened opportunity."""
    students = (
        db.query(Student)
        .join(User, Student.student_id == User.user_id)
        .options(joinedload(Student.user))
        .filter(User.role == UserRole.STUDENT, User.status == UserStatus.ACTIVE)
        .all()
    )
    company_name = opportunity.company.company_name if opportunity.company else "A partner company"
    notified = 0
    for student in students:
        evaluation = evaluate_match(student, opportunity)
        if evaluation["is_eligible"] or evaluation["probability_score"] >= 65.0:
            title = f"New Matching Role: {opportunity.title}"
            message = (
                f"{company_name} posted '{opportunity.title}' ({opportunity.type.value.replace('_', ' ')}). "
                f"Your estimated match score is {evaluation['probability_score']:.1f}%."
            )
            create_notification(
                db=db,
                user_id=student.student_id,
                title=title,
                message=message,
                recipient_email=student.user.email if student.user else None,
            )
            notified += 1
    return notified


def notify_application_status_change(
    db: Session,
    application: Application,
    old_status: str,
    new_status: str,
) -> Notification | None:
    """Notify student when a recruiter updates their application stage."""
    if not application.student or not application.opportunity:
        return None
    company_name = (
        application.opportunity.company.company_name
        if application.opportunity.company
        else "Recruiter"
    )
    title = f"Application Update: {application.opportunity.title}"
    message = (
        f"Your application at {company_name} for '{application.opportunity.title}' "
        f"moved from {old_status.replace('_', ' ')} to {new_status.replace('_', ' ')}."
    )
    email = application.student.user.email if application.student.user else None
    return create_notification(
        db=db,
        user_id=application.student_id,
        title=title,
        message=message,
        recipient_email=email,
    )


def notify_interview_scheduled(
    db: Session,
    interview: Interview,
    is_update: bool = False,
) -> Notification | None:
    """Notify student when an interview slot is scheduled or updated."""
    app = interview.application
    if not app or not app.student or not app.opportunity:
        return None
    company_name = app.opportunity.company.company_name if app.opportunity.company else "Recruiter"
    action_word = "updated" if is_update else "scheduled"
    title = f"Interview {action_word.title()}: {app.opportunity.title}"
    message = (
        f"{company_name} has {action_word} an {interview.format.value.replace('_', ' ')} interview "
        f"on {interview.interview_date.isoformat()} at {interview.time_slot} "
        f"({interview.location_or_link}). Please confirm or request a reschedule."
    )
    email = app.student.user.email if app.student.user else None
    return create_notification(
        db=db,
        user_id=app.student_id,
        title=title,
        message=message,
        recipient_email=email,
    )


def notify_interview_confirmation(db: Session, interview: Interview) -> Notification | None:
    """Notify recruiter when a student confirms or requests reschedule for an interview."""
    app = interview.application
    if not app or not app.student or not app.opportunity:
        return None
    company = app.opportunity.company
    if not company:
        return None
    status_label = interview.confirmation_status.value.replace("_", " ").title()
    title = f"Interview {status_label}: {app.student.full_name}"
    message = (
        f"{app.student.full_name} ({app.student.brac_id}) marked the interview for "
        f"'{app.opportunity.title}' on {interview.interview_date.isoformat()} ({interview.time_slot}) "
        f"as {status_label}."
    )
    email = company.user.email if company.user else None
    return create_notification(
        db=db,
        user_id=company.company_id,
        title=title,
        message=message,
        recipient_email=email,
    )
