"""Authenticated API routes for the AI BrandPlus platform assistant."""
from __future__ import annotations
import logging
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth import get_current_user_id
from .assistant_config import AGENT_MAX_MESSAGE_CHARS, AI_ASSISTANT_NAME
from .assistant_actions import approve_action, list_pending_actions, reject_action
from .assistant_audit import log_tool_event
from .assistant_context import load_business_context
from .assistant_schemas import (
    AssistantChatRequest, AssistantChatResponse, AssistantVoiceSessionRequest, ConversationCreateRequest,
    ConversationDetailResponse, ConversationResponse,
)
from .assistant_service import chat, create_conversation, get_conversation, list_conversations, archive_conversation
from .assistant_tool_registry import list_tools
from .agent_ai_management import get_assistant_ai_status
from .assistant_voice import router as assistant_voice_router, create_voice_ticket
from . import assistant_tools as _assistant_tools  # ensure deterministic tool registration

router = APIRouter(prefix="/api/ai-assistant", tags=["AI Assistant"])
router.include_router(assistant_voice_router)
logger = logging.getLogger(__name__)


def _audit_approval(user_id: int, action_id: str, tool_name: str, status: str, message: str) -> None:
    """Best-effort audit after the action result is already committed."""
    db = cursor = None
    try:
        from app.database import get_db
        db = get_db(); cursor = db.cursor()
        cursor.execute("SELECT conversation_id FROM ai_assistant_actions WHERE action_id=%s AND user_id=%s", (action_id, int(user_id)))
        row = cursor.fetchone()
        if row:
            log_tool_event(user_id, str(row[0]), tool_name, status, {"action_id": action_id}, message[:300])
    except Exception:
        logger.exception("Unable to write assistant approval audit for user_id=%s", int(user_id))
    finally:
        if cursor: cursor.close()
        if db: db.close()


def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail="Invalid ID.") from exc


@router.get("/status")
def assistant_status(user_id: int = Depends(get_current_user_id)):
    status = get_assistant_ai_status()
    return {"success": True, "assistant_name": AI_ASSISTANT_NAME, "assistant": status, "tools": len(list_tools()),
            "capabilities": ["account_profile", "business_profile", "business_staff", "email_campaigns", "contacts", "contact_groups", "campaign_controls", "approval_workflow", "live_multilingual_voice"]}


@router.get("/context")
def assistant_context(user_id: int = Depends(get_current_user_id)):
    context = load_business_context(user_id)
    profile = context.get("business_profile") or {}
    return {
        "success": True,
        "account_configured": bool(context.get("account_configured")),
        "account_profile": context.get("account_profile") or {},
        "profile_configured": bool(context.get("profile_configured")),
        "business_profile": profile,
        "available_capabilities": [
            "Signed-in account email, account business name and mobile lookup",
            "Business profile and staff lookup; approval-gated profile updates",
            "Email campaign overview, sender, contact-group and contact lookup",
            "Approval-gated contact and contact-group creation",
            "Email campaign draft preparation and approval-gated queueing",
            "Approval-gated pause, resume and cancel of email campaigns",
            "Real-time multilingual spoken conversation with live interruption support",
        ],
    }


@router.get("/tools")
def assistant_tools(user_id: int = Depends(get_current_user_id)):
    return {"success": True, "tools": list_tools()}


@router.post("/conversations", response_model=ConversationResponse)
def create_conversation_api(request: ConversationCreateRequest, user_id: int = Depends(get_current_user_id)):
    try:
        return create_conversation(user_id, request.title)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/conversations", response_model=list[ConversationResponse])
def list_conversations_api(limit: int = Query(default=30, ge=1, le=100),
                          offset: int = Query(default=0, ge=0, le=100000),
                          user_id: int = Depends(get_current_user_id)):
    return list_conversations(user_id, limit, offset)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation_api(conversation_id: str, limit: int = Query(default=100, ge=1, le=500),
                         user_id: int = Depends(get_current_user_id)):
    return get_conversation(user_id, _uuid(conversation_id), limit)


@router.post("/chat", response_model=AssistantChatResponse)
def assistant_chat_api(request: AssistantChatRequest, user_id: int = Depends(get_current_user_id)):
    if len(request.message) > AGENT_MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail="Message exceeds the configured limit.")
    return chat(user_id, request.conversation_id, request.message)




@router.post("/voice/session-ticket")
def create_voice_session_ticket_api(
    request: AssistantVoiceSessionRequest,
    user_id: int = Depends(get_current_user_id),
):
    try:
        return create_voice_ticket(user_id, request.conversation_id)
    except HTTPException:
        raise
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Unable to start a voice session. Please try again.") from exc


@router.get("/actions/pending")
def pending_actions_api(conversation_id: str | None = None, user_id: int = Depends(get_current_user_id)):
    validated = _uuid(conversation_id) if conversation_id else None
    return {"success": True, "actions": list_pending_actions(user_id, validated)}


@router.post("/actions/{action_id}/approve")
def approve_action_api(action_id: str, user_id: int = Depends(get_current_user_id)):
    validated_id = _uuid(action_id)
    result = approve_action(user_id, validated_id)
    _audit_approval(user_id, validated_id, "assistant.approval.approve",
                    result.get("status", "completed"), str(result.get("message") or "Approved action completed."))
    return result


@router.post("/actions/{action_id}/reject")
def reject_action_api(action_id: str, user_id: int = Depends(get_current_user_id)):
    validated_id = _uuid(action_id)
    result = reject_action(user_id, validated_id)
    _audit_approval(user_id, validated_id, "assistant.approval.reject", "rejected",
                    "User rejected the proposed action.")
    return result


@router.delete("/conversations/{conversation_id}")
def archive_conversation_api(conversation_id: str, user_id: int = Depends(get_current_user_id)):
    archive_conversation(user_id, _uuid(conversation_id))
    return {"success": True, "message": "Conversation archived."}
