"""MySQL connection pool for the existing AI BrandPlus master database.

This module connects only to ai_reviewer. Campaign data uses its own
connection pool in campaign.email.database and ai_brandplus_bulk.
"""

from __future__ import annotations

import os

import mysql.connector
from mysql.connector import pooling
from dotenv import load_dotenv

# Load backend/.env before reading database credentials. Existing process
# environment variables take precedence over values from the .env file.
load_dotenv()


def _positive_int(name: str, default: int, minimum: int = 1, maximum: int = 64) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}.")
    return value


# Master application database. Keep these names aligned with your existing .env.
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": _positive_int("DB_PORT", 3306, 1, 65535),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "ai_reviewer"),
    "charset": "utf8mb4",
    "use_unicode": True,
}

DB_POOL_SIZE = _positive_int("DB_POOL_SIZE", 10, 1, 32)

# Preserve the application's existing pooled connection model.
connection_pool = pooling.MySQLConnectionPool(
    pool_name="ai_reviewer_pool",
    pool_size=DB_POOL_SIZE,
    pool_reset_session=True,
    autocommit=False,
    connection_timeout=10,
    **DB_CONFIG,
)


def get_db():
    """Return a pooled ai_reviewer connection with its session set to UTC."""
    connection = connection_pool.get_connection()
    cursor = None
    try:
        if not connection.is_connected():
            connection.reconnect(attempts=3, delay=1)

        cursor = connection.cursor()
        cursor.execute("SET time_zone = '+00:00'")
        return connection
    except Exception:
        # Return the borrowed pooled connection even if session setup fails.
        connection.close()
        raise
    finally:
        if cursor is not None:
            cursor.close()
