"""Admin control panel routes: verification, user moderation, job moderation, and audit."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import get_current_user, require_role
from app.models import (
    Application,
    ApplicationStatus,
    Company,
    Opportunity,
    OpportunityStatus,
    Student,
    User,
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    total_students = db.query(Student).count()
    verified_companies = db.query(Company).filter(Company.is_verified.is_(True)).count()
    pending_companies_count = db.query(Company).filter(Company.is_verified.is_(False)).count()
    active_jobs = (
        db.query(Opportunity)
        .filter(Opportunity.status == OpportunityStatus.OPEN)
        .count()
    )

    total_applications = db.query(Application).count()
    accepted_applications = (
        db.query(Application)
        .filter(Application.status == ApplicationStatus.ACCEPTED)
        .count()
    )
    placement_rate = (
        round((accepted_applications / total_applications) * 100.0, 1)
        if total_applications > 0
        else 0.0
    )

    companies = (
        db.query(Company)
        .options(joinedload(Company.user), joinedload(Company.opportunities))
        .order_by(Company.is_verified.asc(), Company.company_name.asc())
        .all()
    )
    users = (
        db.query(User)
        .options(
            joinedload(User.student),
            joinedload(User.company),
            joinedload(User.admin),
        )
        .order_by(User.created_at.desc())
        .all()
    )
    opportunities = (
        db.query(Opportunity)
        .options(joinedload(Opportunity.company), joinedload(Opportunity.applications))
        .order_by(Opportunity.created_at.desc())
        .all()
    )
    applications = (
        db.query(Application)
        .options(
            joinedload(Application.student),
            joinedload(Application.opportunity).joinedload(Opportunity.company),
            joinedload(Application.eligibility_review),
        )
        .order_by(Application.applied_at.desc())
        .limit(100)
        .all()
    )

    return render_template(
        request,
        "admin/dashboard.html",
        context={
            "metrics": {
                "total_students": total_students,
                "verified_companies": verified_companies,
                "pending_companies": pending_companies_count,
                "active_jobs": active_jobs,
                "placement_rate": placement_rate,
                "accepted_applications": accepted_applications,
                "total_applications": total_applications,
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = (
        db.query(Company)
        .options(joinedload(Company.user))
        .filter(Company.company_id == company_id)
        .first()
    )
    if company is None:
        set_flash(request, "Company not found.", "danger")
        return RedirectResponse(url="/admin/dashboard", status_code=303)

    if action == "revoke":
        company.is_verified = False
        if company.user:
            company.user.status = UserStatus.PENDING
        create_notification(
            db=db,
            user_id=company.company_id,
            title="Company Verification Updated",
            message="Your company verification status was set back to Pending by an administrator.",
            recipient_email=company.user.email if company.user else None,
        )
        set_flash(request, f"Revoked verification for {company.company_name}.", "warning")
    else:
        company.is_verified = True
        if company.user and company.user.status == UserStatus.PENDING:
            company.user.status = UserStatus.ACTIVE
        create_notification(
            db=db,
            user_id=company.company_id,
            title="Company Verified!",
            message=(
                f"Congratulations! {company.company_name} has been verified by CareerBridge BRAC Admin. "
                "You can now publish opportunities to BRAC University students."
            ),
            recipient_email=company.user.email if company.user else None,
        )
        set_flash(request, f"Verified company {company.company_name}.", "success")

    db.commit()
    return RedirectResponse(url="/admin/dashboard#companies-panel", status_code=303)


@router.post("/users/{user_id}/status")
@require_role("ADMIN")
async def toggle_user_status(
    user_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    if user_id == current_user.user_id:
        set_flash(request, "You cannot suspend your own active Admin account.", "warning")
        return RedirectResponse(url="/admin/dashboard#users-panel", status_code=303)

    target_user = db.query(User).filter(User.user_id == user_id).first()
    if target_user is None:
        set_flash(request, "User not found.", "danger")
        return RedirectResponse(url="/admin/dashboard#users-panel", status_code=303)

    if target_user.status == UserStatus.SUSPENDED:
        target_user.status = UserStatus.ACTIVE
        set_flash(request, f"Activated account {target_user.email}.", "success")
    else:
        target_user.status = UserStatus.SUSPENDED
        set_flash(request, f"Suspended account {target_user.email}.", "warning")

    db.commit()
    return RedirectResponse(url="/admin/dashboard#users-panel", status_code=303)


@router.post("/opportunities/{opportunity_id}/status")
@require_role("ADMIN")
async def moderate_opportunity_status(
    opportunity_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    opportunity = db.query(Opportunity).filter(Opportunity.opportunity_id == opportunity_id).first()
    if opportunity is None:
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)

    opportunity.status = (
        OpportunityStatus.CLOSED
        if opportunity.status == OpportunityStatus.OPEN
        else OpportunityStatus.OPEN
    )
    db.commit()
    set_flash(
        request,
        f"Opportunity '{opportunity.title}' marked {opportunity.status.value}.",
        "info",
    )
    return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)


@router.post("/opportunities/{opportunity_id}/delete")
@require_role("ADMIN")
async def delete_opportunity_admin(
    opportunity_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    opportunity = db.query(Opportunity).filter(Opportunity.opportunity_id == opportunity_id).first()
    if opportunity is None:
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)

    title = opportunity.title
    db.delete(opportunity)
    db.commit()
    set_flash(request, f"Removed opportunity '{title}' during moderation.", "info")
    return RedirectResponse(url="/admin/dashboard#opportunities-panel", status_code=303)
