"""Shared environment-backed settings for all AI BrandPlus campaign channels.

Channel-specific values belong in the respective channel module, e.g.
email/email_config.py, whatsapp/whatsapp_config.py or sms/sms_config.py.
"""
from __future__ import annotations

import os
from dotenv import load_dotenv

# Load the backend .env. Explicit process environment values take precedence.
load_dotenv()


def _first_env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name)
        if value is not None and value.strip() != "":
            return value.strip()
    return default


def _int_env(name: str, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    raw = _first_env(name, default=str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Environment variable {name} must be an integer.") from exc
    value = max(minimum, value)
    return min(value, maximum) if maximum is not None else value


def _float_env(name: str, default: float, minimum: float = 0.1) -> float:
    raw = _first_env(name, default=str(default))
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Environment variable {name} must be numeric.") from exc
    return max(minimum, value)



class CampaignSettings:
    """Shared settings reused by email, WhatsApp, SMS and future channels."""

    # Dedicated campaign DB. Legacy EMAIL_DB_* names are read only as a
    # migration fallback so deployments can move the .env values safely.
    db_host = _first_env("CAMPAIGN_DB_HOST", "EMAIL_DB_HOST", "DB_HOST", default="127.0.0.1")
    db_port = int(_first_env("CAMPAIGN_DB_PORT", "EMAIL_DB_PORT", "DB_PORT", default="3306"))
    db_user = _first_env("CAMPAIGN_DB_USER", "EMAIL_DB_USER", "DB_USER", default="root")
    db_password = _first_env("CAMPAIGN_DB_PASSWORD", "EMAIL_DB_PASSWORD", "DB_PASSWORD", default="")
    db_name = _first_env("CAMPAIGN_DB_NAME", "EMAIL_DB_NAME", default="ai_brandplus_bulk")
    db_pool_size = _int_env(
        "CAMPAIGN_DB_POOL_SIZE",
        int(_first_env("EMAIL_DB_POOL_SIZE", default="8")),
        minimum=2,
        maximum=32,
    )

    # Shared platform secrets. Keep the old EMAIL_* names as a migration
    # fallback; move the exact existing secret values to the new names.
    credential_encryption_key = _first_env(
        "CAMPAIGN_CREDENTIAL_ENCRYPTION_KEY", "EMAIL_CREDENTIAL_ENCRYPTION_KEY"
    )
    unsubscribe_secret = _first_env(
        "CAMPAIGN_UNSUBSCRIBE_SECRET", "EMAIL_UNSUBSCRIBE_SECRET", "JWT_SECRET_KEY"
    )
    public_api_url = _first_env(
        "CAMPAIGN_PUBLIC_API_URL", "EMAIL_PUBLIC_BASE_URL", default="http://127.0.0.1:8000"
    ).rstrip("/")

    # Shared MySQL polling-worker and reliability settings.
    # Transitional fallbacks allow a safe .env rename without downtime.
    _worker_enabled_raw = _first_env(
        "CAMPAIGN_WORKER_ENABLED", "EMAIL_DB_WORKER_ENABLED", default="true"
    ).lower()
    if _worker_enabled_raw in {"1", "true", "yes", "on"}:
        worker_enabled = True
    elif _worker_enabled_raw in {"0", "false", "no", "off"}:
        worker_enabled = False
    else:
        raise RuntimeError("CAMPAIGN_WORKER_ENABLED must be true or false.")
    worker_poll_seconds = _float_env(
        "CAMPAIGN_WORKER_POLL_SECONDS",
        float(_first_env("EMAIL_DB_WORKER_POLL_SECONDS", default="2")),
    )
    recipient_lease_seconds = _int_env(
        "CAMPAIGN_RECIPIENT_LEASE_SECONDS",
        int(_first_env("EMAIL_RECIPIENT_LEASE_SECONDS", default="300")),
        minimum=60,
        maximum=86400,
    )
    max_attempts = _int_env(
        "CAMPAIGN_MAX_ATTEMPTS",
        int(_first_env("EMAIL_MAX_ATTEMPTS", default="3")),
        minimum=1,
        maximum=5,
    )


campaign_settings = CampaignSettings()
