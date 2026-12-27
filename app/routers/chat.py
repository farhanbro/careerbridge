"""Simple User-to-User Chat routes using direct parameterized PyMySQL SQL."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pymysql.connections import Connection

from app.database import Record, execute_sql, fetch_all, fetch_one, get_db
from app.dependencies import get_current_user
from app.security import verify_csrf_token
from app.templating import render_template

router = APIRouter(prefix="/chat", tags=["Chat"])


def _fetch_conversation(conn: Connection, my_id: int, other_id: int) -> list[dict]:
    """Mark incoming messages as read and return the chat history between two users."""
    # Mark unread messages sent by the other user to me as read
    execute_sql(
        conn,
        """
        UPDATE message
        SET is_read = 1
        WHERE sender_id = %s AND receiver_id = %s AND is_read = 0
        """,
        (other_id, my_id),
    )
    conn.commit()

    # Load all messages exchanged between me and the selected user in chronological order
    rows = fetch_all(
        conn,
        """
        SELECT message_id, sender_id, receiver_id, body, is_read, sent_at
        FROM message
        WHERE (sender_id = %s AND receiver_id = %s)
           OR (sender_id = %s AND receiver_id = %s)
        ORDER BY sent_at ASC, message_id ASC
        """,
        (my_id, other_id, other_id, my_id),
    )
    return [
        {
            "message_id": r["message_id"],
            "sender_id": r["sender_id"],
            "receiver_id": r["receiver_id"],
            "body": r["body"],
            "is_read": bool(r["is_read"]),
            "sent_at": r["sent_at"].strftime("%b %d, %I:%M %p"),
        }
        for r in rows
    ]


@router.get("")
async def chat_page(
    request: Request,
    user_id: int | None = None,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Render the two-column chat page with the user list and selected conversation."""
    my_id = current_user["user_id"]

    # Fetch all other non-suspended users along with their display name and unread count
    users = fetch_all(
        db,
        """
        SELECT
            u.user_id,
            u.role,
            COALESCE(s.full_name, c.company_name, a.full_name, u.email) AS display_name,
            (
                SELECT COUNT(*)
                FROM message m
                WHERE m.sender_id = u.user_id
                  AND m.receiver_id = %s
                  AND m.is_read = 0
            ) AS unread_count
        FROM `user` u
        LEFT JOIN student s ON s.student_id = u.user_id
        LEFT JOIN company c ON c.company_id = u.user_id
        LEFT JOIN admin a ON a.admin_id = u.user_id
        WHERE u.user_id <> %s AND u.status <> 'SUSPENDED'
        ORDER BY u.role ASC, display_name ASC
        """,
        (my_id, my_id),
    )

    # Pick the requested ?user_id=... if valid, otherwise select the first user in the list
    selected_user = next((u for u in users if u["user_id"] == user_id), None)
    if selected_user is None and users:
        selected_user = users[0]

    messages = (
        _fetch_conversation(db, my_id, selected_user["user_id"])
        if selected_user is not None
        else []
    )
    if selected_user is not None:
        selected_user["unread_count"] = 0

    return render_template(
        request,
        "chat/index.html",
        context={
            "users": users,
            "selected_user": selected_user,
            "messages": messages,
        },
        current_user=current_user,
        db=db,
    )


@router.get("/messages/{other_user_id}")
async def get_messages(
    other_user_id: int,
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Return JSON messages with other_user_id and mark incoming messages as read."""
    messages = _fetch_conversation(db, current_user["user_id"], other_user_id)
    return JSONResponse({"ok": True, "messages": messages})


@router.post("/send")
async def send_message(
    request: Request,
    current_user: Record = Depends(get_current_user),
    db: Connection = Depends(get_db),
):
    """Validate and insert a new chat message into MySQL, then return it as JSON."""
    csrf_token = request.headers.get("x-csrf-token")
    if "application/json" in request.headers.get("content-type", ""):
        payload = await request.json()
        csrf_token = csrf_token or payload.get("csrf_token")
    else:
        form = await request.form()
        payload = dict(form)
        csrf_token = csrf_token or payload.get("csrf_token")

    verify_csrf_token(request, str(csrf_token) if csrf_token else None)

    body_text = str(payload.get("body", "")).strip()
    if not body_text:
        return JSONResponse({"ok": False, "error": "Message cannot be empty."}, status_code=400)

    try:
        receiver_id = int(payload.get("receiver_id"))
    except (TypeError, ValueError):
        return JSONResponse({"ok": False, "error": "Invalid recipient."}, status_code=400)

    my_id = current_user["user_id"]
    if receiver_id == my_id:
        return JSONResponse({"ok": False, "error": "You cannot message yourself."}, status_code=400)

    # Confirm the recipient user exists before inserting the message
    recipient = fetch_one(
        db,
        "SELECT user_id FROM `user` WHERE user_id = %s AND status <> 'SUSPENDED' LIMIT 1",
        (receiver_id,),
    )
    if recipient is None:
        return JSONResponse({"ok": False, "error": "Recipient not found."}, status_code=404)

    # Insert the new message row and commit the transaction
    message_id = execute_sql(
        db,
        "INSERT INTO message (sender_id, receiver_id, body) VALUES (%s, %s, %s)",
        (my_id, receiver_id, body_text),
    )
    db.commit()

    # Fetch the saved message row so sent_at matches the database timestamp
    saved = fetch_one(
        db,
        "SELECT message_id, sender_id, receiver_id, body, is_read, sent_at FROM message WHERE message_id = %s",
        (message_id,),
    )
    return JSONResponse(
        {
            "ok": True,
            "message": {
                "message_id": saved["message_id"],
                "sender_id": saved["sender_id"],
                "receiver_id": saved["receiver_id"],
                "body": saved["body"],
                "is_read": bool(saved["is_read"]),
                "sent_at": saved["sent_at"].strftime("%b %d, %I:%M %p"),
            },
        },
        status_code=201,
    )
