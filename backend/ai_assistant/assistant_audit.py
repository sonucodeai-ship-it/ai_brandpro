"""Minimal audit logging for tool calls and approval decisions."""
from __future__ import annotations
import json
from typing import Any
from app.database import get_db


def log_tool_event(user_id: int, conversation_id: str, tool_name: str, status: str,
                   arguments: dict[str, Any] | None = None, summary: str = "") -> None:
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        cursor.execute(
            """INSERT INTO ai_assistant_tool_audit
               (user_id,conversation_id,tool_name,status,arguments_json,result_summary,created_at)
               VALUES (%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6))""",
            (int(user_id), conversation_id, tool_name[:120], status[:40],
             json.dumps(arguments or {}, ensure_ascii=False, default=str)[:20000], summary[:1000]),
        )
        connection.commit()
    except Exception:
        if connection:
            connection.rollback()
        # Audit failure must not silently turn a successful write into a repeated write.
        # The primary action/operation itself remains authoritative.
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()
