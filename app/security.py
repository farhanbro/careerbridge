"""Password hashing and CSRF token utilities."""

import hmac
import secrets
from fastapi import HTTPException, Request, status
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """Hash a plain-text password with bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plain-text password against a stored bcrypt hash."""
    return pwd_context.verify(plain_password, password_hash)


def get_or_create_csrf_token(request: Request) -> str:
    """Fetch existing CSRF token from signed session or generate a new one."""
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def verify_csrf_token(request: Request, submitted_token: str | None) -> None:
    """Validate submitted CSRF token against session token in constant time."""
    session_token = request.session.get("csrf_token")
    if (
        not session_token
        or not submitted_token
        or not hmac.compare_digest(str(session_token), str(submitted_token))
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing CSRF token. Please refresh the page and try again.",
        )


def set_flash(request: Request, message: str, category: str = "info") -> None:
    """Store a one-time flash message in the user's session."""
    flashes = request.session.get("_flashes", [])
    flashes.append({"message": message, "category": category})
    request.session["_flashes"] = flashes


def pop_flashes(request: Request) -> list[dict[str, str]]:
    """Retrieve and clear queued flash messages from the session."""
    return request.session.pop("_flashes", [])
