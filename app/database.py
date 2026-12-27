"""Direct PyMySQL database connection helpers and SQL query utilities (no ORM)."""

from collections.abc import Generator
import json
import ssl
from typing import Any

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor

from app.config import get_settings


class Record(dict):
    """Dictionary row wrapper supporting attribute access (row.col) for Jinja2 & services."""

    def __getattr__(self, key: str) -> Any:
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def __setattr__(self, key: str, value: Any) -> None:
        self[key] = value


class RecordDictCursor(DictCursor):
    """PyMySQL DictCursor returning Record instances."""

    dict_type = Record


def get_db_connection(use_db: bool = True) -> Connection:
    """Open a raw PyMySQL connection configured for UTF-8 and dictionary rows."""
    settings = get_settings()
    kwargs: dict[str, Any] = {
        "host": settings.DB_HOST,
        "port": settings.DB_PORT,
        "user": settings.DB_USER,
        "password": settings.DB_PASSWORD,
        "charset": "utf8mb4",
        "cursorclass": RecordDictCursor,
        "autocommit": False,
    }
    if use_db:
        kwargs["database"] = settings.DB_NAME
    if settings.DB_SSL:
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        kwargs["ssl"] = ssl_ctx
    return pymysql.connect(**kwargs)


def get_db() -> Generator[Connection, None, None]:
    """FastAPI dependency yielding a PyMySQL connection per request with clean rollback/close."""
    conn = get_db_connection(use_db=True)
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_one(conn: Connection, sql: str, params: tuple | list = ()) -> Record | None:
    """Execute a parameterized SELECT query and return a single Record or None."""
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def fetch_all(conn: Connection, sql: str, params: tuple | list = ()) -> list[Record]:
    """Execute a parameterized SELECT query and return all matching Records."""
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        return list(cursor.fetchall())


def execute_sql(conn: Connection, sql: str, params: tuple | list = ()) -> int:
    """Execute an INSERT/UPDATE/DELETE statement and return lastrowid (if > 0) or rowcount."""
    with conn.cursor() as cursor:
        affected = cursor.execute(sql, params)
        return cursor.lastrowid if cursor.lastrowid else affected


def parse_json_list(raw_val: Any) -> list[str]:
    """Decode a MySQL/MariaDB JSON column into a clean Python list of strings."""
    if raw_val is None:
        return []
    if isinstance(raw_val, list):
        return [str(x) for x in raw_val]
    if isinstance(raw_val, (bytes, bytearray)):
        raw_val = raw_val.decode("utf-8", errors="ignore")
    if isinstance(raw_val, str):
        raw_val = raw_val.strip()
        if not raw_val:
            return []
        try:
            decoded = json.loads(raw_val)
            if isinstance(decoded, list):
                return [str(x) for x in decoded]
        except json.JSONDecodeError:
            return [s.strip() for s in raw_val.split(",") if s.strip()]
    return []
