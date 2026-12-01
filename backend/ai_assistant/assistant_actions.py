"""Pending-action storage and explicit server-side approval execution."""
from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import HTTPException
from app.database import get_db
from .assistant_config import AGENT_ACTION_EXPIRY_MINUTES


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _decode(value: Any, fallback: Any):
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def create_pending_action(
    user_id: int,
    conversation_id: str,
    action_type: str,
    payload: dict[str, Any],
    preview: dict[str, Any],
) -> dict[str, Any]:
    action_id = str(uuid.uuid4())
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        connection.start_transaction()
        cursor.execute(
            """SELECT conversation_id FROM ai_assistant_conversations
               WHERE conversation_id=%s AND user_id=%s AND status='active' FOR UPDATE""",
            (conversation_id, int(user_id)),
        )
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="The assistant conversation is not available for this account.")
        cursor.execute(
            """INSERT INTO ai_assistant_actions
               (action_id,user_id,conversation_id,action_type,status,payload_json,preview_json,
                expires_at,created_at,updated_at)
               VALUES (%s,%s,%s,%s,'pending_approval',%s,%s,
                       DATE_ADD(UTC_TIMESTAMP(6), INTERVAL %s MINUTE),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))""",
            (action_id, int(user_id), conversation_id, action_type, _json(payload), _json(preview), AGENT_ACTION_EXPIRY_MINUTES),
        )
        connection.commit()
        return {
            "action_id": action_id,
            "action_type": action_type,
            "status": "pending_approval",
            "expires_in_minutes": AGENT_ACTION_EXPIRY_MINUTES,
            "preview": preview,
            "requires_user_approval": True,
        }
    except HTTPException:
        if connection:
            connection.rollback()
        raise
    except Exception as exc:
        if connection:
            connection.rollback()
        raise RuntimeError("Unable to prepare the requested approval action.") from exc
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def list_pending_actions(user_id: int, conversation_id: str | None = None) -> list[dict[str, Any]]:
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """UPDATE ai_assistant_actions SET status='expired',updated_at=UTC_TIMESTAMP(6)
               WHERE user_id=%s AND status='pending_approval' AND expires_at<=UTC_TIMESTAMP(6)""",
            (int(user_id),),
        )
        # Recover approvals left in 'executing' by a process crash or EC2 restart.
        cursor.execute(
            """UPDATE ai_assistant_actions SET status='failed',
               result_json=%s,completed_at=UTC_TIMESTAMP(6),updated_at=UTC_TIMESTAMP(6)
               WHERE user_id=%s AND status='executing'
                 AND updated_at < DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 15 MINUTE)""",
            (_json({"error": "Execution did not complete; check the relevant workspace before retrying."}), int(user_id)),
        )
        connection.commit()
        sql = """SELECT action_id,conversation_id,action_type,status,preview_json,expires_at,created_at
                 FROM ai_assistant_actions WHERE user_id=%s AND status='pending_approval'"""
        params: list[Any] = [int(user_id)]
        if conversation_id:
            sql += " AND conversation_id=%s"
            params.append(conversation_id)
        sql += " ORDER BY created_at DESC LIMIT 30"
        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()
        return [
            {
                "action_id": str(row["action_id"]),
                "conversation_id": str(row["conversation_id"]),
                "action_type": row["action_type"],
                "status": row["status"],
                "preview": _decode(row.get("preview_json"), {}),
                "expires_at": row["expires_at"].isoformat() if row.get("expires_at") else None,
                "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
            }
            for row in rows
        ]
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _get_action_for_execution(user_id: int, action_id: str) -> dict[str, Any]:
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor(dictionary=True)
        connection.start_transaction()
        cursor.execute(
            """SELECT action_id,conversation_id,action_type,status,payload_json,preview_json,expires_at
               FROM ai_assistant_actions WHERE action_id=%s AND user_id=%s FOR UPDATE""",
            (action_id, int(user_id)),
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        if row["status"] != "pending_approval":
            raise HTTPException(status_code=409, detail=f"This action is {row['status']} and cannot be approved.")
        cursor.execute(
            """UPDATE ai_assistant_actions SET status='executing',approved_at=UTC_TIMESTAMP(6),
               updated_at=UTC_TIMESTAMP(6) WHERE action_id=%s AND user_id=%s AND status='pending_approval'
                 AND expires_at>UTC_TIMESTAMP(6)""",
            (action_id, int(user_id)),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=410, detail="This approval has expired. Ask the assistant to prepare it again.")
        connection.commit()
        return {
            "action_id": str(row["action_id"]),
            "conversation_id": str(row["conversation_id"]),
            "action_type": row["action_type"],
            "payload": _decode(row.get("payload_json"), {}),
            "preview": _decode(row.get("preview_json"), {}),
        }
    except Exception:
        if connection:
            connection.rollback()
        raise
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _complete_action(user_id: int, action_id: str, status: str, result: dict[str, Any] | None = None) -> None:
    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        cursor.execute(
            """UPDATE ai_assistant_actions SET status=%s,result_json=%s,completed_at=UTC_TIMESTAMP(6),
               updated_at=UTC_TIMESTAMP(6) WHERE action_id=%s AND user_id=%s""",
            (status, _json(result or {}), action_id, int(user_id)),
        )
        connection.commit()
    except Exception:
        if connection:
            connection.rollback()
        raise
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _append_action_message(user_id: int, conversation_id: str, content: str) -> None:
    """Persist a concise assistant-side record so the conversation remains auditable."""
    connection = cursor = None
    try:
        connection = get_db(); cursor = connection.cursor()
        cursor.execute(
            """INSERT INTO ai_assistant_messages
               (conversation_id,role,content,status,created_at)
               SELECT conversation_id,'assistant',%s,'completed',UTC_TIMESTAMP(6)
               FROM ai_assistant_conversations
               WHERE conversation_id=%s AND user_id=%s AND status='active'""",
            (content[:2000], conversation_id, int(user_id)),
        )
        if cursor.rowcount:
            cursor.execute(
                """UPDATE ai_assistant_conversations SET last_message_at=UTC_TIMESTAMP(6),
                   updated_at=UTC_TIMESTAMP(6) WHERE conversation_id=%s AND user_id=%s""",
                (conversation_id, int(user_id)),
            )
        connection.commit()
    except Exception:
        if connection:
            connection.rollback()
        # The action result is authoritative; a history-write failure must not repeat it.
    finally:
        if cursor: cursor.close()
        if connection: connection.close()


def reject_action(user_id: int, action_id: str) -> dict[str, Any]:
    connection = cursor = None
    conversation_id = None
    try:
        connection = get_db()
        cursor = connection.cursor(dictionary=True)
        connection.start_transaction()
        cursor.execute(
            """SELECT conversation_id FROM ai_assistant_actions
               WHERE action_id=%s AND user_id=%s AND status='pending_approval'
                 AND expires_at>UTC_TIMESTAMP(6) FOR UPDATE""",
            (action_id, int(user_id)),
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="A pending approval was not found. It may have expired or already been handled.")
        conversation_id = str(row["conversation_id"])
        cursor.execute(
            """UPDATE ai_assistant_actions SET status='rejected',completed_at=UTC_TIMESTAMP(6),
               updated_at=UTC_TIMESTAMP(6) WHERE action_id=%s AND user_id=%s AND status='pending_approval'""",
            (action_id, int(user_id)),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=409, detail="This approval has already been handled.")
        connection.commit()
        _append_action_message(user_id, conversation_id, "The proposed action was rejected. No application change was made.")
        return {"success": True, "status": "rejected", "conversation_id": conversation_id,
                "message": "The action was rejected. No application change was made."}
    except HTTPException:
        if connection: connection.rollback()
        raise
    except Exception as exc:
        if connection: connection.rollback()
        raise RuntimeError("Unable to reject this action.") from exc
    finally:
        if cursor: cursor.close()
        if connection: connection.close()


def _execute_business_profile_update(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "owner_name": ("owner_name", 160),
        "phone_number": ("phone_number", 30),
        "business_name": ("business_name", 180),
        "business_type": ("business_type", 160),
        "about_business": ("about_business", 5000),
        "year_established": ("year_established", None),
        "google_review_link": ("google_review_link", 2048),
        "instagram_link": ("instagram_link", 2048),
        "facebook_link": ("facebook_link", 2048),
    }
    values: dict[str, Any] = {}
    for key, value in payload.items():
        if key not in allowed:
            raise HTTPException(status_code=400, detail=f"Unsupported business profile field: {key}")
        if key == "year_established":
            try:
                value = int(value)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="Year established must be a number.") from exc
            if value < 1800 or value > 2100:
                raise HTTPException(status_code=422, detail="Year established is outside the supported range.")
        elif value is not None:
            value = str(value).strip()
            if key in {"google_review_link", "instagram_link", "facebook_link"} and value:
                from urllib.parse import urlparse
                parsed = urlparse(value)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    raise HTTPException(status_code=422, detail=f"{key} must be a valid http or https URL.")
            if len(value) > allowed[key][1]:
                raise HTTPException(status_code=422, detail=f"{key} is too long.")
            if any(ord(ch) < 32 and ch not in "\t\n" for ch in value):
                raise HTTPException(status_code=422, detail=f"{key} contains invalid characters.")
        values[key] = value
    if not values:
        raise HTTPException(status_code=422, detail="No business profile fields were supplied.")

    connection = cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        assignments = ", ".join(f"{column}=%s" for column in values)
        cursor.execute(
            f"UPDATE business_info SET {assignments} WHERE user_id=%s",
            (*values.values(), int(user_id)),
        )
        if cursor.rowcount == 0:
            cursor.execute("SELECT business_id FROM business_info WHERE user_id=%s LIMIT 1", (int(user_id),))
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="No business profile exists yet. Complete Business Information before updating it.")
        connection.commit()
        return {"success": True, "message": "Business profile updated successfully.", "updated_fields": list(values)}
    except HTTPException:
        if connection:
            connection.rollback()
        raise
    except Exception as exc:
        if connection:
            connection.rollback()
        raise RuntimeError("Unable to update the business profile.") from exc
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def _execute_campaign_action(user_id: int, action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Reuse the established campaign route/service instead of duplicating queue logic."""
    try:
        from campaign.email.email_routes import (
            create_campaign, pause_campaign, resume_campaign, cancel_campaign,
        )
        from campaign.email.email_schemas import CampaignCreateRequest
    except Exception as exc:
        raise HTTPException(status_code=503, detail="The Campaign Email module is not installed or available.") from exc

    if action_type == "campaign.create_email":
        campaign_payload = CampaignCreateRequest.model_validate(payload)
        return create_campaign(campaign_payload, user_id=int(user_id))
    campaign_id = int(payload.get("campaign_id") or 0)
    if campaign_id <= 0:
        raise HTTPException(status_code=422, detail="Campaign ID is invalid.")
    if action_type == "campaign.pause":
        return pause_campaign(campaign_id, user_id=int(user_id))
    if action_type == "campaign.resume":
        return resume_campaign(campaign_id, user_id=int(user_id))
    if action_type == "campaign.cancel":
        return cancel_campaign(campaign_id, user_id=int(user_id))
    raise HTTPException(status_code=400, detail="Unsupported campaign action.")


def _execute_create_contact_group(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Reuse the campaign module's validated contact-group endpoint."""
    try:
        from campaign.email.email_routes import create_contact_group
        from campaign.email.email_schemas import ContactGroupCreate
        request = ContactGroupCreate.model_validate(payload)
        return create_contact_group(request, user_id=int(user_id))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="The contact group could not be created. Check the Contacts page before retrying.") from exc


def _execute_create_contact(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        from campaign.email.email_routes import create_contacts
        from campaign.email.email_schemas import ContactsCreateRequest
        request = ContactsCreateRequest.model_validate({"contacts": [payload["contact"]]})
        result = create_contacts(request, user_id=int(user_id))
        result["message"] = "Contact record saved successfully."
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="The contact could not be saved. Check the Contacts page before retrying.") from exc


def approve_action(user_id: int, action_id: str) -> dict[str, Any]:
    action = _get_action_for_execution(user_id, action_id)
    try:
        action_type = action["action_type"]
        payload = action["payload"]
        if action_type == "business.update_profile":
            result = _execute_business_profile_update(user_id, payload)
        elif action_type in {"campaign.create_email", "campaign.pause", "campaign.resume", "campaign.cancel"}:
            result = _execute_campaign_action(user_id, action_type, payload)
        elif action_type == "campaign.create_contact_group":
            result = _execute_create_contact_group(user_id, payload)
        elif action_type == "campaign.create_contact":
            result = _execute_create_contact(user_id, payload)
        else:
            raise HTTPException(status_code=400, detail="This approval type is not supported.")
        _complete_action(user_id, action_id, "completed", result)
        message = result.get("message")
        if not message and action_type == "campaign.create_contact_group":
            message = f"Contact group '{result.get('group_name') or payload.get('group_name')}' created successfully."
        elif not message and action_type == "campaign.create_contact":
            message = f"Contact saved successfully. {int(result.get('inserted') or 0)} new and {int(result.get('updated') or 0)} updated."
        elif not message and action_type == "business.update_profile":
            message = "Business profile updated successfully."
        final_message = message or "The approved action completed."
        _append_action_message(user_id, action["conversation_id"], final_message)
        return {"success": True, "status": "completed", "conversation_id": action["conversation_id"],
                "message": final_message, "result": result}
    except Exception as exc:
        try:
            _complete_action(user_id, action_id, "failed", {"error": str(exc)[:400]})
        except Exception:
            pass
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=503, detail="The approved action could not be completed. Check the relevant workspace page before retrying.") from exc
