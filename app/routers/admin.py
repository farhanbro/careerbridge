"""Admin control panel routes using direct parameterized PyMySQL SQL."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from pymysql.connections import Connection

from app.database import Record, execute_sql, fetch_all, fetch_one, get_db
from app.dependencies import get_current_user, require_role
from app.enums import (
    ApplicationStatus,
    OpportunityStatus,
    OpportunityType,
    UserRole,
    UserStatus,
)
from app.security import set_flash, verify_csrf_token
from app.services.notifier import create_notification
from app.templating import render_template

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.get("/dashboard")
@require_role("ADMIN")
async def dashboard(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    counts = fetch_one(
        db,
        """
        SELECT
            (SELECT COUNT(*) FROM student) AS total_students,
            (SELECT COUNT(*) FROM company WHERE is_verified = 1) AS verified_companies,
            (SELECT COUNT(*) FROM company WHERE is_verified = 0) AS pending_companies,
            (SELECT COUNT(*) FROM opportunity WHERE status = %s) AS active_jobs,
            (SELECT COUNT(*) FROM application) AS total_applications,
            (SELECT COUNT(*) FROM application WHERE status = %s) AS accepted_applications
        """,
        (OpportunityStatus.OPEN.value, ApplicationStatus.ACCEPTED.value),
    )

    total_apps = int(counts["total_applications"]) if counts else 0
    accepted_apps = int(counts["accepted_applications"]) if counts else 0
    placement_rate = round((accepted_apps / total_apps) * 100.0, 1) if total_apps > 0 else 0.0

    company_rows = fetch_all(
        db,
        """
        SELECT
            c.company_id, c.company_name, c.industry, c.website, c.is_verified,
            u.email AS user_email,
            COUNT(o.opportunity_id) AS opp_count
        FROM company c
        INNER JOIN `user` u ON u.user_id = c.company_id
        LEFT JOIN opportunity o ON o.company_id = c.company_id
        GROUP BY c.company_id, c.company_name, c.industry, c.website, c.is_verified, u.email
        ORDER BY c.is_verified ASC, c.company_name ASC
        """,
    )
    companies = [
        Record(
            company_id=r["company_id"],
            company_name=r["company_name"],
            industry=r["industry"],
            website=r["website"],
            is_verified=bool(r["is_verified"]),
            user=Record(email=r["user_email"]),
            opportunities=[None] * int(r["opp_count"]),
        )
        for r in company_rows
    ]

    user_rows = fetch_all(
        db,
        """
        SELECT
            u.user_id, u.email, u.role, u.status, u.created_at,
            s.student_id, s.full_name AS student_name, s.brac_id,
            c.company_id, c.company_name,
            a.admin_id, a.full_name AS admin_name
        FROM `user` u
        LEFT JOIN student s ON s.student_id = u.user_id
        LEFT JOIN company c ON c.company_id = u.user_id
        LEFT JOIN admin a ON a.admin_id = u.user_id
        ORDER BY u.created_at DESC
        """,
    )
    users = [
        Record(
            user_id=r["user_id"],
            email=r["email"],
            role=UserRole(r["role"]),
            status=UserStatus(r["status"]),
            created_at=r["created_at"],
            student=Record(full_name=r["student_name"], brac_id=r["brac_id"])
            if r["student_id"] is not None
            else None,
            company=Record(company_name=r["company_name"])
            if r["company_id"] is not None
            else None,
            admin=Record(full_name=r["admin_name"]) if r["admin_id"] is not None else None,
        )
        for r in user_rows
    ]

    opp_rows = fetch_all(
        db,
        """
        SELECT
            o.opportunity_id, o.title, o.type, o.min_cgpa, o.required_exp,
            o.deadline, o.status, o.created_at,
            c.company_name,
            COUNT(ap.application_id) AS app_count
        FROM opportunity o
        INNER JOIN company c ON c.company_id = o.company_id
        LEFT JOIN application ap ON ap.opportunity_id = o.opportunity_id
        GROUP BY o.opportunity_id, o.title, o.type, o.min_cgpa, o.required_exp,
                 o.deadline, o.status, o.created_at, c.company_name
        ORDER BY o.created_at DESC
        """,
    )
    opportunities = [
        Record(
            opportunity_id=r["opportunity_id"],
            title=r["title"],
            type=OpportunityType(r["type"]),
            min_cgpa=r["min_cgpa"],
            required_exp=r["required_exp"],
            deadline=r["deadline"],
            status=OpportunityStatus(r["status"]),
            company=Record(company_name=r["company_name"]),
            applications=[None] * int(r["app_count"]),
        )
        for r in opp_rows
    ]

    app_rows = fetch_all(
        db,
        """
        SELECT
            ap.application_id, ap.status, ap.applied_at,
            s.full_name AS student_name, s.brac_id,
            o.title AS opp_title,
            c.company_name,
            er.probability_score
        FROM application ap
        INNER JOIN student s ON s.student_id = ap.student_id
        INNER JOIN opportunity o ON o.opportunity_id = ap.opportunity_id
        INNER JOIN company c ON c.company_id = o.company_id
        LEFT JOIN eligibility_review er ON er.application_id = ap.application_id
        ORDER BY ap.applied_at DESC
        LIMIT 100
        """,
    )
    applications = [
        Record(
            application_id=r["application_id"],
            status=ApplicationStatus(r["status"]),
            applied_at=r["applied_at"],
            student=Record(full_name=r["student_name"], brac_id=r["brac_id"]),
            opportunity=Record(
                title=r["opp_title"],
                company=Record(company_name=r["company_name"]),
            ),
            eligibility_review=Record(probability_score=r["probability_score"])
            if r["probability_score"] is not None
            else None,
        )
        for r in app_rows
    ]

    return render_template(
        request,
        "admin/dashboard.html",
        context={
            "metrics": {
                "total_students": int(counts["total_students"]),
                "verified_companies": int(counts["verified_companies"]),
                "pending_companies": int(counts["pending_companies"]),
                "active_jobs": int(counts["active_jobs"]),
                "placement_rate": placement_rate,
                "accepted_applications": accepted_apps,
                "total_applications": total_apps,
            },
            "companies": companies,
            "users": users,
            "opportunities": opportunities,
            "applications": applications,
            "admin_profile": current_user.admin,
        },
        current_user=current_user,
        db=db,
    )


@router.post("/companies/{company_id}/verify")
@require_role("ADMIN")
async def verify_company(
    company_id: int,
    request: Request,
    csrf_token: str = Form(...),
    action: str = Form("verify"),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = fetch_one(
        db,
        """
        SELECT c.company_id, c.company_name, u.email, u.status AS user_status
        FROM company c
        INNER JOIN `user` u ON u.user_id = c.company_id
        WHERE c.company_id = %s
        LIMIT 1
        """,
        (company_id,),
    )
    if company is None:
        set_flash(request, "Company not found.", "danger")
        return RedirectResponse(url="/admin/dashboard", status_code=303)

    try:
        if action == "revoke":
            execute_sql(
                db,
                "UPDATE company SET is_verified = 0 WHERE company_id = %s",
                (company_id,),
            )
            execute_sql(
                db,
                "UPDATE `user` SET status = %s WHERE user_id = %s",
                (UserStatus.PENDING.value, company_id),
            )
            create_notification(
                db=db,
                user_id=company_id,
                title="Company Verification Updated",
                message="Your company verification status was set back to Pending by an administrator.",
                recipient_email=company["email"],
            )
            set_flash(request, f"Revoked verification for {company['company_name']}.", "warning")
        else:
            execute_sql(
                db,
                "UPDATE company SET is_verified = 1 WHERE company_id = %s",
                (company_id,),
            )
            if company["user_status"] == UserStatus.PENDING.value:
                execute_sql(
                    db,
                    "UPDATE `user` SET status = %s WHERE user_id = %s",
                    (UserStatus.ACTIVE.value, company_id),
                )
            create_notification(
                db=db,
                user_id=company_id,
                title="Company Verified!",
                message=(
                    f"Congratulations! {company['company_name']} has been verified by CareerBridge BRAC Admin. "
                    "You can now publish opportunities to BRAC University students."
                ),
                recipient_email=company["email"],
            )
            set_flash(request, f"Verified company {company['company_name']}.", "success")

        db.commit()
    except Exception:
        db.rollback()
        raise

    return RedirectResponse(url="/admin/dashboard#companies-panel", status_code=303)


@router.post("/users/{user_id}/status")
@require_role("ADMIN")
async def toggle_user_status(
    user_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    if user_id == current_user["user_id"]:
        set_flash(request, "You cannot suspend your own active Admin account.", "warning")
        return RedirectResponse(url="/admin/dashboard#users-panel", status_code=303)

    target_user = fetch_one(
        db,
        "SELECT user_id, email, status FROM `user` WHERE user_id = %s LIMIT 1",
        (user_id,),
    )
    if target_user is None:
        set_flash(request, "User not found.", "danger")
        return RedirectResponse(url="/admin/dashboard#users-panel", status_code=303)

    new_status = (
        UserStatus.ACTIVE.value
        if target_user["status"] == UserStatus.SUSPENDED.value
        else UserStatus.SUSPENDED.value
    )
    try:
        execute_sql(
            db,
            "UPDATE `user` SET status = %s WHERE user_id = %s",
            (new_status, user_id),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    verb = "Activated" if new_status == UserStatus.ACTIVE.value else "Suspended"
    cat = "success" if new_status == UserStatus.ACTIVE.value else "warning"
    set_flash(request, f"{verb} account {target_user['email']}.", cat)
    return RedirectResponse(url="/admin/dashboard#users-panel", status_code=303)


@router.post("/opportunities/{opportunity_id}/status")
@require_role("ADMIN")
async def moderate_opportunity_status(
    opportunity_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    opportunity = fetch_one(
        db,
        "SELECT opportunity_id, title, status FROM opportunity WHERE opportunity_id = %s LIMIT 1",
        (opportunity_id,),
    )
    if opportunity is None:
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)

    new_status = (
        OpportunityStatus.CLOSED.value
        if opportunity["status"] == OpportunityStatus.OPEN.value
        else OpportunityStatus.OPEN.value
    )
    try:
        execute_sql(
            db,
            "UPDATE opportunity SET status = %s WHERE opportunity_id = %s",
            (new_status, opportunity_id),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(request, f"Opportunity '{opportunity['title']}' marked {new_status}.", "info")
    return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)


@router.post("/opportunities/{opportunity_id}/delete")
@require_role("ADMIN")
async def delete_opportunity_admin(
    opportunity_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    opportunity = fetch_one(
        db,
        "SELECT opportunity_id, title FROM opportunity WHERE opportunity_id = %s LIMIT 1",
        (opportunity_id,),
    )
    if opportunity is None:
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)

    try:
        execute_sql(
            db,
            "DELETE FROM opportunity WHERE opportunity_id = %s",
            (opportunity_id,),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(request, f"Removed opportunity '{opportunity['title']}' during moderation.", "info")
    return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)
