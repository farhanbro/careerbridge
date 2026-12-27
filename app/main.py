"""FastAPI application entrypoint, middleware, exception handlers, and routers."""

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.database import Record, get_db
from app.dependencies import AuthRedirectException, get_current_user_optional, role_home_url
from app.routers import admin, api, auth, chat, company, settings as settings_router, student

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

settings = get_settings()

app = FastAPI(
    title=settings.APP_NAME,
    description="BRAC University Recruitment, Internship & Career-Matching Platform",
    version="1.0.0",
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SECRET_KEY,
    session_cookie="careerbridge_session",
    max_age=settings.SESSION_MAX_AGE,
    same_site="lax",
    https_only=False,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

app.include_router(auth.router)
app.include_router(student.router)
app.include_router(company.router)
app.include_router(admin.router)
app.include_router(api.router)
app.include_router(chat.router)
app.include_router(settings_router.router)


@app.exception_handler(AuthRedirectException)
async def auth_redirect_handler(request: Request, exc: AuthRedirectException):
    """Redirect unauthenticated browser requests cleanly to login."""
    return RedirectResponse(url=exc.redirect_url, status_code=303)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Render clean HTML error pages for browser requests, JSON for API routes."""
    accept = request.headers.get("accept", "")
    if request.url.path.startswith("/api/") or "application/json" in accept:
        from fastapi.responses import JSONResponse

        return JSONResponse({"ok": False, "detail": exc.detail}, status_code=exc.status_code)

    return HTMLResponse(
        content=f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{exc.status_code} - CareerBridge BRAC</title>
<link rel="stylesheet" href="/static/css/style.css"></head>
<body class="auth-body"><div class="auth-card" style="max-width:520px;margin:4rem auto;text-align:center;">
<h1 style="color:#0b2d5c;margin-bottom:0.5rem;">Error {exc.status_code}</h1>
<p style="color:#475569;margin-bottom:1.5rem;">{exc.detail}</p>
<a href="/" class="btn btn-primary">Return to CareerBridge BRAC</a>
</div></body></html>""",
        status_code=exc.status_code,
    )


@app.get("/")
async def home(
    request: Request,
    current_user: Record | None = Depends(get_current_user_optional),
    db=Depends(get_db),
):
    """Redirect authenticated users to their role dashboard, else show login."""
    if current_user is not None:
        return RedirectResponse(url=role_home_url(current_user.role), status_code=303)
    return RedirectResponse(url="/auth/login", status_code=303)
