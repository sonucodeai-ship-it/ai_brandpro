"""Shared encryption helpers for provider credentials stored by campaign channels."""
from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from campaign.config import campaign_settings


def _fernet() -> Fernet:
    key = campaign_settings.credential_encryption_key
    if not key:
        raise RuntimeError(
            "CAMPAIGN_CREDENTIAL_ENCRYPTION_KEY is missing. Generate a Fernet key and add it to backend .env."
        )
    try:
        return Fernet(key.encode("ascii"))
    except Exception as exc:
        raise RuntimeError(
            "CAMPAIGN_CREDENTIAL_ENCRYPTION_KEY is invalid; it must be a valid Fernet key."
        ) from exc


def encrypt_secret(value: str) -> bytes:
    if not value:
        raise ValueError("Cannot encrypt an empty secret.")
    return _fernet().encrypt(value.encode("utf-8"))


def decrypt_secret(value: bytes | str) -> str:
    if not value:
        raise ValueError("Encrypted secret is empty.")
    raw = value.encode("ascii") if isinstance(value, str) else bytes(value)
    try:
        return _fernet().decrypt(raw).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError(
            "Stored campaign provider credential cannot be decrypted. Check CAMPAIGN_CREDENTIAL_ENCRYPTION_KEY."
        ) from exc
