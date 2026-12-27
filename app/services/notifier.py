"""In-app notification persistence (direct SQL) and optional SMTP email delivery."""

from email.message import EmailMessage
import logging
import smtplib

from pymysql.connections import Connection

from app.config import get_settings
from app.database import Record, execute_sql, fetch_all, parse_json_list
from app.enums import UserRole, UserStatus, utc_now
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
    db: Connection,
    user_id: int,
    title: str,
    message: str,
    recipient_email: str | None = None,
    send_email: bool = True,
) -> int:
    """Persist an in-app notification row via INSERT SQL and optionally dispatch an email."""
    notif_id = execute_sql(
        db,
        """
        INSERT INTO notification (user_id, title, message, is_read, created_at)
        VALUES (%s, %s, %s, 0, %s)
        """,
        (user_id, title[:180], message, utc_now()),
    )
    if send_email and recipient_email:
        send_email_notification(recipient_email, title, message)
    return notif_id


def notify_matching_students_for_opportunity(
    db: Connection,
    opportunity: Record | dict,
    company_name: str,
) -> int:
    """Notify active students whose profile matches a newly opened opportunity."""
    students = fetch_all(
        db,
        """
        SELECT
            s.student_id, s.brac_id, s.full_name, s.department,
            s.cgpa, s.experience_years, s.skills, u.email, u.email_notifications
        FROM student s
        INNER JOIN `user` u ON u.user_id = s.student_id
        WHERE u.role = %s AND u.status = %s
        """,
        (UserRole.STUDENT.value, UserStatus.ACTIVE.value),
    )

    opp_type_label = str(
        opportunity["type"].value
        if hasattr(opportunity["type"], "value")
        else opportunity["type"]
    ).replace("_", " ")

    notified = 0
    for st in students:
        st["skills"] = parse_json_list(st["skills"])
        evaluation = evaluate_match(st, opportunity)
        if evaluation["is_eligible"] or evaluation["probability_score"] >= 65.0:
            title = f"New Matching Role: {opportunity['title']}"
            message = (
                f"{company_name} posted '{opportunity['title']}' ({opp_type_label}). "
                f"Your estimated match score is {evaluation['probability_score']:.1f}%."
            )
            create_notification(
                db=db,
                user_id=st["student_id"],
                title=title,
                message=message,
                recipient_email=st["email"],
                send_email=bool(st["email_notifications"]),
            )
            notified += 1
    return notified


def notify_application_status_change(
    db: Connection,
    student_id: int,
    student_email: str | None,
    company_name: str,
    opportunity_title: str,
    old_status: str,
    new_status: str,
) -> int:
    """Notify student when a recruiter updates their application stage."""
    title = f"Application Update: {opportunity_title}"
    message = (
        f"Your application at {company_name} for '{opportunity_title}' "
        f"moved from {old_status.replace('_', ' ')} to {new_status.replace('_', ' ')}."
    )
    return create_notification(
        db=db,
        user_id=student_id,
        title=title,
        message=message,
        recipient_email=student_email,
    )


def notify_interview_scheduled(
    db: Connection,
    student_id: int,
    student_email: str | None,
    company_name: str,
    opportunity_title: str,
    interview_date: str,
    time_slot: str,
    interview_format: str,
    location_or_link: str,
    is_update: bool = False,
) -> int:
    """Notify student when an interview slot is scheduled or updated."""
    action_word = "updated" if is_update else "scheduled"
    title = f"Interview {action_word.title()}: {opportunity_title}"
    message = (
        f"{company_name} has {action_word} an {interview_format.replace('_', ' ')} interview "
        f"on {interview_date} at {time_slot} ({location_or_link}). "
        "Please confirm or request a reschedule."
    )
    return create_notification(
        db=db,
        user_id=student_id,
        title=title,
        message=message,
        recipient_email=student_email,
    )


def notify_interview_confirmation(
    db: Connection,
    company_id: int,
    company_email: str | None,
    student_name: str,
    brac_id: str,
    opportunity_title: str,
    interview_date: str,
    time_slot: str,
    confirmation_status: str,
) -> int:
    """Notify recruiter when a student confirms or requests reschedule for an interview."""
    status_label = confirmation_status.replace("_", " ").title()
    title = f"Interview {status_label}: {student_name}"
    message = (
        f"{student_name} ({brac_id}) marked the interview for "
        f"'{opportunity_title}' on {interview_date} ({time_slot}) as {status_label}."
    )
    return create_notification(
        db=db,
        user_id=company_id,
        title=title,
        message=message,
        recipient_email=company_email,
    )
