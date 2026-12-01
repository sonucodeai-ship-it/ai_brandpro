"""Gmail SMTP transport. The host and port are intentionally not user-configurable."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from .email_config import email_settings


class SMTPAuthenticationFailed(Exception):
    pass


def test_gmail_smtp(gmail_email: str, app_password: str) -> None:
    """Verify Gmail App Password without sending an email."""
    try:
        with smtplib.SMTP(email_settings.smtp_host, email_settings.smtp_port, timeout=email_settings.smtp_timeout_seconds) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            smtp.login(gmail_email, app_password)
    except smtplib.SMTPAuthenticationError as exc:
        raise SMTPAuthenticationFailed("Google rejected the App Password. Check 2-Step Verification and App Password settings.") from exc
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        raise RuntimeError("Could not connect to Gmail SMTP. Check the network, account settings and App Password availability.") from exc


def send_gmail_message(
    *, gmail_email: str, app_password: str, from_name: str, to_email: str,
    subject: str, text_body: str, html_body: str, unsubscribe_url: str,
) -> None:
    """Send one separately addressed message. It raises SMTP errors to the worker."""
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((from_name or gmail_email, gmail_email))
    message["To"] = to_email
    message["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    message["X-Auto-Response-Suppress"] = "All"
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP(email_settings.smtp_host, email_settings.smtp_port, timeout=email_settings.smtp_timeout_seconds) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            smtp.login(gmail_email, app_password)
            refused = smtp.send_message(message, from_addr=gmail_email, to_addrs=[to_email])
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)
    except smtplib.SMTPAuthenticationError as exc:
        raise SMTPAuthenticationFailed("Google rejected SMTP authentication.") from exc
