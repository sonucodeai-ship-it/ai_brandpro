"""MySQL-backed sending worker. No external broker or scheduler is required."""
from __future__ import annotations

import html
import logging
import re
import smtplib
import threading
import time
from datetime import datetime, timedelta, timezone


from campaign.config import campaign_settings
from campaign.database import get_campaign_db
from campaign.security import decrypt_secret
from .email_config import email_settings
from .email_provider import SMTPAuthenticationFailed, send_gmail_message
from .email_security import make_unsubscribe_token

logger = logging.getLogger("aibrandplus.email_worker")
_stop_event = threading.Event()
_worker_thread: threading.Thread | None = None
_worker_lock = threading.Lock()


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _activate_due_campaigns() -> None:
    db = get_campaign_db(); cur = db.cursor()
    try:
        cur.execute("UPDATE email_campaigns SET status='sending',updated_at=UTC_TIMESTAMP(6) WHERE status='scheduled' AND scheduled_at<=UTC_TIMESTAMP(6)")
        cur.execute("UPDATE email_campaigns SET status='sending',pause_reason=NULL,resume_at=NULL,updated_at=UTC_TIMESTAMP(6) WHERE status='paused' AND pause_reason IN ('gmail_daily_cap','gmail_throttled') AND resume_at<=UTC_TIMESTAMP(6)")
        db.commit()
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


def _recover_expired_leases() -> None:
    """Requeue expired claims after a process restart. This is at-least-once delivery."""
    db = get_campaign_db(); cur = db.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT r.campaign_id,
                   SUM(CASE WHEN c.status='cancelled' THEN 1 ELSE 0 END) AS skipped_n,
                   SUM(CASE WHEN c.status<>'cancelled' AND r.attempts >= %s THEN 1 ELSE 0 END) AS failed_n
            FROM email_campaign_recipients r
            JOIN email_campaigns c ON c.campaign_id=r.campaign_id
            WHERE r.status='sending' AND r.lease_until<UTC_TIMESTAMP(6)
            GROUP BY r.campaign_id
        """, (campaign_settings.max_attempts,))
        expired_by_campaign = cur.fetchall()
        cur.execute("""
            UPDATE email_campaign_recipients r
            JOIN email_campaigns c ON c.campaign_id=r.campaign_id
            SET r.status=CASE
                  WHEN c.status='cancelled' THEN 'skipped'
                  WHEN r.attempts >= %s THEN 'failed'
                  ELSE 'queued' END,
                r.next_attempt_at=UTC_TIMESTAMP(6),r.lease_until=NULL,
                r.last_error_code='WORKER_LEASE_EXPIRED',
                r.last_error_message='Worker stopped before recording the SMTP result.'
            WHERE r.status='sending' AND r.lease_until<UTC_TIMESTAMP(6)
        """, (campaign_settings.max_attempts,))
        for row in expired_by_campaign:
            cur.execute("UPDATE email_campaigns SET failed_count=failed_count+%s,skipped_count=skipped_count+%s WHERE campaign_id=%s", (int(row["failed_n"] or 0),int(row["skipped_n"] or 0),row["campaign_id"]))
        cur.execute("""
            UPDATE email_campaigns c SET c.status='completed',c.completed_at=UTC_TIMESTAMP(6)
            WHERE c.status='sending' AND NOT EXISTS (
              SELECT 1 FROM email_campaign_recipients r
              WHERE r.campaign_id=c.campaign_id AND r.status IN ('queued','sending')
            )
        """)
        db.commit()
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


def _claim_next_recipient() -> dict | None:
    db = get_campaign_db(); cur = db.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT r.recipient_id,r.campaign_id,r.user_id,r.contact_id,r.email,
                   r.first_name,r.last_name,r.attempts,
                   c.smtp_account_id,c.subject,c.content_text,c.content_html,c.postal_address,
                   a.smtp_email,a.app_password_encrypted,a.from_name
            FROM email_campaign_recipients r
            JOIN email_campaigns c ON c.campaign_id=r.campaign_id
            JOIN email_smtp_accounts a ON a.account_id=c.smtp_account_id
            JOIN contacts ct ON ct.contact_id=r.contact_id AND ct.user_id=r.user_id
            LEFT JOIN email_suppressions sup ON sup.user_id=r.user_id AND sup.email=r.email
            WHERE r.status='queued' AND r.next_attempt_at<=UTC_TIMESTAMP(6)
              AND c.status='sending' AND a.account_status='connected'
              AND (a.next_send_at IS NULL OR a.next_send_at<=UTC_TIMESTAMP(6))
              AND ct.email IS NOT NULL AND ct.consent_status='subscribed' AND sup.suppression_id IS NULL
            ORDER BY c.created_at,r.recipient_id
            LIMIT 1 FOR UPDATE SKIP LOCKED
        """)
        item = cur.fetchone()
        if not item:
            db.rollback(); return None

        # Lock the SMTP account row to serialize sends and quota reservations across app processes.
        cur.execute("SELECT account_id,next_send_at FROM email_smtp_accounts WHERE account_id=%s FOR UPDATE", (item["smtp_account_id"],))
        account_lock = cur.fetchone()
        if not account_lock:
            db.rollback(); return None

        cur.execute("""
            SELECT COUNT(*) AS sent_24h,MIN(r.sent_at) AS oldest_sent
            FROM email_campaign_recipients r
            JOIN email_campaigns c ON c.campaign_id=r.campaign_id
            WHERE c.smtp_account_id=%s AND r.status='sent'
              AND r.sent_at>=UTC_TIMESTAMP(6)-INTERVAL 24 HOUR
        """, (item["smtp_account_id"],))
        usage = cur.fetchone()
        if int(usage["sent_24h"] or 0) >= email_settings.gmail_daily_soft_limit:
            oldest = usage["oldest_sent"] or _utcnow_naive()
            resume_at = oldest + timedelta(hours=24, seconds=5)
            cur.execute("""
                UPDATE email_campaigns
                SET status='paused',pause_reason='gmail_daily_cap',resume_at=%s
                WHERE smtp_account_id=%s AND status='sending'
            """, (resume_at,item["smtp_account_id"]))
            cur.execute("INSERT INTO email_campaign_events (user_id,campaign_id,event_type,event_message) VALUES (%s,%s,'paused','Paused at the configured rolling 24-hour Gmail safety limit.')", (item["user_id"],item["campaign_id"]))
            db.commit()
            return None

        now = _utcnow_naive()
        cur.execute("UPDATE email_smtp_accounts SET next_send_at=%s WHERE account_id=%s", (now + timedelta(seconds=email_settings.send_interval_seconds),item["smtp_account_id"]))
        cur.execute("""
            UPDATE email_campaign_recipients
            SET status='sending',attempts=attempts+1,lease_until=%s
            WHERE recipient_id=%s AND status='queued'
        """, (now + timedelta(seconds=campaign_settings.recipient_lease_seconds),item["recipient_id"]))
        if cur.rowcount != 1:
            db.rollback(); return None
        item["attempts"] = int(item["attempts"] or 0) + 1
        db.commit()
        return item
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


def _personalize(value: str, item: dict) -> str:
    variables = {
        "first_name": item.get("first_name") or "",
        "last_name": item.get("last_name") or "",
        "email": item.get("email") or "",
    }
    for key, content in variables.items():
        value = value.replace("{{" + key + "}}", content)
    return value


def _personalize_html(value: str, item: dict) -> str:
    variables = {
        "first_name": item.get("first_name") or "",
        "last_name": item.get("last_name") or "",
        "email": item.get("email") or "",
    }
    for key, content in variables.items():
        value = value.replace("{{" + key + "}}", html.escape(content, quote=True))
    return value


def _preflight(item: dict) -> bool:
    """Recheck cancellation and consent immediately before provider hand-off."""
    db = get_campaign_db(); cur = db.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT c.status,ct.email,ct.consent_status,s.suppression_id
            FROM email_campaigns c
            JOIN contacts ct ON ct.contact_id=%s AND ct.user_id=c.user_id
            LEFT JOIN email_suppressions s ON s.user_id=c.user_id AND s.email=ct.email
            WHERE c.campaign_id=%s AND c.user_id=%s
        """, (item["contact_id"],item["campaign_id"],item["user_id"]))
        row = cur.fetchone()
        if row and row["status"] == "sending" and row["email"] is not None and row["consent_status"] == "subscribed" and row["suppression_id"] is None:
            return True
        cur.execute("UPDATE email_campaign_recipients SET status='skipped',lease_until=NULL,last_error_code='NOT_ELIGIBLE' WHERE recipient_id=%s AND status='sending'", (item["recipient_id"],))
        cur.execute("UPDATE email_campaigns SET skipped_count=skipped_count+1 WHERE campaign_id=%s", (item["campaign_id"],))
        db.commit()
        _complete_campaign_if_idle(item["campaign_id"])
        return False
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


def _complete_campaign_if_idle(campaign_id: int) -> None:
    db = get_campaign_db(); cur = db.cursor()
    try:
        cur.execute("""
            UPDATE email_campaigns c SET c.status='completed',c.completed_at=UTC_TIMESTAMP(6)
            WHERE c.campaign_id=%s AND c.status='sending'
              AND NOT EXISTS (SELECT 1 FROM email_campaign_recipients r WHERE r.campaign_id=c.campaign_id AND r.status IN ('queued','sending'))
        """, (campaign_id,))
        db.commit()
    finally:
        cur.close(); db.close()


def _complete_success(item: dict) -> None:
    db = get_campaign_db(); cur = db.cursor()
    try:
        cur.execute("UPDATE email_campaign_recipients SET status='sent',sent_at=UTC_TIMESTAMP(6),lease_until=NULL,last_error_code=NULL,last_error_message=NULL WHERE recipient_id=%s AND status='sending'", (item["recipient_id"],))
        if cur.rowcount:
            cur.execute("UPDATE email_campaigns SET sent_count=sent_count+1 WHERE campaign_id=%s", (item["campaign_id"],))
            cur.execute("INSERT INTO email_campaign_events (user_id,campaign_id,recipient_id,event_type,event_message) VALUES (%s,%s,%s,'smtp_accepted','Gmail SMTP accepted the message for relay.')", (item["user_id"],item["campaign_id"],item["recipient_id"]))
        db.commit()
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()
    _complete_campaign_if_idle(item["campaign_id"])


def _record_auth_failure(item: dict) -> None:
    db = get_campaign_db(); cur = db.cursor()
    try:
        cur.execute("SELECT status FROM email_campaigns WHERE campaign_id=%s FOR UPDATE", (item["campaign_id"],))
        campaign = cur.fetchone()
        cur.execute("UPDATE email_smtp_accounts SET account_status='error',last_error_code='SMTP_AUTH_FAILED' WHERE account_id=%s", (item["smtp_account_id"],))
        cur.execute("UPDATE email_campaigns SET status='paused',pause_reason='smtp_authentication',resume_at=NULL WHERE smtp_account_id=%s AND status='sending'", (item["smtp_account_id"],))
        if campaign and campaign[0] == 'cancelled':
            cur.execute("UPDATE email_campaign_recipients SET status='skipped',lease_until=NULL,last_error_code='CAMPAIGN_CANCELLED' WHERE recipient_id=%s AND status='sending'", (item["recipient_id"],))
            cur.execute("UPDATE email_campaigns SET skipped_count=skipped_count+1 WHERE campaign_id=%s", (item["campaign_id"],))
        else:
            cur.execute("UPDATE email_campaign_recipients SET status='queued',lease_until=NULL,next_attempt_at=UTC_TIMESTAMP(6),last_error_code='SMTP_AUTH_FAILED',last_error_message='Gmail rejected the stored App Password. Reconnect the Gmail account.' WHERE recipient_id=%s AND status='sending'", (item["recipient_id"],))
        cur.execute("INSERT INTO email_campaign_events (user_id,campaign_id,recipient_id,event_type,event_message) VALUES (%s,%s,%s,'smtp_auth_failed','Sending paused because Gmail rejected SMTP authentication.')", (item["user_id"],item["campaign_id"],item["recipient_id"]))
        db.commit()
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


def _record_failure(item: dict, exc: Exception) -> None:
    code = "SMTP_ERROR"
    retryable = isinstance(exc, (OSError, TimeoutError, smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError))
    if isinstance(exc, smtplib.SMTPResponseException):
        code = f"SMTP_{int(exc.smtp_code)}"
        retryable = 400 <= int(exc.smtp_code) < 500
    elif isinstance(exc, smtplib.SMTPRecipientsRefused):
        code = "RECIPIENT_REFUSED"
        codes = [int(v[0]) for v in exc.recipients.values() if isinstance(v, tuple) and v]
        retryable = bool(codes) and all(400 <= value < 500 for value in codes)
    elif isinstance(exc, smtplib.SMTPException):
        code = type(exc).__name__.upper()[:60]
        retryable = True

    attempts = int(item.get("attempts") or 1)
    raw_message = str(exc)
    provider_throttled = "4.7.28" in raw_message or "quota" in raw_message.lower() or "rate limit" in raw_message.lower()
    retry = retryable and attempts < campaign_settings.max_attempts
    delay = 600 if provider_throttled else min(900, 15 * (2 ** max(0, attempts - 1)))
    safe_message = re.sub(r"[\r\n\t]+", " ", raw_message)[:450]
    db = get_campaign_db(); cur = db.cursor(dictionary=True)
    try:
        cur.execute("SELECT status FROM email_campaigns WHERE campaign_id=%s FOR UPDATE", (item["campaign_id"],))
        campaign = cur.fetchone()
        if campaign and campaign["status"] == "cancelled":
            cur.execute("UPDATE email_campaign_recipients SET status='skipped',lease_until=NULL,last_error_code='CAMPAIGN_CANCELLED' WHERE recipient_id=%s AND status='sending'", (item["recipient_id"],))
            if cur.rowcount:
                cur.execute("UPDATE email_campaigns SET skipped_count=skipped_count+1 WHERE campaign_id=%s", (item["campaign_id"],))
            db.commit()
            return
        if provider_throttled:
            cur.execute("""
                UPDATE email_campaigns SET status='paused',pause_reason='gmail_throttled',
                  resume_at=%s WHERE smtp_account_id=%s AND status='sending'
            """, (_utcnow_naive()+timedelta(seconds=600),item["smtp_account_id"]))
        if retry:
            cur.execute("""
                UPDATE email_campaign_recipients
                SET status='queued',next_attempt_at=%s,lease_until=NULL,last_error_code=%s,last_error_message=%s
                WHERE recipient_id=%s AND status='sending'
            """, (_utcnow_naive()+timedelta(seconds=delay),code,safe_message,item["recipient_id"]))
        else:
            cur.execute("""
                UPDATE email_campaign_recipients
                SET status='failed',lease_until=NULL,last_error_code=%s,last_error_message=%s
                WHERE recipient_id=%s AND status='sending'
            """, (code,safe_message,item["recipient_id"]))
            if cur.rowcount:
                cur.execute("UPDATE email_campaigns SET failed_count=failed_count+1 WHERE campaign_id=%s", (item["campaign_id"],))
        cur.execute("INSERT INTO email_campaign_events (user_id,campaign_id,recipient_id,event_type,event_message) VALUES (%s,%s,%s,%s,%s)", (item["user_id"],item["campaign_id"],item["recipient_id"],"retry_scheduled" if retry else "send_failed",f"{code}: {safe_message}"))
        db.commit()
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()
    if not retry:
        _complete_campaign_if_idle(item["campaign_id"])


def _send_claimed(item: dict) -> None:
    if not _preflight(item):
        return
    try:
        password = decrypt_secret(item["app_password_encrypted"])
        token = make_unsubscribe_token(item["recipient_id"],item["user_id"])
        unsubscribe_url = f"{campaign_settings.public_api_url}/api/campaign/email/unsubscribe/{token}"
        subject = _personalize(item["subject"],item)
        plain = _personalize(item["content_text"],item)
        html_body = _personalize_html(item.get("content_html") or "",item)
        footer_text = f"\n\n{item['postal_address']}\nUnsubscribe: {unsubscribe_url}"
        if "{{unsubscribe_url}}" in plain:
            plain = plain.replace("{{unsubscribe_url}}",unsubscribe_url)
        else:
            plain += footer_text
        footer_html = (
            f"<hr><p style='font-size:12px;color:#667085'>{html.escape(item['postal_address'])}<br>"
            f"<a href='{html.escape(unsubscribe_url, quote=True)}'>Unsubscribe</a></p>"
        )
        if "{{unsubscribe_url}}" in html_body:
            html_body = html_body.replace("{{unsubscribe_url}}",f"<a href='{html.escape(unsubscribe_url, quote=True)}'>Unsubscribe</a>")
        else:
            html_body += footer_html
        send_gmail_message(
            gmail_email=item["smtp_email"],app_password=password,from_name=item.get("from_name") or "",
            to_email=item["email"],subject=subject,text_body=plain,html_body=html_body,
            unsubscribe_url=unsubscribe_url,
        )
        _complete_success(item)
    except SMTPAuthenticationFailed:
        _record_auth_failure(item)
    except Exception as exc:
        logger.warning("Email recipient %s failed with %s", item.get("recipient_id"), type(exc).__name__)
        _record_failure(item,exc)


def run_worker_cycle() -> bool:
    """Perform one bounded unit of work. Returns True when a recipient was claimed."""
    _activate_due_campaigns()
    _recover_expired_leases()
    item = _claim_next_recipient()
    if item is None:
        return False
    _send_claimed(item)
    return True


def _worker_loop() -> None:
    logger.info("MySQL Campaign email worker started.")
    while not _stop_event.is_set():
        try:
            did_work = run_worker_cycle()
            if not did_work:
                _stop_event.wait(campaign_settings.worker_poll_seconds)
        except Exception as exc:
            logger.error("Email worker cycle failed: %s", type(exc).__name__)
            _stop_event.wait(max(3.0, campaign_settings.worker_poll_seconds))
    logger.info("MySQL Campaign email worker stopped.")


def start_email_worker() -> None:
    global _worker_thread
    if not campaign_settings.worker_enabled:
        logger.info("MySQL Campaign email worker is disabled by configuration.")
        return
    with _worker_lock:
        if _worker_thread and _worker_thread.is_alive():
            return
        _stop_event.clear()
        _worker_thread = threading.Thread(target=_worker_loop,name="aibrandplus-campaign-email-worker",daemon=True)
        _worker_thread.start()


def stop_email_worker() -> None:
    global _worker_thread
    _stop_event.set()
    with _worker_lock:
        thread = _worker_thread
    if thread and thread.is_alive():
        thread.join(timeout=10)
    with _worker_lock:
        _worker_thread = None

