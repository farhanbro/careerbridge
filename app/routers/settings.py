"""User settings routes (profile, password change, preferences, account deletion) via raw SQL."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from pymysql.connections import Connection

from app.database import Record, execute_sql, fetch_one, get_db
from app.dependencies import get_current_user
from app.enums import UserRole
from app.security import (
    hash_password,
    set_flash,
    verify_csrf_token,
    verify_password,
)
from app.templating import render_template

router = APIRouter(prefix="/settings", tags=["Settings"])


@router.get("")
async def settings_page(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Render the Settings page for the logged-in Student, Company, or Admin."""
    return render_template(
        request,
        "settings.html",
        context={"user": current_user},
        current_user=current_user,
        db=db,
    )


@router.post("/profile")
async def update_profile(
    request: Request,
    csrf_token: str = Form(...),
    # Student / Admin shared or role-specific fields
    full_name: str = Form(""),
    department: str = Form(""),
    phone: str = Form(""),
    bio: str = Form(""),
    # Company fields
    company_name: str = Form(""),
    industry: str = Form(""),
    website: str = Form(""),
    description: str = Form(""),
    # Admin field
    admin_level: str = Form(""),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Update the logged-in user's role-specific profile fields using parameterized SQL."""
    verify_csrf_token(request, csrf_token)
    user_id = current_user["user_id"]
    role = current_user["role"]

    try:
        if role == UserRole.STUDENT:
            if not full_name.strip() or not department.strip():
                set_flash(request, "Full Name and Department are required.", "danger")
                return RedirectResponse(url="/settings", status_code=303)
            execute_sql(
                db,
                """
                UPDATE student
                SET full_name = %s,
                    department = %s,
                    phone = %s,
                    bio = %s
                WHERE student_id = %s
                """,
                (
                    full_name.strip(),
                    department.strip(),
                    phone.strip() or None,
                    bio.strip() or None,
                    user_id,
                ),
            )

        elif role == UserRole.COMPANY:
            if not company_name.strip() or not industry.strip():
                set_flash(request, "Company Name and Industry are required.", "danger")
                return RedirectResponse(url="/settings", status_code=303)
            execute_sql(
                db,
                """
                UPDATE company
                SET company_name = %s,
                    industry = %s,
                    website = %s,
                    description = %s
                WHERE company_id = %s
                """,
                (
                    company_name.strip(),
                    industry.strip(),
                    website.strip() or None,
                    description.strip() or None,
                    user_id,
                ),
            )

        elif role == UserRole.ADMIN:
            if not full_name.strip():
                set_flash(request, "Full Name is required.", "danger")
                return RedirectResponse(url="/settings", status_code=303)
            execute_sql(
                db,
                """
                UPDATE admin
                SET full_name = %s,
                    admin_level = %s
                WHERE admin_id = %s
                """,
                (
                    full_name.strip(),
                    admin_level.strip() or "SYSTEM_ADMIN",
                    user_id,
                ),
            )

        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(request, "Profile settings updated successfully.", "success")
    return RedirectResponse(url="/settings", status_code=303)


@router.post("/password")
async def change_password(
    request: Request,
    csrf_token: str = Form(...),
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Verify current password, validate new password, and update password_hash in MySQL."""
    verify_csrf_token(request, csrf_token)

    if len(new_password) < 8:
        set_flash(request, "New password must be at least 8 characters long.", "danger")
        return RedirectResponse(url="/settings", status_code=303)

    if new_password != confirm_password:
        set_flash(request, "New password and confirmation password do not match.", "danger")
        return RedirectResponse(url="/settings", status_code=303)

    user_row = fetch_one(
        db,
        "SELECT password_hash FROM `user` WHERE user_id = %s LIMIT 1",
        (current_user["user_id"],),
    )
    if user_row is None or not verify_password(current_password, user_row["password_hash"]):
        set_flash(request, "Current password is incorrect.", "danger")
        return RedirectResponse(url="/settings", status_code=303)

    new_hash = hash_password(new_password)
    try:
        execute_sql(
            db,
            "UPDATE `user` SET password_hash = %s WHERE user_id = %s",
            (new_hash, current_user["user_id"]),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(request, "Password changed successfully.", "success")
    return RedirectResponse(url="/settings", status_code=303)


@router.post("/preferences")
async def update_preferences(
    request: Request,
    csrf_token: str = Form(...),
    email_notifications: str | None = Form(None),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Persist user notification preferences in the user table."""
    verify_csrf_token(request, csrf_token)
    enabled = 1 if email_notifications == "1" else 0

    try:
        execute_sql(
            db,
            "UPDATE `user` SET email_notifications = %s WHERE user_id = %s",
            (enabled, current_user["user_id"]),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(request, "Notification preferences saved.", "success")
    return RedirectResponse(url="/settings", status_code=303)


@router.post("/delete")
async def delete_account(
    request: Request,
    csrf_token: str = Form(...),
    confirm_password: str = Form(...),
    confirm_text: str = Form(""),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Verify password and DELETE confirmation, delete user (ON DELETE CASCADE), and clear session."""
    verify_csrf_token(request, csrf_token)

    if confirm_text.strip().upper() != "DELETE":
        set_flash(request, "Please type DELETE to confirm account deletion.", "danger")
        return RedirectResponse(url="/settings", status_code=303)

    user_row = fetch_one(
        db,
        "SELECT password_hash FROM `user` WHERE user_id = %s LIMIT 1",
        (current_user["user_id"],),
    )
    if user_row is None or not verify_password(confirm_password, user_row["password_hash"]):
        set_flash(request, "Incorrect password. Account was not deleted.", "danger")
        return RedirectResponse(url="/settings", status_code=303)

    try:
        execute_sql(
            db,
            "DELETE FROM `user` WHERE user_id = %s",
            (current_user["user_id"],),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    request.session.clear()
    set_flash(request, "Your account has been permanently deleted.", "info")
    return RedirectResponse(url="/", status_code=303)
