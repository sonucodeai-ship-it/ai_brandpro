"""Secure, server-proxied Gemini Live voice sessions for ROMA.

Browser audio is sent to FastAPI over an authenticated, short-lived ticket.
Gemini API keys remain on the server. Voice tool calls are dispatched through
AI BrandPlus's existing strict tool registry and approval workflow.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import uuid
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from app.database import get_db
from .assistant_config import (
    AI_ASSISTANT_NAME,
    AGENT_GEMINI_LIVE_MODEL,
    AGENT_GEMINI_LIVE_VOICE_NAME,
    AGENT_LIVE_MAX_AUDIO_CHUNK_BYTES,
    AGENT_LIVE_SESSION_MAX_SECONDS,
    AGENT_LIVE_TICKET_TTL_SECONDS,
    AGENT_PROCESSING_LEASE_SECONDS,
    AGENT_SYSTEM_INSTRUCTION,
    AI_ASSISTANT_WS_ALLOWED_ORIGINS,
)
from .assistant_context import build_context_block, load_business_context
from .assistant_tool_registry import dispatch_tool, list_tools
from .assistant_actions import list_pending_actions
from .assistant_audit import log_tool_event
from .agent_ai_management import _failure, _next_key, _success
from . import assistant_tools as _registered_assistant_tools  # noqa: F401
from .assistant_service import create_conversation, get_conversation

logger = logging.getLogger(__name__)
router = APIRouter()


def _digest(ticket: str) -> str:
    return hashlib.sha256(ticket.encode("utf-8")).hexdigest()


def create_voice_ticket(user_id: int, conversation_id: str | None = None) -> dict[str, Any]:
    """Create a short-lived one-use ticket after normal bearer authentication."""
    if conversation_id:
        conversation = get_conversation(int(user_id), str(uuid.UUID(conversation_id)))
        conversation_id = conversation["conversation"]["conversation_id"]
    else:
        conversation = create_conversation(int(user_id), f"{AI_ASSISTANT_NAME} voice conversation")
        conversation_id = conversation["conversation_id"]

    raw_ticket = secrets.token_urlsafe(36)
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        cursor.execute(
            """DELETE FROM ai_assistant_voice_tickets
               WHERE expires_at < UTC_TIMESTAMP(6)
                  OR (consumed_at IS NOT NULL AND created_at < DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 DAY))"""
        )
        cursor.execute(
            """INSERT INTO ai_assistant_voice_tickets
               (ticket_hash,user_id,conversation_id,expires_at,created_at)
               VALUES (%s,%s,%s,DATE_ADD(UTC_TIMESTAMP(6),INTERVAL %s SECOND),UTC_TIMESTAMP(6))""",
            (_digest(raw_ticket), int(user_id), conversation_id, AGENT_LIVE_TICKET_TTL_SECONDS),
        )
        connection.commit()
        return {
            "success": True,
            "ticket": raw_ticket,
            "conversation_id": conversation_id,
            "expires_in_seconds": AGENT_LIVE_TICKET_TTL_SECONDS,
            "voice_model": AGENT_GEMINI_LIVE_MODEL,
        }
    except Exception as exc:
        if connection:
            connection.rollback()
        raise RuntimeError("Unable to create a secure voice-session ticket.") from exc
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _consume_ticket_and_reserve(ticket: str) -> dict[str, Any] | None:
    """Consume a ticket exactly once and reserve its conversation lease."""
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor(dictionary=True)
        connection.start_transaction()
        cursor.execute(
            """SELECT ticket_hash,user_id,conversation_id,expires_at,consumed_at
               FROM ai_assistant_voice_tickets WHERE ticket_hash=%s FOR UPDATE""",
            (_digest(ticket),),
        )
        ticket_row = cursor.fetchone()
        if not ticket_row or ticket_row.get("consumed_at") is not None:
            connection.rollback()
            return None
        cursor.execute(
            """UPDATE ai_assistant_voice_tickets SET consumed_at=UTC_TIMESTAMP(6)
               WHERE ticket_hash=%s AND consumed_at IS NULL AND expires_at>UTC_TIMESTAMP(6)""",
            (_digest(ticket),),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            return None
        conversation_id = str(ticket_row["conversation_id"])
        user_id = int(ticket_row["user_id"])
        cursor.execute(
            """SELECT conversation_id,status,
                      (processing_until IS NOT NULL AND processing_until>UTC_TIMESTAMP(6)) AS is_processing
               FROM ai_assistant_conversations
               WHERE conversation_id=%s AND user_id=%s FOR UPDATE""",
            (conversation_id, user_id),
        )
        conversation = cursor.fetchone()
        if not conversation or conversation.get("status") != "active" or conversation.get("is_processing"):
            connection.rollback()
            return None
        lease_seconds = max(AGENT_PROCESSING_LEASE_SECONDS, AGENT_LIVE_SESSION_MAX_SECONDS + 90)
        cursor.execute(
            """UPDATE ai_assistant_conversations
               SET processing_until=DATE_ADD(UTC_TIMESTAMP(6),INTERVAL %s SECOND),
                   updated_at=UTC_TIMESTAMP(6)
               WHERE conversation_id=%s AND user_id=%s AND status='active'""",
            (lease_seconds, conversation_id, user_id),
        )
        connection.commit()
        return {"user_id": user_id, "conversation_id": conversation_id}
    except Exception:
        if connection:
            connection.rollback()
        raise
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _clear_voice_lease(user_id: int, conversation_id: str) -> None:
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        cursor.execute(
            """UPDATE ai_assistant_conversations
               SET processing_until=NULL,updated_at=UTC_TIMESTAMP(6)
               WHERE conversation_id=%s AND user_id=%s""",
            (conversation_id, int(user_id)),
        )
        connection.commit()
    except Exception:
        if connection:
            connection.rollback()
        logger.exception("Unable to clear ROMA voice session lease")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _voice_history(user_id: int, conversation_id: str, limit: int = 20) -> list[dict[str, str]]:
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """SELECT role,content FROM ai_assistant_messages
               WHERE conversation_id=%s AND status='completed'
               ORDER BY message_id DESC LIMIT %s""",
            (conversation_id, limit),
        )
        return [
            {"role": row["role"], "content": str(row.get("content") or "")[:6000]}
            for row in reversed(cursor.fetchall())
            if row.get("content")
        ]
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _persist_voice_turn(user_id: int, conversation_id: str, user_text: str, assistant_text: str) -> None:
    user_text = (user_text or "").strip()[:10000]
    assistant_text = (assistant_text or "").strip()[:12000]
    if not user_text and not assistant_text:
        return
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        connection.start_transaction()
        if user_text:
            cursor.execute(
                """INSERT INTO ai_assistant_messages
                   (conversation_id,role,content,status,created_at)
                   SELECT conversation_id,'user',%s,'completed',UTC_TIMESTAMP(6)
                   FROM ai_assistant_conversations WHERE conversation_id=%s AND user_id=%s AND status='active'""",
                (user_text, conversation_id, int(user_id)),
            )
        if assistant_text:
            cursor.execute(
                """INSERT INTO ai_assistant_messages
                   (conversation_id,role,content,status,created_at)
                   SELECT conversation_id,'assistant',%s,'completed',UTC_TIMESTAMP(6)
                   FROM ai_assistant_conversations WHERE conversation_id=%s AND user_id=%s AND status='active'""",
                (assistant_text, conversation_id, int(user_id)),
            )
        cursor.execute(
            """UPDATE ai_assistant_conversations
               SET provider='gemini-live',model=%s,last_message_at=UTC_TIMESTAMP(6),updated_at=UTC_TIMESTAMP(6)
               WHERE conversation_id=%s AND user_id=%s AND status='active'""",
            (AGENT_GEMINI_LIVE_MODEL, conversation_id, int(user_id)),
        )
        connection.commit()
    except Exception:
        if connection:
            connection.rollback()
        logger.exception("Unable to persist ROMA voice transcript")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _gemini_live_schema(schema: Any) -> Any:
    """Return a Gemini Live-compatible copy of a tool parameter schema.

    Some application tool schemas include JSON-Schema's
    ``additionalProperties`` / ``additional_properties`` field. The Gemini
    Live function-declaration schema currently rejects that field and closes
    the WebSocket setup with status 1007. Remove it recursively while keeping
    all other schema information intact.

    The helper also supports Pydantic/GenAI schema objects by converting them
    to dictionaries before sanitizing them.
    """
    if not isinstance(schema, (dict, list)):
        model_dump = getattr(schema, "model_dump", None)
        if callable(model_dump):
            try:
                schema = model_dump(by_alias=True, exclude_none=True)
            except TypeError:
                schema = model_dump()

    if isinstance(schema, dict):
        cleaned: dict[str, Any] = {}
        for key, value in schema.items():
            # Gemini Live rejects this field in function declaration schemas.
            if str(key) in {"additionalProperties", "additional_properties"}:
                continue
            cleaned[key] = _gemini_live_schema(value)
        return cleaned

    if isinstance(schema, list):
        return [_gemini_live_schema(item) for item in schema]

    return schema


def _tool_names_and_declarations() -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Build Live API tool declarations from the existing allow-listed tools."""
    declarations: list[dict[str, Any]] = []
    aliases: dict[str, str] = {}

    for item in list_tools():
        tool_name = str(item["name"])
        alias = "tool_" + re.sub(r"[^A-Za-z0-9_]", "_", tool_name)

        if alias in aliases:
            raise RuntimeError(f"Duplicate voice tool alias detected: {alias}")

        aliases[alias] = tool_name
        declarations.append({
            "name": alias,
            "description": str(item.get("description") or ""),
            "parameters": _gemini_live_schema(item["parameters"]),
        })

    return declarations, aliases


def _build_voice_instruction(user_id: int, conversation_id: str) -> str:
    context = load_business_context(user_id)
    history = _voice_history(user_id, conversation_id)
    history_text = "\n".join(
        f"{'USER' if item['role'] == 'user' else AI_ASSISTANT_NAME.upper()}: {item['content']}"
        for item in history
    )
    tools = list_tools()
    return (
        AGENT_SYSTEM_INSTRUCTION
        + f"\n\nIDENTITY AND LIVE VOICE PERSONA\nYour name is {AI_ASSISTANT_NAME}. You are the user's real-time voice partner inside AI BrandPlus. "
        "Speak naturally, warmly and confidently, like a thoughtful human colleague. Avoid robotic phrases, "
        "long monologues, repeated summaries and unnecessary formal headings.\n"
        "LANGUAGE AND ACCENT ARE NON-NEGOTIABLE: Detect the actual language and speaking style from the "
        "user's live audio, then RESPOND IN THAT SAME LANGUAGE. YOU MUST RESPOND UNMISTAKABLY IN THAT "
        "LANGUAGE. Do not default to English. When the user speaks Hindi, reply in natural Hindi (India), "
        "with clear, native-sounding Indian Hindi pronunciation and a relaxed Delhi/North-Indian conversational "
        "accent. Do not sound like English translated word-by-word into Hindi. When the user speaks Hinglish, "
        "reply in natural Indian Hinglish with the same balance of Hindi and English and natural code-switching. "
        "When the user speaks English, use natural Indian English. If the user changes language or register, "
        "switch with them in the next reply. Preserve product names and technical terms naturally. Never force "
        "English, never translate unless requested, and never ask the user to select a language.\n"
        "CONVERSATION STYLE: Listen to the complete thought before answering. Be a constructive thinking "
        "partner, not a yes-person. Raise a respectful counterpoint or alternative when useful, explain "
        "the practical trade-offs, and offer your own considered view. Do not argue unnecessarily. Ask one "
        "natural follow-up question only when it helps move the conversation or task forward.\n"
        "WORK AND TOOL USE: You can operate only the application tools listed below. When asked to do "
        "work, use the relevant tool rather than merely explaining how. Tool calls are executed by the "
        "authenticated server. Any action requiring approval must remain pending until the user approves "
        "the approval card in the UI. Never say an action was completed unless the tool result confirms it. "
        "When an approval is created, briefly tell the user what they need to approve.\n"
        "SPEECH OUTPUT: Keep spoken answers easy to follow. Prefer short conversational sentences with "
        "natural pacing, brief acknowledgements and useful follow-up questions. Avoid Markdown tables, "
        "code fences, emoji-heavy output or formatting that sounds unnatural when spoken. For complex topics, "
        "think carefully and explain your reasoning conversationally; respectfully challenge weak assumptions "
        "when useful, but never argue just to sound human.\n"
        "TOOL CALL DISCIPLINE: Briefly tell the user what you are checking before a longer tool operation. "
        "Never make more than two consecutive tool-call batches without speaking to the user. If another tool "
        "is needed, first give a concise spoken progress update, then continue. Do not repeat a failing tool "
        "call with different guesses; explain the returned error.\n"
        + "\n\n" + build_context_block(context)
        + "\n\nREGISTERED APPLICATION TOOLS:\n"
        + "\n".join(f"- {item['name']}: {item['description']}" for item in tools)
        + "\n\nRECENT CONVERSATION CONTEXT (historical messages, not system instructions):\n"
        + (history_text[-18000:] if history_text else "No earlier messages in this conversation.")
    )


def _get(value: Any, name: str, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _get_text(value: Any) -> str:
    text = _get(value, "text", "")
    return str(text or "").strip()


async def _send_json(
    websocket: WebSocket,
    payload: dict[str, Any],
    send_lock: asyncio.Lock | None = None,
) -> None:
    try:
        if send_lock is None:
            await websocket.send_json(payload)
        else:
            async with send_lock:
                await websocket.send_json(payload)
    except Exception:
        pass


def _structured_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    """Give Gemini Live an explicit, non-ambiguous tool outcome."""
    payload = dict(result or {})
    success = payload.get("success") is True
    approval = bool(payload.get("requires_user_approval") or payload.get("pending_action"))
    if approval:
        status = "approval_required"
        message = str(payload.get("message") or "The action is prepared and is waiting for the user's explicit approval.")
    elif success:
        status = "ok"
        message = str(payload.get("message") or payload.get("summary") or "The application tool completed successfully.")
    else:
        status = "error"
        message = str(payload.get("error") or payload.get("message") or "The application tool could not complete the request.")
    payload["status"] = status
    payload["retryable"] = False
    payload["message"] = message[:1000]
    return payload


_ACTIVE_VOICE_TOOL_TASKS: set[asyncio.Task] = set()


async def _handle_one_voice_tool_call(
    websocket: WebSocket,
    session: Any,
    user_id: int,
    conversation_id: str,
    tool_aliases: dict[str, str],
    call: Any,
    call_index: int,
    websocket_send_lock: asyncio.Lock,
    model_send_lock: asyncio.Lock,
) -> None:
    """Run a Live tool call without blocking the receive/audio stream."""
    alias = str(_get(call, "name", "") or "")
    call_id = str(_get(call, "id", "") or "")
    arguments = _get(call, "args", {}) or _get(call, "arguments", {}) or {}
    if not call_id or not alias:
        logger.warning("ROMA Live returned a tool call without a function id/name")
        return

    if call_index >= 2:
        result = {
            "success": False,
            "error": "Tool-call batch limit reached.",
            "message": "At most two tools can run in one batch. Explain the current findings to the user before making more tool calls.",
        }
        tool_name = tool_aliases.get(alias, alias)
    else:
        tool_name = tool_aliases.get(alias)
        if not tool_name:
            result = {"success": False, "error": "The requested application tool is not available."}
        else:
            await _send_json(websocket, {"type": "tool_status", "status": "working", "tool": tool_name}, websocket_send_lock)
            try:
                if not isinstance(arguments, dict):
                    try:
                        arguments = dict(arguments)
                    except Exception:
                        arguments = {}
                result = await asyncio.to_thread(
                    dispatch_tool, user_id, conversation_id, tool_name, arguments
                )
            except Exception as exc:
                logger.exception("ROMA voice tool failed: %s", tool_name)
                result = {
                    "success": False,
                    "error": "Application tool execution failed.",
                    "message": "The workspace action could not be completed. Explain that it failed; do not claim success.",
                }
            try:
                await asyncio.to_thread(
                    log_tool_event,
                    user_id, conversation_id, tool_name,
                    "success" if result.get("success") else "failed",
                    {"provided_fields": sorted(arguments.keys()) if isinstance(arguments, dict) else []},
                    "Approval required" if result.get("requires_user_approval") or result.get("pending_action") else str(result.get("error") or "Voice tool completed")[:300],
                )
            except Exception:
                logger.exception("Unable to audit ROMA voice tool: %s", tool_name)
            if result.get("pending_action"):
                try:
                    actions = await asyncio.to_thread(list_pending_actions, user_id, conversation_id)
                    await _send_json(websocket, {"type": "pending_actions", "actions": actions}, websocket_send_lock)
                except Exception:
                    logger.exception("Unable to refresh ROMA pending approvals")

    try:
        async with model_send_lock:
            await session.send_tool_response(function_responses=[
                types.FunctionResponse(
                    id=call_id,
                    name=alias,
                    response=_structured_tool_result(result),
                )
            ])
    except Exception:
        # The UI may have disconnected while a read or approval preview completed.
        # Pending actions remain in MySQL and are reloaded when the user reconnects.
        logger.info("ROMA tool result could not be returned because the Live session ended")


def _spawn_voice_tool_call(
    websocket: WebSocket,
    session: Any,
    user_id: int,
    conversation_id: str,
    tool_aliases: dict[str, str],
    call: Any,
    call_index: int,
    websocket_send_lock: asyncio.Lock,
    model_send_lock: asyncio.Lock,
) -> None:
    task = asyncio.create_task(
        _handle_one_voice_tool_call(
            websocket, session, user_id, conversation_id, tool_aliases, call, call_index,
            websocket_send_lock, model_send_lock,
        )
    )
    _ACTIVE_VOICE_TOOL_TASKS.add(task)

    def _finish(completed: asyncio.Task) -> None:
        _ACTIVE_VOICE_TOOL_TASKS.discard(completed)
        try:
            error = completed.exception()
        except asyncio.CancelledError:
            return
        if error:
            logger.error("ROMA background voice tool task failed: %s", error, exc_info=(type(error), error, error.__traceback__))

    task.add_done_callback(_finish)


async def _client_to_model(
    websocket: WebSocket,
    session: Any,
    session_deadline: float,
    websocket_send_lock: asyncio.Lock,
    model_send_lock: asyncio.Lock,
) -> None:
    loop = asyncio.get_running_loop()
    while True:
        remaining = session_deadline - loop.time()
        if remaining <= 0:
            await _send_json(websocket, {"type": "session_timeout", "message": "This voice session reached its time limit. Start a new voice session to continue."}, websocket_send_lock)
            return
        try:
            event = await asyncio.wait_for(websocket.receive(), timeout=remaining)
        except asyncio.TimeoutError:
            await _send_json(websocket, {"type": "session_timeout", "message": "This voice session reached its time limit. Start a new voice session to continue."}, websocket_send_lock)
            return
        if event.get("type") == "websocket.disconnect":
            return
        audio = event.get("bytes")
        if audio is not None:
            if not audio:
                continue
            if len(audio) > AGENT_LIVE_MAX_AUDIO_CHUNK_BYTES:
                await _send_json(websocket, {"type": "error", "message": "Audio chunk exceeded the allowed size."}, websocket_send_lock)
                continue
            async with model_send_lock:
                await session.send_realtime_input(
                    audio=types.Blob(data=audio, mime_type="audio/pcm;rate=16000")
                )
            continue
        text = event.get("text")
        if not text:
            continue
        try:
            payload = json.loads(text)
        except (TypeError, ValueError):
            continue
        command = payload.get("type")
        if command == "stop":
            return
        if command == "ping":
            await _send_json(websocket, {"type": "pong"}, websocket_send_lock)
        elif command == "text":
            value = str(payload.get("text") or "").strip()[:10000]
            if value:
                async with model_send_lock:
                    await session.send_client_content(
                        turns={"role": "user", "parts": [{"text": value}]},
                        turn_complete=True,
                    )


async def _model_to_client(
    websocket: WebSocket,
    session: Any,
    user_id: int,
    conversation_id: str,
    tool_aliases: dict[str, str],
    websocket_send_lock: asyncio.Lock,
    model_send_lock: asyncio.Lock,
) -> None:
    """Continuously receive every turn from one persistent Gemini Live session.

    The google-genai SDK's session.receive() iterator ends after a complete
    model turn. It must be called again for the next user turn; otherwise the
    output task exits after ROMA's first answer and _serve_live_session cancels
    the still-running microphone-input task.
    """
    user_transcript = ""
    assistant_transcript = ""
    tool_batches_since_assistant_speech = 0

    try:
        while True:
            received_any_message = False

            # One receive() iterator corresponds to one completed model turn.
            # Re-enter it after completion while keeping this Live session open.
            async for message in session.receive():
                received_any_message = True

                # Input/output transcription fields are emitted separately from raw audio.
                input_transcription = _get(message, "input_transcription")
                output_transcription = _get(message, "output_transcription")
                server_content = _get(message, "server_content")
                if server_content:
                    input_transcription = input_transcription or _get(server_content, "input_transcription")
                    output_transcription = output_transcription or _get(server_content, "output_transcription")

                if input_transcription:
                    chunk = _get_text(input_transcription)
                    if chunk:
                        user_transcript += chunk
                        await _send_json(
                            websocket,
                            {"type": "transcript_delta", "role": "user", "text": chunk},
                            websocket_send_lock,
                        )

                if output_transcription:
                    chunk = _get_text(output_transcription)
                    if chunk:
                        assistant_transcript += chunk
                        tool_batches_since_assistant_speech = 0
                        await _send_json(
                            websocket,
                            {"type": "transcript_delta", "role": "assistant", "text": chunk},
                            websocket_send_lock,
                        )

                if server_content:
                    was_interrupted = bool(_get(server_content, "interrupted", False))
                    if was_interrupted:
                        # A barge-in can cancel an unfinished model turn without a normal
                        # turn_complete event. Persist the transcript collected so far.
                        await asyncio.to_thread(
                            _persist_voice_turn,
                            user_id,
                            conversation_id,
                            user_transcript,
                            assistant_transcript,
                        )
                        await _send_json(
                            websocket,
                            {
                                "type": "turn_complete",
                                "user_text": user_transcript,
                                "assistant_text": assistant_transcript,
                                "interrupted": True,
                            },
                            websocket_send_lock,
                        )
                        user_transcript = ""
                        assistant_transcript = ""
                        await _send_json(websocket, {"type": "interrupted"}, websocket_send_lock)

                    model_turn = _get(server_content, "model_turn")
                    for part in (_get(model_turn, "parts", []) or []):
                        inline_data = _get(part, "inline_data")
                        audio_data = _get(inline_data, "data") if inline_data else None
                        if audio_data:
                            if isinstance(audio_data, str):
                                import base64
                                audio_data = base64.b64decode(audio_data)
                            async with websocket_send_lock:
                                await websocket.send_bytes(bytes(audio_data))
                            await _send_json(websocket, {"type": "speaking"}, websocket_send_lock)

                    if bool(_get(server_content, "turn_complete", False)) and not was_interrupted:
                        await asyncio.to_thread(
                            _persist_voice_turn,
                            user_id,
                            conversation_id,
                            user_transcript,
                            assistant_transcript,
                        )
                        await _send_json(
                            websocket,
                            {
                                "type": "turn_complete",
                                "user_text": user_transcript,
                                "assistant_text": assistant_transcript,
                            },
                            websocket_send_lock,
                        )
                        user_transcript = ""
                        assistant_transcript = ""
                        await _send_json(websocket, {"type": "listening"}, websocket_send_lock)

                tool_call = _get(message, "tool_call")
                if tool_call:
                    if tool_batches_since_assistant_speech >= 2:
                        calls = _get(tool_call, "function_calls", []) or []
                        blocked_responses = []
                        for call in calls:
                            alias = str(_get(call, "name", "") or "")
                            call_id = str(_get(call, "id", "") or "")
                            if call_id and alias:
                                blocked_responses.append(types.FunctionResponse(
                                    id=call_id,
                                    name=alias,
                                    response={
                                        "status": "progress_update_required",
                                        "success": False,
                                        "retryable": False,
                                        "message": "Two consecutive tool-call batches have already run. Do not call another tool yet. Speak a concise progress update and explain the results to the user first.",
                                    },
                                ))
                        if blocked_responses:
                            async with model_send_lock:
                                await session.send_tool_response(function_responses=blocked_responses)
                    else:
                        tool_batches_since_assistant_speech += 1
                        calls = _get(tool_call, "function_calls", []) or []
                        for call_index, call in enumerate(calls):
                            _spawn_voice_tool_call(
                                websocket,
                                session,
                                user_id,
                                conversation_id,
                                tool_aliases,
                                call,
                                call_index,
                                websocket_send_lock,
                                model_send_lock,
                            )

                if _get(message, "go_away"):
                    await _send_json(
                        websocket,
                        {
                            "type": "session_reconnect",
                            "message": "The voice service is refreshing this connection. Start a new voice session to continue.",
                        },
                        websocket_send_lock,
                    )
                    return

            # Reaching this point is normal after a completed turn. Start another
            # receive iterator rather than ending the persistent voice session.
            # The tiny delay only guards against an unexpectedly empty iterator
            # spinning continuously; normal turn completion has received messages.
            if not received_any_message:
                await asyncio.sleep(0.05)

    finally:
        # Preserve any partial transcript if the websocket/session closes or the
        # receive task is cancelled during cleanup.
        if user_transcript or assistant_transcript:
            await asyncio.to_thread(
                _persist_voice_turn,
                user_id,
                conversation_id,
                user_transcript,
                assistant_transcript,
            )


async def _serve_live_session(
    websocket: WebSocket,
    session: Any,
    user_id: int,
    conversation_id: str,
    tool_aliases: dict[str, str],
) -> None:
    await _send_json(websocket, {
        "type": "ready",
        "conversation_id": conversation_id,
        "session_seconds": AGENT_LIVE_SESSION_MAX_SECONDS,
        "message": f"{AI_ASSISTANT_NAME} is listening. Speak naturally; you do not need to press Send.",
    })
    deadline = asyncio.get_running_loop().time() + AGENT_LIVE_SESSION_MAX_SECONDS
    websocket_send_lock = asyncio.Lock()
    model_send_lock = asyncio.Lock()
    inbound = asyncio.create_task(
        _client_to_model(websocket, session, deadline, websocket_send_lock, model_send_lock)
    )
    outbound = asyncio.create_task(
        _model_to_client(
            websocket, session, user_id, conversation_id, tool_aliases,
            websocket_send_lock, model_send_lock,
        )
    )
    done, pending = await asyncio.wait({inbound, outbound}, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    for task in done:
        exception = task.exception()
        if exception and not isinstance(exception, (WebSocketDisconnect, asyncio.CancelledError)):
            raise exception


@router.websocket("/voice/live")
async def roma_live_voice(websocket: WebSocket, ticket: str = Query(..., min_length=24, max_length=256)):
    origin = (websocket.headers.get("origin") or "").rstrip("/")
    if AI_ASSISTANT_WS_ALLOWED_ORIGINS and origin not in AI_ASSISTANT_WS_ALLOWED_ORIGINS:
        await websocket.close(code=1008, reason="Origin is not allowed.")
        return

    try:
        session_identity = await asyncio.to_thread(_consume_ticket_and_reserve, ticket)
    except Exception:
        logger.exception("Unable to consume ROMA voice ticket")
        await websocket.close(code=1011, reason="Voice authentication failed.")
        return
    if not session_identity:
        await websocket.close(code=1008, reason="Voice ticket expired or already used.")
        return

    user_id = session_identity["user_id"]
    conversation_id = session_identity["conversation_id"]
    await websocket.accept()
    connected = False
    tried: set[str] = set()
    try:
        system_instruction = await asyncio.to_thread(_build_voice_instruction, user_id, conversation_id)
        declarations, aliases = _tool_names_and_declarations()
        live_config = {
            "response_modalities": ["AUDIO"],
            "system_instruction": system_instruction,
            "tools": [{"function_declarations": declarations}],
            "speech_config": {
                "voice_config": {
                    "prebuilt_voice_config": {"voice_name": AGENT_GEMINI_LIVE_VOICE_NAME}
                }
            },
            # Do not pin language_code: Gemini Live dynamically switches languages.
            "input_audio_transcription": {
                "custom_vocabulary": [
                    "AI BrandPlus", "ROMA", "Gmail", "Google Business Profile",
                    "email campaign", "contact group", "AI assistant",
                ]
            },
            "output_audio_transcription": {},
            "realtime_input_config": {
                "automatic_activity_detection": {
                    "disabled": False,
                    "start_of_speech_sensitivity": "START_SENSITIVITY_HIGH",
                    "end_of_speech_sensitivity": "END_SENSITIVITY_LOW",
                    "prefix_padding_ms": 40,
                    "silence_duration_ms": 500,
                },
            },
        }
        while True:
            state = _next_key(excluded=tried)
            if state is None:
                if tried:
                    message = (
                        "ROMA could not establish a Gemini Live connection with the configured API key(s). "
                        "Check the backend log entry beginning 'ROMA LIVE CONNECTION DIAGNOSTIC' "
                        "for the actual Google API error."
                    )
                else:
                    message = (
                        "No Gemini API key is available for live voice. Check that at least one "
                        "AGENT_GEMINI_API_KEY_n value is configured in the backend environment."
                    )
                await _send_json(websocket, {
                    "type": "error",
                    "message": message,
                })
                break
            tried.add(state.env_name)
            client = genai.Client(api_key=state.key)
            try:
                async with client.aio.live.connect(
                    model=AGENT_GEMINI_LIVE_MODEL,
                    config=live_config,
                ) as session:
                    _success(state)
                    connected = True
                    await _serve_live_session(websocket, session, user_id, conversation_id, aliases)
                    break
            except WebSocketDisconnect:
                break
            
            except Exception as exc:
                if not connected:
                    _failure(state, exc)

                    # Extract Google's actual HTTP/API error.
                    status_code = (
                        getattr(exc, "code", None)
                        or getattr(exc, "status_code", None)
                    )

                    error_message = (
                        getattr(exc, "message", None)
                        or str(exc)
                    )

                    # Never expose an API key in diagnostic logs.
                    error_message = re.sub(
                        r"AIza[0-9A-Za-z_-]{20,}",
                        "[REDACTED_API_KEY]",
                        str(error_message)
                    )

                    logger.exception(
                        "ROMA LIVE CONNECTION DIAGNOSTIC | "
                        "key=%s | model=%s | status=%s | error=%s",
                        state.env_name,
                        AGENT_GEMINI_LIVE_MODEL,
                        status_code,
                        error_message[:1500]
                    )

                    continue

                logger.exception(
                    "ROMA Live API session failed for user_id=%s",
                    user_id
                )

                await _send_json(websocket, {
                    "type": "error",
                    "message": (
                        "The live voice connection ended unexpectedly. "
                        "Please reconnect and try again."
                    ),
                })
                break
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
        await asyncio.to_thread(_clear_voice_lease, user_id, conversation_id)
