"""Student routes: dashboard, opportunity matching, one-click apply, interviews, resume & skill gaps."""

from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import get_current_user, require_role
from app.models import (
    Application,
    ApplicationStatus,
    Company,
    ConfirmationStatus,
    Interview,
    Opportunity,
    OpportunityStatus,
    OpportunityType,
    Student,
    User,
)
from app.security import set_flash, verify_csrf_token
from app.services.matching_engine import (
    evaluate_match,
    parse_skills_input,
    recalculate_student_reviews,
    upsert_eligibility_review,
)
from app.services.notifier import notify_interview_confirmation
from app.services.pdf_resume import generate_student_resume_pdf
from app.templating import render_template

router = APIRouter(prefix="/student", tags=["Student"])


def _get_student_or_404(db: Session, user: User) -> Student:
    student = db.query(Student).filter(Student.student_id == user.user_id).first()
    if student is None:
        raise HTTPException(status_code=404, detail="Student profile not found.")
    return student


def _is_json_request(request: Request) -> bool:
    return (
        "application/json" in request.headers.get("accept", "")
        or "application/json" in request.headers.get("content-type", "")
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
    )


@router.get("/dashboard")
@require_role("STUDENT")
async def dashboard(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)

    open_opps = (
        db.query(Opportunity)
        .join(Company, Opportunity.company_id == Company.company_id)
        .options(joinedload(Opportunity.company))
        .filter(
            Opportunity.status == OpportunityStatus.OPEN,
            Company.is_verified.is_(True),
        )
        .order_by(Opportunity.created_at.desc())
        .all()
    )

    applications = (
        db.query(Application)
        .options(
            joinedload(Application.opportunity).joinedload(Opportunity.company),
            joinedload(Application.eligibility_review),
            joinedload(Application.interview),
        )
        .filter(Application.student_id == student.student_id)
        .order_by(Application.applied_at.desc())
        .all()
    )

    applied_opp_ids = {app.opportunity_id for app in applications}

    evaluated_opps: list[dict[str, Any]] = []
    eligible_count = 0
    for opp in open_opps:
        ev = evaluate_match(student, opp)
        if ev["is_eligible"]:
            eligible_count += 1
        evaluated_opps.append(
            {
                "opportunity": opp,
                "match": ev,
                "already_applied": opp.opportunity_id in applied_opp_ids,
            }
        )

    evaluated_opps.sort(key=lambda item: item["match"]["probability_score"], reverse=True)

    avg_prob = 0.0
    probs = [
        float(app.eligibility_review.probability_score)
        for app in applications
        if app.eligibility_review is not None
    ]
    if probs:
        avg_prob = round(sum(probs) / len(probs), 1)

    active_interviews = sum(
        1
        for app in applications
        if app.interview is not None and app.status != ApplicationStatus.REJECTED
    )
    shortlisted_count = sum(
        1
        for app in applications
        if app.status
        in {
            ApplicationStatus.SHORTLISTED,
            ApplicationStatus.INTERVIEW_SCHEDULED,
            ApplicationStatus.ACCEPTED,
        }
    )

    return render_template(
        request,
        "student/dashboard.html",
        context={
            "student": student,
            "metrics": {
                "eligible_roles": eligible_count,
                "open_roles": len(open_opps),
                "applications_count": len(applications),
                "shortlisted_count": shortlisted_count,
                "active_interviews": active_interviews,
                "avg_probability": avg_prob,
            },
            "top_matches": evaluated_opps[:4],
            "recent_applications": applications[:5],
        },
        current_user=current_user,
        db=db,
    )


@router.get("/opportunities")
@require_role("STUDENT")
async def opportunities_list(
    request: Request,
    q: str = "",
    opp_type: str = "",
    eligible_only: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    query = (
        db.query(Opportunity)
        .join(Company, Opportunity.company_id == Company.company_id)
        .options(joinedload(Opportunity.company))
        .filter(
            Opportunity.status == OpportunityStatus.OPEN,
            Company.is_verified.is_(True),
        )
    )
    if opp_type in {t.value for t in OpportunityType}:
        query = query.filter(Opportunity.type == OpportunityType(opp_type))

    opps = query.order_by(Opportunity.created_at.desc()).all()
    applied_map = {
        app.opportunity_id: app.status.value
        for app in db.query(Application)
        .filter(Application.student_id == student.student_id)
        .all()
    }

    search_term = q.strip().lower()
    cards: list[dict[str, Any]] = []
    for opp in opps:
        if search_term:
            haystack = " ".join(
                [
                    opp.title,
                    opp.description,
                    opp.company.company_name if opp.company else "",
                    " ".join(opp.required_skills or []),
                ]
            ).lower()
            if search_term not in haystack:
                continue
        ev = evaluate_match(student, opp)
        if eligible_only == "1" and not ev["is_eligible"]:
            continue
        cards.append(
            {
                "opportunity": opp,
                "match": ev,
                "applied_status": applied_map.get(opp.opportunity_id),
            }
        )

    cards.sort(key=lambda item: item["match"]["probability_score"], reverse=True)

    return render_template(
        request,
        "student/opportunities.html",
        context={
            "student": student,
            "cards": cards,
            "filters": {
                "q": q,
                "opp_type": opp_type,
                "eligible_only": eligible_only,
            },
            "opportunity_types": [t.value for t in OpportunityType],
        },
        current_user=current_user,
        db=db,
    )


@router.post("/apply")
@require_role("STUDENT")
async def apply_opportunity(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    is_json = _is_json_request(request)

    if "application/json" in request.headers.get("content-type", ""):
        body = await request.json()
        csrf_token = request.headers.get("x-csrf-token") or body.get("csrf_token")
        opp_id_raw = body.get("opportunity_id")
    else:
        form = await request.form()
        csrf_token = request.headers.get("x-csrf-token") or form.get("csrf_token")
        opp_id_raw = form.get("opportunity_id")

    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    try:
        opportunity_id = int(opp_id_raw)
    except (TypeError, ValueError):
        if is_json:
            return JSONResponse({"ok": False, "error": "Invalid opportunity ID."}, status_code=400)
        set_flash(request, "Invalid opportunity ID.", "danger")
        return RedirectResponse(url="/student/opportunities", status_code=303)

    opportunity = (
        db.query(Opportunity)
        .join(Company, Opportunity.company_id == Company.company_id)
        .options(joinedload(Opportunity.company))
        .filter(
            Opportunity.opportunity_id == opportunity_id,
            Opportunity.status == OpportunityStatus.OPEN,
            Company.is_verified.is_(True),
        )
        .first()
    )
    if opportunity is None:
        if is_json:
            return JSONResponse(
                {"ok": False, "error": "Opportunity not found or is no longer open."},
                status_code=404,
            )
        set_flash(request, "Opportunity not found or closed.", "danger")
        return RedirectResponse(url="/student/opportunities", status_code=303)

    existing = (
        db.query(Application)
        .filter(
            Application.student_id == student.student_id,
            Application.opportunity_id == opportunity_id,
        )
        .first()
    )
    if existing is not None:
        if is_json:
            return JSONResponse(
                {"ok": False, "error": "You have already applied to this opportunity."},
                status_code=409,
            )
        set_flash(request, "You have already applied to this opportunity.", "warning")
        return RedirectResponse(url="/student/opportunities", status_code=303)

    application = Application(
        student_id=student.student_id,
        opportunity_id=opportunity_id,
        status=ApplicationStatus.PENDING,
    )
    db.add(application)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if is_json:
            return JSONResponse(
                {"ok": False, "error": "Duplicate application blocked."},
                status_code=409,
            )
        set_flash(request, "Duplicate application blocked.", "warning")
        return RedirectResponse(url="/student/opportunities", status_code=303)

    application.student = student
    application.opportunity = opportunity
    review = upsert_eligibility_review(db, application)
    db.commit()

    if is_json:
        return JSONResponse(
            {
                "ok": True,
                "message": f"Applied to {opportunity.title}!",
                "application_id": application.application_id,
                "status": application.status.value,
                "probability_score": float(review.probability_score),
            },
            status_code=status.HTTP_201_CREATED,
        )

    set_flash(
        request,
        f"Applied to {opportunity.title}! Match probability: {float(review.probability_score):.1f}%.",
        "success",
    )
    return RedirectResponse(url="/student/applications", status_code=303)


@router.get("/applications")
@require_role("STUDENT")
async def applications_list(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    applications = (
        db.query(Application)
        .options(
            joinedload(Application.opportunity).joinedload(Opportunity.company),
            joinedload(Application.eligibility_review),
            joinedload(Application.interview),
        )
        .filter(Application.student_id == student.student_id)
        .order_by(Application.applied_at.desc())
        .all()
    )

    items = []
    for app in applications:
        match_data = evaluate_match(student, app.opportunity)
        items.append({"application": app, "match": match_data})

    return render_template(
        request,
        "student/applications.html",
        context={"student": student, "items": items},
        current_user=current_user,
        db=db,
    )


@router.get("/interviews")
@require_role("STUDENT")
async def interviews_list(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    interviews = (
        db.query(Interview)
        .join(Application, Interview.application_id == Application.application_id)
        .options(
            joinedload(Interview.application)
            .joinedload(Application.opportunity)
            .joinedload(Opportunity.company)
        )
        .filter(Application.student_id == student.student_id)
        .order_by(Interview.interview_date.asc(), Interview.time_slot.asc())
        .all()
    )
    return render_template(
        request,
        "student/interviews.html",
        context={"student": student, "interviews": interviews},
        current_user=current_user,
        db=db,
    )


@router.post("/interviews/{interview_id}/respond")
@require_role("STUDENT")
async def respond_interview(
    interview_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    is_json = _is_json_request(request)

    if "application/json" in request.headers.get("content-type", ""):
        body = await request.json()
        csrf_token = request.headers.get("x-csrf-token") or body.get("csrf_token")
        decision = str(body.get("confirmation_status", "")).strip().upper()
    else:
        form = await request.form()
        csrf_token = request.headers.get("x-csrf-token") or form.get("csrf_token")
        decision = str(form.get("confirmation_status", "")).strip().upper()

    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    if decision not in {
        ConfirmationStatus.CONFIRMED.value,
        ConfirmationStatus.RESCHEDULE_REQUESTED.value,
    }:
        if is_json:
            return JSONResponse({"ok": False, "error": "Invalid confirmation status."}, status_code=400)
        set_flash(request, "Invalid confirmation choice.", "danger")
        return RedirectResponse(url="/student/interviews", status_code=303)

    interview = (
        db.query(Interview)
        .join(Application, Interview.application_id == Application.application_id)
        .options(
            joinedload(Interview.application)
            .joinedload(Application.opportunity)
            .joinedload(Opportunity.company)
            .joinedload(Company.user),
            joinedload(Interview.application).joinedload(Application.student),
        )
        .filter(
            Interview.interview_id == interview_id,
            Application.student_id == student.student_id,
        )
        .first()
    )
    if interview is None:
        if is_json:
            return JSONResponse({"ok": False, "error": "Interview not found."}, status_code=404)
        set_flash(request, "Interview not found.", "danger")
        return RedirectResponse(url="/student/interviews", status_code=303)

    interview.confirmation_status = ConfirmationStatus(decision)
    notify_interview_confirmation(db, interview)
    db.commit()

    if is_json:
        return JSONResponse(
            {"ok": True, "confirmation_status": interview.confirmation_status.value}
        )
    set_flash(
        request,
        f"Interview status updated to {interview.confirmation_status.value.replace('_', ' ').title()}.",
        "success",
    )
    return RedirectResponse(url="/student/interviews", status_code=303)


@router.get("/resume")
@require_role("STUDENT")
async def resume_builder(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    open_opps = (
        db.query(Opportunity)
        .join(Company, Opportunity.company_id == Company.company_id)
        .options(joinedload(Opportunity.company))
        .filter(
            Opportunity.status == OpportunityStatus.OPEN,
            Company.is_verified.is_(True),
        )
        .order_by(Opportunity.created_at.desc())
        .all()
    )

    skill_gap_counter: Counter[str] = Counter()
    opp_gaps = []
    for opp in open_opps:
        ev = evaluate_match(student, opp)
        for missing in ev["missing_skills"]:
            skill_gap_counter[missing] += 1
        opp_gaps.append({"opportunity": opp, "match": ev})

    opp_gaps.sort(key=lambda item: item["match"]["probability_score"], reverse=True)
    top_missing_skills = skill_gap_counter.most_common(8)

    return render_template(
        request,
        "student/resume.html",
        context={
            "student": student,
            "opp_gaps": opp_gaps,
            "top_missing_skills": top_missing_skills,
        },
        current_user=current_user,
        db=db,
    )


@router.post("/resume")
@require_role("STUDENT")
async def update_resume_profile(
    request: Request,
    csrf_token: str = Form(...),
    full_name: str = Form(...),
    department: str = Form(...),
    cgpa: str = Form(...),
    experience_years: str = Form(...),
    skills: str = Form(""),
    phone: str = Form(""),
    bio: str = Form(""),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    student = _get_student_or_404(db, current_user)

    try:
        cgpa_dec = Decimal(cgpa.strip())
        exp_dec = Decimal(experience_years.strip())
    except InvalidOperation:
        set_flash(request, "CGPA and Experience Years must be valid numbers.", "danger")
        return RedirectResponse(url="/student/resume", status_code=303)

    if not (Decimal("0.00") <= cgpa_dec <= Decimal("4.00")):
        set_flash(request, "CGPA must be between 0.00 and 4.00.", "danger")
        return RedirectResponse(url="/student/resume", status_code=303)
    if not (Decimal("0.0") <= exp_dec <= Decimal("50.0")):
        set_flash(request, "Experience Years must be between 0.0 and 50.0.", "danger")
        return RedirectResponse(url="/student/resume", status_code=303)
    if not full_name.strip() or not department.strip():
        set_flash(request, "Full Name and Department cannot be empty.", "danger")
        return RedirectResponse(url="/student/resume", status_code=303)

    student.full_name = full_name.strip()
    student.department = department.strip()
    student.cgpa = cgpa_dec
    student.experience_years = exp_dec
    student.skills = parse_skills_input(skills)
    student.phone = phone.strip() or None
    student.bio = bio.strip() or None

    recalculated = recalculate_student_reviews(db, student)
    db.commit()

    set_flash(
        request,
        f"Profile updated! Recalculated eligibility & probability scores for {recalculated} application(s).",
        "success",
    )
    return RedirectResponse(url="/student/resume", status_code=303)


@router.get("/resume/pdf")
@require_role("STUDENT")
async def download_resume_pdf(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = (
        db.query(Student)
        .options(joinedload(Student.user))
        .filter(Student.student_id == current_user.user_id)
        .first()
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    pdf_bytes = generate_student_resume_pdf(student)
    safe_id = "".join(ch for ch in student.brac_id if ch.isalnum() or ch in ("-", "_")) or "student"
    filename = f"BRAC_CV_{safe_id}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
