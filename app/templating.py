"""Shared Jinja2 template engine and context injection helpers (direct SQL)."""

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pymysql.connections import Connection

from app.database import Record, fetch_one
from app.security import get_or_create_csrf_token, pop_flashes

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def render_template(
    request: Request,
    template_name: str,
    context: dict[str, Any] | None = None,
    current_user: Record | None = None,
    db: Connection | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """Render a Jinja2 template with common auth, CSRF, flash, and notification context."""
    csrf_token = get_or_create_csrf_token(request)
    flashes = pop_flashes(request)

    unread_count = 0
    if current_user is not None and db is not None:
        row = fetch_one(
            db,
            "SELECT COUNT(*) AS cnt FROM notification WHERE user_id = %s AND is_read = 0",
            (current_user["user_id"],),
        )
        unread_count = int(row["cnt"]) if row else 0

    payload: dict[str, Any] = {
        "request": request,
        "current_user": current_user,
        "csrf_token": csrf_token,
        "flashes": flashes,
        "unread_count": unread_count,
    }
    if context:
        payload.update(context)
    return templates.TemplateResponse(request, template_name, payload, status_code=status_code)
