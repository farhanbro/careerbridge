"""REST JSON API endpoints for notifications dropdown and health checks (direct SQL)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pymysql.connections import Connection

from app.database import Record, execute_sql, fetch_all, fetch_one, get_db
from app.dependencies import get_current_user
from app.security import verify_csrf_token

router = APIRouter(prefix="/api", tags=["API"])


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Basic application liveness endpoint."""
    return {"status": "ok", "service": "CareerBridge BRAC"}


@router.get("/notifications")
async def list_notifications(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Return latest 20 notifications and unread count for the logged-in user."""
    items = fetch_all(
        db,
        """
        SELECT notification_id, title, message, is_read, created_at
        FROM notification
        WHERE user_id = %s
        ORDER BY created_at DESC
        LIMIT 20
        """,
        (current_user["user_id"],),
    )
    unread_row = fetch_one(
        db,
        "SELECT COUNT(*) AS cnt FROM notification WHERE user_id = %s AND is_read = 0",
        (current_user["user_id"],),
    )
    unread_count = int(unread_row["cnt"]) if unread_row else 0

    return JSONResponse(
        {
            "ok": True,
            "unread_count": unread_count,
            "notifications": [
                {
                    "notification_id": n["notification_id"],
                    "title": n["title"],
                    "message": n["message"],
                    "is_read": bool(n["is_read"]),
                    "created_at": n["created_at"].strftime("%Y-%m-%d %H:%M"),
                }
                for n in items
            ],
        }
    )


@router.post("/notifications/read")
async def mark_notifications_read(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Mark a single notification or all notifications as read."""
    notification_id = None
    csrf_token = request.headers.get("x-csrf-token")
    if "application/json" in request.headers.get("content-type", ""):
        body = await request.json()
        csrf_token = csrf_token or body.get("csrf_token")
        notification_id = body.get("notification_id")

    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    try:
        if notification_id is not None:
            updated = execute_sql(
                db,
                """
                UPDATE notification
                SET is_read = 1
                WHERE user_id = %s AND is_read = 0 AND notification_id = %s
                """,
                (current_user["user_id"], int(notification_id)),
            )
        else:
            updated = execute_sql(
                db,
                "UPDATE notification SET is_read = 1 WHERE user_id = %s AND is_read = 0",
                (current_user["user_id"],),
            )
        db.commit()
    except Exception:
        db.rollback()
        raise

    unread_row = fetch_one(
        db,
        "SELECT COUNT(*) AS cnt FROM notification WHERE user_id = %s AND is_read = 0",
        (current_user["user_id"],),
    )
    remaining_unread = int(unread_row["cnt"]) if unread_row else 0

    return JSONResponse(
        {
            "ok": True,
            "marked_read": updated,
            "unread_count": remaining_unread,
        }
    )
