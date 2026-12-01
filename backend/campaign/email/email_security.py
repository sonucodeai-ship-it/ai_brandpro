"""Email-channel unsubscribe token helpers.

Provider credential encryption is shared across channels and lives in
campaign/security.py.
"""
from __future__ import annotations

import base64
import hashlib
import hmac

from campaign.config import campaign_settings


def make_unsubscribe_token(recipient_id: int, user_id: int) -> str:
    secret = campaign_settings.unsubscribe_secret.encode("utf-8")
    if len(secret) < 32:
        raise RuntimeError("CAMPAIGN_UNSUBSCRIBE_SECRET must contain at least 32 characters.")
    payload = f"{int(recipient_id)}:{int(user_id)}"
    signature = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
    raw = f"{payload}:{signature}".encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def verify_unsubscribe_token(token: str) -> tuple[int, int] | None:
    secret = campaign_settings.unsubscribe_secret.encode("utf-8")
    if len(secret) < 32:
        return None
    try:
        padded = token + ("=" * (-len(token) % 4))
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
        recipient_raw, user_raw, signature = raw.split(":", 2)
        payload = f"{recipient_raw}:{user_raw}"
        expected = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        recipient_id, user_id = int(recipient_raw), int(user_raw)
        if recipient_id <= 0 or user_id <= 0:
            return None
        return recipient_id, user_id
    except Exception:
        return None
