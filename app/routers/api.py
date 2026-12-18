"""REST JSON API endpoints for notifications dropdown and health checks."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Notification, User
from app.security import verify_csrf_token

router = APIRouter(prefix="/api", tags=["API"])


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Basic application liveness endpoint."""
    return {"status": "ok", "service": "CareerBridge BRAC"}


@router.get("/notifications")
async def list_notifications(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return latest 20 notifications and unread count for the logged-in user."""
    items = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.user_id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )
    unread_count = (
        db.query(Notification)
        .filter(
            Notification.user_id == current_user.user_id,
            Notification.is_read.is_(False),
        )
        .count()
    )
    return JSONResponse(
        {
            "ok": True,
            "unread_count": unread_count,
            "notifications": [
                {
                    "notification_id": n.notification_id,
                    "title": n.title,
                    "message": n.message,
                    "is_read": n.is_read,
                    "created_at": n.created_at.strftime("%Y-%m-%d %H:%M"),
                }
                for n in items
            ],
        }
    )


@router.post("/notifications/read")
async def mark_notifications_read(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark a single notification or all notifications as read."""
    notification_id = None
    csrf_token = request.headers.get("x-csrf-token")
    if "application/json" in request.headers.get("content-type", ""):
        body = await request.json()
        csrf_token = csrf_token or body.get("csrf_token")
        notification_id = body.get("notification_id")

    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    query = db.query(Notification).filter(
        Notification.user_id == current_user.user_id,
        Notification.is_read.is_(False),
    )
    if notification_id is not None:
        query = query.filter(Notification.notification_id == int(notification_id))

    updated = query.update({"is_read": True}, synchronize_session=False)
    db.commit()

    remaining_unread = (
        db.query(Notification)
        .filter(
            Notification.user_id == current_user.user_id,
            Notification.is_read.is_(False),
        )
        .count()
    )

    return JSONResponse(
        {
            "ok": True,
            "marked_read": updated,
            "unread_count": remaining_unread,
        }
    )
