"""Persistent conversational and tool-orchestration application service."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from app.database import get_db
from .assistant_actions import list_pending_actions
from .assistant_audit import log_tool_event
from .assistant_config import (
    AGENT_CONTEXT_MESSAGE_LIMIT, AGENT_MAX_MESSAGE_CHARS,
    AGENT_PROCESSING_LEASE_SECONDS, AGENT_CONVERSATION_TITLE_CHARS,
    AGENT_GEMINI_MODEL, AGENT_SYSTEM_INSTRUCTION, AI_ASSISTANT_NAME,
)
from .assistant_context import load_business_context, build_context_block
from .assistant_tool_registry import dispatch_tool, gemini_tool_definitions, list_tools
from .agent_ai_management import run_agent_turn

# Importing this module registers the currently implemented business/campaign tools.
from . import assistant_tools as _registered_assistant_tools  # noqa: F401

logger = logging.getLogger(__name__)


def _cursor(connection):
    return connection.cursor(dictionary=True)


def _serialize_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.isoformat(sep=" ")
    return value.isoformat()


def _conversation_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "conversation_id": str(row["conversation_id"]),
        "title": row["title"],
        "status": row["status"],
        "created_at": _serialize_datetime(row.get("created_at")),
        "updated_at": _serialize_datetime(row.get("updated_at")),
        "last_message_at": _serialize_datetime(row.get("last_message_at")),
    }


def _message_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "message_id": int(row["message_id"]),
        "role": row["role"],
        "content": row["content"],
        "status": row["status"],
        "created_at": _serialize_datetime(row.get("created_at")),
    }


def create_conversation(user_id: int, title: str | None = None) -> dict[str, Any]:
    conversation_id = str(uuid.uuid4())
    cleaned_title = (title or "New conversation").strip()[:160] or "New conversation"
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        cursor.execute(
            """INSERT INTO ai_assistant_conversations
               (conversation_id,user_id,title,status,provider,model,created_at,updated_at,last_message_at)
               VALUES (%s,%s,%s,'active','gemini',%s,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))""",
            (conversation_id, int(user_id), cleaned_title, AGENT_GEMINI_MODEL),
        )
        connection.commit()
        return {"conversation_id": conversation_id, "title": cleaned_title, "status": "active",
                "created_at": None, "updated_at": None, "last_message_at": None}
    except Exception as exc:
        if connection:
            connection.rollback()
        raise RuntimeError("Unable to create assistant conversation.") from exc
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def list_conversations(user_id: int, limit: int = 30, offset: int = 0) -> list[dict[str, Any]]:
    connection = cursor = None
    try:
        connection = get_db(); cursor = _cursor(connection)
        cursor.execute(
            """SELECT conversation_id,title,status,created_at,updated_at,last_message_at
               FROM ai_assistant_conversations WHERE user_id=%s AND status='active'
               ORDER BY COALESCE(last_message_at,created_at) DESC LIMIT %s OFFSET %s""",
            (int(user_id), limit, offset),
        )
        return [_conversation_dict(row) for row in cursor.fetchall()]
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def get_conversation(user_id: int, conversation_id: str, message_limit: int = 100) -> dict[str, Any]:
    connection = cursor = None
    try:
        connection = get_db(); cursor = _cursor(connection)
        cursor.execute(
            """SELECT conversation_id,title,status,created_at,updated_at,last_message_at
               FROM ai_assistant_conversations
               WHERE conversation_id=%s AND user_id=%s AND status='active' LIMIT 1""",
            (conversation_id, int(user_id)),
        )
        conversation = cursor.fetchone()
        if not conversation:
            raise HTTPException(status_code=404, detail="Assistant conversation not found.")
        cursor.execute(
            """SELECT message_id,role,content,status,created_at FROM ai_assistant_messages
               WHERE conversation_id=%s AND status IN ('completed','failed')
               ORDER BY message_id DESC LIMIT %s""",
            (conversation_id, message_limit),
        )
        messages = list(reversed(cursor.fetchall()))
        return {"conversation": _conversation_dict(conversation), "messages": [_message_dict(row) for row in messages]}
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def archive_conversation(user_id: int, conversation_id: str) -> None:
    connection = cursor = None
    try:
        connection = get_db(); cursor = connection.cursor()
        cursor.execute(
            """UPDATE ai_assistant_conversations SET status='archived',updated_at=UTC_TIMESTAMP(6),
               processing_until=NULL WHERE conversation_id=%s AND user_id=%s AND status='active'""",
            (conversation_id, int(user_id)),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Assistant conversation not found.")
        # Unapproved actions from an archived conversation are invalidated.
        cursor.execute(
            """UPDATE ai_assistant_actions SET status='rejected',completed_at=UTC_TIMESTAMP(6),
               updated_at=UTC_TIMESTAMP(6) WHERE conversation_id=%s AND user_id=%s AND status='pending_approval'""",
            (conversation_id, int(user_id)),
        )
        connection.commit()
    except HTTPException:
        if connection:
            connection.rollback()
        raise
    except Exception as exc:
        if connection:
            connection.rollback()
        raise RuntimeError("Unable to archive assistant conversation.") from exc
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _tool_dispatcher(user_id: int, conversation_id: str):
    def dispatch(name: str, arguments: Any) -> dict[str, Any]:
        result = dispatch_tool(user_id, conversation_id, name, arguments)
        # Do not copy message bodies or arbitrary customer data into the audit table.
        safe_arguments = {"provided_fields": sorted(arguments.keys())} if isinstance(arguments, dict) else {}
        log_tool_event(
            user_id, conversation_id, name,
            "success" if result.get("success") else "failed",
            safe_arguments,
            "Approval required" if result.get("requires_user_approval") else str(result.get("error") or "Tool completed")[:300],
        )
        return result
    return dispatch


def chat(user_id: int, conversation_id: str | None, message: str) -> dict[str, Any]:
    message = (message or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message cannot be empty.")
    if len(message) > AGENT_MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail="Message exceeds the maximum allowed length.")
    if not conversation_id:
        conversation = create_conversation(user_id, message[:AGENT_CONVERSATION_TITLE_CHARS])
        conversation_id = conversation["conversation_id"]

    connection = cursor = None
    user_message_id = None
    previous_interaction_id = None
    provider_key_name = None
    history: list[dict[str, str]] = []
    try:
        connection = get_db(); cursor = _cursor(connection)
        connection.start_transaction()
        cursor.execute(
            """SELECT conversation_id,provider_interaction_id,provider_key_name,
                      (processing_until IS NOT NULL AND processing_until>UTC_TIMESTAMP(6)) AS is_processing
               FROM ai_assistant_conversations
               WHERE conversation_id=%s AND user_id=%s AND status='active' FOR UPDATE""",
            (conversation_id, int(user_id)),
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Assistant conversation not found.")
        if row.get("is_processing"):
            raise HTTPException(status_code=409, detail="This conversation is already processing another message.")
        cursor.execute(
            "UPDATE ai_assistant_messages SET status='failed' WHERE conversation_id=%s AND status='pending'",
            (conversation_id,),
        )
        previous_interaction_id = row.get("provider_interaction_id")
        provider_key_name = row.get("provider_key_name")
        cursor.execute(
            """SELECT role,content FROM ai_assistant_messages WHERE conversation_id=%s AND status='completed'
               ORDER BY message_id DESC LIMIT %s""",
            (conversation_id, AGENT_CONTEXT_MESSAGE_LIMIT),
        )
        history = list(reversed(cursor.fetchall()))
        cursor.execute(
            """INSERT INTO ai_assistant_messages (conversation_id,role,content,status,created_at)
               VALUES (%s,'user',%s,'pending',UTC_TIMESTAMP(6))""",
            (conversation_id, message),
        )
        user_message_id = int(cursor.lastrowid)
        cursor.execute(
            """UPDATE ai_assistant_conversations
               SET processing_until=DATE_ADD(UTC_TIMESTAMP(6),INTERVAL %s SECOND),
                   updated_at=UTC_TIMESTAMP(6),last_message_at=UTC_TIMESTAMP(6)
               WHERE conversation_id=%s AND user_id=%s""",
            (AGENT_PROCESSING_LEASE_SECONDS, conversation_id, int(user_id)),
        )
        connection.commit()
    except HTTPException:
        if connection:
            connection.rollback()
        raise
    except Exception as exc:
        if connection:
            connection.rollback()
        raise RuntimeError("Unable to reserve assistant conversation.") from exc
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()
    # The conversation reservation connection is closed; do not reuse it in error handling.
    connection = cursor = None

    try:
        business_context = load_business_context(user_id)
        identity_instruction = (
            f"IDENTITY\nYour name is {AI_ASSISTANT_NAME}. You are the conversational AI assistant "
            "inside AI BrandPlus. Introduce yourself using this configured name when it is natural. "
            "Speak naturally and directly to the user; do not refer to yourself as a generic system."
        )
        persona_instruction = (
            "\n\nCONVERSATIONAL PERSONA\n"
            "Be a natural, thoughtful human-like conversational partner. Engage warmly and directly, "
            "remember the context of the discussion, and move naturally between brainstorming, "
            "constructive disagreement, reasoning and doing work. When the user shares a plan or "
            "opinion, do not agree automatically: respectfully point out weak assumptions, useful "
            "counterarguments and trade-offs when they genuinely matter. Do not force debate headings "
            "or argue for the sake of arguing. Match the user's language, script and register. "
            "If the user speaks Hindi, respond in natural Hindi; if they speak Hinglish, reply naturally "
            "in Hinglish. Do not translate into English unless asked. Keep the tone friendly, clear and "
            "spoken rather than formal or robotic. For application work, use the same registered tools "
            "and approval workflow; never claim an action is complete unless the tool confirms it."
        )
        system_instruction = (
            AGENT_SYSTEM_INSTRUCTION
            + "\n\n" + identity_instruction
            + persona_instruction
            + "\n\n" + build_context_block(business_context)
            + "\n\nAVAILABLE APPLICATION TOOLS:\n"
            + "\n".join(f"- {item['name']}: {item['description']}" for item in list_tools())
            + "\nOnly these tools are currently available in this deployment."
        )
        tool_definitions = gemini_tool_definitions()
        result = run_agent_turn(
            message=message,
            history=history,
            previous_interaction_id=previous_interaction_id,
            provider_key_name=provider_key_name,
            system_instruction=system_instruction,
            tools=tool_definitions,
            tool_dispatcher=_tool_dispatcher(user_id, conversation_id),
        )

        connection = get_db(); cursor = _cursor(connection)
        connection.start_transaction()
        cursor.execute(
            """UPDATE ai_assistant_messages SET status='completed'
               WHERE message_id=%s AND conversation_id=%s AND role='user'""",
            (user_message_id, conversation_id),
        )
        cursor.execute(
            """INSERT INTO ai_assistant_messages
               (conversation_id,role,content,status,provider_interaction_id,created_at)
               VALUES (%s,'assistant',%s,'completed',%s,UTC_TIMESTAMP(6))""",
            (conversation_id, result.text, result.interaction_id),
        )
        assistant_message_id = int(cursor.lastrowid)
        cursor.execute(
            """UPDATE ai_assistant_conversations SET provider=%s,model=%s,
               provider_interaction_id=%s,provider_key_name=%s,processing_until=NULL,
               updated_at=UTC_TIMESTAMP(6),last_message_at=UTC_TIMESTAMP(6),
               title=CASE WHEN title='New conversation' THEN %s ELSE title END
               WHERE conversation_id=%s AND user_id=%s""",
            (result.provider, result.model, result.interaction_id, result.key_name,
             message[:AGENT_CONVERSATION_TITLE_CHARS], conversation_id, int(user_id)),
        )
        connection.commit()
        pending = list_pending_actions(user_id, conversation_id)
        return {
            "success": True,
            "conversation_id": conversation_id,
            "message": {"message_id": assistant_message_id, "role": "assistant", "content": result.text,
                        "status": "completed", "created_at": None},
            "provider": result.provider,
            "model": result.model,
            "context_replayed": result.used_history_replay,
            "context": {
                "account_configured": bool(business_context.get("account_configured")),
                "account_profile": business_context.get("account_profile") or {},
                "business_profile_configured": bool(business_context.get("profile_configured")),
                "business_name": (business_context.get("business_profile") or {}).get("business_name"),
            },
            "tool_events": result.tool_events,
            "pending_actions": pending,
        }
    except Exception as exc:
        logger.exception("AI assistant turn failed for user_id=%s conversation_id=%s", int(user_id), conversation_id)
        if connection:
            try:
                connection.rollback()
            except Exception:
                pass
        cleanup_connection = cleanup_cursor = None
        try:
            cleanup_connection = get_db(); cleanup_cursor = cleanup_connection.cursor()
            cleanup_cursor.execute(
                "UPDATE ai_assistant_messages SET status='failed' WHERE message_id=%s AND conversation_id=%s",
                (user_message_id, conversation_id),
            )
            cleanup_cursor.execute(
                "UPDATE ai_assistant_conversations SET processing_until=NULL,updated_at=UTC_TIMESTAMP(6) WHERE conversation_id=%s AND user_id=%s",
                (conversation_id, int(user_id)),
            )
            cleanup_connection.commit()
        except Exception:
            if cleanup_connection:
                cleanup_connection.rollback()
        finally:
            if cleanup_cursor:
                cleanup_cursor.close()
            if cleanup_connection:
                cleanup_connection.close()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=503, detail=str(exc)[:500] if "tool step" in str(exc) else "The AI assistant is temporarily unavailable. Please try again. ") from exc
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()
