"""FastAPI authentication dependencies and @require_role RBAC decorator."""

from functools import wraps
import inspect
from typing import Any, Callable
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import User, UserRole, UserStatus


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
    db: Session = Depends(get_db),
) -> User | None:
    """Load the logged-in User from signed session cookie, or return None."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = (
        db.query(User)
        .options(
            joinedload(User.student),
            joinedload(User.company),
            joinedload(User.admin),
        )
        .filter(User.user_id == int(user_id))
        .first()
    )
    if user is None or user.status == UserStatus.SUSPENDED:
        request.session.pop("user_id", None)
        request.session.pop("role", None)
        return None
    return user


def get_current_user(
    request: Request,
    user: User | None = Depends(get_current_user_optional),
) -> User:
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
    """Decorator RBAC guard enforcing that current_user has one of allowed_roles.

    Can be applied directly above FastAPI route handlers that include
    ``request: Request`` and ``current_user: User = Depends(get_current_user)``
    (or ``user: User = Depends(get_current_user)``).
    """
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
