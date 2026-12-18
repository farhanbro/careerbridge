"""Eligibility & shortlisting probability engine for CareerBridge BRAC."""

from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models import Application, EligibilityReview, Opportunity, Student, utc_now


def parse_skills_input(raw_skills: str | list[str] | None) -> list[str]:
    """Normalize comma-separated string or list of skills into deduplicated clean tags."""
    if raw_skills is None:
        return []
    if isinstance(raw_skills, str):
        candidates = [item.strip() for item in raw_skills.split(",")]
    else:
        candidates = [str(item).strip() for item in raw_skills]

    seen: set[str] = set()
    cleaned: list[str] = []
    for skill in candidates:
        if not skill:
            continue
        key = skill.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(skill)
    return cleaned


def evaluate_match(student: Student, opportunity: Opportunity) -> dict[str, Any]:
    """Compute eligibility criteria, skill gap, and weighted probability score.

    Formula:
      probability_score = 40% * skill_match_pct + 35% * cgpa_score + 25% * exp_score
      (capped at 100.00)
    """
    student_cgpa = float(student.cgpa or 0.0)
    min_cgpa = float(opportunity.min_cgpa or 0.0)
    cgpa_pass = student_cgpa >= min_cgpa

    student_exp = float(student.experience_years or 0.0)
    req_exp = float(opportunity.required_exp or 0.0)
    exp_pass = student_exp >= req_exp

    student_skills = parse_skills_input(student.skills or [])
    required_skills = parse_skills_input(opportunity.required_skills or [])

    student_skill_keys = {s.lower() for s in student_skills}
    matched_skills = [s for s in required_skills if s.lower() in student_skill_keys]
    missing_skills = [s for s in required_skills if s.lower() not in student_skill_keys]

    if required_skills:
        skill_match_pct = (len(matched_skills) / len(required_skills)) * 100.0
        skills_pass = skill_match_pct >= 50.0
    else:
        skill_match_pct = 100.0
        skills_pass = True

    cgpa_score = min((student_cgpa / 4.0) * 100.0, 100.0)
    exp_score = min((student_exp / req_exp) * 100.0, 100.0) if req_exp > 0 else 100.0

    probability_score = min(
        0.40 * skill_match_pct + 0.35 * cgpa_score + 0.25 * exp_score,
        100.0,
    )

    cgpa_score_r = round(cgpa_score, 2)
    skill_match_r = round(skill_match_pct, 2)
    exp_score_r = round(exp_score, 2)
    probability_r = round(probability_score, 2)

    is_eligible = cgpa_pass and exp_pass and skills_pass

    if probability_r >= 80 and is_eligible:
        tier = "Strong Fit"
    elif probability_r >= 60 and cgpa_pass and exp_pass:
        tier = "Competitive Candidate"
    elif is_eligible:
        tier = "Eligible Candidate"
    else:
        tier = "Below Threshold / Upskilling Needed"

    remarks_parts = [
        f"Tier: {tier} ({probability_r:.1f}% shortlist probability).",
        f"CGPA {student_cgpa:.2f} vs min {min_cgpa:.2f} ({'PASS' if cgpa_pass else 'FAIL'}).",
        f"Experience {student_exp:.1f} yrs vs min {req_exp:.1f} yrs ({'PASS' if exp_pass else 'FAIL'}).",
    ]
    if required_skills:
        remarks_parts.append(
            f"Skills matched: {len(matched_skills)}/{len(required_skills)} ({skill_match_r:.0f}%)."
        )
        if missing_skills:
            remarks_parts.append(f"Missing skills: {', '.join(missing_skills)}.")
    else:
        remarks_parts.append("No specific skills mandated.")

    return {
        "cgpa_pass": cgpa_pass,
        "exp_pass": exp_pass,
        "skills_pass": skills_pass,
        "is_eligible": is_eligible,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "cgpa_score": cgpa_score_r,
        "skill_match_pct": skill_match_r,
        "exp_score": exp_score_r,
        "probability_score": probability_r,
        "tier": tier,
        "remarks": " ".join(remarks_parts),
    }


def upsert_eligibility_review(db: Session, application: Application) -> EligibilityReview:
    """Create or update the weak-entity EligibilityReview for an Application."""
    result = evaluate_match(application.student, application.opportunity)
    review = application.eligibility_review
    if review is None:
        review = (
            db.query(EligibilityReview)
            .filter(EligibilityReview.application_id == application.application_id)
            .first()
        )
    if review is None:
        review = EligibilityReview(
            application_id=application.application_id,
            cgpa_score=Decimal(f"{result['cgpa_score']:.2f}"),
            skill_match_pct=Decimal(f"{result['skill_match_pct']:.2f}"),
            exp_score=Decimal(f"{result['exp_score']:.2f}"),
            probability_score=Decimal(f"{result['probability_score']:.2f}"),
            remarks=result["remarks"],
            evaluated_at=utc_now(),
        )
        db.add(review)
    else:
        review.cgpa_score = Decimal(f"{result['cgpa_score']:.2f}")
        review.skill_match_pct = Decimal(f"{result['skill_match_pct']:.2f}")
        review.exp_score = Decimal(f"{result['exp_score']:.2f}")
        review.probability_score = Decimal(f"{result['probability_score']:.2f}")
        review.remarks = result["remarks"]
        review.evaluated_at = utc_now()
    db.flush()
    return review


def recalculate_student_reviews(db: Session, student: Student) -> int:
    """Recompute all EligibilityReview entries when a student updates their profile."""
    applications = (
        db.query(Application)
        .options(
            joinedload(Application.opportunity),
            joinedload(Application.eligibility_review),
        )
        .filter(Application.student_id == student.student_id)
        .all()
    )
    updated_count = 0
    for app in applications:
        app.student = student
        upsert_eligibility_review(db, app)
        updated_count += 1
    db.flush()
    return updated_count
