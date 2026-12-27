"""FastAPI authentication dependencies and @require_role RBAC decorator (direct SQL)."""

from functools import wraps
import inspect
from typing import Any, Callable
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request, status
from pymysql.connections import Connection

from app.database import Record, fetch_one, get_db, parse_json_list
from app.enums import UserRole, UserStatus


class AuthRedirectException(Exception):
    """Raised when an unauthenticated browser request needs redirection to login."""

    def __init__(self, redirect_url: str) -> None:
        self.redirect_url = redirect_url


def _prefers_json(request: Request) -> bool:
    """Return True for API paths or requests explicitly expecting JSON."""
    accept = request.headers.get("accept", "")
    return (
        request.url.path.startswith("/api/")
        or "application/json" in accept
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
    )


def get_current_user_optional(
    request: Request,
    db: Connection = Depends(get_db),
) -> Record | None:
    """Load the logged-in User and role subclass via SQL JOIN, or return None."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None

    row = fetch_one(
        db,
        """
        SELECT
            u.user_id, u.email, u.password_hash, u.role, u.status,
            u.email_notifications, u.created_at, u.updated_at,
            s.student_id, s.brac_id, s.full_name AS student_full_name, s.department,
            s.cgpa, s.experience_years, s.skills, s.phone, s.bio,
            c.company_id, c.company_name, c.industry, c.website,
            c.description AS company_description, c.is_verified,
            a.admin_id, a.full_name AS admin_full_name, a.admin_level
        FROM `user` u
        LEFT JOIN student s ON s.student_id = u.user_id
        LEFT JOIN company c ON c.company_id = u.user_id
        LEFT JOIN admin a ON a.admin_id = u.user_id
        WHERE u.user_id = %s
        LIMIT 1
        """,
        (int(user_id),),
    )

    if row is None or row["status"] == UserStatus.SUSPENDED.value:
        request.session.pop("user_id", None)
        request.session.pop("role", None)
        return None

    user = Record(
        user_id=row["user_id"],
        email=row["email"],
        password_hash=row["password_hash"],
        role=UserRole(row["role"]),
        status=UserStatus(row["status"]),
        email_notifications=bool(row["email_notifications"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        student=None,
        company=None,
        admin=None,
    )
    if row["student_id"] is not None:
        user.student = Record(
            student_id=row["student_id"],
            brac_id=row["brac_id"],
            full_name=row["student_full_name"],
            department=row["department"],
            cgpa=row["cgpa"],
            experience_years=row["experience_years"],
            skills=parse_json_list(row["skills"]),
            phone=row["phone"],
            bio=row["bio"],
        )
    if row["company_id"] is not None:
        user.company = Record(
            company_id=row["company_id"],
            company_name=row["company_name"],
            industry=row["industry"],
            website=row["website"],
            description=row["company_description"],
            is_verified=bool(row["is_verified"]),
        )
    if row["admin_id"] is not None:
        user.admin = Record(
            admin_id=row["admin_id"],
            full_name=row["admin_full_name"],
            admin_level=row["admin_level"],
        )
    return user


def get_current_user(
    request: Request,
    user: Record | None = Depends(get_current_user_optional),
) -> Record:
    """Require an active authenticated user, redirecting HTML requests to /auth/login."""
    if user is None:
        if _prefers_json(request):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )
        next_url = quote(str(request.url.path), safe="/")
        raise AuthRedirectException(f"/auth/login?next={next_url}")
    return user


def role_home_url(role: UserRole | str) -> str:
    """Return default dashboard path for a given role."""
    role_val = role.value if isinstance(role, UserRole) else str(role)
    if role_val == UserRole.STUDENT.value:
        return "/student/dashboard"
    if role_val == UserRole.COMPANY.value:
        return "/company/dashboard"
    if role_val == UserRole.ADMIN.value:
        return "/admin/dashboard"
    return "/auth/login"


def require_role(*allowed_roles: str) -> Callable:
    """Decorator RBAC guard enforcing that current_user has one of allowed_roles."""
    normalized_roles = {
        r.value if isinstance(r, UserRole) else str(r).upper() for r in allowed_roles
    }

    def decorator(func: Callable) -> Callable:
        is_async = inspect.iscoroutinefunction(func)

        def _authorize(kwargs: dict[str, Any]) -> None:
            user = kwargs.get("current_user") or kwargs.get("user")
            request = kwargs.get("request")
            if user is None:
                if request is not None and not _prefers_json(request):
                    raise AuthRedirectException("/auth/login")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required.",
                )
            user_role = user.role.value if isinstance(user.role, UserRole) else str(user.role)
            if user_role not in normalized_roles:
                if request is not None and not _prefers_json(request):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"Access restricted to roles: {', '.join(sorted(normalized_roles))}.",
                    )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to perform this action.",
                )

        if is_async:
            @wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                _authorize(kwargs)
                return await func(*args, **kwargs)

            return async_wrapper

        @wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            _authorize(kwargs)
            return func(*args, **kwargs)

        return sync_wrapper

    return decorator
