"""Email-channel settings; shared campaign settings are in campaign/config.py."""
from __future__ import annotations

import os


def _int_env(name: str, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Environment variable {name} must be an integer.") from exc
    value = max(minimum, value)
    return min(value, maximum) if maximum is not None else value


class EmailSettings:
    """Settings owned only by the email delivery channel."""

    smtp_host = "smtp.gmail.com"
    smtp_port = 587
    smtp_timeout_seconds = _int_env("EMAIL_SMTP_TIMEOUT_SECONDS", 25, minimum=10, maximum=120)
    send_interval_seconds = _int_env("EMAIL_GMAIL_SEND_INTERVAL_SECONDS", 6, minimum=3, maximum=3600)
    gmail_daily_soft_limit = _int_env("EMAIL_GMAIL_DAILY_SOFT_LIMIT", 350, minimum=1, maximum=2000)
    max_campaign_recipients = _int_env("EMAIL_MAX_CAMPAIGN_RECIPIENTS", 2000, minimum=1, maximum=100000)
    max_import_bytes = _int_env("EMAIL_MAX_IMPORT_BYTES", int(os.getenv("EMAIL_MAX_CSV_BYTES", str(5 * 1024 * 1024))), minimum=1024, maximum=50 * 1024 * 1024)
    max_import_rows = _int_env("EMAIL_MAX_IMPORT_ROWS", int(os.getenv("EMAIL_MAX_CSV_ROWS", "10000")), minimum=1, maximum=500000)


email_settings = EmailSettings()
