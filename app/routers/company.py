"""Company / Recruiter routes using direct parameterized PyMySQL SQL queries."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pymysql.connections import Connection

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


def _get_company_or_404(db: Connection, user: Record) -> Record:
    row = fetch_one(
        db,
        """
        SELECT company_id, company_name, industry, website, description, is_verified
        FROM company
        WHERE company_id = %s
        LIMIT 1
        """,
        (user["user_id"],),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Company profile not found.")
    row["is_verified"] = bool(row["is_verified"])
    return row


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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)

    opp_rows = fetch_all(
        db,
        """
        SELECT opportunity_id, title, type, min_cgpa, required_exp, deadline, status, created_at
        FROM opportunity
        WHERE company_id = %s
        ORDER BY created_at DESC
        """,
        (company["company_id"],),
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
        )
        for r in opp_rows
    ]

    app_rows = fetch_all(
        db,
        """
        SELECT
            a.application_id, a.status, a.applied_at,
            s.full_name AS student_name, s.department, s.cgpa,
            o.title AS opp_title,
            er.probability_score,
            iv.interview_id
        FROM application a
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN student s ON s.student_id = a.student_id
        LEFT JOIN eligibility_review er ON er.application_id = a.application_id
        LEFT JOIN interview iv ON iv.application_id = a.application_id
        WHERE o.company_id = %s
        ORDER BY a.applied_at DESC
        """,
        (company["company_id"],),
    )
    applications = [
        Record(
            application_id=r["application_id"],
            status=ApplicationStatus(r["status"]),
            applied_at=r["applied_at"],
            student=Record(
                full_name=r["student_name"],
                department=r["department"],
                cgpa=r["cgpa"],
            ),
            opportunity=Record(title=r["opp_title"]),
            eligibility_review=Record(probability_score=r["probability_score"])
            if r["probability_score"] is not None
            else None,
            interview=Record(interview_id=r["interview_id"])
            if r["interview_id"] is not None
            else None,
        )
        for r in app_rows
    ]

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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)

    sql = """
        SELECT
            o.opportunity_id, o.title, o.type, o.description, o.min_cgpa,
            o.required_exp, o.required_skills, o.deadline, o.status, o.created_at,
            COUNT(a.application_id) AS app_count
        FROM opportunity o
        LEFT JOIN application a ON a.opportunity_id = o.opportunity_id
        WHERE o.company_id = %s
    """
    params: list[Any] = [company["company_id"]]
    if status_filter in {s.value for s in OpportunityStatus}:
        sql += " AND o.status = %s"
        params.append(status_filter)
    if opp_type in {t.value for t in OpportunityType}:
        sql += " AND o.type = %s"
        params.append(opp_type)
    sql += """
        GROUP BY o.opportunity_id, o.title, o.type, o.description, o.min_cgpa,
                 o.required_exp, o.required_skills, o.deadline, o.status, o.created_at
        ORDER BY o.created_at DESC
    """

    rows = fetch_all(db, sql, params)
    opps = [
        Record(
            opportunity_id=r["opportunity_id"],
            title=r["title"],
            type=OpportunityType(r["type"]),
            description=r["description"],
            min_cgpa=r["min_cgpa"],
            required_exp=r["required_exp"],
            required_skills=parse_json_list(r["required_skills"]),
            deadline=r["deadline"],
            status=OpportunityStatus(r["status"]),
            applications=[None] * int(r["app_count"]),
        )
        for r in rows
    ]

    search_term = q.strip().lower()
    if search_term:
        opps = [
            o
            for o in opps
            if search_term
            in f"{o.title} {o.description} {' '.join(o.required_skills)}".lower()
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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = _get_company_or_404(db, current_user)

    if not company["is_verified"]:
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

    skills_list = parse_skills_input(required_skills)
    clean_title = title.strip()

    try:
        opp_id = execute_sql(
            db,
            """
            INSERT INTO opportunity
                (company_id, title, type, description, min_cgpa, required_exp,
                 required_skills, deadline, status, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                company["company_id"],
                clean_title,
                o_type.value,
                description.strip(),
                cgpa_dec,
                exp_dec,
                json.dumps(skills_list),
                deadline_dt,
                o_status.value,
                utc_now(),
            ),
        )

        notified_count = 0
        if o_status == OpportunityStatus.OPEN:
            opp_rec = Record(
                opportunity_id=opp_id,
                title=clean_title,
                type=o_type,
                min_cgpa=cgpa_dec,
                required_exp=exp_dec,
                required_skills=skills_list,
            )
            notified_count = notify_matching_students_for_opportunity(
                db, opp_rec, company["company_name"]
            )

        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(
        request,
        f"Opportunity '{clean_title}' created! Notified {notified_count} matching student(s).",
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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = _get_company_or_404(db, current_user)

    opportunity = fetch_one(
        db,
        """
        SELECT opportunity_id FROM opportunity
        WHERE opportunity_id = %s AND company_id = %s
        LIMIT 1
        """,
        (opportunity_id, company["company_id"]),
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

    skills_list = parse_skills_input(required_skills)
    clean_title = title.strip()

    try:
        execute_sql(
            db,
            """
            UPDATE opportunity
            SET title = %s,
                type = %s,
                description = %s,
                min_cgpa = %s,
                required_exp = %s,
                required_skills = %s,
                deadline = %s,
                status = %s
            WHERE opportunity_id = %s AND company_id = %s
            """,
            (
                clean_title,
                o_type.value,
                description.strip(),
                cgpa_dec,
                exp_dec,
                json.dumps(skills_list),
                deadline_dt,
                o_status.value,
                opportunity_id,
                company["company_id"],
            ),
        )

        updated_opp = Record(
            opportunity_id=opportunity_id,
            title=clean_title,
            min_cgpa=cgpa_dec,
            required_exp=exp_dec,
            required_skills=skills_list,
        )
        applicant_rows = fetch_all(
            db,
            """
            SELECT
                a.application_id,
                s.student_id, s.brac_id, s.full_name, s.department,
                s.cgpa, s.experience_years, s.skills
            FROM application a
            INNER JOIN student s ON s.student_id = a.student_id
            WHERE a.opportunity_id = %s
            """,
            (opportunity_id,),
        )
        for st in applicant_rows:
            st["skills"] = parse_json_list(st["skills"])
            upsert_eligibility_review(db, st["application_id"], st, updated_opp)

        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(request, f"Updated '{clean_title}' and refreshed applicant scores.", "success")
    return RedirectResponse(url="/company/opportunities", status_code=303)


@router.post("/opportunities/{opportunity_id}/toggle-status")
@require_role("COMPANY")
async def toggle_opportunity_status(
    opportunity_id: int,
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    is_json = _is_json_request(request)
    if is_json:
        csrf_token = request.headers.get("x-csrf-token")
    else:
        form = await request.form()
        csrf_token = request.headers.get("x-csrf-token") or form.get("csrf_token")
    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    opportunity = fetch_one(
        db,
        """
        SELECT opportunity_id, status FROM opportunity
        WHERE opportunity_id = %s AND company_id = %s
        LIMIT 1
        """,
        (opportunity_id, company["company_id"]),
    )
    if opportunity is None:
        if is_json:
            return JSONResponse({"ok": False, "error": "Opportunity not found."}, status_code=404)
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    new_status = (
        OpportunityStatus.CLOSED.value
        if opportunity["status"] == OpportunityStatus.OPEN.value
        else OpportunityStatus.OPEN.value
    )
    try:
        execute_sql(
            db,
            "UPDATE opportunity SET status = %s WHERE opportunity_id = %s AND company_id = %s",
            (new_status, opportunity_id, company["company_id"]),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    if is_json:
        return JSONResponse({"ok": True, "status": new_status})
    set_flash(request, f"Opportunity status changed to {new_status}.", "info")
    return RedirectResponse(url="/company/opportunities", status_code=303)


@router.post("/opportunities/{opportunity_id}/delete")
@require_role("COMPANY")
async def delete_opportunity(
    opportunity_id: int,
    request: Request,
    csrf_token: str = Form(...),
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    company = _get_company_or_404(db, current_user)
    opportunity = fetch_one(
        db,
        """
        SELECT opportunity_id, title FROM opportunity
        WHERE opportunity_id = %s AND company_id = %s
        LIMIT 1
        """,
        (opportunity_id, company["company_id"]),
    )
    if opportunity is None:
        set_flash(request, "Opportunity not found.", "danger")
        return RedirectResponse(url="/company/opportunities", status_code=303)

    try:
        execute_sql(
            db,
            "DELETE FROM opportunity WHERE opportunity_id = %s AND company_id = %s",
            (opportunity_id, company["company_id"]),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    set_flash(request, f"Deleted opportunity '{opportunity['title']}'.", "info")
    return RedirectResponse(url="/company/opportunities", status_code=303)


@router.get("/applicants")
@require_role("COMPANY")
async def applicants_page(
    request: Request,
    opportunity_id: str = "",
    status_filter: str = "",
    q: str = "",
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)
    company_opps = fetch_all(
        db,
        """
        SELECT opportunity_id, title
        FROM opportunity
        WHERE company_id = %s
        ORDER BY created_at DESC
        """,
        (company["company_id"],),
    )

    sql = """
        SELECT
            a.application_id, a.status, a.applied_at,
            s.student_id, s.brac_id, s.full_name, s.department,
            s.cgpa, s.experience_years, s.skills,
            o.opportunity_id, o.title, o.min_cgpa, o.required_exp, o.required_skills,
            er.review_id, er.probability_score, er.remarks,
            iv.interview_id, iv.interview_date, iv.time_slot, iv.format AS iv_format,
            iv.location_or_link, iv.confirmation_status
        FROM application a
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN student s ON s.student_id = a.student_id
        LEFT JOIN eligibility_review er ON er.application_id = a.application_id
        LEFT JOIN interview iv ON iv.application_id = a.application_id
        WHERE o.company_id = %s
    """
    params: list[Any] = [company["company_id"]]
    if opportunity_id.isdigit():
        sql += " AND a.opportunity_id = %s"
        params.append(int(opportunity_id))
    if status_filter in {s.value for s in ApplicationStatus}:
        sql += " AND a.status = %s"
        params.append(status_filter)
    sql += " ORDER BY a.applied_at DESC"

    app_rows = fetch_all(db, sql, params)
    search_term = q.strip().lower()

    rows: list[dict[str, Any]] = []
    for r in app_rows:
        st_skills = parse_json_list(r["skills"])
        opp_skills = parse_json_list(r["required_skills"])

        if search_term:
            haystack = (
                f"{r['full_name']} {r['brac_id']} "
                f"{r['department']} {r['title']} {' '.join(st_skills)}"
            ).lower()
            if search_term not in haystack:
                continue

        student_rec = Record(
            student_id=r["student_id"],
            brac_id=r["brac_id"],
            full_name=r["full_name"],
            department=r["department"],
            cgpa=r["cgpa"],
            experience_years=r["experience_years"],
            skills=st_skills,
        )
        opp_rec = Record(
            opportunity_id=r["opportunity_id"],
            title=r["title"],
            min_cgpa=r["min_cgpa"],
            required_exp=r["required_exp"],
            required_skills=opp_skills,
        )
        review_rec = (
            Record(
                review_id=r["review_id"],
                probability_score=r["probability_score"],
                remarks=r["remarks"],
            )
            if r["review_id"] is not None
            else None
        )
        interview_rec = (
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
        app_rec = Record(
            application_id=r["application_id"],
            status=ApplicationStatus(r["status"]),
            applied_at=r["applied_at"],
            student=student_rec,
            opportunity=opp_rec,
            eligibility_review=review_rec,
            interview=interview_rec,
        )
        match_eval = evaluate_match(student_rec, opp_rec)
        rows.append({"application": app_rec, "match": match_eval})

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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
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

    application = fetch_one(
        db,
        """
        SELECT
            a.application_id, a.student_id, a.status,
            o.title AS opp_title,
            u.email AS student_email
        FROM application a
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN student s ON s.student_id = a.student_id
        INNER JOIN `user` u ON u.user_id = s.student_id
        WHERE a.application_id = %s AND o.company_id = %s
        LIMIT 1
        """,
        (application_id, company["company_id"]),
    )
    if application is None:
        if is_json:
            return JSONResponse({"ok": False, "error": "Application not found."}, status_code=404)
        set_flash(request, "Application not found.", "danger")
        return RedirectResponse(url="/company/applicants", status_code=303)

    old_status = application["status"]
    if old_status != new_status_raw:
        try:
            execute_sql(
                db,
                "UPDATE application SET status = %s WHERE application_id = %s",
                (new_status_raw, application_id),
            )
            notify_application_status_change(
                db=db,
                student_id=application["student_id"],
                student_email=application["student_email"],
                company_name=company["company_name"],
                opportunity_title=application["opp_title"],
                old_status=old_status,
                new_status=new_status_raw,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

    if is_json:
        return JSONResponse(
            {
                "ok": True,
                "application_id": application_id,
                "status": new_status_raw,
                "message": f"Updated status to {new_status_raw.replace('_', ' ')}.",
            }
        )
    set_flash(request, f"Application stage updated to {new_status_raw}.", "success")
    return RedirectResponse(url="/company/applicants", status_code=303)


@router.get("/interviews")
@router.get("/interviews/schedule")
@require_role("COMPANY")
async def interviews_page(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    company = _get_company_or_404(db, current_user)

    shortlisted_rows = fetch_all(
        db,
        """
        SELECT
            a.application_id,
            s.full_name AS student_name, s.brac_id,
            o.title AS opp_title,
            iv.interview_id, iv.interview_date, iv.time_slot
        FROM application a
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN student s ON s.student_id = a.student_id
        LEFT JOIN interview iv ON iv.application_id = a.application_id
        WHERE o.company_id = %s
          AND a.status IN (%s, %s)
        ORDER BY a.applied_at DESC
        """,
        (
            company["company_id"],
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
        ),
    )
    shortlisted_apps = [
        Record(
            application_id=r["application_id"],
            student=Record(full_name=r["student_name"], brac_id=r["brac_id"]),
            opportunity=Record(title=r["opp_title"]),
            interview=Record(
                interview_id=r["interview_id"],
                interview_date=r["interview_date"],
                time_slot=r["time_slot"],
            )
            if r["interview_id"] is not None
            else None,
        )
        for r in shortlisted_rows
    ]

    interview_rows = fetch_all(
        db,
        """
        SELECT
            iv.interview_id, iv.interview_date, iv.time_slot, iv.format,
            iv.location_or_link, iv.confirmation_status,
            s.full_name AS student_name,
            o.title AS opp_title
        FROM interview iv
        INNER JOIN application a ON a.application_id = iv.application_id
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN student s ON s.student_id = a.student_id
        WHERE o.company_id = %s
        ORDER BY iv.interview_date ASC, iv.time_slot ASC
        """,
        (company["company_id"],),
    )
    interviews = [
        Record(
            interview_id=r["interview_id"],
            interview_date=r["interview_date"],
            time_slot=r["time_slot"],
            format=InterviewFormat(r["format"]),
            location_or_link=r["location_or_link"],
            confirmation_status=ConfirmationStatus(r["confirmation_status"]),
            application=Record(
                student=Record(full_name=r["student_name"]),
                opportunity=Record(title=r["opp_title"]),
            ),
        )
        for r in interview_rows
    ]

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
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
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

    application = fetch_one(
        db,
        """
        SELECT
            a.application_id, a.student_id, a.status,
            s.full_name AS student_name, u.email AS student_email,
            o.title AS opp_title,
            iv.interview_id
        FROM application a
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN student s ON s.student_id = a.student_id
        INNER JOIN `user` u ON u.user_id = s.student_id
        LEFT JOIN interview iv ON iv.application_id = a.application_id
        WHERE a.application_id = %s AND o.company_id = %s
        LIMIT 1
        """,
        (application_id, company["company_id"]),
    )
    if application is None:
        return fail("Application not found for your company.", 404)

    if application["status"] not in {
        ApplicationStatus.SHORTLISTED.value,
        ApplicationStatus.INTERVIEW_SCHEDULED.value,
    }:
        return fail("Only SHORTLISTED or INTERVIEW_SCHEDULED applicants can be scheduled.")

    # Direct SQL JOIN conflict check: prevent double-booking student or company
    conflicts = fetch_all(
        db,
        """
        SELECT
            iv.interview_id,
            a.student_id AS conflict_student_id,
            o.company_id AS conflict_company_id,
            s.full_name AS conflict_student_name,
            o.title AS conflict_opp_title
        FROM interview iv
        INNER JOIN application a ON a.application_id = iv.application_id
        INNER JOIN opportunity o ON o.opportunity_id = a.opportunity_id
        INNER JOIN student s ON s.student_id = a.student_id
        WHERE iv.interview_date = %s
          AND iv.time_slot = %s
          AND iv.application_id <> %s
          AND a.status <> %s
          AND (a.student_id = %s OR o.company_id = %s)
        """,
        (
            interview_dt,
            time_slot,
            application_id,
            ApplicationStatus.REJECTED.value,
            application["student_id"],
            company["company_id"],
        ),
    )

    if conflicts:
        reasons = []
        for c in conflicts:
            if c["conflict_student_id"] == application["student_id"]:
                reasons.append(
                    f"Student {application['student_name']} already has an interview at {time_slot} on {interview_dt.isoformat()}"
                )
            if c["conflict_company_id"] == company["company_id"]:
                reasons.append(
                    f"Your company already booked {c['conflict_student_name']} for '{c['conflict_opp_title']}' at {time_slot} on {interview_dt.isoformat()}"
                )
        return fail("Schedule conflict detected: " + "; ".join(dict.fromkeys(reasons)), code=409)

    is_update = application["interview_id"] is not None
    try:
        if is_update:
            interview_id = application["interview_id"]
            execute_sql(
                db,
                """
                UPDATE interview
                SET interview_date = %s,
                    time_slot = %s,
                    format = %s,
                    location_or_link = %s,
                    confirmation_status = %s
                WHERE application_id = %s
                """,
                (
                    interview_dt,
                    time_slot,
                    iv_format.value,
                    location_or_link,
                    ConfirmationStatus.PENDING.value,
                    application_id,
                ),
            )
        else:
            interview_id = execute_sql(
                db,
                """
                INSERT INTO interview
                    (application_id, interview_date, time_slot, format, location_or_link, confirmation_status)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    application_id,
                    interview_dt,
                    time_slot,
                    iv_format.value,
                    location_or_link,
                    ConfirmationStatus.PENDING.value,
                ),
            )

        old_status = application["status"]
        execute_sql(
            db,
            "UPDATE application SET status = %s WHERE application_id = %s",
            (ApplicationStatus.INTERVIEW_SCHEDULED.value, application_id),
        )
        if old_status != ApplicationStatus.INTERVIEW_SCHEDULED.value:
            notify_application_status_change(
                db=db,
                student_id=application["student_id"],
                student_email=application["student_email"],
                company_name=company["company_name"],
                opportunity_title=application["opp_title"],
                old_status=old_status,
                new_status=ApplicationStatus.INTERVIEW_SCHEDULED.value,
            )

        notify_interview_scheduled(
            db=db,
            student_id=application["student_id"],
            student_email=application["student_email"],
            company_name=company["company_name"],
            opportunity_title=application["opp_title"],
            interview_date=interview_dt.isoformat(),
            time_slot=time_slot,
            interview_format=iv_format.value,
            location_or_link=location_or_link,
            is_update=is_update,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    if is_json:
        return JSONResponse(
            {
                "ok": True,
                "message": "Interview scheduled successfully without conflicts.",
                "interview_id": interview_id,
                "confirmation_status": ConfirmationStatus.PENDING.value,
            },
            status_code=200 if is_update else 201,
        )

    set_flash(
        request,
        f"Interview {'updated' if is_update else 'scheduled'} for {application['student_name']} on {interview_dt.isoformat()} ({time_slot}).",
        "success",
    )
    return RedirectResponse(url="/company/interviews", status_code=303)
