"""Authenticated, multi-tenant Gmail SMTP email-campaign APIs."""
from __future__ import annotations

import csv
import html
import io
import re
from datetime import datetime, timezone

from openpyxl import load_workbook
from pydantic import ValidationError

import bleach
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from app.auth import get_current_user_id
from campaign.config import campaign_settings
from campaign.database import get_campaign_db
from campaign.security import encrypt_secret
from .email_config import email_settings
from .email_provider import SMTPAuthenticationFailed, test_gmail_smtp
from .email_schemas import (
    CampaignCreateRequest, ContactsCreateRequest, SMTPAccountCreate,
    ContactGroupCreate, ContactGroupUpdate, ContactGroupAssignment, ContactInput,
)
from .email_security import verify_unsubscribe_token

router = APIRouter(prefix="/api/campaign/email", tags=["Campaign - Email"])

_ALLOWED_TAGS = {
    "a", "b", "blockquote", "br", "div", "em", "h1", "h2", "h3", "hr",
    "i", "li", "ol", "p", "span", "strong", "table", "tbody", "td", "th",
    "thead", "tr", "u", "ul",
}
_ALLOWED_ATTRIBUTES = {"a": ["href", "title", "rel"], "*": ["align"]}


def _user_id(raw_user_id) -> int:
    try:
        return int(raw_user_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user.") from exc


def _cursor(db):
    return db.cursor(dictionary=True)


def _dt_fields(row: dict) -> dict:
    result = dict(row)
    for key, value in list(result.items()):
        if isinstance(value, datetime):
            result[key] = value.replace(tzinfo=timezone.utc).isoformat()
            result[f"{key}_formatted"] = f"{value.day} {value.strftime('%b %y at %H:%M')}"
        if isinstance(value, (bytes, bytearray)):
            result[key] = None
    return result


def _clean_html(value: str | None, text_value: str) -> str:
    if value and value.strip():
        return bleach.clean(
            value, tags=_ALLOWED_TAGS, attributes=_ALLOWED_ATTRIBUTES,
            protocols={"https", "http", "mailto"}, strip=True,
        )
    paragraphs = "".join(f"<p>{html.escape(line)}</p>" for line in text_value.splitlines() if line.strip())
    return paragraphs or f"<p>{html.escape(text_value)}</p>"


def _error_status(message: str) -> int:
    lowered = message.lower()
    if "not configured" in lowered or "invalid" in lowered:
        return 503
    return 400


@router.get("/overview")
def get_overview(user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db()
    cur = _cursor(db)
    try:
        cur.execute("SELECT COUNT(*) AS count FROM email_campaigns WHERE user_id=%s", (uid,))
        campaigns = cur.fetchone()["count"]
        cur.execute("SELECT COUNT(*) AS count FROM contacts WHERE user_id=%s", (uid,))
        contacts = cur.fetchone()["count"]
        cur.execute("SELECT COUNT(*) AS count FROM contacts c LEFT JOIN email_suppressions s ON s.user_id=c.user_id AND s.email=c.email WHERE c.user_id=%s AND c.email IS NOT NULL AND c.consent_status='subscribed' AND s.suppression_id IS NULL", (uid,))
        eligible = cur.fetchone()["count"]
        cur.execute("SELECT COUNT(*) AS count FROM email_smtp_accounts WHERE user_id=%s AND account_status='connected'", (uid,))
        connected = cur.fetchone()["count"]
        cur.execute("SELECT COALESCE(SUM(sent_count),0) AS count FROM email_campaigns WHERE user_id=%s", (uid,))
        sent = cur.fetchone()["count"]
        cur.execute("SELECT COALESCE(SUM(failed_count),0) AS count FROM email_campaigns WHERE user_id=%s", (uid,))
        failed = cur.fetchone()["count"]
        return {
            "campaigns": campaigns,
            "contacts": contacts,
            "subscribed_contacts": eligible,
            "connected_smtp_accounts": connected,
            "email_totals": {"sent": sent, "failed": failed},
            "transport": "gmail_smtp",
            "worker": "mysql_polling",
            "gmail_daily_soft_limit": email_settings.gmail_daily_soft_limit,
        }
    finally:
        cur.close(); db.close()


@router.get("/senders")
def list_smtp_accounts(user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""
            SELECT account_id AS sender_id, smtp_email AS from_email, from_name,
                   account_status, last_tested_at, created_at, last_error_code
            FROM email_smtp_accounts WHERE user_id=%s AND account_status <> 'disabled'
            ORDER BY account_id DESC
        """, (uid,))
        return {"senders": [_dt_fields(row) for row in cur.fetchall()]}
    finally:
        cur.close(); db.close()


@router.post("/senders/test")
def test_smtp_account(payload: SMTPAccountCreate, user_id: int = Depends(get_current_user_id)):
    try:
        test_gmail_smtp(payload.gmail_email, payload.app_password)
    except SMTPAuthenticationFailed as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"success": True, "message": "Gmail SMTP authentication succeeded. No email was sent."}


@router.post("/senders", status_code=201)
def save_smtp_account(payload: SMTPAccountCreate, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    try:
        test_gmail_smtp(payload.gmail_email, payload.app_password)
        encrypted = encrypt_secret(payload.app_password)
    except SMTPAuthenticationFailed as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=_error_status(str(exc)), detail=str(exc)) from exc

    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""
            INSERT INTO email_smtp_accounts
                (user_id, smtp_email, smtp_host, smtp_port, app_password_encrypted,
                 from_name, account_status, last_tested_at, last_error_code)
            VALUES (%s,%s,'smtp.gmail.com',587,%s,%s,'connected',UTC_TIMESTAMP(6),NULL)
            ON DUPLICATE KEY UPDATE
                app_password_encrypted=VALUES(app_password_encrypted),
                from_name=VALUES(from_name), account_status='connected',
                last_tested_at=UTC_TIMESTAMP(6), last_error_code=NULL
        """, (uid, payload.gmail_email, encrypted, payload.from_name))
        cur.execute("SELECT account_id AS sender_id, smtp_email AS from_email, from_name, account_status, created_at FROM email_smtp_accounts WHERE user_id=%s AND smtp_email=%s", (uid, payload.gmail_email))
        account = _dt_fields(cur.fetchone())
        # A corrected App Password can resume campaigns paused by SMTP auth failure.
        cur.execute("""
            UPDATE email_campaigns SET status='sending', pause_reason=NULL, resume_at=NULL
            WHERE user_id=%s AND smtp_account_id=%s AND status='paused'
              AND pause_reason IN ('smtp_authentication','smtp_disconnected')
        """, (uid, account["sender_id"]))
        db.commit()
        return {"success": True, "message": "Gmail SMTP account connected and verified.", "sender": account}
    except HTTPException:
        db.rollback(); raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to save Gmail SMTP account.") from exc
    finally:
        cur.close(); db.close()


@router.delete("/senders/{sender_id}")
def disconnect_smtp_account(sender_id: int, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("UPDATE email_smtp_accounts SET account_status='disabled', app_password_encrypted='', updated_at=UTC_TIMESTAMP(6) WHERE account_id=%s AND user_id=%s", (sender_id, uid))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Gmail SMTP account not found.")
        cur.execute("UPDATE email_campaigns SET status='paused', pause_reason='smtp_disconnected' WHERE smtp_account_id=%s AND user_id=%s AND status IN ('sending','scheduled')", (sender_id, uid))
        db.commit()
        return {"success": True, "message": "Gmail SMTP account disconnected. Its active campaigns were paused."}
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


def _validate_group(cur, uid: int, contact_group_id: int) -> dict:
    cur.execute(
        "SELECT contact_group_id,group_name FROM contact_groups WHERE contact_group_id=%s AND user_id=%s LIMIT 1",
        (contact_group_id, uid),
    )
    group = cur.fetchone()
    if not group:
        raise HTTPException(status_code=404, detail="Contact group not found for this account.")
    return group


def _save_universal_contact(cur, uid: int, item: dict) -> tuple[int, bool]:
    """Insert or safely update a contact without silently re-subscribing an unsubscribed email."""
    email = item.get("email") or None
    phone = item.get("phone_number") or None
    group_id = int(item["contact_group_id"])
    first_name = (item.get("first_name") or "").strip()[:120]
    last_name = (item.get("last_name") or "").strip()[:120]
    consent_confirmed = bool(item.get("consent_confirmed"))
    consent_source = (item.get("consent_source") or "").strip()[:200]

    if not email and not phone:
        raise ValueError("At least an email address or phone number is required.")
    if email and (not consent_confirmed or not consent_source):
        raise ValueError("Email contacts require confirmed marketing consent and a consent source.")

    cur.execute(
        "SELECT contact_group_id FROM contact_groups WHERE contact_group_id=%s AND user_id=%s LIMIT 1",
        (group_id, uid),
    )
    if not cur.fetchone():
        raise HTTPException(status_code=404, detail="Contact group not found for this account.")

    cur.execute("""
        SELECT contact_id,email,phone_number,consent_status,consent_source
        FROM contacts
        WHERE user_id=%s
          AND ((%s IS NOT NULL AND email=%s) OR (%s IS NOT NULL AND phone_number=%s))
        FOR UPDATE
    """, (uid, email, email, phone, phone))
    matches = cur.fetchall()
    ids = {int(row["contact_id"]) for row in matches}
    if len(ids) > 1:
        raise ValueError("The supplied email and phone number belong to different existing contacts. Resolve the duplicate records first.")

    if matches:
        existing = matches[0]
        if existing["email"] and email and existing["email"].lower() != email:
            raise ValueError("This phone number is already linked to a different email address.")
        if existing["phone_number"] and phone and existing["phone_number"] != phone:
            raise ValueError("This email address is already linked to a different phone number.")

        # An existing unsubscribed email stays unsubscribed. A phone-only record
        # can receive its first email after explicit consent is confirmed.
        new_consent = existing["consent_status"]
        new_source = existing["consent_source"]
        consent_at_sql = "consent_at"
        if not existing["email"] and email and consent_confirmed:
            new_consent = "subscribed"
            new_source = consent_source
            consent_at_sql = "UTC_TIMESTAMP(6)"
        cur.execute(f"""
            UPDATE contacts
            SET contact_group_id=%s,
                email=COALESCE(%s,email),
                phone_number=COALESCE(%s,phone_number),
                first_name=CASE WHEN %s<>'' THEN %s ELSE first_name END,
                last_name=CASE WHEN %s<>'' THEN %s ELSE last_name END,
                consent_status=%s,
                consent_source=%s,
                consent_at={consent_at_sql},
                updated_at=UTC_TIMESTAMP(6)
            WHERE contact_id=%s AND user_id=%s
        """, (group_id, email, phone, first_name, first_name, last_name, last_name,
              new_consent, new_source, existing["contact_id"], uid))
        return int(existing["contact_id"]), False

    consent_status = "subscribed" if email and consent_confirmed else "unsubscribed"
    source_value = consent_source if email else "Not provided"
    cur.execute("""
        INSERT INTO contacts
            (user_id,contact_group_id,email,phone_number,first_name,last_name,
             consent_status,consent_source,consent_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,IF(%s='subscribed',UTC_TIMESTAMP(6),NULL))
    """, (uid, group_id, email, phone, first_name, last_name,
          consent_status, source_value, consent_status))
    return int(cur.lastrowid), True


def _read_contact_import(file: UploadFile, raw: bytes) -> tuple[list[str], list[list[str]]]:
    """Read bounded CSV/XLSX uploads and enforce row limits during parsing."""
    filename = (file.filename or "").lower()
    if filename.endswith(".csv"):
        try:
            reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
            first = next(reader, None)
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="CSV must use UTF-8 encoding.") from exc
        if not first:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
        headers = [re.sub(r"[\s-]+", "_", (value or "").strip().lower()) for value in first]
        rows = []
        for row_number, row in enumerate(reader, start=1):
            if row_number > email_settings.max_import_rows:
                raise HTTPException(status_code=413, detail=f"Import exceeds {email_settings.max_import_rows:,} data rows.")
            rows.append(row)
        return headers, rows

    if filename.endswith(".xlsx"):
        workbook = None
        try:
            workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            worksheet = workbook.active
            iterator = worksheet.iter_rows(values_only=True)
            first = next(iterator, None)
            if not first:
                raise HTTPException(status_code=400, detail="The uploaded Excel sheet is empty.")
            headers = [re.sub(r"[\s-]+", "_", str(value or "").strip().lower()) for value in first]
            rows = []
            for row_number, row in enumerate(iterator, start=1):
                if row_number > email_settings.max_import_rows:
                    raise HTTPException(status_code=413, detail=f"Import exceeds {email_settings.max_import_rows:,} data rows.")
                normalized = []
                for value in row:
                    if value is None:
                        normalized.append("")
                    elif isinstance(value, float) and value.is_integer():
                        normalized.append(str(int(value)))
                    else:
                        normalized.append(str(value).strip())
                rows.append(normalized)
            return headers, rows
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Unable to read this .xlsx file. Please save it as a valid Excel Workbook.") from exc
        finally:
            if workbook is not None:
                workbook.close()

    raise HTTPException(status_code=400, detail="Upload a .csv or .xlsx file.")


@router.get("/contact-groups")
def list_contact_groups(user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""
            SELECT g.contact_group_id,g.group_name,g.description,g.created_at,
                   COUNT(c.contact_id) AS contact_count,
                   SUM(CASE WHEN c.email IS NOT NULL AND c.consent_status='subscribed' AND es.suppression_id IS NULL THEN 1 ELSE 0 END) AS eligible_email_count
            FROM contact_groups g
            LEFT JOIN contacts c ON c.contact_group_id=g.contact_group_id AND c.user_id=g.user_id
            LEFT JOIN email_suppressions es ON es.user_id=c.user_id AND es.email=c.email
            WHERE g.user_id=%s
            GROUP BY g.contact_group_id,g.group_name,g.description,g.created_at
            ORDER BY g.group_name,g.contact_group_id
        """, (uid,))
        return {"groups": [_dt_fields(row) for row in cur.fetchall()]}
    finally:
        cur.close(); db.close()


@router.post("/contact-groups", status_code=201)
def create_contact_group(payload: ContactGroupCreate, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("INSERT INTO contact_groups (user_id,group_name,description) VALUES (%s,%s,%s)",
                    (uid, payload.group_name, payload.description))
        group_id = int(cur.lastrowid)
        db.commit()
        return {"success": True, "contact_group_id": group_id, "group_name": payload.group_name}
    except Exception as exc:
        db.rollback()
        if getattr(exc, "errno", None) == 1062:
            raise HTTPException(status_code=409, detail="A group with this name already exists.") from exc
        raise HTTPException(status_code=500, detail="Unable to create contact group.") from exc
    finally:
        cur.close(); db.close()


@router.patch("/contact-groups/{contact_group_id}")
def update_contact_group(contact_group_id: int, payload: ContactGroupUpdate, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("UPDATE contact_groups SET group_name=%s,description=%s WHERE contact_group_id=%s AND user_id=%s",
                    (payload.group_name, payload.description, contact_group_id, uid))
        if cur.rowcount == 0:
            cur.execute("SELECT contact_group_id FROM contact_groups WHERE contact_group_id=%s AND user_id=%s", (contact_group_id, uid))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Contact group not found.")
        db.commit()
        return {"success": True, "message": "Contact group updated."}
    except HTTPException:
        db.rollback(); raise
    except Exception as exc:
        db.rollback()
        if getattr(exc, "errno", None) == 1062:
            raise HTTPException(status_code=409, detail="A group with this name already exists.") from exc
        raise HTTPException(status_code=500, detail="Unable to update contact group.") from exc
    finally:
        cur.close(); db.close()


@router.delete("/contact-groups/{contact_group_id}")
def delete_contact_group(contact_group_id: int, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("SELECT COUNT(*) AS count FROM contacts WHERE contact_group_id=%s AND user_id=%s", (contact_group_id, uid))
        if cur.fetchone()["count"]:
            raise HTTPException(status_code=409, detail="This group contains contacts. Move those contacts before deleting the group.")
        cur.execute("SELECT COUNT(*) AS count FROM email_campaigns WHERE contact_group_id=%s AND user_id=%s", (contact_group_id, uid))
        if cur.fetchone()["count"]:
            raise HTTPException(status_code=409, detail="This group is referenced by campaign history and cannot be deleted.")
        cur.execute("DELETE FROM contact_groups WHERE contact_group_id=%s AND user_id=%s", (contact_group_id, uid))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Contact group not found.")
        db.commit()
        return {"success": True, "message": "Empty contact group deleted."}
    except HTTPException:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


@router.get("/contacts")
def list_contacts(
    limit: int = 200,
    offset: int = 0,
    search: str = "",
    contact_group_id: int | None = None,
    user_id: int = Depends(get_current_user_id),
):
    uid = _user_id(user_id)
    limit = max(1, min(int(limit), 500)); offset = max(0, int(offset))
    search_value = search.strip()
    term = f"%{search_value}%"
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""
            SELECT c.contact_id,c.contact_group_id,g.group_name,c.email,c.phone_number,
                   c.first_name,c.last_name,
                   CASE WHEN es.suppression_id IS NOT NULL THEN 'suppressed' ELSE c.consent_status END AS consent_status,
                   c.consent_source,c.consent_at,c.created_at,
                   CASE WHEN c.email IS NOT NULL AND c.consent_status='subscribed' AND es.suppression_id IS NULL THEN 1 ELSE 0 END AS email_eligible
            FROM contacts c
            INNER JOIN contact_groups g ON g.contact_group_id=c.contact_group_id AND g.user_id=c.user_id
            LEFT JOIN email_suppressions es ON es.user_id=c.user_id AND es.email=c.email
            WHERE c.user_id=%s
              AND (%s IS NULL OR c.contact_group_id=%s)
              AND (%s='' OR COALESCE(c.email,'') LIKE %s OR COALESCE(c.phone_number,'') LIKE %s
                   OR c.first_name LIKE %s OR c.last_name LIKE %s)
            ORDER BY c.contact_id DESC LIMIT %s OFFSET %s
        """, (uid, contact_group_id, contact_group_id, search_value, term, term, term, term, limit, offset))
        contacts = [_dt_fields(row) for row in cur.fetchall()]
        cur.execute("""
            SELECT COUNT(*) AS total_count,
                   SUM(CASE WHEN c.email IS NOT NULL AND c.consent_status='subscribed' AND s.suppression_id IS NULL THEN 1 ELSE 0 END) AS eligible_total
            FROM contacts c
            LEFT JOIN email_suppressions s ON s.user_id=c.user_id AND s.email=c.email
            WHERE c.user_id=%s AND (%s IS NULL OR c.contact_group_id=%s)
              AND (%s='' OR COALESCE(c.email,'') LIKE %s OR COALESCE(c.phone_number,'') LIKE %s
                   OR c.first_name LIKE %s OR c.last_name LIKE %s)
        """, (uid, contact_group_id, contact_group_id, search_value, term, term, term, term))
        counts = cur.fetchone()
        return {"contacts": contacts, "total_count": int(counts["total_count"] or 0),
                "eligible_total": int(counts["eligible_total"] or 0), "limit": limit, "offset": offset,
                "contact_group_id": contact_group_id}
    finally:
        cur.close(); db.close()


@router.post("/contacts", status_code=201)
def create_contacts(payload: ContactsCreateRequest, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        inserted = updated = 0
        for item in payload.contacts:
            _, created = _save_universal_contact(cur, uid, item.model_dump())
            inserted += int(created)
            updated += int(not created)
        db.commit()
        return {"success": True, "processed": len(payload.contacts), "inserted": inserted, "updated": updated}
    except HTTPException:
        db.rollback(); raise
    except ValueError as exc:
        db.rollback(); raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback(); raise HTTPException(status_code=500, detail="Unable to save contacts.") from exc
    finally:
        cur.close(); db.close()


@router.post("/contacts/import", status_code=201)
def import_contacts(
    file: UploadFile = File(...),
    contact_group_id: int = Form(...),
    consent_confirmed: bool = Form(False),
    consent_source: str = Form(""),
    user_id: int = Depends(get_current_user_id),
):
    uid = _user_id(user_id)
    raw = file.file.read(email_settings.max_import_bytes + 1)
    file.file.close()
    if len(raw) > email_settings.max_import_bytes:
        raise HTTPException(status_code=413, detail="Import file exceeds the configured size limit.")
    if not raw:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    headers, rows = _read_contact_import(file, raw)
    header_index = {name: index for index, name in enumerate(headers) if name}
    if "email" not in header_index and not ({"phone_number", "phone", "mobile", "mobile_number"} & set(header_index)):
        raise HTTPException(status_code=400, detail="File must contain an email or phone_number column.")
    phone_col = next((name for name in ("phone_number", "phone", "mobile", "mobile_number") if name in header_index), None)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        _validate_group(cur, uid, contact_group_id)
        processed = inserted = updated = skipped = 0
        row_errors = []
        for row_number, values in enumerate(rows, start=2):
            if row_number - 1 > email_settings.max_import_rows:
                raise HTTPException(status_code=413, detail=f"Import exceeds {email_settings.max_import_rows:,} data rows.")
            raw_map = {name: (values[index] if index < len(values) else "") for name, index in header_index.items()}
            def text_value(value):
                return "" if value is None else str(value).strip()
            row_email = text_value(raw_map.get("email")) or None
            row_phone = text_value(raw_map.get(phone_col)) if phone_col else ""
            row_phone = row_phone or None
            if not row_email and not row_phone:
                skipped += 1
                if len(row_errors) < 100:
                    row_errors.append({"row": row_number, "reason": "Email and phone number are both empty."})
                continue
            if row_email and (not consent_confirmed or not consent_source.strip()):
                raise HTTPException(status_code=400, detail="For imports containing email addresses, confirm email marketing consent and provide its source.")
            item = {
                "email": row_email,
                "phone_number": row_phone,
                "first_name": text_value(raw_map.get("first_name"))[:120],
                "last_name": text_value(raw_map.get("last_name"))[:120],
                "contact_group_id": contact_group_id,
                "consent_confirmed": bool(consent_confirmed and row_email),
                "consent_source": consent_source.strip()[:200] if row_email else "",
            }
            try:
                validated = ContactInput.model_validate(item)
                _, created = _save_universal_contact(cur, uid, validated.model_dump())
                inserted += int(created)
                updated += int(not created)
                processed += 1
            except (ValueError, ValidationError) as exc:
                # Validation and row-level uniqueness conflicts are reported without
                # poisoning valid rows in the same import.
                skipped += 1
                if len(row_errors) < 100:
                    row_errors.append({"row": row_number, "reason": str(exc)[:250]})
        db.commit()
        return {"success": True, "processed": processed, "inserted": inserted, "updated": updated,
                "skipped": skipped, "row_errors": row_errors}
    except HTTPException:
        db.rollback(); raise
    except Exception as exc:
        db.rollback(); raise HTTPException(status_code=500, detail="Unable to import contacts.") from exc
    finally:
        cur.close(); db.close()


@router.patch("/contacts/{contact_id}/group")
def move_contact_to_group(
    contact_id: int,
    payload: ContactGroupAssignment,
    user_id: int = Depends(get_current_user_id),
):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        _validate_group(cur, uid, payload.contact_group_id)
        cur.execute(
            "UPDATE contacts SET contact_group_id=%s,updated_at=UTC_TIMESTAMP(6) WHERE contact_id=%s AND user_id=%s",
            (payload.contact_group_id, contact_id, uid),
        )
        if cur.rowcount == 0:
            cur.execute("SELECT contact_id FROM contacts WHERE contact_id=%s AND user_id=%s", (contact_id, uid))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Contact not found.")
        db.commit()
        return {"success": True, "message": "Contact moved to the selected group."}
    except HTTPException:
        db.rollback(); raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to move contact to the selected group.") from exc
    finally:
        cur.close(); db.close()


@router.delete("/contacts/{contact_id}")
def delete_contact(contact_id: int, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("UPDATE contacts SET consent_status='unsubscribed' WHERE contact_id=%s AND user_id=%s AND email IS NOT NULL", (contact_id, uid))
        if cur.rowcount == 0:
            cur.execute("SELECT contact_id FROM contacts WHERE contact_id=%s AND user_id=%s", (contact_id, uid))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Contact not found.")
            raise HTTPException(status_code=400, detail="This contact has no email address to unsubscribe.")
        db.commit()
        return {"success": True, "message": "Email consent revoked. Existing queued sends will be skipped."}
    except HTTPException:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


@router.post("/campaigns", status_code=201)
def create_campaign(payload: CampaignCreateRequest, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("SELECT campaign_id,status,total_recipients FROM email_campaigns WHERE user_id=%s AND idempotency_key=%s", (uid, str(payload.idempotency_key)))
        existing = cur.fetchone()
        if existing:
            return {"success": True, "campaign_id": existing["campaign_id"], "status": existing["status"], "total_recipients": existing["total_recipients"], "duplicate_request": True}
        cur.execute("SELECT account_id,smtp_email,account_status FROM email_smtp_accounts WHERE account_id=%s AND user_id=%s", (payload.sender_id, uid))
        account = cur.fetchone()
        if not account or account["account_status"] != "connected":
            raise HTTPException(status_code=400, detail="Connect and verify a Gmail SMTP account before creating a campaign.")

        if payload.contact_group_id is not None:
            _validate_group(cur, uid, payload.contact_group_id)

        eligible_where = "c.user_id=%s AND c.email IS NOT NULL AND c.consent_status='subscribed' AND s.suppression_id IS NULL"
        group_params = ()
        if payload.contact_group_id is not None:
            eligible_where += " AND c.contact_group_id=%s"
            group_params = (payload.contact_group_id,)

        if payload.all_subscribed_contacts:
            cur.execute(f"""
                SELECT c.contact_id,c.email,c.first_name,c.last_name
                FROM contacts c LEFT JOIN email_suppressions s
                  ON s.user_id=c.user_id AND s.email=c.email
                WHERE {eligible_where}
                ORDER BY c.contact_id
            """, (uid, *group_params))
        else:
            placeholders = ",".join(["%s"] * len(payload.contact_ids))
            cur.execute(f"""
                SELECT c.contact_id,c.email,c.first_name,c.last_name
                FROM contacts c LEFT JOIN email_suppressions s
                  ON s.user_id=c.user_id AND s.email=c.email
                WHERE {eligible_where} AND c.contact_id IN ({placeholders})
                ORDER BY c.contact_id
            """, (uid, *group_params, *payload.contact_ids))
            selected_rows = cur.fetchall()
            if len(selected_rows) != len(payload.contact_ids):
                raise HTTPException(status_code=400, detail="One or more selected contacts are not eligible, do not belong to the selected group, or are no longer subscribed.")
            recipients = selected_rows
        if payload.all_subscribed_contacts:
            recipients = cur.fetchall()
        if not recipients:
            raise HTTPException(status_code=400, detail="No eligible subscribed contacts were found.")
        if len(recipients) > email_settings.max_campaign_recipients:
            raise HTTPException(status_code=400, detail=f"Campaign exceeds the configured {email_settings.max_campaign_recipients:,}-recipient limit.")

        scheduled_utc = None
        if payload.scheduled_at:
            scheduled_utc = payload.scheduled_at.astimezone(timezone.utc).replace(tzinfo=None)
        status = "scheduled" if scheduled_utc and scheduled_utc > datetime.now(timezone.utc).replace(tzinfo=None) else "sending"
        safe_html = _clean_html(payload.content_html, payload.content_text)
        cur.execute("""
            INSERT INTO email_campaigns
                (user_id,smtp_account_id,contact_group_id,idempotency_key,name,subject,content_text,content_html,
                 postal_address,status,scheduled_at,total_recipients)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (uid,account["account_id"],payload.contact_group_id,str(payload.idempotency_key),payload.name,payload.subject,
              payload.content_text,safe_html,payload.postal_address,status,scheduled_utc,len(recipients)))
        campaign_id = cur.lastrowid
        cur.executemany("""
            INSERT INTO email_campaign_recipients
                (campaign_id,user_id,contact_id,email,first_name,last_name,status,next_attempt_at)
            VALUES (%s,%s,%s,%s,%s,%s,'queued',UTC_TIMESTAMP(6))
        """, [(campaign_id,uid,r["contact_id"],r["email"],r["first_name"],r["last_name"]) for r in recipients])
        cur.execute("INSERT INTO email_campaign_events (user_id,campaign_id,event_type,event_message) VALUES (%s,%s,'created',%s)", (uid,campaign_id,f"Campaign created with {len(recipients)} eligible recipients."))
        db.commit()
        return {"success": True, "campaign_id": campaign_id, "status": status, "total_recipients": len(recipients), "message": "Campaign scheduled." if status == "scheduled" else "Campaign queued in MySQL and will be sent by the background worker."}
    except HTTPException:
        db.rollback(); raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to create the email campaign.") from exc
    finally:
        cur.close(); db.close()


@router.get("/campaigns")
def list_campaigns(user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""
            SELECT c.campaign_id,c.name,c.subject,c.status,c.pause_reason,c.scheduled_at,
                   c.contact_group_id,g.group_name,c.total_recipients,c.sent_count,c.failed_count,c.skipped_count,c.created_at,
                   a.smtp_email AS from_email
            FROM email_campaigns c
            JOIN email_smtp_accounts a ON a.account_id=c.smtp_account_id
            LEFT JOIN contact_groups g ON g.contact_group_id=c.contact_group_id AND g.user_id=c.user_id
            WHERE c.user_id=%s ORDER BY c.campaign_id DESC LIMIT 200
        """, (uid,))
        return {"campaigns": [_dt_fields(row) for row in cur.fetchall()]}
    finally:
        cur.close(); db.close()


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: int, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""
            SELECT c.*,a.smtp_email AS from_email,a.from_name,g.group_name
            FROM email_campaigns c
            JOIN email_smtp_accounts a ON a.account_id=c.smtp_account_id
            LEFT JOIN contact_groups g ON g.contact_group_id=c.contact_group_id AND g.user_id=c.user_id
            WHERE c.campaign_id=%s AND c.user_id=%s
        """, (campaign_id,uid))
        campaign = cur.fetchone()
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found.")
        cur.execute("SELECT status,COUNT(*) AS count FROM email_campaign_recipients WHERE campaign_id=%s AND user_id=%s GROUP BY status", (campaign_id,uid))
        campaign["recipient_status_counts"] = {row["status"]: row["count"] for row in cur.fetchall()}
        cur.execute("SELECT recipient_id,email,status,attempts,last_error_code,last_error_message,sent_at FROM email_campaign_recipients WHERE campaign_id=%s AND user_id=%s ORDER BY recipient_id DESC LIMIT 200", (campaign_id,uid))
        campaign["recent_recipients"] = [_dt_fields(row) for row in cur.fetchall()]
        return _dt_fields(campaign)
    finally:
        cur.close(); db.close()


@router.post("/campaigns/{campaign_id}/cancel")
def cancel_campaign(campaign_id: int, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id)
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("UPDATE email_campaigns SET status='cancelled',pause_reason=NULL,resume_at=NULL WHERE campaign_id=%s AND user_id=%s AND status IN ('scheduled','sending','paused')", (campaign_id,uid))
        if cur.rowcount == 0:
            cur.execute("SELECT campaign_id FROM email_campaigns WHERE campaign_id=%s AND user_id=%s", (campaign_id,uid))
            if not cur.fetchone(): raise HTTPException(status_code=404, detail="Campaign not found.")
            raise HTTPException(status_code=409, detail="This campaign can no longer be cancelled.")
        cur.execute("UPDATE email_campaign_recipients SET status='skipped',last_error_code='CAMPAIGN_CANCELLED',lease_until=NULL WHERE campaign_id=%s AND status='queued'", (campaign_id,))
        skipped = cur.rowcount
        cur.execute("UPDATE email_campaigns SET skipped_count=skipped_count+%s WHERE campaign_id=%s", (skipped,campaign_id))
        cur.execute("INSERT INTO email_campaign_events (user_id,campaign_id,event_type,event_message) VALUES (%s,%s,'cancelled','Campaign cancelled by account owner.')", (uid,campaign_id))
        db.commit()
        return {"success": True, "message": "Campaign cancelled. Messages already accepted by Gmail cannot be recalled."}
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


@router.post("/campaigns/{campaign_id}/pause")
def pause_campaign(campaign_id: int, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id); db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("UPDATE email_campaigns SET status='paused',pause_reason='manual',resume_at=NULL WHERE campaign_id=%s AND user_id=%s AND status IN ('scheduled','sending')", (campaign_id,uid))
        if cur.rowcount == 0: raise HTTPException(status_code=404, detail="Campaign not found or cannot be paused.")
        db.commit(); return {"success": True, "message": "Campaign paused."}
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


@router.post("/campaigns/{campaign_id}/resume")
def resume_campaign(campaign_id: int, user_id: int = Depends(get_current_user_id)):
    uid = _user_id(user_id); db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""
            UPDATE email_campaigns c JOIN email_smtp_accounts a ON a.account_id=c.smtp_account_id
            SET c.status='sending',c.pause_reason=NULL,c.resume_at=NULL,c.scheduled_at=NULL
            WHERE c.campaign_id=%s AND c.user_id=%s AND c.status='paused' AND a.account_status='connected'
        """, (campaign_id,uid))
        if cur.rowcount == 0: raise HTTPException(status_code=409, detail="Campaign cannot be resumed. Check the Gmail SMTP connection and campaign status.")
        db.commit(); return {"success": True, "message": "Campaign resumed."}
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()


@router.get("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_landing(token: str):
    valid = verify_unsubscribe_token(token)
    if not valid:
        return HTMLResponse("<h2>Invalid or expired unsubscribe link</h2>", status_code=400)
    post_url = f"{campaign_settings.public_api_url}/api/campaign/email/unsubscribe/{html.escape(token)}"
    return HTMLResponse(f"""<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'><title>Unsubscribe</title></head><body style='font-family:Arial,sans-serif;max-width:560px;margin:60px auto;padding:24px;color:#182230'><h2>Unsubscribe from these emails</h2><p>Confirm below to stop receiving marketing emails from this sender.</p><form method='post' action='{post_url}'><button style='padding:12px 20px;border:0;border-radius:8px;background:#111827;color:white;font-size:15px'>Unsubscribe</button></form></body></html>""")


@router.post("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_confirm(token: str):
    valid = verify_unsubscribe_token(token)
    if not valid:
        return HTMLResponse("<h2>Invalid or expired unsubscribe link</h2>", status_code=400)
    recipient_id, uid = valid
    db = get_campaign_db(); cur = _cursor(db)
    try:
        cur.execute("SELECT contact_id,email,campaign_id FROM email_campaign_recipients WHERE recipient_id=%s AND user_id=%s", (recipient_id,uid))
        recipient = cur.fetchone()
        if not recipient:
            return HTMLResponse("<h2>Unsubscribe link not found</h2>", status_code=404)
        cur.execute("UPDATE contacts SET consent_status='unsubscribed' WHERE contact_id=%s AND user_id=%s AND email IS NOT NULL", (recipient["contact_id"],uid))
        cur.execute("INSERT INTO email_suppressions (user_id,email,reason) VALUES (%s,%s,'unsubscribe') ON DUPLICATE KEY UPDATE reason='unsubscribe'", (uid,recipient["email"]))
        cur.execute("SELECT campaign_id,COUNT(*) AS n FROM email_campaign_recipients WHERE contact_id=%s AND user_id=%s AND status='queued' GROUP BY campaign_id", (recipient["contact_id"],uid))
        counts = cur.fetchall()
        cur.execute("UPDATE email_campaign_recipients SET status='skipped',last_error_code='UNSUBSCRIBED',lease_until=NULL WHERE contact_id=%s AND user_id=%s AND status='queued'", (recipient["contact_id"],uid))
        for item in counts:
            cur.execute("UPDATE email_campaigns SET skipped_count=skipped_count+%s WHERE campaign_id=%s", (item["n"],item["campaign_id"]))
        db.commit()
        return HTMLResponse("<h2>You have been unsubscribed</h2><p>You will not receive further marketing emails from this sender.</p>")
    except Exception:
        db.rollback(); raise
    finally:
        cur.close(); db.close()
