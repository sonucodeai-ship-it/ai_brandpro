"""API schemas for assistant conversations and action approvals."""
from __future__ import annotations
from pydantic import BaseModel, Field, field_validator


class ConversationCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value):
        return value.strip() or None if value is not None else None


class AssistantChatRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=36)
    message: str = Field(min_length=1, max_length=10000)

    @field_validator("conversation_id")
    @classmethod
    def valid_conversation_id(cls, value):
        if value is None:
            return None
        import uuid
        try:
            return str(uuid.UUID(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("conversation_id must be a valid UUID.") from exc

    @field_validator("message")
    @classmethod
    def clean_message(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be empty.")
        return value


class ConversationResponse(BaseModel):
    conversation_id: str
    title: str
    status: str
    created_at: str | None = None
    updated_at: str | None = None
    last_message_at: str | None = None


class AssistantMessageResponse(BaseModel):
    message_id: int
    role: str
    content: str
    status: str
    created_at: str | None = None


class AssistantChatResponse(BaseModel):
    success: bool = True
    conversation_id: str
    message: AssistantMessageResponse
    provider: str
    model: str
    context_replayed: bool
    context: dict = Field(default_factory=dict)
    tool_events: list[dict] = Field(default_factory=list)
    pending_actions: list[dict] = Field(default_factory=list)


class ConversationDetailResponse(BaseModel):
    conversation: ConversationResponse
    messages: list[AssistantMessageResponse]


class AssistantVoiceSessionRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=36)

    @field_validator("conversation_id")
    @classmethod
    def valid_voice_conversation_id(cls, value):
        if value is None:
            return None
        import uuid
        try:
            return str(uuid.UUID(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("conversation_id must be a valid UUID.") from exc
