"""Validated request models for Gmail SMTP campaigns and universal contacts."""
from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, Field, field_validator, model_validator

_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_PHONE_RE = re.compile(r"^\+?[1-9]\d{6,14}$")


def normalize_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 254 or not _EMAIL_RE.fullmatch(value):
        raise ValueError("Enter a valid email address.")
    return value


def normalize_phone(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    # Accept common visual separators, but store a normalized number.
    has_plus = value.startswith("+")
    digits = re.sub(r"\D", "", value)
    normalized = ("+" if has_plus else "") + digits
    if not _PHONE_RE.fullmatch(normalized):
        raise ValueError("Enter a valid phone number with 7 to 15 digits; include the country code when possible.")
    return normalized


class SMTPAccountCreate(BaseModel):
    gmail_email: str = Field(min_length=5, max_length=254)
    app_password: str = Field(min_length=8, max_length=100)
    from_name: str = Field(default="", max_length=120)

    @field_validator("gmail_email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("app_password")
    @classmethod
    def normalize_password(cls, value: str) -> str:
        value = re.sub(r"\s+", "", value)
        if len(value) < 8:
            raise ValueError("Enter the Gmail App Password, not the normal Google Account password.")
        return value

    @field_validator("from_name")
    @classmethod
    def safe_from_name(cls, value: str) -> str:
        value = value.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise ValueError("Sender name contains an invalid control character.")
        return value


class ContactGroupCreate(BaseModel):
    group_name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)

    @field_validator("group_name", "description")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if any(ord(ch) < 32 and ch not in "\t" for ch in value):
            raise ValueError("Text contains an invalid control character.")
        return value


class ContactGroupUpdate(BaseModel):
    group_name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)

    @field_validator("group_name", "description")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if any(ord(ch) < 32 and ch not in "\t" for ch in value):
            raise ValueError("Text contains an invalid control character.")
        return value


class ContactGroupAssignment(BaseModel):
    contact_group_id: int = Field(gt=0)


class ContactInput(BaseModel):
    email: str | None = Field(default=None, max_length=254)
    phone_number: str | None = Field(default=None, max_length=24)
    first_name: str = Field(default="", max_length=120)
    last_name: str = Field(default="", max_length=120)
    contact_group_id: int = Field(gt=0)
    consent_confirmed: bool = False
    consent_source: str = Field(default="", max_length=200)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_email(value)

    @field_validator("phone_number")
    @classmethod
    def valid_phone(cls, value: str | None) -> str | None:
        return normalize_phone(value)

    @field_validator("first_name", "last_name", "consent_source")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if any(ord(ch) < 32 and ch not in "\t" for ch in value):
            raise ValueError("Text contains an invalid control character.")
        return value

    @model_validator(mode="after")
    def require_contact_channel_and_email_consent(self):
        if not self.email and not self.phone_number:
            raise ValueError("Enter at least an email address or phone number.")
        if self.email and not self.consent_confirmed:
            raise ValueError("Confirm valid marketing consent before adding an email address.")
        if self.email and not self.consent_source:
            raise ValueError("Consent source is required when an email address is provided.")
        return self


class ContactsCreateRequest(BaseModel):
    contacts: list[ContactInput] = Field(min_length=1, max_length=500)


class CampaignCreateRequest(BaseModel):
    idempotency_key: UUID
    name: str = Field(min_length=2, max_length=160)
    sender_id: int = Field(gt=0)
    subject: str = Field(min_length=1, max_length=200)
    content_text: str = Field(min_length=1, max_length=100000)
    content_html: str | None = Field(default=None, max_length=200000)
    contact_ids: list[int] = Field(default_factory=list, max_length=10000)
    contact_group_id: int | None = Field(default=None, gt=0)
    all_subscribed_contacts: bool = False
    postal_address: str = Field(min_length=5, max_length=500)
    scheduled_at: datetime | None = None

    @field_validator("subject", "name", "postal_address")
    @classmethod
    def clean_single_line_fields(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise ValueError("This field is required and contains invalid characters.")
        return value

    @field_validator("scheduled_at")
    @classmethod
    def aware_schedule(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone offset.")
        return value

    @field_validator("contact_ids")
    @classmethod
    def unique_ids(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Duplicate contact IDs are not allowed.")
        return value

    @model_validator(mode="after")
    def audience_selected(self):
        if self.all_subscribed_contacts and self.contact_ids:
            raise ValueError("Choose all subscribed contacts or selected contacts, not both.")
        if not self.all_subscribed_contacts and not self.contact_ids:
            raise ValueError("Select recipients or choose all subscribed contacts.")
        return self
