"""Shared, lazy MySQL connection pool for the campaign database.

All channel modules use get_campaign_db(); channel tables remain isolated by
prefix and ownership constraints inside the same ai_brandplus_bulk database.
The existing application master DB remains in app/database.py.
"""
from __future__ import annotations

import threading
from mysql.connector import pooling

from campaign.config import campaign_settings

_pool = None
_pool_lock = threading.Lock()


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                if not campaign_settings.db_user:
                    raise RuntimeError("CAMPAIGN_DB_USER is not configured.")
                if campaign_settings.db_name != "ai_brandplus_bulk":
                    raise RuntimeError(
                        "CAMPAIGN_DB_NAME must be ai_brandplus_bulk for this module."
                    )
                _pool = pooling.MySQLConnectionPool(
                    pool_name="aibrandplus_campaign_pool",
                    pool_size=campaign_settings.db_pool_size,
                    pool_reset_session=True,
                    host=campaign_settings.db_host,
                    port=campaign_settings.db_port,
                    user=campaign_settings.db_user,
                    password=campaign_settings.db_password,
                    database=campaign_settings.db_name,
                    charset="utf8mb4",
                    collation="utf8mb4_0900_ai_ci",
                    autocommit=False,
                    connection_timeout=10,
                )
    return _pool


def get_campaign_db():
    """Return a campaign DB connection with its session timezone set to UTC."""
    connection = _get_pool().get_connection()
    try:
        if not connection.is_connected():
            connection.reconnect(attempts=3, delay=1)
        cursor = connection.cursor()
        try:
            cursor.execute("SET time_zone = '+00:00'")
        finally:
            cursor.close()
        return connection
    except Exception:
        connection.close()
        raise
