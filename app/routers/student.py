"""Student routes using direct parameterized PyMySQL SQL queries."""

from collections import Counter
from decimal import Decimal, InvalidOperation
import json
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from pymysql.connections import Connection
from pymysql.err import IntegrityError

from app.database import Record, execute_sql, fetch_all, fetch_one, get_db, parse_json_list
from app.dependencies import get_current_user, require_role
from app.enums import (
    ApplicationStatus,
    ConfirmationStatus,
    InterviewFormat,
    OpportunityStatus,
    OpportunityType,
    utc_now,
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


def _get_student_or_404(db: Connection, user: Record) -> Record:
    row = fetch_one(
        db,
        """
        SELECT student_id, brac_id, full_name, department, cgpa,
               experience_years, skills, phone, bio
        FROM student
        WHERE student_id = %s
        LIMIT 1
        """,
        (user["user_id"],),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Student profile not found.")
    row["skills"] = parse_json_list(row["skills"])
    return row


def _is_json_request(request: Request) -> bool:
    return (
        "application/json" in request.headers.get("accept", "")
        or "application/json" in request.headers.get("content-type", "")
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
    )


def _wrap_opportunity_row(r: Record) -> Record:
    return Record(
        opportunity_id=r["opportunity_id"],
        company_id=r["company_id"],
        title=r["title"],
        type=OpportunityType(r["type"]),
        description=r["description"],
        min_cgpa=r["min_cgpa"],
        required_exp=r["required_exp"],
        required_skills=parse_json_list(r["required_skills"]),
        deadline=r["deadline"],
        status=OpportunityStatus(r["status"]),
        created_at=r["created_at"],
        company=Record(
            company_id=r["company_id"],
            company_name=r["company_name"],
            industry=r.get("industry", ""),
        ),
    )


def _fetch_student_applications(db: Connection, student_id: int) -> list[Record]:
    rows = fetch_all(
        db,
        """
        SELECT
            a.application_id, a.student_id, a.opportunity_id, a.status, a.applied_at,
            o.title, o.type, o.description, o.min_cgpa, o.required_exp,
            o.required_skills, o.deadline, o.status AS opp_status, o.company_id,
            c.company_name, c.industry,
            er.review_id, er.cgpa_score, er.skill_match_pct, er.exp_score,
            er.probability_score, er.remarks, er.evaluated_at,
            iv.interview_id, iv.interview_date, iv.time_slot, iv.format AS iv_format,
            iv.location_or_link, iv.confirmation_status
        FROM application a
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN company c ON c.company_id = o.company_id
        LEFT JOIN eligibility_review er ON er.application_id = a.application_id
        LEFT JOIN interview iv ON iv.application_id = a.application_id
        WHERE a.student_id = %s
        ORDER BY a.applied_at DESC
        """,
        (student_id,),
    )
    apps: list[Record] = []
    for r in rows:
        opp = Record(
            opportunity_id=r["opportunity_id"],
            company_id=r["company_id"],
            title=r["title"],
            type=OpportunityType(r["type"]),
            description=r["description"],
            min_cgpa=r["min_cgpa"],
            required_exp=r["required_exp"],
            required_skills=parse_json_list(r["required_skills"]),
            deadline=r["deadline"],
            status=OpportunityStatus(r["opp_status"]),
            company=Record(company_name=r["company_name"], industry=r["industry"]),
        )
        review = (
            Record(
                review_id=r["review_id"],
                cgpa_score=r["cgpa_score"],
                skill_match_pct=r["skill_match_pct"],
                exp_score=r["exp_score"],
                probability_score=r["probability_score"],
                remarks=r["remarks"],
                evaluated_at=r["evaluated_at"],
            )
            if r["review_id"] is not None
            else None
        )
        interview = (
            Record(
                interview_id=r["interview_id"],
                interview_date=r["interview_date"],
                time_slot=r["time_slot"],
                format=InterviewFormat(r["iv_format"]),
                location_or_link=r["location_or_link"],
                confirmation_status=ConfirmationStatus(r["confirmation_status"]),
            )
            if r["interview_id"] is not None
            else None
        )
        apps.append(
            Record(
                application_id=r["application_id"],
                student_id=r["student_id"],
                opportunity_id=r["opportunity_id"],
                status=ApplicationStatus(r["status"]),
                applied_at=r["applied_at"],
                opportunity=opp,
                eligibility_review=review,
                interview=interview,
            )
        )
    return apps


@router.get("/dashboard")
@require_role("STUDENT")
async def dashboard(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)

    open_rows = fetch_all(
        db,
        """
        SELECT
            o.opportunity_id, o.company_id, o.title, o.type, o.description,
            o.min_cgpa, o.required_exp, o.required_skills, o.deadline,
            o.status, o.created_at, c.company_name, c.industry
        FROM opportunity o
        INNER JOIN company c ON c.company_id = o.company_id
        WHERE o.status = %s AND c.is_verified = 1
        ORDER BY o.created_at DESC
        """,
        (OpportunityStatus.OPEN.value,),
    )
    open_opps = [_wrap_opportunity_row(r) for r in open_rows]
    applications = _fetch_student_applications(db, student["student_id"])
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

    probs = [
        float(app.eligibility_review.probability_score)
        for app in applications
        if app.eligibility_review is not None
    ]
    avg_prob = round(sum(probs) / len(probs), 1) if probs else 0.0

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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)

    sql = """
        SELECT
            o.opportunity_id, o.company_id, o.title, o.type, o.description,
            o.min_cgpa, o.required_exp, o.required_skills, o.deadline,
            o.status, o.created_at, c.company_name, c.industry
        FROM opportunity o
        INNER JOIN company c ON c.company_id = o.company_id
        WHERE o.status = %s AND c.is_verified = 1
    """
    params: list[Any] = [OpportunityStatus.OPEN.value]
    if opp_type in {t.value for t in OpportunityType}:
        sql += " AND o.type = %s"
        params.append(opp_type)
    sql += " ORDER BY o.created_at DESC"

    opps = [_wrap_opportunity_row(r) for r in fetch_all(db, sql, params)]

    applied_rows = fetch_all(
        db,
        "SELECT opportunity_id, status FROM application WHERE student_id = %s",
        (student["student_id"],),
    )
    applied_map = {r["opportunity_id"]: r["status"] for r in applied_rows}

    search_term = q.strip().lower()
    cards: list[dict[str, Any]] = []
    for opp in opps:
        if search_term:
            haystack = " ".join(
                [
                    opp.title,
                    opp.description,
                    opp.company.company_name,
                    " ".join(opp.required_skills),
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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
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

    opportunity = fetch_one(
        db,
        """
        SELECT
            o.opportunity_id, o.company_id, o.title, o.type, o.description,
            o.min_cgpa, o.required_exp, o.required_skills, o.deadline, o.status,
            c.company_name
        FROM opportunity o
        INNER JOIN company c ON c.company_id = o.company_id
        WHERE o.opportunity_id = %s AND o.status = %s AND c.is_verified = 1
        LIMIT 1
        """,
        (opportunity_id, OpportunityStatus.OPEN.value),
    )
    if opportunity is None:
        if is_json:
            return JSONResponse(
                {"ok": False, "error": "Opportunity not found or is no longer open."},
                status_code=404,
            )
        set_flash(request, "Opportunity not found or closed.", "danger")
        return RedirectResponse(url="/student/opportunities", status_code=303)

    opportunity["required_skills"] = parse_json_list(opportunity["required_skills"])

    existing = fetch_one(
        db,
        """
        SELECT application_id FROM application
        WHERE student_id = %s AND opportunity_id = %s
        LIMIT 1
        """,
        (student["student_id"], opportunity_id),
    )
    if existing is not None:
        if is_json:
            return JSONResponse(
                {"ok": False, "error": "You have already applied to this opportunity."},
                status_code=409,
            )
        set_flash(request, "You have already applied to this opportunity.", "warning")
        return RedirectResponse(url="/student/opportunities", status_code=303)

    try:
        application_id = execute_sql(
            db,
            """
            INSERT INTO application (student_id, opportunity_id, status, applied_at)
            VALUES (%s, %s, %s, %s)
            """,
            (student["student_id"], opportunity_id, ApplicationStatus.PENDING.value, utc_now()),
        )
        review = upsert_eligibility_review(db, application_id, student, opportunity)
        db.commit()
    except IntegrityError:
        db.rollback()
        if is_json:
            return JSONResponse(
                {"ok": False, "error": "Duplicate application blocked."},
                status_code=409,
            )
        set_flash(request, "Duplicate application blocked.", "warning")
        return RedirectResponse(url="/student/opportunities", status_code=303)
    except Exception:
        db.rollback()
        raise

    if is_json:
        return JSONResponse(
            {
                "ok": True,
                "message": f"Applied to {opportunity['title']}!",
                "application_id": application_id,
                "status": ApplicationStatus.PENDING.value,
                "probability_score": float(review["probability_score"]),
            },
            status_code=status.HTTP_201_CREATED,
        )

    set_flash(
        request,
        f"Applied to {opportunity['title']}! Match probability: {float(review['probability_score']):.1f}%.",
        "success",
    )
    return RedirectResponse(url="/student/applications", status_code=303)


@router.get("/applications")
@require_role("STUDENT")
async def applications_list(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    applications = _fetch_student_applications(db, student["student_id"])

    items = [
        {"application": app, "match": evaluate_match(student, app.opportunity)}
        for app in applications
    ]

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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    rows = fetch_all(
        db,
        """
        SELECT
            iv.interview_id, iv.application_id, iv.interview_date, iv.time_slot,
            iv.format, iv.location_or_link, iv.confirmation_status,
            o.title AS opp_title, c.company_name
        FROM interview iv
        INNER JOIN application a ON a.application_id = iv.application_id
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN company c ON c.company_id = o.company_id
        WHERE a.student_id = %s
        ORDER BY iv.interview_date ASC, iv.time_slot ASC
        """,
        (student["student_id"],),
    )
    interviews = [
        Record(
            interview_id=r["interview_id"],
            application_id=r["application_id"],
            interview_date=r["interview_date"],
            time_slot=r["time_slot"],
            format=InterviewFormat(r["format"]),
            location_or_link=r["location_or_link"],
            confirmation_status=ConfirmationStatus(r["confirmation_status"]),
            application=Record(
                opportunity=Record(
                    title=r["opp_title"],
                    company=Record(company_name=r["company_name"]),
                )
            ),
        )
        for r in rows
    ]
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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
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

    interview = fetch_one(
        db,
        """
        SELECT
            iv.interview_id, iv.interview_date, iv.time_slot,
            o.title AS opp_title, o.company_id,
            u.email AS company_email
        FROM interview iv
        INNER JOIN application a ON a.application_id = iv.application_id
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN company c ON c.company_id = o.company_id
        INNER JOIN `user` u ON u.user_id = c.company_id
        WHERE iv.interview_id = %s AND a.student_id = %s
        LIMIT 1
        """,
        (interview_id, student["student_id"]),
    )
    if interview is None:
        if is_json:
            return JSONResponse({"ok": False, "error": "Interview not found."}, status_code=404)
        set_flash(request, "Interview not found.", "danger")
        return RedirectResponse(url="/student/interviews", status_code=303)

    try:
        execute_sql(
            db,
            "UPDATE interview SET confirmation_status = %s WHERE interview_id = %s",
            (decision, interview_id),
        )
        notify_interview_confirmation(
            db=db,
            company_id=interview["company_id"],
            company_email=interview["company_email"],
            student_name=student["full_name"],
            brac_id=student["brac_id"],
            opportunity_title=interview["opp_title"],
            interview_date=interview["interview_date"].isoformat(),
            time_slot=interview["time_slot"],
            confirmation_status=decision,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    if is_json:
        return JSONResponse({"ok": True, "confirmation_status": decision})
    set_flash(
        request,
        f"Interview status updated to {decision.replace('_', ' ').title()}.",
        "success",
    )
    return RedirectResponse(url="/student/interviews", status_code=303)


@router.get("/resume")
@require_role("STUDENT")
async def resume_builder(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    student = _get_student_or_404(db, current_user)
    open_rows = fetch_all(
        db,
        """
        SELECT
            o.opportunity_id, o.company_id, o.title, o.type, o.description,
            o.min_cgpa, o.required_exp, o.required_skills, o.deadline,
            o.status, o.created_at, c.company_name, c.industry
        FROM opportunity o
        INNER JOIN company c ON c.company_id = o.company_id
        WHERE o.status = %s AND c.is_verified = 1
        ORDER BY o.created_at DESC
        """,
        (OpportunityStatus.OPEN.value,),
    )
    open_opps = [_wrap_opportunity_row(r) for r in open_rows]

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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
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

    cleaned_skills = parse_skills_input(skills)
    student["full_name"] = full_name.strip()
    student["department"] = department.strip()
    student["cgpa"] = cgpa_dec
    student["experience_years"] = exp_dec
    student["skills"] = cleaned_skills
    student["phone"] = phone.strip() or None
    student["bio"] = bio.strip() or None

    try:
        execute_sql(
            db,
            """
            UPDATE student
            SET full_name = %s,
                department = %s,
                cgpa = %s,
                experience_years = %s,
                skills = %s,
                phone = %s,
                bio = %s
            WHERE student_id = %s
            """,
            (
                student["full_name"],
                student["department"],
                student["cgpa"],
                student["experience_years"],
                json.dumps(cleaned_skills),
                student["phone"],
                student["bio"],
                student["student_id"],
            ),
        )
        recalculated = recalculate_student_reviews(db, student)
        db.commit()
    except Exception:
        db.rollback()
        raise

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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    row = fetch_one(
        db,
        """
        SELECT
            s.student_id, s.brac_id, s.full_name, s.department,
            s.cgpa, s.experience_years, s.skills, s.phone, s.bio,
            u.email
        FROM student s
        INNER JOIN `user` u ON u.user_id = s.student_id
        WHERE s.student_id = %s
        LIMIT 1
        """,
        (current_user["user_id"],),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Student profile not found.")

    row["skills"] = parse_json_list(row["skills"])
    row["user"] = Record(email=row["email"])

    pdf_bytes = generate_student_resume_pdf(row)
    safe_id = "".join(ch for ch in row["brac_id"] if ch.isalnum() or ch in ("-", "_")) or "student"
    filename = f"BRAC_CV_{safe_id}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
