"""Concrete platform tools currently exposed to the assistant.

Every query is scoped to the authenticated user_id supplied by the server.
Mutations create pending approval records; they do not execute here.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from app.database import get_db
from .assistant_actions import create_pending_action
from .assistant_context import load_business_context
from .assistant_tool_registry import AssistantTool, register_tool


def _campaign_db():
    try:
        from campaign.database import get_campaign_db
        return get_campaign_db()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Campaign workspace is not available. Check its database configuration and router installation.") from exc


def _cursor(connection):
    return connection.cursor(dictionary=True)


def _business_get(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    context = load_business_context(user_id)
    account = context.get("account_profile") or {}
    if not context.get("profile_configured"):
        return {
            "success": True,
            "account_profile": account,
            "profile_configured": False,
            "message": "No business profile has been saved for this account yet.",
        }
    profile = context.get("business_profile") or {}
    safe_profile = {
        key: profile.get(key) for key in (
            "owner_name", "phone_number", "business_name", "business_type", "about_business",
            "year_established", "google_review_link", "instagram_link", "facebook_link", "updated_at",
        )
    }
    safe_profile["staff_members"] = [
        {"role": member.get("role"), "name": member.get("name")}
        for member in profile.get("staff_members", [])
    ]
    return {
        "success": True,
        "account_profile": account,
        "profile_configured": True,
        "business_profile": safe_profile,
    }


def _business_update_prepare(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "owner_name": 160, "phone_number": 30, "business_name": 180,
        "business_type": 160, "about_business": 5000, "year_established": 4,
        "google_review_link": 2048, "instagram_link": 2048, "facebook_link": 2048,
    }
    proposed_fields = args.get("updates") if isinstance(args.get("updates"), dict) else args
    changes = {key: value for key, value in proposed_fields.items() if key in allowed and value is not None}
    if not changes:
        raise HTTPException(status_code=422, detail="Provide at least one supported field to update.")
    for key, value in changes.items():
        if key == "year_established":
            try:
                year = int(value)
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=422, detail="Year established must be a number.") from exc
            if year < 1800 or year > 2100:
                raise HTTPException(status_code=422, detail="Year established must be between 1800 and 2100.")
            changes[key] = year
        else:
            value = str(value).strip()
            if len(value) > allowed[key]:
                raise HTTPException(status_code=422, detail=f"{key} exceeds the allowed length.")
            if key in {"google_review_link", "instagram_link", "facebook_link"} and value:
                from urllib.parse import urlparse
                parsed = urlparse(value)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    raise HTTPException(status_code=422, detail=f"{key} must be a valid http or https URL.")
            if any(ord(ch) < 32 and ch not in "\t\n" for ch in value):
                raise HTTPException(status_code=422, detail=f"{key} contains invalid control characters.")
            changes[key] = value

    current = load_business_context(user_id).get("business_profile")
    if not current:
        raise HTTPException(status_code=404, detail="No business profile exists yet. Complete Business Information first.")
    before_after = {
        key: {"current": current.get(key), "proposed": value}
        for key, value in changes.items()
    }
    action = create_pending_action(
        user_id, conversation_id, "business.update_profile", changes,
        {"title": "Update business information", "changes": before_after,
         "warning": "No profile data will change until you approve this request."},
    )
    return {"success": True, "requires_user_approval": True, "pending_action": action}


def _campaign_overview(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    db = _campaign_db(); cur = _cursor(db)
    try:
        cur.execute("SELECT COUNT(*) AS count FROM email_campaigns WHERE user_id=%s", (user_id,))
        campaigns = int(cur.fetchone()["count"] or 0)
        cur.execute("SELECT COUNT(*) AS count FROM contacts WHERE user_id=%s", (user_id,))
        contacts = int(cur.fetchone()["count"] or 0)
        cur.execute("""SELECT COUNT(*) AS count FROM contacts c
                       LEFT JOIN email_suppressions s ON s.user_id=c.user_id AND s.email=c.email
                       WHERE c.user_id=%s AND c.email IS NOT NULL
                         AND c.consent_status='subscribed' AND s.suppression_id IS NULL""", (user_id,))
        eligible = int(cur.fetchone()["count"] or 0)
        cur.execute("SELECT COUNT(*) AS count FROM email_smtp_accounts WHERE user_id=%s AND account_status='connected'", (user_id,))
        senders = int(cur.fetchone()["count"] or 0)
        cur.execute("SELECT COALESCE(SUM(sent_count),0) AS sent, COALESCE(SUM(failed_count),0) AS failed FROM email_campaigns WHERE user_id=%s", (user_id,))
        totals = cur.fetchone() or {}
        return {"success": True, "campaigns": campaigns, "contacts": contacts,
                "eligible_subscribed_email_contacts": eligible, "connected_gmail_senders": senders,
                "sent_total": int(totals.get("sent") or 0), "failed_total": int(totals.get("failed") or 0),
                "delivery_method": "Existing Gmail SMTP campaign queue"}
    finally:
        cur.close(); db.close()


def _campaign_senders(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    db = _campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""SELECT account_id AS sender_id,smtp_email AS email,from_name,account_status,last_tested_at
                       FROM email_smtp_accounts WHERE user_id=%s AND account_status<>'disabled'
                       ORDER BY account_id DESC""", (user_id,))
        return {"success": True, "senders": cur.fetchall()}
    finally:
        cur.close(); db.close()


def _campaign_groups(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    db = _campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""SELECT g.contact_group_id,g.group_name,g.description,
                           COUNT(c.contact_id) AS total_contacts,
                           SUM(CASE WHEN c.email IS NOT NULL AND c.consent_status='subscribed'
                                    AND es.suppression_id IS NULL THEN 1 ELSE 0 END) AS eligible_email_contacts
                       FROM contact_groups g
                       LEFT JOIN contacts c ON c.contact_group_id=g.contact_group_id AND c.user_id=g.user_id
                       LEFT JOIN email_suppressions es ON es.user_id=c.user_id AND es.email=c.email
                       WHERE g.user_id=%s
                       GROUP BY g.contact_group_id,g.group_name,g.description
                       ORDER BY g.group_name""", (user_id,))
        rows = cur.fetchall()
        for row in rows:
            row["total_contacts"] = int(row.get("total_contacts") or 0)
            row["eligible_email_contacts"] = int(row.get("eligible_email_contacts") or 0)
        return {"success": True, "groups": rows}
    finally:
        cur.close(); db.close()


def _campaign_contacts(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    """List only the authenticated user's contacts; return no consent evidence beyond saved status."""
    search = str(args.get("search") or "").strip()[:120]
    group_id = args.get("contact_group_id")
    group_id = int(group_id) if group_id not in (None, "") else None
    limit = max(1, min(int(args.get("limit") or 25), 100))
    offset = max(0, min(int(args.get("offset") or 0), 100000))
    try:
        from campaign.email.email_routes import list_contacts
        result = list_contacts(limit=limit, offset=offset, search=search,
                               contact_group_id=group_id, user_id=int(user_id))
        # Minimize personal data sent to the LLM; phone numbers are opt-in per query.
        include_phone = args.get("include_phone") is True
        safe_contacts = []
        for row in result.get("contacts", []):
            safe_row = {key: row.get(key) for key in (
                "contact_id", "contact_group_id", "group_name", "email", "first_name",
                "last_name", "consent_status", "email_eligible", "created_at",
            )}
            if include_phone:
                safe_row["phone_number"] = row.get("phone_number")
            safe_contacts.append(safe_row)
        return {**result, "contacts": safe_contacts}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Contacts are not available right now.") from exc


def _campaign_contact_prepare(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    email = str(args.get("email") or "").strip().lower() or None
    phone = str(args.get("phone_number") or "").strip() or None
    first = str(args.get("first_name") or "").strip()[:120]
    last = str(args.get("last_name") or "").strip()[:120]
    group_id = int(args.get("contact_group_id") or 0)
    consent_confirmed = args.get("consent_confirmed") is True
    consent_source = str(args.get("consent_source") or "").strip()[:200]
    if not email and not phone:
        raise HTTPException(status_code=422, detail="Provide at least an email address or phone number.")
    if group_id <= 0:
        raise HTTPException(status_code=422, detail="A contact group is required.")
    if email and (not consent_confirmed or not consent_source):
        raise HTTPException(status_code=422, detail="Email contacts require confirmed marketing consent and a consent source. The assistant cannot assume consent.")

    db = _campaign_db(); cur = _cursor(db)
    try:
        cur.execute("SELECT contact_group_id,group_name FROM contact_groups WHERE contact_group_id=%s AND user_id=%s", (group_id, user_id))
        group = cur.fetchone()
        if not group:
            raise HTTPException(status_code=404, detail="Contact group not found for this account.")
    finally:
        cur.close(); db.close()

    try:
        from campaign.email.email_schemas import ContactsCreateRequest
        validated = ContactsCreateRequest.model_validate({"contacts": [{
            "email": email,
            "phone_number": phone,
            "first_name": first,
            "last_name": last,
            "contact_group_id": group_id,
            "consent_confirmed": consent_confirmed if email else False,
            "consent_source": consent_source if email else "",
        }]})
        contact_payload = validated.contacts[0].model_dump()
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=422, detail="The contact details or consent information are invalid.") from exc
    action = create_pending_action(
        user_id, conversation_id, "campaign.create_contact", {"contact": contact_payload},
        {"title": "Add or update contact", "contact_name": " ".join(x for x in (first, last) if x),
         "email": email, "phone_number": phone, "contact_group_name": group["group_name"],
         "email_consent": "Confirmed" if email and consent_confirmed else ("Not provided" if email else "Not applicable to phone-only contact"),
         "consent_source": consent_source if email else None,
         "warning": "No contact data will change until you approve. Existing unsubscribed email contacts will not be silently re-subscribed."},
    )
    return {"success": True, "requires_user_approval": True, "pending_action": action}


def _campaign_list(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    db = _campaign_db(); cur = _cursor(db)
    try:
        cur.execute("""SELECT c.campaign_id,c.name,c.subject,c.status,c.pause_reason,c.scheduled_at,
                           g.group_name,c.total_recipients,c.sent_count,c.failed_count,c.skipped_count,
                           c.created_at,a.smtp_email AS from_email
                       FROM email_campaigns c
                       JOIN email_smtp_accounts a ON a.account_id=c.smtp_account_id
                       LEFT JOIN contact_groups g ON g.contact_group_id=c.contact_group_id AND g.user_id=c.user_id
                       WHERE c.user_id=%s ORDER BY c.campaign_id DESC LIMIT 30""", (user_id,))
        rows = cur.fetchall()
        for row in rows:
            for key, value in list(row.items()):
                if isinstance(value, datetime):
                    row[key] = value.isoformat()
        return {"success": True, "campaigns": rows}
    finally:
        cur.close(); db.close()


def _campaign_create_email_prepare(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("campaign_name") or "").strip()
    subject = str(args.get("subject") or "").strip()
    body = str(args.get("body_text") or "").strip()
    postal_address = str(args.get("postal_address") or "").strip()
    sender_id = int(args.get("sender_id") or 0)
    group_id = int(args.get("contact_group_id") or 0)
    if len(name) < 2 or len(name) > 160:
        raise HTTPException(status_code=422, detail="Campaign name must contain 2 to 160 characters.")
    if not subject or len(subject) > 200:
        raise HTTPException(status_code=422, detail="Email subject is required and must be 200 characters or fewer.")
    if not body or len(body) > 100000:
        raise HTTPException(status_code=422, detail="Email body is required and must be 100,000 characters or fewer.")
    if not postal_address or len(postal_address) > 500:
        raise HTTPException(status_code=422, detail="A valid business postal address is required for the email footer.")
    if sender_id <= 0 or group_id <= 0:
        raise HTTPException(status_code=422, detail="Select a connected Gmail sender and a contact group.")

    scheduled_at = args.get("scheduled_at")
    if scheduled_at:
        try:
            parsed_schedule = datetime.fromisoformat(str(scheduled_at).replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="scheduled_at must be an ISO-8601 datetime with a timezone offset.") from exc
        if parsed_schedule.tzinfo is None:
            raise HTTPException(status_code=422, detail="scheduled_at must include a timezone offset.")
        scheduled_at = parsed_schedule.isoformat()

    db = _campaign_db(); cur = _cursor(db)
    try:
        cur.execute("SELECT account_id,smtp_email,from_name,account_status FROM email_smtp_accounts WHERE account_id=%s AND user_id=%s", (sender_id, user_id))
        sender = cur.fetchone()
        if not sender or sender["account_status"] != "connected":
            raise HTTPException(status_code=400, detail="The selected Gmail sender is not connected for this account.")
        cur.execute("SELECT contact_group_id,group_name FROM contact_groups WHERE contact_group_id=%s AND user_id=%s", (group_id, user_id))
        group = cur.fetchone()
        if not group:
            raise HTTPException(status_code=404, detail="The selected contact group does not belong to this account.")
        cur.execute("""SELECT COUNT(*) AS eligible FROM contacts c
                       LEFT JOIN email_suppressions s ON s.user_id=c.user_id AND s.email=c.email
                       WHERE c.user_id=%s AND c.contact_group_id=%s AND c.email IS NOT NULL
                         AND c.consent_status='subscribed' AND s.suppression_id IS NULL""", (user_id, group_id))
        eligible_count = int(cur.fetchone()["eligible"] or 0)
    finally:
        cur.close(); db.close()

    if eligible_count < 1:
        raise HTTPException(status_code=400, detail="This group has no currently eligible email contacts with valid marketing consent.")

    payload = {
        "idempotency_key": str(uuid.uuid4()),
        "name": name,
        "sender_id": sender_id,
        "subject": subject,
        "content_text": body,
        "content_html": None,
        "contact_ids": [],
        "contact_group_id": group_id,
        "all_subscribed_contacts": True,
        "postal_address": postal_address,
        "scheduled_at": scheduled_at,
    }
    preview = {
        "title": "Email campaign ready for approval",
        "campaign_name": name,
        "subject": subject,
        "sender_email": sender["smtp_email"],
        "sender_name": sender.get("from_name") or "",
        "contact_group_id": group_id,
        "contact_group_name": group["group_name"],
        "eligible_recipient_count_at_preview": eligible_count,
        "scheduled_at": scheduled_at,
        "body_preview": body[:1600],
        "postal_address": postal_address,
        "warning": "This is only a draft preview. No message has been queued or sent. Recipient eligibility will be checked again after approval.",
    }
    action = create_pending_action(user_id, conversation_id, "campaign.create_email", payload, preview)
    return {"success": True, "requires_user_approval": True, "pending_action": action}


def _campaign_control_prepare(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    campaign_id = int(args.get("campaign_id") or 0)
    action = str(args.get("action") or "").strip().lower()
    if campaign_id <= 0 or action not in {"pause", "resume", "cancel"}:
        raise HTTPException(status_code=422, detail="Provide a valid campaign ID and action: pause, resume, or cancel.")
    db = _campaign_db(); cur = _cursor(db)
    try:
        cur.execute("SELECT campaign_id,name,status,subject,total_recipients,sent_count FROM email_campaigns WHERE campaign_id=%s AND user_id=%s", (campaign_id, user_id))
        campaign = cur.fetchone()
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found for this account.")
        allowed = {
            "pause": {"sending", "scheduled"},
            "resume": {"paused"},
            "cancel": {"sending", "scheduled", "paused"},
        }
        if campaign["status"] not in allowed[action]:
            raise HTTPException(status_code=409, detail=f"Campaign status is {campaign['status']}; it cannot be {action}d.")
    finally:
        cur.close(); db.close()
    action_type = f"campaign.{action}"
    approval = create_pending_action(
        user_id, conversation_id, action_type, {"campaign_id": campaign_id},
        {"title": f"{action.title()} campaign", "campaign_id": campaign_id,
         "campaign_name": campaign["name"], "current_status": campaign["status"],
         "warning": f"The campaign will not be {action}d until you approve this request."},
    )
    return {"success": True, "requires_user_approval": True, "pending_action": approval}


def _campaign_group_prepare(user_id: int, conversation_id: str, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("group_name") or "").strip()
    description = str(args.get("description") or "").strip()
    if len(name) < 2 or len(name) > 120:
        raise HTTPException(status_code=422, detail="Group name must contain 2 to 120 characters.")
    if len(description) > 500:
        raise HTTPException(status_code=422, detail="Group description must be 500 characters or fewer.")
    action = create_pending_action(
        user_id, conversation_id, "campaign.create_contact_group",
        {"group_name": name, "description": description},
        {"title": "Create contact group", "group_name": name, "description": description,
         "warning": "No contact group will be created until you approve this request."},
    )
    return {"success": True, "requires_user_approval": True, "pending_action": action}


# Keep tool declarations small and deterministic. The model never receives raw SQL or DB handles.
_OBJ = {"type": "object", "additionalProperties": False}

register_tool(AssistantTool(
    name="business.get_profile",
    description="Read the current authenticated user's saved AI BrandPlus business profile and staff list.",
    parameters={**_OBJ, "properties": {}}, handler=_business_get,
))
register_tool(AssistantTool(
    name="business.prepare_profile_update",
    description="Prepare a proposed update to the current user's business profile. This creates a confirmation card and does not change data until approved.",
    parameters={**_OBJ, "properties": {
        "updates": {"type": "object", "additionalProperties": False, "properties": {
            "owner_name": {"type": "string"}, "phone_number": {"type": "string"},
            "business_name": {"type": "string"}, "business_type": {"type": "string"},
            "about_business": {"type": "string"}, "year_established": {"type": "integer"},
            "google_review_link": {"type": "string"}, "instagram_link": {"type": "string"},
            "facebook_link": {"type": "string"},
        }},
    }, "required": ["updates"]}, handler=_business_update_prepare, confirmation_required=True,
))
register_tool(AssistantTool(
    name="campaign.get_overview", description="Read this user's email campaign totals, contacts, consent-eligible email count, connected Gmail senders, sent and failed totals.",
    parameters={**_OBJ, "properties": {}}, handler=_campaign_overview,
))
register_tool(AssistantTool(
    name="campaign.list_senders", description="List this user's connected or errored Gmail SMTP sender accounts. Never return SMTP App Passwords.",
    parameters={**_OBJ, "properties": {}}, handler=_campaign_senders,
))
register_tool(AssistantTool(
    name="campaign.list_contact_groups", description="List this user's contact groups and counts of contacts eligible for email marketing.",
    parameters={**_OBJ, "properties": {}}, handler=_campaign_groups,
))
register_tool(AssistantTool(
    name="campaign.list_contacts",
    description="Search and list the authenticated user's contacts. Use only when needed and do not expose full personal data unnecessarily. Search can match name, email or phone; optionally filter by contact group.",
    parameters={**_OBJ, "properties": {
        "search": {"type": "string"}, "contact_group_id": {"type": "integer"},
        "include_phone": {"type": "boolean", "description": "Set true only when the user explicitly requests phone numbers."},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        "offset": {"type": "integer", "minimum": 0},
    }}, handler=_campaign_contacts,
))
register_tool(AssistantTool(
    name="campaign.prepare_add_contact",
    description="Prepare adding or updating a contact in one of the user's groups. Email contacts MUST have explicit confirmed marketing consent and a consent source; never infer consent. Phone-only contacts do not imply WhatsApp or SMS consent. No record is changed until user approval.",
    parameters={**_OBJ, "properties": {
        "email": {"type": "string"}, "phone_number": {"type": "string"},
        "first_name": {"type": "string"}, "last_name": {"type": "string"},
        "contact_group_id": {"type": "integer"}, "consent_confirmed": {"type": "boolean"},
        "consent_source": {"type": "string"},
    }, "required": ["contact_group_id"]}, handler=_campaign_contact_prepare, confirmation_required=True,
))
register_tool(AssistantTool(
    name="campaign.list_campaigns", description="List the most recent email campaigns belonging to the authenticated user and their statuses and delivery counts.",
    parameters={**_OBJ, "properties": {}}, handler=_campaign_list,
))
register_tool(AssistantTool(
    name="campaign.prepare_email_campaign",
    description="Prepare an email campaign draft for review. Use a connected sender ID and owned contact group ID obtained from tools. The tool never sends or queues email; it creates a user approval card. The postal_address must be supplied by the user or saved business data—never invent it. Only already-subscribed, unsuppressed email contacts in the selected group can receive the campaign.",
    parameters={**_OBJ, "properties": {
        "campaign_name": {"type": "string"}, "subject": {"type": "string"},
        "body_text": {"type": "string"}, "sender_id": {"type": "integer"},
        "contact_group_id": {"type": "integer"}, "postal_address": {"type": "string"},
        "scheduled_at": {"type": "string", "description": "Optional ISO-8601 datetime with timezone offset."},
    }, "required": ["campaign_name", "subject", "body_text", "sender_id", "contact_group_id", "postal_address"]},
    handler=_campaign_create_email_prepare, confirmation_required=True,
))
register_tool(AssistantTool(
    name="campaign.prepare_campaign_control",
    description="Prepare a pause, resume, or cancel operation for one of the user's email campaigns. The change is not applied until the user approves.",
    parameters={**_OBJ, "properties": {
        "campaign_id": {"type": "integer"}, "action": {"type": "string", "enum": ["pause", "resume", "cancel"]},
    }, "required": ["campaign_id", "action"]}, handler=_campaign_control_prepare, confirmation_required=True,
))
register_tool(AssistantTool(
    name="campaign.prepare_contact_group",
    description="Prepare creation of a contact group. A confirmation card is shown and no group is created until approval.",
    parameters={**_OBJ, "properties": {"group_name": {"type": "string"}, "description": {"type": "string"}},
    "required": ["group_name"]}, handler=_campaign_group_prepare, confirmation_required=True,
))
