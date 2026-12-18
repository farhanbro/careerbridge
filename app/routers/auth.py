"""Authentication routes: login, role-based registration, demo login, and logout."""

from decimal import Decimal, InvalidOperation
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, ValidationError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user_optional, role_home_url
from app.models import Admin, Company, Student, User, UserRole, UserStatus
from app.security import hash_password, set_flash, verify_csrf_token, verify_password
from app.services.matching_engine import parse_skills_input
from app.templating import render_template

router = APIRouter(prefix="/auth", tags=["Authentication"])


class BaseRegisterSchema(BaseModel):
    email: EmailStr
    password: str
    role: UserRole


def _safe_next_url(next_url: str | None, fallback: str) -> str:
    """Only allow relative internal redirects."""
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return fallback


@router.get("/login")
async def login_page(
    request: Request,
    next: str | None = None,
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    if current_user is not None:
        return RedirectResponse(url=role_home_url(current_user.role), status_code=303)
    return render_template(
        request,
        "auth/login.html",
        context={"next_url": next or "", "email_value": ""},
        db=db,
    )


@router.post("/login")
async def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(...),
    next_url: str = Form(""),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    clean_email = email.strip().lower()

    user = db.query(User).filter(User.email == clean_email).first()
    if user is None or not verify_password(password, user.password_hash):
        return render_template(
            request,
            "auth/login.html",
            context={
                "error": "Invalid email or password.",
                "email_value": clean_email,
                "next_url": next_url,
            },
            db=db,
            status_code=400,
        )

    if user.status == UserStatus.SUSPENDED:
        return render_template(
            request,
            "auth/login.html",
            context={
                "error": "Your account has been suspended by an administrator.",
                "email_value": clean_email,
                "next_url": next_url,
            },
            db=db,
            status_code=403,
        )

    request.session["user_id"] = user.user_id
    request.session["role"] = user.role.value
    set_flash(request, f"Welcome back to CareerBridge BRAC!", "success")

    target = _safe_next_url(next_url, role_home_url(user.role))
    return RedirectResponse(url=target, status_code=303)


@router.get("/register")
async def register_page(
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    if current_user is not None:
        return RedirectResponse(url=role_home_url(current_user.role), status_code=303)
    return render_template(
        request,
        "auth/register.html",
        context={"form_data": {"role": "STUDENT"}},
        db=db,
    )


@router.post("/register")
async def register_submit(
    request: Request,
    csrf_token: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    role: str = Form(...),
    # Student fields
    brac_id: str = Form(""),
    student_full_name: str = Form(""),
    department: str = Form(""),
    cgpa: str = Form("0.00"),
    experience_years: str = Form("0.0"),
    skills: str = Form(""),
    phone: str = Form(""),
    bio: str = Form(""),
    # Company fields
    company_name: str = Form(""),
    industry: str = Form(""),
    website: str = Form(""),
    company_description: str = Form(""),
    # Admin fields
    admin_full_name: str = Form(""),
    admin_level: str = Form("MODERATOR"),
    db: Session = Depends(get_db),
):
    verify_csrf_token(request, csrf_token)
    clean_email = email.strip().lower()
    form_data = {
        "email": clean_email,
        "role": role.strip().upper(),
        "brac_id": brac_id.strip(),
        "student_full_name": student_full_name.strip(),
        "department": department.strip(),
        "cgpa": cgpa.strip(),
        "experience_years": experience_years.strip(),
        "skills": skills.strip(),
        "phone": phone.strip(),
        "bio": bio.strip(),
        "company_name": company_name.strip(),
        "industry": industry.strip(),
        "website": website.strip(),
        "company_description": company_description.strip(),
        "admin_full_name": admin_full_name.strip(),
        "admin_level": admin_level.strip(),
    }

    def fail(msg: str):
        return render_template(
            request,
            "auth/register.html",
            context={"error": msg, "form_data": form_data},
            db=db,
            status_code=400,
        )

    try:
        validated = BaseRegisterSchema(
            email=clean_email,
            password=password,
            role=UserRole(form_data["role"]),
        )
    except (ValidationError, ValueError):
        return fail("Please provide a valid email address and select a valid role.")

    if len(password) < 8:
        return fail("Password must be at least 8 characters long.")
    if password != confirm_password:
        return fail("Passwords do not match.")

    if db.query(User).filter(User.email == str(validated.email)).first():
        return fail("An account with this email already exists.")

    selected_role = validated.role
    user_status = UserStatus.PENDING if selected_role == UserRole.COMPANY else UserStatus.ACTIVE

    # Role-specific validation prior to insert
    if selected_role == UserRole.STUDENT:
        if not form_data["brac_id"] or not form_data["student_full_name"] or not form_data["department"]:
            return fail("BRAC ID, Full Name, and Department are required for student accounts.")
        if db.query(Student).filter(Student.brac_id == form_data["brac_id"]).first():
            return fail("This BRAC ID is already registered.")
        try:
            cgpa_dec = Decimal(form_data["cgpa"] or "0.00")
            exp_dec = Decimal(form_data["experience_years"] or "0.0")
        except InvalidOperation:
            return fail("CGPA and Experience Years must be valid numbers.")
        if not (Decimal("0.00") <= cgpa_dec <= Decimal("4.00")):
            return fail("CGPA must be between 0.00 and 4.00.")
        if exp_dec < Decimal("0.0") or exp_dec > Decimal("50.0"):
            return fail("Experience years must be between 0.0 and 50.0.")

    elif selected_role == UserRole.COMPANY:
        if not form_data["company_name"] or not form_data["industry"]:
            return fail("Company Name and Industry are required for company accounts.")

    elif selected_role == UserRole.ADMIN:
        if not form_data["admin_full_name"]:
            return fail("Full Name is required for admin accounts.")

    user = User(
        email=str(validated.email),
        password_hash=hash_password(password),
        role=selected_role,
        status=user_status,
    )
    db.add(user)
    db.flush()

    if selected_role == UserRole.STUDENT:
        student = Student(
            student_id=user.user_id,
            brac_id=form_data["brac_id"],
            full_name=form_data["student_full_name"],
            department=form_data["department"],
            cgpa=cgpa_dec,
            experience_years=exp_dec,
            skills=parse_skills_input(form_data["skills"]),
            phone=form_data["phone"] or None,
            bio=form_data["bio"] or None,
        )
        db.add(student)
    elif selected_role == UserRole.COMPANY:
        company = Company(
            company_id=user.user_id,
            company_name=form_data["company_name"],
            industry=form_data["industry"],
            website=form_data["website"] or None,
            description=form_data["company_description"] or None,
            is_verified=False,
        )
        db.add(company)
    elif selected_role == UserRole.ADMIN:
        admin = Admin(
            admin_id=user.user_id,
            full_name=form_data["admin_full_name"],
            admin_level=form_data["admin_level"] or "MODERATOR",
        )
        db.add(admin)

    db.commit()

    request.session["user_id"] = user.user_id
    request.session["role"] = user.role.value
    if selected_role == UserRole.COMPANY:
        set_flash(
            request,
            "Company account created! An Admin must verify your company before you can post opportunities.",
            "warning",
        )
    else:
        set_flash(request, "Account registered successfully! Welcome to CareerBridge BRAC.", "success")

    return RedirectResponse(url=role_home_url(user.role), status_code=303)


@router.post("/logout")
async def logout(
    request: Request,
    csrf_token: str = Form(...),
):
    verify_csrf_token(request, csrf_token)
    request.session.clear()
    set_flash(request, "You have been logged out securely.", "info")
    return RedirectResponse(url="/auth/login", status_code=303)
