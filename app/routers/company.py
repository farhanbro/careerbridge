"""Company / Recruiter routes: opportunity CRUD, applicant review, and interview conflict checks."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import get_current_user, require_role
from app.models import (
    Application,
    ApplicationStatus,
    Company,
    ConfirmationStatus,
    Interview,
    InterviewFormat,
    Opportunity,
    OpportunityStatus,
    OpportunityType,
    User,
)
from app.security import set_flash, verify_csrf_token
from app.services.matching_engine import (
    evaluate_match,
    parse_skills_input,
    upsert_eligibility_review,
)
from app.services.notifier import (
    notify_application_status_change,
    notify_interview_scheduled,
    notify_matching_students_for_opportunity,
)
from app.templating import render_template

router = APIRouter(prefix="/company", tags=["Company"])

TIME_SLOTS = [
    "09:00 AM - 09:30 AM",
    "09:30 AM - 10:00 AM",
    "10:00 AM - 10:30 AM",
    "10:30 AM - 11:00 AM",
    "11:00 AM - 11:30 AM",
    "11:30 AM - 12:00 PM",
    "02:00 PM - 02:30 PM",
    "02:30 PM - 03:00 PM",
    "03:00 PM - 03:30 PM",
    "03:30 PM - 04:00 PM",
    "04:00 PM - 04:30 PM",
]


def _get_company_or_404(db: Session, user: User) -> Company:
    company = db.query(Company).filter(Company.company_id == user.user_id).first()
    if company is None:
        raise HTTPException(status_code=404, detail="Company profile not found.")
    return company


def _is_json_request(request: Request) -> bool:
    return (
        "application/json" in request.headers.get("accept", "")
        or "application/json" in request.headers.get("content-type", "")
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
    )


@router.get("/dashboard")
@require_role("COMPANY")
async def dashboard(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    opportunities = (
        db.query(Opportunity)
        .filter(Opportunity.company_id == company.company_id)
        .order_by(Opportunity.created_at.desc())
        .all()
    )

    applications = (
        db.query(Application)
        .join(Opportunity, Application.opportunity_id == Opportunity.opportunity_id)
        .options(
            joinedload(Application.student),
            joinedload(Application.opportunity),
            joinedload(Application.eligibility_review),
            joinedload(Application.interview),
        )
        .filter(Opportunity.company_id == company.company_id)
        .order_by(Application.applied_at.desc())
        .all()
    )

    open_count = sum(1 for o in opportunities if o.status == OpportunityStatus.OPEN)
    shortlisted_count = sum(
        1
        for a in applications
        if a.status in {ApplicationStatus.SHORTLISTED, ApplicationStatus.INTERVIEW_SCHEDULED}
    )
    interviews_count = sum(1 for a in applications if a.interview is not None)

    ranked_applicants = sorted(
        applications,
        key=lambda a: float(a.eligibility_review.probability_score) if a.eligibility_review else 0.0,
        reverse=True,
    )[:6]

    return render_template(
        request,
        "company/dashboard.html",
        context={
            "company": company,
            "metrics": {
                "total_opportunities": len(opportunities),
                "open_opportunities": open_count,
                "total_applicants": len(applications),
                "shortlisted_count": shortlisted_count,
                "interviews_count": interviews_count,
            },
            "opportunities": opportunities[:5],
            "top_applicants": ranked_applicants,
        },
        current_user=current_user,
        db=db,
    )


@router.get("/opportunities")
@require_role("COMPANY")
async def opportunities_page(
    request: Request,
    q: str = "",
    status_filter: str = "",
    opp_type: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    query = db.query(Opportunity).options(joinedload(Opportunity.applications)).filter(
        Opportunity.company_id == company.company_id
    )
    if status_filter in {s.value for s in OpportunityStatus}:
        query = query.filter(Opportunity.status == OpportunityStatus(status_filter))
    if opp_type in {t.value for t in OpportunityType}:
        query = query.filter(Opportunity.type == OpportunityType(opp_type))

    opps = query.order_by(Opportunity.created_at.desc()).all()
    search_term = q.strip().lower()
    if search_term:
        opps = [
            o
            for o in opps
            if search_term
            in f"{o.title} {o.description} {' '.join(o.required_skills or [])}".lower()
        ]

    return render_template(
        request,
        "company/opportunities.html",
        context={
            "company": company,
            "opportunities": opps,
            "filters": {"q": q, "status_filter": status_filter, "opp_type": opp_type},
            "opportunity_types": [t.value for t in OpportunityType],
            "opportunity_statuses": [s.value for s in OpportunityStatus],
            "today_iso": date.today().isoformat(),
        },
        current_user=current_user,
        db=db,
    )


@router.post("/opportunities")
@require_role("COMPANY")
async def create_opportunity(
    request: Request,
    csrf_token: str = Form(...),
    title: str = Form(...),
    opp_type: str = Form(...),
    description: str = Form(...),
    min_cgpa: str = Form("2.50"),
    required_exp: str = Form("0.0"),
    required_skills: str = Form(""),
    deadline: str = Form(...),
    opp_status: str = Form("OPEN"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = _get_company_or_404(db, current_user)

    if not company.is_verified:
        set_flash(
            request,
            "Your company is pending Admin verification. You can post opportunities once verified.",
            "warning",
        )
        return RedirectResponse(url="/company/opportunities", status_code=303)

    try:
        cgpa_dec = Decimal(min_cgpa.strip())
        exp_dec = Decimal(required_exp.strip())
        deadline_dt = datetime.strptime(deadline.strip(), "%Y-%m-%d").date()
        o_type = OpportunityType(opp_type.strip().upper())
        o_status = OpportunityStatus(opp_status.strip().upper())
    except (InvalidOperation, ValueError):
        set_flash(request, "Please check numeric fields, opportunity type, and deadline format.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    if not (Decimal("0.00") <= cgpa_dec <= Decimal("4.00")):
        set_flash(request, "Minimum CGPA must be between 0.00 and 4.00.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)
    if exp_dec < Decimal("0.0"):
        set_flash(request, "Required experience cannot be negative.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)
    if not title.strip() or not description.strip():
        set_flash(request, "Title and Description are required.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    opportunity = Opportunity(
        company_id=company.company_id,
        title=title.strip(),
        type=o_type,
        description=description.strip(),
        min_cgpa=cgpa_dec,
        required_exp=exp_dec,
        required_skills=parse_skills_input(required_skills),
        deadline=deadline_dt,
        status=o_status,
    )
    db.add(opportunity)
    db.flush()

    notified_count = 0
    if opportunity.status == OpportunityStatus.OPEN:
        opportunity.company = company
        notified_count = notify_matching_students_for_opportunity(db, opportunity)

    db.commit()
    set_flash(
        request,
        f"Opportunity '{opportunity.title}' created! Notified {notified_count} matching student(s).",
        "success",
    )
    return RedirectResponse(url="/company/opportunities", status_code=303)


@router.post("/opportunities/{opportunity_id}/edit")
@require_role("COMPANY")
async def edit_opportunity(
    opportunity_id: int,
    request: Request,
    csrf_token: str = Form(...),
    title: str = Form(...),
    opp_type: str = Form(...),
    description: str = Form(...),
    min_cgpa: str = Form(...),
    required_exp: str = Form(...),
    required_skills: str = Form(""),
    deadline: str = Form(...),
    opp_status: str = Form("OPEN"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = _get_company_or_404(db, current_user)
    opportunity = (
        db.query(Opportunity)
        .options(
            joinedload(Opportunity.applications).joinedload(Application.student),
            joinedload(Opportunity.applications).joinedload(Application.eligibility_review),
        )
        .filter(
            Opportunity.opportunity_id == opportunity_id,
            Opportunity.company_id == company.company_id,
        )
        .first()
    )
    if opportunity is None:
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    try:
        cgpa_dec = Decimal(min_cgpa.strip())
        exp_dec = Decimal(required_exp.strip())
        deadline_dt = datetime.strptime(deadline.strip(), "%Y-%m-%d").date()
        o_type = OpportunityType(opp_type.strip().upper())
        o_status = OpportunityStatus(opp_status.strip().upper())
    except (InvalidOperation, ValueError):
        set_flash(request, "Invalid input values while updating opportunity.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    if not (Decimal("0.00") <= cgpa_dec <= Decimal("4.00")) or exp_dec < Decimal("0.0"):
        set_flash(request, "CGPA must be 0.00-4.00 and experience >= 0.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    opportunity.title = title.strip()
    opportunity.type = o_type
    opportunity.description = description.strip()
    opportunity.min_cgpa = cgpa_dec
    opportunity.required_exp = exp_dec
    opportunity.required_skills = parse_skills_input(required_skills)
    opportunity.deadline = deadline_dt
    opportunity.status = o_status

    for app in opportunity.applications:
        app.opportunity = opportunity
        upsert_eligibility_review(db, app)

    db.commit()
    set_flash(request, f"Updated '{opportunity.title}' and refreshed applicant scores.", "success")
    return RedirectResponse(url="/company/opportunities", status_code=303)


@router.post("/opportunities/{opportunity_id}/toggle-status")
@require_role("COMPANY")
async def toggle_opportunity_status(
    opportunity_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    is_json = _is_json_request(request)
    if is_json:
        csrf_token = request.headers.get("x-csrf-token")
    else:
        form = await request.form()
        csrf_token = request.headers.get("x-csrf-token") or form.get("csrf_token")
    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    opportunity = (
        db.query(Opportunity)
        .filter(
            Opportunity.opportunity_id == opportunity_id,
            Opportunity.company_id == company.company_id,
        )
        .first()
    )
    if opportunity is None:
        if is_json:
            return JSONResponse({"ok": False, "error": "Opportunity not found."}, status_code=404)
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    opportunity.status = (
        OpportunityStatus.CLOSED
        if opportunity.status == OpportunityStatus.OPEN
        else OpportunityStatus.OPEN
    )
    db.commit()
    if is_json:
        return JSONResponse({"ok": True, "status": opportunity.status.value})
    set_flash(request, f"Opportunity status changed to {opportunity.status.value}.", "info")
    return RedirectResponse(url="/company/opportunities", status_code=303)


@router.post("/opportunities/{opportunity_id}/delete")
@require_role("COMPANY")
async def delete_opportunity(
    opportunity_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = _get_company_or_404(db, current_user)
    opportunity = (
        db.query(Opportunity)
        .filter(
            Opportunity.opportunity_id == opportunity_id,
            Opportunity.company_id == company.company_id,
        )
        .first()
    )
    if opportunity is None:
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    title = opportunity.title
    db.delete(opportunity)
    db.commit()
    set_flash(request, f"Deleted opportunity '{title}'.", "info")
    return RedirectResponse(url="/company/opportunities", status_code=303)


@router.get("/applicants")
@require_role("COMPANY")
async def applicants_page(
    request: Request,
    opportunity_id: str = "",
    status_filter: str = "",
    q: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    company_opps = (
        db.query(Opportunity)
        .filter(Opportunity.company_id == company.company_id)
        .order_by(Opportunity.created_at.desc())
        .all()
    )

    query = (
        db.query(Application)
        .join(Opportunity, Application.opportunity_id == Opportunity.opportunity_id)
        .options(
            joinedload(Application.student),
            joinedload(Application.opportunity),
            joinedload(Application.eligibility_review),
            joinedload(Application.interview),
        )
        .filter(Opportunity.company_id == company.company_id)
    )

    if opportunity_id.isdigit():
        query = query.filter(Application.opportunity_id == int(opportunity_id))
    if status_filter in {s.value for s in ApplicationStatus}:
        query = query.filter(Application.status == ApplicationStatus(status_filter))

    applications = query.order_by(Application.applied_at.desc()).all()
    search_term = q.strip().lower()

    rows: list[dict[str, Any]] = []
    for app in applications:
        if search_term:
            haystack = (
                f"{app.student.full_name} {app.student.brac_id} "
                f"{app.student.department} {app.opportunity.title} "
                f"{' '.join(app.student.skills or [])}"
            ).lower()
            if search_term not in haystack:
                continue
        match_eval = evaluate_match(app.student, app.opportunity)
        rows.append({"application": app, "match": match_eval})

    rows.sort(
        key=lambda item: float(item["application"].eligibility_review.probability_score)
        if item["application"].eligibility_review
        else item["match"]["probability_score"],
        reverse=True,
    )

    return render_template(
        request,
        "company/applicants.html",
        context={
            "company": company,
            "company_opps": company_opps,
            "rows": rows,
            "filters": {
                "opportunity_id": opportunity_id,
                "status_filter": status_filter,
                "q": q,
            },
            "application_statuses": [s.value for s in ApplicationStatus],
            "time_slots": TIME_SLOTS,
            "today_iso": date.today().isoformat(),
        },
        current_user=current_user,
        db=db,
    )


@router.post("/applicants/{application_id}/status")
@require_role("COMPANY")
async def update_applicant_status(
    application_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    is_json = _is_json_request(request)

    if "application/json" in request.headers.get("content-type", ""):
        body = await request.json()
        csrf_token = request.headers.get("x-csrf-token") or body.get("csrf_token")
        new_status_raw = str(body.get("status", "")).strip().upper()
    else:
        form = await request.form()
        csrf_token = request.headers.get("x-csrf-token") or form.get("csrf_token")
        new_status_raw = str(form.get("status", "")).strip().upper()

    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    if new_status_raw not in {s.value for s in ApplicationStatus}:
        if is_json:
            return JSONResponse({"ok": False, "error": "Invalid application status."}, status_code=400)
        set_flash(request, "Invalid application status.", "danger")
        return RedirectResponse(url="/company/applicants", status_code=303)

    application = (
        db.query(Application)
        .join(Opportunity, Application.opportunity_id == Opportunity.opportunity_id)
        .options(
            joinedload(Application.student).joinedload(Student.user),
            joinedload(Application.opportunity).joinedload(Opportunity.company),
        )
        .filter(
            Application.application_id == application_id,
            Opportunity.company_id == company.company_id,
        )
        .first()
    )
    if application is None:
        if is_json:
            return JSONResponse({"ok": False, "error": "Application not found."}, status_code=404)
        set_flash(request, "Application not found.", "danger")
        return RedirectResponse(url="/company/applicants", status_code=303)

    old_status = application.status.value
    new_status = ApplicationStatus(new_status_raw)
    if old_status != new_status.value:
        application.status = new_status
        notify_application_status_change(db, application, old_status, new_status.value)
        db.commit()

    if is_json:
        return JSONResponse(
            {
                "ok": True,
                "application_id": application.application_id,
                "status": application.status.value,
                "message": f"Updated status to {application.status.value.replace('_', ' ')}.",
            }
        )
    set_flash(request, f"Application stage updated to {application.status.value}.", "success")
    return RedirectResponse(url="/company/applicants", status_code=303)


@router.get("/interviews")
@router.get("/interviews/schedule")
@require_role("COMPANY")
async def interviews_page(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)

    shortlisted_apps = (
        db.query(Application)
        .join(Opportunity, Application.opportunity_id == Opportunity.opportunity_id)
        .options(
            joinedload(Application.student),
            joinedload(Application.opportunity),
            joinedload(Application.interview),
        )
        .filter(
            Opportunity.company_id == company.company_id,
            Application.status.in_(
                [ApplicationStatus.SHORTLISTED, ApplicationStatus.INTERVIEW_SCHEDULED]
            ),
        )
        .order_by(Application.applied_at.desc())
        .all()
    )

    interviews = (
        db.query(Interview)
        .join(Application, Interview.application_id == Application.application_id)
        .join(Opportunity, Application.opportunity_id == Opportunity.opportunity_id)
        .options(
            joinedload(Interview.application).joinedload(Application.student),
            joinedload(Interview.application).joinedload(Application.opportunity),
        )
        .filter(Opportunity.company_id == company.company_id)
        .order_by(Interview.interview_date.asc(), Interview.time_slot.asc())
        .all()
    )

    return render_template(
        request,
        "company/interviews.html",
        context={
            "company": company,
            "shortlisted_apps": shortlisted_apps,
            "interviews": interviews,
            "time_slots": TIME_SLOTS,
            "formats": [f.value for f in InterviewFormat],
            "today_iso": date.today().isoformat(),
        },
        current_user=current_user,
        db=db,
    )


@router.post("/interviews/schedule")
@require_role("COMPANY")
async def schedule_interview(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    is_json = _is_json_request(request)

    if "application/json" in request.headers.get("content-type", ""):
        body = await request.json()
        csrf_token = request.headers.get("x-csrf-token") or body.get("csrf_token")
        app_id_raw = body.get("application_id")
        date_raw = str(body.get("interview_date", "")).strip()
        time_slot = str(body.get("time_slot", "")).strip()
        format_raw = str(body.get("format", "")).strip().upper()
        location_or_link = str(body.get("location_or_link", "")).strip()
    else:
        form = await request.form()
        csrf_token = request.headers.get("x-csrf-token") or form.get("csrf_token")
        app_id_raw = form.get("application_id")
        date_raw = str(form.get("interview_date", "")).strip()
        time_slot = str(form.get("time_slot", "")).strip()
        format_raw = str(form.get("format", "")).strip().upper()
        location_or_link = str(form.get("location_or_link", "")).strip()

    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    def fail(msg: str, code: int = 400):
        if is_json:
            return JSONResponse({"ok": False, "error": msg}, status_code=code)
        set_flash(request, msg, "danger")
        return RedirectResponse(url="/company/interviews", status_code=303)

    try:
        application_id = int(app_id_raw)
        interview_dt = datetime.strptime(date_raw, "%Y-%m-%d").date()
        iv_format = InterviewFormat(format_raw)
    except (TypeError, ValueError):
        return fail("Please provide a valid application, interview date, and format.")

    if not time_slot or not location_or_link:
        return fail("Time slot and Location / Meeting Link are required.")

    application = (
        db.query(Application)
        .join(Opportunity, Application.opportunity_id == Opportunity.opportunity_id)
        .options(
            joinedload(Application.student).joinedload(Student.user),
            joinedload(Application.opportunity).joinedload(Opportunity.company),
            joinedload(Application.interview),
        )
        .filter(
            Application.application_id == application_id,
            Opportunity.company_id == company.company_id,
        )
        .first()
    )
    if application is None:
        return fail("Application not found for your company.", 404)

    if application.status not in {
        ApplicationStatus.SHORTLISTED,
        ApplicationStatus.INTERVIEW_SCHEDULED,
    }:
        return fail("Only SHORTLISTED or INTERVIEW_SCHEDULED applicants can be scheduled.")

    # Database conflict check: neither recruiter/company nor student can be double-booked
    conflicts = (
        db.query(Interview)
        .join(Application, Interview.application_id == Application.application_id)
        .join(Opportunity, Application.opportunity_id == Opportunity.opportunity_id)
        .options(
            joinedload(Interview.application).joinedload(Application.student),
            joinedload(Interview.application).joinedload(Application.opportunity),
        )
        .filter(
            Interview.interview_date == interview_dt,
            Interview.time_slot == time_slot,
            Interview.application_id != application.application_id,
            Application.status != ApplicationStatus.REJECTED,
            or_(
                Application.student_id == application.student_id,
                Opportunity.company_id == company.company_id,
            ),
        )
        .all()
    )

    if conflicts:
        reasons = []
        for c in conflicts:
            if c.application.student_id == application.student_id:
                reasons.append(
                    f"Student {application.student.full_name} already has an interview at {time_slot} on {interview_dt.isoformat()}"
                )
            if c.application.opportunity.company_id == company.company_id:
                reasons.append(
                    f"Your company already booked {c.application.student.full_name} for '{c.application.opportunity.title}' at {time_slot} on {interview_dt.isoformat()}"
                )
        return fail("Schedule conflict detected: " + "; ".join(dict.fromkeys(reasons)), code=409)

    is_update = application.interview is not None
    if is_update:
        interview = application.interview
        interview.interview_date = interview_dt
        interview.time_slot = time_slot
        interview.format = iv_format
        interview.location_or_link = location_or_link
        interview.confirmation_status = ConfirmationStatus.PENDING
    else:
        interview = Interview(
            application_id=application.application_id,
            interview_date=interview_dt,
            time_slot=time_slot,
            format=iv_format,
            location_or_link=location_or_link,
            confirmation_status=ConfirmationStatus.PENDING,
        )
        db.add(interview)
        db.flush()
        interview.application = application

    old_status = application.status.value
    application.status = ApplicationStatus.INTERVIEW_SCHEDULED
    if old_status != ApplicationStatus.INTERVIEW_SCHEDULED.value:
        notify_application_status_change(
            db, application, old_status, ApplicationStatus.INTERVIEW_SCHEDULED.value
        )
    notify_interview_scheduled(db, interview, is_update=is_update)

    db.commit()

    if is_json:
        return JSONResponse(
            {
                "ok": True,
                "message": "Interview scheduled successfully without conflicts.",
                "interview_id": interview.interview_id,
                "confirmation_status": interview.confirmation_status.value,
            },
            status_code=200 if is_update else 201,
        )

    set_flash(
        request,
        f"Interview {'updated' if is_update else 'scheduled'} for {application.student.full_name} on {interview_dt.isoformat()} ({time_slot}).",
        "success",
    )
    return RedirectResponse(url="/company/interviews", status_code=303)
