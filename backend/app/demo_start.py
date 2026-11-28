"""First-save onboarding orchestration for AI Brand Plus.

This module deliberately contains NO dashboard, questionnaire, website, QR,
or coin-ledger SQL. It coordinates the existing FastAPI route handlers so the
same validation, generation, persistence, and billing logic is used by both
manual UI workflows and first-save onboarding.

The endpoint is retry-safe:
- Existing dashboards and questionnaires are reused.
- An existing published website is reused; an existing draft is published
  through the normal website-generation route.
- An existing QR linked to the selected dashboard + published website version
  is reused.
- A MySQL named lock serializes concurrent onboarding requests for one user.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.auth import get_current_user_id
from app.database import get_db
from app.pagination_source import PaginationParams, SortDirection
from app.coin_routes import (
    get_coin_balance as get_coin_balance_route,
    grant_starter_bonus,
)

# Reuse the current dashboard endpoints/handlers.
from app.dashboard_routes import (
    create_dashboard as create_dashboard_route,
    list_dashboards as list_dashboards_route,
)

# Reuse the current review questionnaire endpoints/handlers.
from app.query_routes import (
    generate_query_questions as generate_query_questions_route,
    get_saved_questions as get_saved_questions_route,
    save_questions as save_questions_route,
)

# Reuse the current website setup and publishing handlers.
from app.your_websie_backend.router import (
    create_website_questions as create_website_questions_route,
    generate_website as generate_website_route,
    get_website_setup as get_website_setup_route,
)
from app.your_websie_backend.schemas import WebsiteGenerateRequest

# Reuse the current QR route handlers and their request validation model.
from app.qr_backend.routes import (
    QRCreateRequest,
    create_qr as create_qr_route,
    list_qr_codes as list_qr_codes_route,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/demo-start",
    tags=["First-time Onboarding"],
)


# ---------------------------------------------------------------------------
# Workflow lock
# ---------------------------------------------------------------------------


def _acquire_user_lock(user_id: int):
    """Hold a connection-scoped MySQL lock during the complete orchestration."""
    db = None
    cursor = None
    lock_name = f"aibrandplus_demo_start_{int(user_id)}"

    try:
        db = get_db()
        cursor = db.cursor(dictionary=True)
        cursor.execute("SELECT GET_LOCK(%s, %s) AS acquired", (lock_name, 10))
        row = cursor.fetchone() or {}

        if row.get("acquired") != 1:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Your initial workspace setup is already running. "
                    "Please retry in a few moments."
                ),
            )

        return db, cursor, lock_name

    except HTTPException:
        if cursor:
            cursor.close()
        if db:
            db.close()
        raise
    except Exception as error:
        logger.exception("Could not acquire onboarding lock for user %s", user_id)
        if cursor:
            cursor.close()
        if db:
            db.close()
        raise HTTPException(
            status_code=503,
            detail="Workspace setup is temporarily unavailable. Please retry.",
        ) from error


def _release_user_lock(db, cursor, lock_name: str) -> None:
    """Release the lock on the same pooled connection that acquired it."""
    try:
        if cursor:
            cursor.execute("SELECT RELEASE_LOCK(%s) AS released", (lock_name,))
            cursor.fetchone()
    except Exception:
        logger.exception("Could not release onboarding lock %s", lock_name)
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                logger.exception("Could not close onboarding lock cursor")
        if db:
            try:
                db.close()
            except Exception:
                logger.exception("Could not return onboarding lock connection")


# ---------------------------------------------------------------------------
# Route-result validation helpers
# ---------------------------------------------------------------------------


def _require_dict(value: Any, step: str) -> dict:
    if not isinstance(value, dict):
        raise HTTPException(
            status_code=502,
            detail=f"The existing {step} workflow returned an invalid response.",
        )
    return value


def _require_id(value: Any, field_name: str, step: str) -> int:
    try:
        identifier = int(value)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=502,
            detail=f"The {step} workflow did not return a valid {field_name}.",
        )
    if identifier <= 0:
        raise HTTPException(
            status_code=502,
            detail=f"The {step} workflow did not return a valid {field_name}.",
        )
    return identifier


def _dashboard_name_for_business(business_name: str) -> str:
    """Return a valid default dashboard name within the existing API limit."""
    name = (business_name or "").strip()
    if not name:
        return "Dashboard"
    # Existing dashboard API allows at most 150 characters.
    return f"{name[:140].rstrip()} Reviews"[:150]


# ---------------------------------------------------------------------------
# Existing dashboard + review-question workflows
# ---------------------------------------------------------------------------


def _list_dashboard_response(user_id: int) -> dict:
    """Load the dashboard list through the existing dashboard handler."""
    pagination = PaginationParams(
        limit=1000,
        offset=0,
        direction=SortDirection.DESC,
    )
    return _require_dict(
        list_dashboards_route(pagination, user_id),
        "dashboard list",
    )


def _list_dashboards(user_id: int) -> list[dict]:
    listed = _list_dashboard_response(user_id)
    dashboards = listed.get("dashboards") or []
    if not isinstance(dashboards, list):
        raise HTTPException(
            status_code=502,
            detail="The existing dashboard workflow returned an invalid dashboard list.",
        )
    return dashboards


def _select_primary_dashboard(dashboards: list[dict]) -> dict | None:
    """Choose the oldest dashboard consistently for both status and setup."""
    if not dashboards:
        return None
    return _require_dict(
        min(dashboards, key=lambda item: int(item.get("dashboard_id") or 0)),
        "dashboard list",
    )


def _get_or_create_dashboard(user_id: int) -> tuple[dict, bool]:
    """Reuse the oldest dashboard or create the first dashboard normally."""
    listed = _list_dashboard_response(user_id)
    dashboards = listed.get("dashboards") or []
    if not isinstance(dashboards, list):
        raise HTTPException(
            status_code=502,
            detail="The existing dashboard workflow returned an invalid dashboard list.",
        )
    existing = _select_primary_dashboard(dashboards)
    if existing:
        return existing, False

    # Business Info has already been saved before this function is called.
    # The existing create route performs ownership checks and persistence.
    business = listed.get("business") or {}
    business_name = str(business.get("business_name") or "").strip()
    created = _require_dict(
        create_dashboard_route(
            {
                "dashboard_name": _dashboard_name_for_business(business_name),
                "language": "English",
            },
            user_id,
        ),
        "dashboard creation",
    )
    dashboard = _require_dict(created.get("dashboard"), "dashboard creation")
    return dashboard, True


def _ensure_review_questions(dashboard: dict, user_id: int) -> bool:
    """Reuse saved questions or generate + persist them using existing routes.

    Returns True only when this invocation generated and saved the questions.
    """
    dashboard_id = _require_id(
        dashboard.get("dashboard_id"),
        "dashboard_id",
        "dashboard",
    )

    saved = _require_dict(
        get_saved_questions_route(dashboard_id, user_id),
        "saved questionnaire",
    )
    existing_questions = saved.get("questions") or []
    existing_questions_are_valid = (
        isinstance(existing_questions, list)
        and 2 <= len(existing_questions) <= 8
        and all(
            isinstance(question, dict)
            and str(question.get("question") or "").strip()
            and isinstance(question.get("options"), list)
            and 2 <= len(question.get("options") or []) <= 20
            for question in existing_questions
        )
    )

    if existing_questions_are_valid:
        return False

    generated = _require_dict(
        generate_query_questions_route(
            {
                "dashboard_id": dashboard_id,
                "question_count": 4,
                "language": str(dashboard.get("language") or "English"),
            },
            user_id,
        ),
        "question generation",
    )
    questions = generated.get("questions")

    if not isinstance(questions, list) or not 2 <= len(questions) <= 8:
        raise HTTPException(
            status_code=502,
            detail="The review questionnaire generator returned an invalid question set.",
        )

    # Save through the same route used by Query Maker. That route performs the
    # existing validation and writes query + option records transactionally.
    saved_result = _require_dict(
        save_questions_route(
            {
                "dashboard_id": dashboard_id,
                "questions": questions,
            },
            user_id,
        ),
        "question saving",
    )
    if not saved_result.get("success"):
        raise HTTPException(
            status_code=502,
            detail="The existing Query Maker workflow did not confirm that questions were saved.",
        )
    return True


# ---------------------------------------------------------------------------
# Existing website-question + website-publishing workflows
# ---------------------------------------------------------------------------


def _get_or_publish_website(user_id: int) -> tuple[dict, bool]:
    """Return a published website version, creating it through existing routes.

    Returns (website_version, was_published_by_this_request).
    """
    setup = _require_dict(
        get_website_setup_route(user_id),
        "website setup",
    )
    version = setup.get("website_version")

    # A published active version is already a valid destination for the QR.
    if isinstance(version, dict) and str(version.get("html_code") or "").strip():
        _require_id(version.get("website_version_id"), "website_version_id", "website")
        if not str(version.get("public_url_id") or "").strip():
            raise HTTPException(
                status_code=502,
                detail="The published website is missing its public URL identifier.",
            )
        return version, False

    # No active draft exists yet. Generate it through the same route used by
    # the Your Website page. This route also creates the website workspace.
    questions = setup.get("questions") or []
    answers = setup.get("answers") or {}

    if not questions:
        generated_draft = _require_dict(
            create_website_questions_route(user_id),
            "website question generation",
        )
        questions = generated_draft.get("questions") or []
        answers = generated_draft.get("answers") or {}
        version = generated_draft.get("website_version")

    if not isinstance(questions, list) or not questions:
        raise HTTPException(
            status_code=502,
            detail="The website question workflow did not return any questions.",
        )

    if not isinstance(answers, dict):
        answers = {}

    request_answers = []
    for question in questions:
        question_id = _require_id(
            question.get("question_id"),
            "question_id",
            "website questionnaire",
        )
        request_answers.append(
            {
                "question_id": question_id,
                "answer": str(answers.get(str(question_id), "") or "").strip(),
            }
        )

    # The normal website route is responsible for required-answer validation,
    # AI/image generation, and centralized website billing (rule_no=2).
    # Do not invent missing business facts or bypass its validation.
    website_request = WebsiteGenerateRequest(answers=request_answers)
    published = _require_dict(
        generate_website_route(website_request, user_id),
        "website publishing",
    )

    website_version_id = _require_id(
        published.get("website_version_id"),
        "website_version_id",
        "website publishing",
    )
    public_url_id = str(published.get("public_url_id") or "").strip()
    if not public_url_id:
        raise HTTPException(
            status_code=502,
            detail="The website was generated but no public URL identifier was returned.",
        )

    # Return the same essential structure as get_website_setup for consumers.
    return {
        "website_version_id": website_version_id,
        "version_number": published.get("version_number"),
        "public_url_id": public_url_id,
        "published": True,
    }, True


# ---------------------------------------------------------------------------
# Existing QR workflows
# ---------------------------------------------------------------------------


def _get_or_create_qr(
    user_id: int,
    business_name: str,
    dashboard_id: int,
    website_version_id: int,
) -> tuple[dict, bool]:
    """Reuse an existing QR for this exact destination or create it normally."""
    listed = _require_dict(
        list_qr_codes_route(user_id),
        "QR list",
    )
    qr_codes = listed.get("qr_codes") or []

    for qr in qr_codes:
        try:
            same_dashboard = int(qr.get("dashboard_id")) == dashboard_id
            same_website = int(qr.get("website_version_id")) == website_version_id
        except (TypeError, ValueError):
            continue
        if same_dashboard and same_website and not bool(qr.get("is_deleted")):
            return _require_dict(qr, "QR list"), False

    qr_name = f"{(business_name or 'Business').strip()[:110]} QR"[:120]
    created = _require_dict(
        create_qr_route(
            QRCreateRequest(
                qr_name=qr_name,
                dashboard_id=dashboard_id,
                website_version_id=website_version_id,
            ),
            user_id,
        ),
        "QR creation",
    )
    qr = _require_dict(created.get("qr"), "QR creation")
    return qr, True


# ---------------------------------------------------------------------------
# Read-only setup status (also uses existing handlers)
# ---------------------------------------------------------------------------


@router.get("/status")
def get_first_save_workspace_status(
    user_id: int = Depends(get_current_user_id),
):
    """Report whether the three first-save assets are already complete.

    This endpoint performs no writes and no AI generation. It calls the
    existing dashboard, query, website, and QR read handlers so the frontend
    can detect incomplete onboarding across browsers and after local storage
    has been cleared.
    """
    try:
        dashboards = _list_dashboards(user_id)
        dashboard = _select_primary_dashboard(dashboards)

        if not dashboard:
            return {
                "success": True,
                "complete": False,
                "dashboard_exists": False,
                "review_questions_ready": False,
                "website_published": False,
                "qr_linked": False,
            }

        dashboard_id = _require_id(
            dashboard.get("dashboard_id"),
            "dashboard_id",
            "dashboard",
        )
        saved_questions = _require_dict(
            get_saved_questions_route(dashboard_id, user_id),
            "saved questionnaire",
        )
        questions = saved_questions.get("questions") or []
        review_questions_ready = (
            isinstance(questions, list)
            and 2 <= len(questions) <= 8
            and all(
                isinstance(question, dict)
                and str(question.get("question") or "").strip()
                and isinstance(question.get("options"), list)
                and 2 <= len(question.get("options") or []) <= 20
                for question in questions
            )
        )

        website_setup = _require_dict(
            get_website_setup_route(user_id),
            "website setup",
        )
        website_version = website_setup.get("website_version")
        website_version_id = None
        website_published = False
        if isinstance(website_version, dict):
            try:
                website_version_id = int(website_version.get("website_version_id"))
                if website_version_id <= 0:
                    website_version_id = None
            except (TypeError, ValueError):
                website_version_id = None
            website_published = bool(
                website_version_id
                and str(website_version.get("html_code") or "").strip()
                and str(website_version.get("public_url_id") or "").strip()
            )

        qr_linked = False
        if website_published and website_version_id:
            qr_result = _require_dict(
                list_qr_codes_route(user_id),
                "QR list",
            )
            qr_codes = qr_result.get("qr_codes") or []
            for qr in qr_codes:
                if not isinstance(qr, dict):
                    continue
                try:
                    if (
                        int(qr.get("dashboard_id") or 0) == dashboard_id
                        and int(qr.get("website_version_id") or 0) == website_version_id
                    ):
                        qr_linked = True
                        break
                except (TypeError, ValueError):
                    continue

        complete = bool(
            review_questions_ready and website_published and qr_linked
        )
        return {
            "success": True,
            "complete": complete,
            "dashboard_exists": True,
            "dashboard_id": dashboard_id,
            "review_questions_ready": review_questions_ready,
            "website_published": website_published,
            "website_version_id": website_version_id,
            "qr_linked": qr_linked,
        }

    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Could not read first-save setup status for user %s", user_id)
        raise HTTPException(
            status_code=500,
            detail="Unable to check your starter workspace status. Please try again.",
        ) from error


# ---------------------------------------------------------------------------
# Public orchestration endpoint
# ---------------------------------------------------------------------------


@router.post("/initialize")
def initialize_first_save_workspace(
    user_id: int = Depends(get_current_user_id),
):
    """Create the first review dashboard, starter website, and linked QR.

    The endpoint is intentionally bodyless. Call it only after
    POST /api/business/info succeeds for a user's first Business Info save,
    or when retrying a previously incomplete first-save setup.
    """
    lock_db = lock_cursor = lock_name = None
    current_step = "workspace setup"

    try:
        lock_db, lock_cursor, lock_name = _acquire_user_lock(user_id)

        # Rule 0 (50-coin welcome bonus) is the first onboarding operation.
        # The central coin module commits it once, and retries reuse the same
        # ledger entry instead of granting another bonus.
        current_step = "starter coin credit"
        starter_credit = grant_starter_bonus(user_id)

        current_step = "dashboard setup"
        dashboard, dashboard_created = _get_or_create_dashboard(user_id)
        dashboard_id = _require_id(
            dashboard.get("dashboard_id"),
            "dashboard_id",
            "dashboard",
        )

        current_step = "review questionnaire setup"
        review_questions_created = _ensure_review_questions(dashboard, user_id)

        business_name = str(dashboard.get("business_name") or "").strip()

        current_step = "website setup"
        website_version, website_published = _get_or_publish_website(user_id)
        website_version_id = _require_id(
            website_version.get("website_version_id"),
            "website_version_id",
            "website",
        )

        current_step = "QR setup"
        qr, qr_created = _get_or_create_qr(
            user_id=user_id,
            business_name=business_name,
            dashboard_id=dashboard_id,
            website_version_id=website_version_id,
        )

        # Read the post-setup wallet through the existing coin-balance handler.
        # This is informational only; a balance-read failure must not undo or
        # mark a completed dashboard/website/QR setup as failed.
        wallet_balance = None
        try:
            wallet_result = _require_dict(
                get_coin_balance_route(user_id),
                "coin balance",
            )
            wallet_balance = int(wallet_result.get("coin_balance") or 0)
        except Exception:
            logger.exception(
                "Could not read the post-onboarding coin balance for user %s",
                user_id,
            )

        return {
            "success": True,
            "message": "Your starter dashboard, website, and QR code are ready.",
            "already_initialized": not any(
                [
                    starter_credit.get("granted"),
                    dashboard_created,
                    review_questions_created,
                    website_published,
                    qr_created,
                ]
            ),
            "starter_credit": {
                "granted": bool(starter_credit.get("granted")),
                "already_granted": bool(starter_credit.get("already_granted")),
                "coins": int(starter_credit.get("coins") or 50),
                "coin_balance_after_credit": int(starter_credit.get("coin_balance") or 0),
                "transaction_id": starter_credit.get("transaction_id"),
            },
            "wallet": {
                "coin_balance": wallet_balance,
            },
            "dashboard": {
                "dashboard_id": dashboard_id,
                "dashboard_name": dashboard.get("dashboard_name"),
                "created": dashboard_created,
                "questions_created": review_questions_created,
            },
            "website": {
                "website_version_id": website_version_id,
                "version_number": website_version.get("version_number"),
                "public_url_id": website_version.get("public_url_id"),
                "published_now": website_published,
            },
            "qr": {
                "qr_id": qr.get("qr_id"),
                "qr_name": qr.get("qr_name"),
                "qr_token": qr.get("qr_token"),
                "dashboard_id": dashboard_id,
                "website_version_id": website_version_id,
                "created": qr_created,
            },
        }

    except HTTPException:
        raise
    except Exception as error:
        logger.exception(
            "First-save onboarding failed during '%s' for user %s",
            current_step,
            user_id,
        )
        raise HTTPException(
            status_code=500,
            detail=(
                f"Your Business Information has been saved, but {current_step} "
                "could not be completed. Please retry Save changes."
            ),
        ) from error
    finally:
        if lock_db is not None or lock_cursor is not None:
            _release_user_lock(lock_db, lock_cursor, lock_name or "")
