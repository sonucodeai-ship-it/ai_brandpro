from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import uuid
from datetime import timedelta
from typing import Any

import razorpay
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from mysql.connector import IntegrityError
from pydantic import BaseModel, Field

from app.auth import get_current_user_id
from app.coin_routes import (
    COIN_TRANSACTION_RULES,
    _get_active_subscription,
    _record_coin_transaction,
)
from app.database import get_db
from app.main import ensure_utc, now_utc, serialize_datetime

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/coins/recharge", tags=["Coin Recharge"])
subscription_router = APIRouter(
    prefix="/api/coins/subscription",
    tags=["Paid Subscriptions"],
)

# Prices and coin quantities are intentionally server-controlled. Never accept
# amount/coins from the browser as authoritative values.
RECHARGE_PACKAGES: dict[str, dict[str, int | str]] = {
    "starter_100": {
        "package_code": "starter_100",
        "name": "Starter",
        "amount_paise": 10_000,
        "base_coins": 100,
        "bonus_coins": 0,
        "total_coins": 100,
    },
    "growth_200": {
        "package_code": "growth_200",
        "name": "Growth",
        "amount_paise": 20_000,
        "base_coins": 200,
        "bonus_coins": 20,
        "total_coins": 220,
    },
    "pro_500": {
        "package_code": "pro_500",
        "name": "Pro",
        "amount_paise": 50_000,
        "base_coins": 500,
        "bonus_coins": 100,
        "total_coins": 600,
    },
}


class CreateRechargeOrderRequest(BaseModel):
    package_code: str = Field(min_length=1, max_length=40)


class VerifyRechargePaymentRequest(BaseModel):
    razorpay_order_id: str = Field(min_length=8, max_length=80)
    razorpay_payment_id: str = Field(min_length=8, max_length=80)
    razorpay_signature: str = Field(min_length=32, max_length=256)


class CreateSubscriptionOrderRequest(BaseModel):
    rule_no: int = Field(gt=0)
    # The authenticated browser may identify the checkout it just dismissed.
    # The backend still verifies ownership and reconciles with Razorpay before
    # releasing that order; this ID is never treated as proof of cancellation.
    previous_order_id: str | None = Field(default=None, min_length=8, max_length=80)


def _env(name: str) -> str:
    return str(os.getenv(name, "")).strip()


def _razorpay_client() -> razorpay.Client:
    key_id = _env("RAZORPAY_KEY_ID")
    key_secret = _env("RAZORPAY_KEY_SECRET")
    mode = _env("RAZORPAY_MODE").lower()

    if not key_id or not key_secret:
        raise HTTPException(
            status_code=503,
            detail="Payment service is not configured. Please try again later.",
        )
    if mode not in {"test", "live"}:
        raise HTTPException(
            status_code=503,
            detail="RAZORPAY_MODE must be explicitly set to 'test' or 'live'.",
        )
    expected_prefix = "rzp_test_" if mode == "test" else "rzp_live_"
    if not key_id.startswith(expected_prefix):
        raise HTTPException(
            status_code=503,
            detail="Razorpay key does not match the configured payment mode.",
        )
    return razorpay.Client(auth=(key_id, key_secret))


def _lock_or_create_wallet(cursor, user_id: int, business_id: int) -> dict[str, Any]:
    """Create wallet safely under concurrent first-time recharge requests."""
    cursor.execute(
        """
        INSERT IGNORE INTO coin_balance (user_id, business_id, coin_balance)
        VALUES (%s, %s, 0)
        """,
        (user_id, business_id),
    )
    cursor.execute(
        """
        SELECT coin_balance_id, user_id, business_id, coin_balance
        FROM coin_balance
        WHERE user_id = %s AND business_id = %s
        LIMIT 1 FOR UPDATE
        """,
        (user_id, business_id),
    )
    row = cursor.fetchone()
    if not row:
        raise RuntimeError("Unable to initialize the coin wallet.")
    return row


def _get_business_for_user(cursor, user_id: int) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT business_id, business_name
        FROM business_info
        WHERE user_id = %s
        ORDER BY business_id ASC
        LIMIT 1
        """,
        (user_id,),
    )
    business = cursor.fetchone()
    if not business:
        raise HTTPException(status_code=404, detail="Business profile not found.")
    return business


def _verify_checkout_signature(order_id: str, payment_id: str, signature: str) -> bool:
    secret = _env("RAZORPAY_KEY_SECRET")
    if not secret:
        return False
    message = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _credit_captured_payment(
    cursor,
    *,
    order_id: str,
    payment_id: str,
    amount_paise: int,
    currency: str,
) -> dict[str, Any]:
    """Credit the wallet once, in the same transaction as order state changes."""
    cursor.execute(
        """
        SELECT *
        FROM coin_recharge_orders
        WHERE razorpay_order_id = %s
        LIMIT 1 FOR UPDATE
        """,
        (order_id,),
    )
    recharge = cursor.fetchone()
    if not recharge:
        return {"matched": False, "credited": False}

    if int(recharge["amount_paise"]) != int(amount_paise) or currency != "INR":
        raise ValueError("Captured payment amount or currency does not match the recharge order.")

    if recharge["wallet_credit_status"] == "credited":
        # Same order already credited: idempotent success. Never add coins twice.
        if recharge.get("razorpay_payment_id") not in (None, payment_id):
            logger.error("A second captured payment was received for credited order %s", order_id)
        return {
            "matched": True,
            "credited": False,
            "already_credited": True,
            "coin_balance": None,
            "total_coins": int(recharge["total_coins"]),
        }

    if recharge.get("razorpay_payment_id") not in (None, payment_id):
        raise ValueError("Recharge order is already associated with a different payment.")

    cursor.execute(
        """
        SELECT coin_balance_id, coin_balance
        FROM coin_balance
        WHERE coin_balance_id = %s
        LIMIT 1 FOR UPDATE
        """,
        (int(recharge["coin_balance_id"]),),
    )
    wallet = cursor.fetchone()
    if not wallet:
        raise RuntimeError("Coin wallet for this recharge order no longer exists.")

    before = int(wallet["coin_balance"] or 0)
    credit = int(recharge["total_coins"])
    after = before + credit
    if after > 18_446_744_073_709_551_615:
        raise OverflowError("Coin balance limit exceeded.")

    cursor.execute(
        """
        UPDATE coin_balance
        SET coin_balance = %s, updates_at = CURRENT_TIMESTAMP
        WHERE coin_balance_id = %s
        """,
        (after, int(wallet["coin_balance_id"])),
    )

    ledger_id = _record_coin_transaction(
        cursor,
        coin_balance_id=int(wallet["coin_balance_id"]),
        rule_no=5,
        coins=credit,
        balance_before=before,
        balance_after=after,
        reference_id=int(recharge["recharge_order_id"]),
        transaction_type="credit",
    )
    amount_rupees = int(recharge["amount_paise"]) / 100
    description = (
        f"Razorpay recharge: {recharge['package_name']} package "
        f"(₹{amount_rupees:.2f}; {credit} coins)."
    )
    cursor.execute(
        "UPDATE coin_transaction_history SET description = %s "
        "WHERE coin_transaction_history_id = %s",
        (description[:255], ledger_id),
    )

    cursor.execute(
        """
        UPDATE coin_recharge_orders
        SET razorpay_payment_id = %s,
            payment_status = 'captured',
            wallet_credit_status = 'credited',
            coin_transaction_history_id = %s,
            credited_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE recharge_order_id = %s
        """,
        (payment_id, ledger_id, int(recharge["recharge_order_id"])),
    )
    return {
        "matched": True,
        "credited": True,
        "already_credited": False,
        "coin_balance": after,
        "total_coins": credit,
        "transaction_id": ledger_id,
    }


def _record_payment_failure(cursor, order_id: str, payment_id: str | None = None) -> None:
    cursor.execute(
        """
        UPDATE coin_recharge_orders
        SET payment_status = 'failed', updated_at = CURRENT_TIMESTAMP
        WHERE razorpay_order_id = %s
          AND wallet_credit_status <> 'credited'
        """,
        (order_id,),
    )


def _get_subscription_rule(rule_no: int) -> dict[str, Any]:
    """Resolve a server-configured paid membership plan."""
    try:
        rule = COIN_TRANSACTION_RULES.get(int(rule_no))
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=400, detail="Invalid membership plan.") from error

    if not rule or rule.get("type") != "subscription":
        raise HTTPException(status_code=400, detail="Please select a valid membership plan.")

    if int(rule.get("price_paise") or 0) <= 0 or int(rule.get("duration_days") or 0) <= 0:
        raise HTTPException(status_code=500, detail="Membership plan pricing is not configured.")

    return rule


def _subscription_order_payload(order: dict[str, Any], business_name: str) -> dict[str, Any]:
    """Build the browser checkout payload using only persisted server values."""
    return {
        "success": True,
        "subscription_payment_order_id": int(order["subscription_payment_order_id"]),
        "razorpay_key_id": _env("RAZORPAY_KEY_ID"),
        "razorpay_order_id": str(order["razorpay_order_id"]),
        "amount": int(order["amount_paise"]),
        "currency": str(order["currency"]),
        "plan": {
            "rule_no": int(order["rule_no"]),
            "code": str(order["plan_code"]),
            "name": str(order["plan_name"]),
            "duration_days": int(order["duration_days"]),
        },
        "business_name": business_name,
        "reused_order": bool(order.get("reused_order", False)),
    }


def _has_subscription_order(cursor, order_id: str) -> bool:
    cursor.execute(
        """
        SELECT subscription_payment_order_id
        FROM subscription_payment_orders
        WHERE razorpay_order_id = %s
        LIMIT 1
        """,
        (order_id,),
    )
    return cursor.fetchone() is not None


def _mark_subscription_payment_failure(cursor, order_id: str) -> None:
    """Record a failed payment attempt without making the Razorpay order unusable."""
    cursor.execute(
        """
        UPDATE subscription_payment_orders
        SET payment_status = 'failed', updated_at = CURRENT_TIMESTAMP
        WHERE razorpay_order_id = %s
          AND activation_status <> 'activated'
        """,
        (order_id,),
    )


def _reconcile_subscription_order(
    cursor,
    client: razorpay.Client,
    order: dict[str, Any],
    *,
    checkout_dismissed: bool = False,
) -> dict[str, Any]:
    """Reconcile one local checkout against Razorpay before releasing it.

    Safety rules:
      * Captured payments are activated immediately and idempotently.
      * Authorized payments remain protected because the customer may already
        have been debited and Razorpay may capture them later.
      * Unknown provider states fail closed and remain pending.
      * A payment in `created` state has not been processed by Razorpay. It can
        be abandoned after an explicit checkout dismissal.
      * Failed/refunded attempts are terminal and can be replaced.
      * A captured payment that arrives after local abandonment is still
        processed by the webhook and earns its paid entitlement.
    """
    order_id = str(order["razorpay_order_id"])
    try:
        gateway_order = client.order.fetch(order_id)
        response = client.order.payments(order_id)
    except Exception as gateway_error:
        logger.exception("Unable to reconcile Razorpay subscription order %s", order_id)
        raise HTTPException(
            status_code=502,
            detail=(
                "Unable to confirm the previous membership payment with Razorpay. "
                "Please retry shortly; no new membership order has been created."
            ),
        ) from gateway_error

    if not isinstance(gateway_order, dict):
        raise HTTPException(
            status_code=502,
            detail="Razorpay returned an invalid order status response.",
        )
    if not isinstance(response, dict):
        raise HTTPException(
            status_code=502,
            detail="Razorpay returned an invalid payment status response.",
        )

    payments = response.get("items") or []
    if not isinstance(payments, list):
        raise HTTPException(
            status_code=502,
            detail="Razorpay returned an invalid payment list.",
        )

    matching_payments: list[dict[str, Any]] = []
    for payment in payments:
        if not isinstance(payment, dict):
            raise HTTPException(status_code=502, detail="Razorpay returned an invalid payment record.")
        if str(payment.get("order_id") or "") != order_id:
            raise HTTPException(status_code=502, detail="Razorpay returned a payment for a different order.")
        matching_payments.append(payment)

    # Never discard a captured transaction just because the checkout window
    # was closed before the browser callback completed.
    captured = [
        payment for payment in matching_payments
        if str(payment.get("status") or "").lower() == "captured"
    ]
    if captured:
        captured.sort(key=lambda item: int(item.get("created_at") or 0))
        payment = captured[0]
        payment_id = str(payment.get("id") or "").strip()
        if not payment_id:
            raise HTTPException(status_code=502, detail="Razorpay returned a captured payment without an ID.")
        result = _activate_paid_subscription(
            cursor,
            order_id=order_id,
            payment_id=payment_id,
            amount_paise=int(payment.get("amount") or 0),
            currency=str(payment.get("currency") or ""),
        )
        if len(captured) > 1:
            logger.critical(
                "Multiple captured payment records found for subscription order %s: %s",
                order_id,
                [str(item.get("id") or "") for item in captured],
            )
        return {"state": "activated", **result}

    statuses = [str(payment.get("status") or "").strip().lower() for payment in matching_payments]
    gateway_status = str((gateway_order or {}).get("status") or "").strip().lower()
    attempts = int((gateway_order or {}).get("attempts") or 0)
    amount_paid = int((gateway_order or {}).get("amount_paid") or 0)
    expected_amount = int(order.get("amount_paise") or 0)

    terminal_statuses = {"failed", "refunded"}
    all_terminal = bool(statuses) and all(status in terminal_statuses for status in statuses)

    # An authorization can represent a debit from the customer's bank account.
    # Do not open another plan while Razorpay is still resolving it.
    if "authorized" in statuses:
        cursor.execute(
            """
            UPDATE subscription_payment_orders
            SET payment_status = 'authorized', updated_at = CURRENT_TIMESTAMP
            WHERE razorpay_order_id = %s AND activation_status = 'pending'
            """,
            (order_id,),
        )
        return {"state": "pending", "payment_status": "authorized"}

    known_statuses = {"created", "failed", "refunded", "authorized", "captured"}
    unknown_statuses = {status for status in statuses if status not in known_statuses}
    if unknown_statuses:
        logger.warning(
            "Unknown Razorpay payment status for subscription order %s: %s",
            order_id,
            sorted(unknown_statuses),
        )
        cursor.execute(
            """
            UPDATE subscription_payment_orders
            SET payment_status = 'processing', updated_at = CURRENT_TIMESTAMP
            WHERE razorpay_order_id = %s AND activation_status = 'pending'
            """,
            (order_id,),
        )
        return {"state": "pending", "payment_status": "processing"}

    # Razorpay keeps an order in `paid` status even after its payment is
    # refunded. Therefore inspect terminal payment states before using the
    # order-level `paid` flag; otherwise a refunded order could block forever.
    if not all_terminal and (
        gateway_status == "paid"
        or (expected_amount > 0 and amount_paid >= expected_amount)
    ):
        cursor.execute(
            """
            UPDATE subscription_payment_orders
            SET payment_status = 'processing', updated_at = CURRENT_TIMESTAMP
            WHERE razorpay_order_id = %s AND activation_status = 'pending'
            """,
            (order_id,),
        )
        return {"state": "pending", "payment_status": "processing"}

    only_unprocessed_or_terminal = all(status in {"created", "failed", "refunded"} for status in statuses)

    # An order with no payment attempts is safe to release. If a payment object
    # exists in `created` state, release it only after the checkout was closed.
    no_attempt_was_submitted = not statuses and attempts == 0
    user_closed_unprocessed_attempt = checkout_dismissed and (
        not statuses or only_unprocessed_or_terminal
    )

    if all_terminal or no_attempt_was_submitted or user_closed_unprocessed_attempt:
        if "refunded" in statuses:
            final_status = "refunded"
            activation_status = "refunded"
        elif all_terminal and "failed" in statuses:
            final_status = "failed"
            activation_status = "failed"
        else:
            final_status = "cancelled"
            activation_status = "cancelled"

        cursor.execute(
            """
            UPDATE subscription_payment_orders
            SET payment_status = %s,
                activation_status = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE razorpay_order_id = %s
              AND activation_status = 'pending'
            """,
            (final_status, activation_status, order_id),
        )
        return {"state": "closed", "payment_status": final_status}

    # This includes an unprocessed payment attempt when no explicit dismissal
    # was received. Preserve the order rather than risk a second debit.
    cursor.execute(
        """
        UPDATE subscription_payment_orders
        SET payment_status = 'processing', updated_at = CURRENT_TIMESTAMP
        WHERE razorpay_order_id = %s
          AND activation_status = 'pending'
        """,
        (order_id,),
    )
    return {"state": "pending", "payment_status": "processing"}


def _activate_paid_subscription(
    cursor,
    *,
    order_id: str,
    payment_id: str,
    amount_paise: int,
    currency: str,
) -> dict[str, Any]:
    """Activate the subscription once after a Razorpay-confirmed capture.

    This deliberately does not update coin_balance and does not write to
    coin_transaction_history. The wallet row is only the existing ownership
    anchor used by coin_subscription_history.
    """
    # Read the ownership key first without locking. All write paths then lock
    # rows in the same order (wallet -> payment order) to reduce deadlock risk
    # against a concurrent checkout-order creation request.
    cursor.execute(
        """
        SELECT subscription_payment_order_id, coin_balance_id, user_id, business_id
        FROM subscription_payment_orders
        WHERE razorpay_order_id = %s
        LIMIT 1
        """,
        (order_id,),
    )
    order_reference = cursor.fetchone()
    if not order_reference:
        return {"matched": False, "activated": False}

    cursor.execute(
        """
        SELECT coin_balance_id
        FROM coin_balance
        WHERE coin_balance_id = %s
          AND user_id = %s
          AND business_id = %s
        LIMIT 1 FOR UPDATE
        """,
        (
            int(order_reference["coin_balance_id"]),
            int(order_reference["user_id"]),
            int(order_reference["business_id"]),
        ),
    )
    wallet = cursor.fetchone()
    if not wallet:
        raise RuntimeError("The membership wallet ownership record could not be found.")

    cursor.execute(
        """
        SELECT *
        FROM subscription_payment_orders
        WHERE subscription_payment_order_id = %s
        LIMIT 1 FOR UPDATE
        """,
        (int(order_reference["subscription_payment_order_id"]),),
    )
    order = cursor.fetchone()
    if not order:
        return {"matched": False, "activated": False}

    if int(order["amount_paise"]) != int(amount_paise):
        raise ValueError("Captured payment amount does not match the subscription order.")
    if str(order["currency"]).upper() != str(currency).upper() or str(currency).upper() != "INR":
        raise ValueError("Captured payment currency does not match the subscription order.")

    stored_payment_id = str(order.get("razorpay_payment_id") or "")
    if str(order["activation_status"]) == "activated":
        if stored_payment_id and stored_payment_id != payment_id:
            # Never grant the same order twice. This is logged for manual
            # reconciliation because a second captured payment may need refund.
            logger.error(
                "A second captured payment %s was received for activated subscription order %s (first payment %s)",
                payment_id,
                order_id,
                stored_payment_id,
            )
        cursor.execute(
            """
            SELECT expires_at
            FROM coin_subscription_history
            WHERE coin_subscription_history_id = %s
            LIMIT 1
            """,
            (order.get("coin_subscription_history_id"),),
        )
        history = cursor.fetchone() or {}
        return {
            "matched": True,
            "activated": True,
            "already_activated": True,
            "duplicate_payment": bool(stored_payment_id and stored_payment_id != payment_id),
            "rule_no": int(order["rule_no"]),
            "plan_name": str(order["plan_name"]),
            "expires_at": serialize_datetime(history.get("expires_at")),
        }

    if stored_payment_id and stored_payment_id != payment_id:
        raise ValueError("Subscription order is already associated with a different payment.")

    # The wallet row above is locked, so concurrent activations for the same
    # business serialize. Its coin_balance value is never read or changed.
    # If another valid subscription was activated while this checkout was
    # open, stack the purchased duration after its expiry rather than dropping
    # a captured payment or granting two overlapping rows as separate plans.
    active = _get_active_subscription(cursor, int(wallet["coin_balance_id"]))
    start_at = now_utc()
    if active:
        active_expiry = ensure_utc(active.get("expires_at"))
        if active_expiry and active_expiry > start_at:
            start_at = active_expiry

    expires_at = start_at + timedelta(days=int(order["duration_days"]))
    expires_at_db = expires_at.replace(tzinfo=None)

    cursor.execute(
        """
        INSERT INTO coin_subscription_history
        (
            coin_balance_id,
            subscription_taken_rule,
            updated_at,
            expires_at
        )
        VALUES (%s, %s, CURRENT_TIMESTAMP, %s)
        """,
        (
            int(wallet["coin_balance_id"]),
            f"Rule {int(order['rule_no'])} - {order['plan_name']}",
            expires_at_db,
        ),
    )
    history_id = int(cursor.lastrowid)

    cursor.execute(
        """
        UPDATE subscription_payment_orders
        SET razorpay_payment_id = %s,
            payment_status = 'captured',
            activation_status = 'activated',
            coin_subscription_history_id = %s,
            activated_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE subscription_payment_order_id = %s
          AND activation_status <> 'activated'
        """,
        (
            payment_id,
            history_id,
            int(order["subscription_payment_order_id"]),
        ),
    )

    return {
        "matched": True,
        "activated": True,
        "already_activated": False,
        "duplicate_payment": False,
        "rule_no": int(order["rule_no"]),
        "plan_name": str(order["plan_name"]),
        "subscription_history_id": history_id,
        "expires_at": serialize_datetime(expires_at),
    }


def _process_verified_webhook_event(
    cursor,
    *,
    event_id: str,
    event_type: str,
    payload_sha256: str,
    payment_entity: dict[str, Any] | None,
) -> dict[str, Any]:
    cursor.execute(
        """
        INSERT INTO razorpay_webhook_events
            (event_id, event_type, payload_sha256, processing_status, received_at)
        VALUES (%s, %s, %s, 'processing', CURRENT_TIMESTAMP)
        """,
        (event_id, event_type, payload_sha256),
    )
    event_row_id = int(cursor.lastrowid)

    result: dict[str, Any] = {"matched": False, "credited": False, "activated": False}
    if payment_entity:
        order_id = str(payment_entity.get("order_id") or "")
        payment_id = str(payment_entity.get("id") or "")
        if order_id and event_type == "payment.captured":
            result = _activate_paid_subscription(
                cursor,
                order_id=order_id,
                payment_id=payment_id,
                amount_paise=int(payment_entity.get("amount") or 0),
                currency=str(payment_entity.get("currency") or ""),
            )
            if not result.get("matched"):
                result = _credit_captured_payment(
                    cursor,
                    order_id=order_id,
                    payment_id=payment_id,
                    amount_paise=int(payment_entity.get("amount") or 0),
                    currency=str(payment_entity.get("currency") or ""),
                )
        elif order_id and event_type == "payment.failed":
            if _has_subscription_order(cursor, order_id):
                _mark_subscription_payment_failure(cursor, order_id)
                result = {"matched": True, "activated": False, "payment_failed": True}
            else:
                _record_payment_failure(cursor, order_id, payment_id)
                result = {"matched": True, "credited": False, "payment_failed": True}

    cursor.execute(
        """
        UPDATE razorpay_webhook_events
        SET processing_status = 'processed', processed_at = CURRENT_TIMESTAMP
        WHERE webhook_event_id = %s
        """,
        (event_row_id,),
    )
    return result


@subscription_router.post("/create-order")
def create_subscription_order(
    payload: CreateSubscriptionOrderRequest,
    user_id: int = Depends(get_current_user_id),
):
    """Create a Razorpay order using only server-controlled plan pricing.

    A prior checkout ID is only a reconciliation hint. The server verifies
    ownership and asks Razorpay for the latest order/payment state before it
    decides whether another membership checkout can safely be opened.
    """
    rule = _get_subscription_rule(payload.rule_no)
    db = None
    cursor = None

    try:
        client = _razorpay_client()
        db = get_db()
        cursor = db.cursor(dictionary=True)
        business = _get_business_for_user(cursor, int(user_id))
        business_id = int(business["business_id"])

        # Existing wallet ID is the FK anchor for coin_subscription_history.
        # No balance amount is read, deducted, or credited by this workflow.
        wallet = _lock_or_create_wallet(cursor, int(user_id), business_id)
        coin_balance_id = int(wallet["coin_balance_id"])

        active = _get_active_subscription(cursor, coin_balance_id)
        if active:
            active_name = str(active.get("subscription_taken_rule") or "membership")
            raise HTTPException(status_code=409, detail=f"Your {active_name} is already active.")

        # First reconcile the exact checkout dismissed by this browser. This
        # prevents an old created/failed attempt from blocking a plan switch.
        if payload.previous_order_id:
            cursor.execute(
                """
                SELECT subscription_payment_order_id, user_id, business_id,
                       coin_balance_id, rule_no, plan_code, plan_name,
                       duration_days, amount_paise, currency, razorpay_order_id,
                       payment_status, activation_status
                FROM subscription_payment_orders
                WHERE razorpay_order_id = %s
                  AND user_id = %s
                  AND business_id = %s
                LIMIT 1 FOR UPDATE
                """,
                (payload.previous_order_id, int(user_id), business_id),
            )
            previous_order = cursor.fetchone()
            if previous_order and str(previous_order.get("activation_status")) == "pending":
                reconciliation = _reconcile_subscription_order(
                    cursor,
                    client,
                    previous_order,
                    checkout_dismissed=True,
                )
                if reconciliation["state"] == "activated":
                    db.commit()
                    raise HTTPException(
                        status_code=409,
                        detail="Your previous payment was captured and the membership is active. Refresh your membership status.",
                    )
                if reconciliation["state"] == "pending":
                    db.commit()
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "Your previous membership payment is already authorized or still being confirmed by Razorpay. "
                            "Please wait for its final status before starting another payment."
                        ),
                    )

        # Also inspect any other unresolved orders (for example, a checkout
        # opened in another tab or an older browser session). Only an unpaid
        # order is released; authorized/unknown provider states remain locked.
        cursor.execute(
            """
            SELECT subscription_payment_order_id, user_id, business_id,
                   coin_balance_id, rule_no, plan_code, plan_name,
                   duration_days, amount_paise, currency, razorpay_order_id,
                   payment_status, activation_status
            FROM subscription_payment_orders
            WHERE user_id = %s
              AND business_id = %s
              AND activation_status = 'pending'
              AND (%s IS NULL OR razorpay_order_id <> %s)
            ORDER BY subscription_payment_order_id DESC
            FOR UPDATE
            """,
            (int(user_id), business_id, payload.previous_order_id, payload.previous_order_id),
        )
        unresolved_orders = cursor.fetchall() or []
        for existing_order in unresolved_orders:
            reconciliation = _reconcile_subscription_order(
                cursor,
                client,
                existing_order,
                checkout_dismissed=False,
            )
            if reconciliation["state"] == "activated":
                db.commit()
                raise HTTPException(
                    status_code=409,
                    detail="A previous payment has completed and your membership is now active. Refresh membership status.",
                )
            if reconciliation["state"] == "pending":
                db.commit()
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Another membership payment is authorized or still being processed by Razorpay. "
                        "We cannot safely start a second payment until its final status is confirmed."
                    ),
                )

        # Recheck entitlement while the wallet row is still locked. Keep this
        # transaction open through order creation so concurrent tabs cannot both
        # observe an empty pending-order set and create duplicate checkouts.
        active = _get_active_subscription(cursor, coin_balance_id)
        if active:
            raise HTTPException(status_code=409, detail="A membership is already active for this business.")

        subscription_uuid = str(uuid.uuid4())
        receipt = subscription_uuid.replace("-", "")[:40]
        amount_paise = int(rule["price_paise"])

        try:
            gateway_order = client.order.create(
                {
                    "amount": amount_paise,
                    "currency": "INR",
                    "receipt": receipt,
                    "notes": {
                        "subscription_reference": subscription_uuid,
                        "rule_no": str(rule["rule_no"]),
                        "plan_code": str(rule["code"]),
                    },
                }
            )
        except Exception as gateway_error:
            logger.exception("Razorpay subscription order creation failed")
            raise HTTPException(
                status_code=502,
                detail="Unable to start membership payment with Razorpay. Please try again.",
            ) from gateway_error

        gateway_order_id = str(gateway_order.get("id") or "").strip()
        if not gateway_order_id:
            raise HTTPException(status_code=502, detail="Razorpay did not return a valid membership order.")

        cursor.execute(
            """
            INSERT INTO subscription_payment_orders
            (
                subscription_uuid, user_id, business_id, coin_balance_id,
                rule_no, plan_code, plan_name, duration_days,
                amount_paise, currency, razorpay_order_id,
                payment_status, activation_status, created_at, updated_at
            )
            VALUES
            (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'INR', %s,
             'created', 'pending', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (
                subscription_uuid,
                int(user_id),
                business_id,
                coin_balance_id,
                int(rule["rule_no"]),
                str(rule["code"]),
                str(rule["name"]),
                int(rule["duration_days"]),
                amount_paise,
                gateway_order_id,
            ),
        )
        subscription_payment_order_id = int(cursor.lastrowid)
        db.commit()

        return {
            "success": True,
            "subscription_payment_order_id": subscription_payment_order_id,
            "razorpay_key_id": _env("RAZORPAY_KEY_ID"),
            "razorpay_order_id": gateway_order_id,
            "amount": amount_paise,
            "currency": "INR",
            "plan": {
                "rule_no": int(rule["rule_no"]),
                "code": str(rule["code"]),
                "name": str(rule["name"]),
                "duration_days": int(rule["duration_days"]),
            },
            "business_name": str(business.get("business_name") or "AI Brand Plus"),
            "reused_order": False,
        }
    except HTTPException:
        if db:
            db.rollback()
        raise
    except Exception as error:
        if db:
            db.rollback()
        logger.exception("Paid subscription order creation failed")
        raise HTTPException(status_code=500, detail="Unable to create membership payment order.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()


class CancelSubscriptionOrderRequest(BaseModel):
    razorpay_order_id: str = Field(min_length=8, max_length=80)


@subscription_router.post("/cancel")
def cancel_subscription_order(
    payload: CancelSubscriptionOrderRequest,
    user_id: int = Depends(get_current_user_id),
):
    """Close an abandoned checkout only after reconciling it with Razorpay."""
    db = None
    cursor = None
    try:
        client = _razorpay_client()
        db = get_db()
        cursor = db.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT subscription_payment_order_id, user_id, business_id,
                   coin_balance_id, rule_no, plan_code, plan_name,
                   duration_days, amount_paise, currency, razorpay_order_id,
                   payment_status, activation_status
            FROM subscription_payment_orders
            WHERE razorpay_order_id = %s AND user_id = %s
            LIMIT 1
            """,
            (payload.razorpay_order_id, int(user_id)),
        )
        order = cursor.fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="Membership payment order not found for this account.")

        # Keep row-lock ordering consistent with activation and order creation:
        # wallet first, subscription order second.
        cursor.execute(
            """
            SELECT coin_balance_id
            FROM coin_balance
            WHERE coin_balance_id = %s
              AND user_id = %s
              AND business_id = %s
            LIMIT 1 FOR UPDATE
            """,
            (int(order["coin_balance_id"]), int(order["user_id"]), int(order["business_id"])),
        )
        if not cursor.fetchone():
            raise HTTPException(status_code=409, detail="Membership ownership could not be verified.")

        if str(order["activation_status"]) == "activated":
            db.commit()
            return {
                "success": True,
                "cancelled": False,
                "activated": True,
                "status": str(order["payment_status"]),
                "message": "Payment was already completed and membership is active.",
            }

        if str(order["activation_status"]) != "pending":
            db.commit()
            return {
                "success": True,
                "cancelled": str(order["activation_status"]) == "cancelled",
                "activated": False,
                "status": str(order["payment_status"]),
                "message": "This checkout is already closed.",
            }

        result = _reconcile_subscription_order(
            cursor, client, order, checkout_dismissed=True
        )
        db.commit()
        return {
            "success": True,
            "cancelled": result["state"] == "closed",
            "activated": bool(result.get("activated")),
            "status": result.get("payment_status", "captured" if result.get("activated") else "processing"),
            "message": (
                "Checkout was cancelled. No membership payment was captured."
                if result["state"] == "closed"
                else "Razorpay still reports a payment in progress. The order has not been cancelled."
                if result["state"] == "pending"
                else "Payment was captured and membership has been activated."
            ),
            "plan_name": result.get("plan_name"),
            "expires_at": result.get("expires_at"),
        }
    except HTTPException:
        if db:
            db.rollback()
        raise
    except Exception as error:
        if db:
            db.rollback()
        logger.exception("Subscription checkout cancellation failed")
        raise HTTPException(status_code=500, detail="Unable to reconcile the membership checkout.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()


@subscription_router.post("/verify")
def verify_subscription_payment(
    payload: VerifyRechargePaymentRequest,
    user_id: int = Depends(get_current_user_id),
):
    """Verify Razorpay checkout and activate only a captured payment."""
    if not _verify_checkout_signature(
        payload.razorpay_order_id,
        payload.razorpay_payment_id,
        payload.razorpay_signature,
    ):
        raise HTTPException(status_code=400, detail="Payment signature verification failed.")

    db = None
    cursor = None
    try:
        client = _razorpay_client()
        db = get_db()
        cursor = db.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT subscription_payment_order_id, razorpay_order_id,
                   amount_paise, currency, payment_status, activation_status
            FROM subscription_payment_orders
            WHERE razorpay_order_id = %s AND user_id = %s
            LIMIT 1
            """,
            (payload.razorpay_order_id, int(user_id)),
        )
        order = cursor.fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="Membership payment order not found for this account.")

        try:
            payment = client.payment.fetch(payload.razorpay_payment_id)
        except Exception as gateway_error:
            logger.exception("Unable to fetch Razorpay subscription payment status")
            raise HTTPException(
                status_code=502,
                detail="Payment status is not yet confirmed. Please refresh shortly.",
            ) from gateway_error

        if str(payment.get("order_id") or "") != payload.razorpay_order_id:
            raise HTTPException(status_code=400, detail="Payment does not belong to this membership order.")
        if int(payment.get("amount") or 0) != int(order["amount_paise"]):
            raise HTTPException(status_code=400, detail="Payment amount does not match the membership price.")
        if str(payment.get("currency") or "").upper() != str(order["currency"]).upper():
            raise HTTPException(status_code=400, detail="Payment currency does not match the membership order.")

        payment_status = str(payment.get("status") or "").lower()
        if payment_status == "captured":
            result = _activate_paid_subscription(
                cursor,
                order_id=payload.razorpay_order_id,
                payment_id=payload.razorpay_payment_id,
                amount_paise=int(payment.get("amount") or 0),
                currency=str(payment.get("currency") or ""),
            )
            db.commit()
            return {
                "success": True,
                "status": "captured",
                "activated": bool(result.get("activated")),
                "already_activated": bool(result.get("already_activated")),
                "duplicate_payment": bool(result.get("duplicate_payment")),
                "rule_no": result.get("rule_no"),
                "plan_name": result.get("plan_name"),
                "expires_at": result.get("expires_at"),
                "message": "Payment verified and membership activated." if result.get("activated") else "Payment captured. Membership activation is being reconciled.",
            }

        if payment_status == "authorized":
            cursor.execute(
                """
                UPDATE subscription_payment_orders
                SET payment_status = 'authorized', updated_at = CURRENT_TIMESTAMP
                WHERE razorpay_order_id = %s AND activation_status <> 'activated'
                """,
                (payload.razorpay_order_id,),
            )
            db.commit()
            return {
                "success": True,
                "status": "authorized",
                "activated": False,
                "message": "Payment is authorized. Membership will activate after Razorpay confirms capture.",
            }

        if payment_status == "failed":
            _mark_subscription_payment_failure(cursor, payload.razorpay_order_id)
            db.commit()
            return {
                "success": True,
                "status": "failed",
                "activated": False,
                "message": "Payment failed. Your membership has not been activated.",
            }

        db.commit()
        return {
            "success": True,
            "status": payment_status or "processing",
            "activated": False,
            "message": "Payment is still processing. Membership will activate after capture is confirmed.",
        }
    except HTTPException:
        if db:
            db.rollback()
        raise
    except Exception as error:
        if db:
            db.rollback()
        logger.exception("Razorpay subscription payment verification failed")
        raise HTTPException(status_code=500, detail="Unable to verify membership payment.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()


@subscription_router.get("/status/{razorpay_order_id}")
def get_subscription_payment_status(
    razorpay_order_id: str,
    user_id: int = Depends(get_current_user_id),
):
    """Return the authenticated owner's subscription activation status."""
    db = None
    cursor = None
    try:
        db = get_db()
        cursor = db.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT po.payment_status, po.activation_status, po.plan_name,
                   po.rule_no, po.amount_paise, po.currency, ch.expires_at
            FROM subscription_payment_orders po
            LEFT JOIN coin_subscription_history ch
              ON ch.coin_subscription_history_id = po.coin_subscription_history_id
            WHERE po.razorpay_order_id = %s AND po.user_id = %s
            LIMIT 1
            """,
            (razorpay_order_id, int(user_id)),
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Membership payment order not found.")

        activated = str(row["activation_status"]) == "activated"
        return {
            "success": True,
            "status": str(row["payment_status"]),
            "activated": activated,
            "rule_no": int(row["rule_no"]),
            "plan_name": str(row["plan_name"]),
            "amount_paise": int(row["amount_paise"]),
            "currency": str(row["currency"]),
            "expires_at": serialize_datetime(row.get("expires_at")),
        }
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Subscription payment status lookup failed")
        raise HTTPException(status_code=500, detail="Unable to retrieve membership payment status.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()


@router.get("/packages")
def get_recharge_packages(user_id: int = Depends(get_current_user_id)):
    # Authenticated endpoint keeps the wallet purchase experience within the
    # logged-in business-owner application. Package amounts are server-owned.
    return {
        "success": True,
        "currency": "INR",
        "packages": [dict(item) for item in RECHARGE_PACKAGES.values()],
    }


@router.post("/create-order")
def create_recharge_order(
    payload: CreateRechargeOrderRequest,
    user_id: int = Depends(get_current_user_id),
):
    package = RECHARGE_PACKAGES.get(payload.package_code)
    if not package:
        raise HTTPException(status_code=400, detail="Please select a valid coin package.")

    db = None
    cursor = None
    try:
        client = _razorpay_client()
        db = get_db()
        cursor = db.cursor(dictionary=True)
        business = _get_business_for_user(cursor, user_id)
        wallet = _lock_or_create_wallet(cursor, int(user_id), int(business["business_id"]))
        db.commit()

        recharge_uuid = str(uuid.uuid4())
        receipt = recharge_uuid.replace("-", "")[:40]
        amount_paise = int(package["amount_paise"])

        try:
            gateway_order = client.order.create(
                {
                    "amount": amount_paise,
                    "currency": "INR",
                    "receipt": receipt,
                    "notes": {
                        "recharge_reference": recharge_uuid,
                        "package_code": str(package["package_code"]),
                    },
                }
            )
        except Exception as gateway_error:
            logger.exception("Razorpay order creation failed")
            raise HTTPException(
                status_code=502,
                detail="Unable to start payment with Razorpay. Please try again.",
            ) from gateway_error

        gateway_order_id = str(gateway_order.get("id") or "")
        if not gateway_order_id:
            raise HTTPException(status_code=502, detail="Razorpay did not return a valid order.")

        cursor.execute(
            """
            INSERT INTO coin_recharge_orders
            (
                recharge_uuid, user_id, business_id, coin_balance_id,
                package_code, package_name, amount_paise, currency,
                base_coins, bonus_coins, total_coins,
                razorpay_order_id, payment_status, wallet_credit_status,
                created_at, updated_at
            )
            VALUES
            (%s, %s, %s, %s, %s, %s, %s, 'INR', %s, %s, %s, %s,
             'created', 'pending', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (
                recharge_uuid,
                int(user_id),
                int(business["business_id"]),
                int(wallet["coin_balance_id"]),
                str(package["package_code"]),
                str(package["name"]),
                amount_paise,
                int(package["base_coins"]),
                int(package["bonus_coins"]),
                int(package["total_coins"]),
                gateway_order_id,
            ),
        )
        recharge_order_id = int(cursor.lastrowid)
        db.commit()

        return {
            "success": True,
            "recharge_order_id": recharge_order_id,
            "razorpay_key_id": _env("RAZORPAY_KEY_ID"),
            "razorpay_order_id": gateway_order_id,
            "amount": amount_paise,
            "currency": "INR",
            "package": {
                "package_code": package["package_code"],
                "name": package["name"],
                "base_coins": package["base_coins"],
                "bonus_coins": package["bonus_coins"],
                "total_coins": package["total_coins"],
            },
            "business_name": str(business.get("business_name") or "AI Brand Plus"),
        }
    except HTTPException:
        if db:
            db.rollback()
        raise
    except Exception as error:
        if db:
            db.rollback()
        logger.exception("Coin recharge order creation failed")
        raise HTTPException(status_code=500, detail="Unable to create recharge order.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()


@router.post("/verify")
def verify_recharge_payment(
    payload: VerifyRechargePaymentRequest,
    user_id: int = Depends(get_current_user_id),
):
    if not _verify_checkout_signature(
        payload.razorpay_order_id,
        payload.razorpay_payment_id,
        payload.razorpay_signature,
    ):
        raise HTTPException(status_code=400, detail="Payment signature verification failed.")

    db = None
    cursor = None
    try:
        client = _razorpay_client()
        db = get_db()
        cursor = db.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT recharge_order_id, razorpay_order_id, amount_paise, currency,
                   payment_status, wallet_credit_status
            FROM coin_recharge_orders
            WHERE razorpay_order_id = %s AND user_id = %s
            LIMIT 1
            """,
            (payload.razorpay_order_id, int(user_id)),
        )
        recharge = cursor.fetchone()
        if not recharge:
            raise HTTPException(status_code=404, detail="Recharge order not found for this account.")

        try:
            payment = client.payment.fetch(payload.razorpay_payment_id)
        except Exception as gateway_error:
            logger.exception("Unable to fetch Razorpay payment status")
            raise HTTPException(
                status_code=502,
                detail="Payment received by checkout, but status is not yet confirmed. Please refresh shortly.",
            ) from gateway_error

        if str(payment.get("order_id") or "") != payload.razorpay_order_id:
            raise HTTPException(status_code=400, detail="Payment does not belong to this order.")
        if int(payment.get("amount") or 0) != int(recharge["amount_paise"]):
            raise HTTPException(status_code=400, detail="Payment amount does not match the recharge package.")
        if str(payment.get("currency") or "") != "INR":
            raise HTTPException(status_code=400, detail="Payment currency is invalid.")

        payment_status = str(payment.get("status") or "").lower()
        if payment_status == "captured":
            result = _credit_captured_payment(
                cursor,
                order_id=payload.razorpay_order_id,
                payment_id=payload.razorpay_payment_id,
                amount_paise=int(payment.get("amount") or 0),
                currency=str(payment.get("currency") or ""),
            )
            db.commit()
            cursor.execute(
                """
                SELECT cb.coin_balance
                FROM coin_recharge_orders ro
                INNER JOIN coin_balance cb ON cb.coin_balance_id = ro.coin_balance_id
                WHERE ro.razorpay_order_id = %s
                LIMIT 1
                """,
                (payload.razorpay_order_id,),
            )
            wallet = cursor.fetchone() or {}
            return {
                "success": True,
                "status": "captured",
                "credited": bool(result.get("credited") or result.get("already_credited")),
                "coin_balance": int(wallet.get("coin_balance") or 0),
                "coins_added": int(result.get("total_coins") or 0),
                "message": "Payment verified and coins credited.",
            }

        if payment_status == "authorized":
            cursor.execute(
                """
                UPDATE coin_recharge_orders
                SET payment_status = 'authorized', updated_at = CURRENT_TIMESTAMP
                WHERE razorpay_order_id = %s AND wallet_credit_status <> 'credited'
                """,
                (payload.razorpay_order_id,),
            )
            db.commit()
            return {
                "success": True,
                "status": "authorized",
                "credited": False,
                "message": "Payment is authorized. Coins will be added after Razorpay confirms capture.",
            }

        if payment_status == "failed":
            _record_payment_failure(cursor, payload.razorpay_order_id, payload.razorpay_payment_id)
            db.commit()
            return {
                "success": True,
                "status": "failed",
                "credited": False,
                "message": "Payment failed. You have not been charged coins.",
            }

        db.commit()
        return {
            "success": True,
            "status": payment_status or "processing",
            "credited": False,
            "message": "Payment is still processing. Please check your balance shortly.",
        }
    except HTTPException:
        if db:
            db.rollback()
        raise
    except Exception as error:
        if db:
            db.rollback()
        logger.exception("Razorpay payment verification failed")
        raise HTTPException(status_code=500, detail="Unable to verify payment.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()


@router.get("/status/{razorpay_order_id}")
def get_recharge_status(
    razorpay_order_id: str,
    user_id: int = Depends(get_current_user_id),
):
    """Return the authenticated owner's recharge status for UI reconciliation."""
    db = None
    cursor = None
    try:
        db = get_db()
        cursor = db.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT ro.payment_status, ro.wallet_credit_status, ro.total_coins,
                   cb.coin_balance
            FROM coin_recharge_orders ro
            INNER JOIN coin_balance cb ON cb.coin_balance_id = ro.coin_balance_id
            WHERE ro.razorpay_order_id = %s AND ro.user_id = %s
            LIMIT 1
            """,
            (razorpay_order_id, int(user_id)),
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Recharge order not found.")
        credited = row["wallet_credit_status"] == "credited"
        return {
            "success": True,
            "status": str(row["payment_status"]),
            "credited": credited,
            "coins_added": int(row["total_coins"]),
            "coin_balance": int(row["coin_balance"] or 0),
        }
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Recharge status lookup failed")
        raise HTTPException(status_code=500, detail="Unable to retrieve recharge status.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()


@router.post("/webhook")
async def razorpay_recharge_webhook(
    request: Request,
    x_razorpay_signature: str | None = Header(default=None, alias="X-Razorpay-Signature"),
    x_razorpay_event_id: str | None = Header(default=None, alias="x-razorpay-event-id"),
):
    """Razorpay webhook: raw-body signature validation + transactional dedupe."""
    webhook_secret = _env("RAZORPAY_WEBHOOK_SECRET")
    if not webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook secret is not configured.")
    if not x_razorpay_signature or not x_razorpay_event_id:
        raise HTTPException(status_code=400, detail="Missing Razorpay webhook signature or event ID.")

    raw_body = await request.body()
    expected = hmac.new(
        webhook_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, x_razorpay_signature.strip()):
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature.")

    try:
        event_data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail="Invalid webhook JSON payload.") from error

    event_type = str(event_data.get("event") or "")
    if event_type not in {"payment.captured", "payment.failed"}:
        return {"success": True, "ignored": True}

    payment_entity = (
        event_data.get("payload", {})
        .get("payment", {})
        .get("entity")
    )
    if not isinstance(payment_entity, dict):
        raise HTTPException(status_code=400, detail="Webhook payment entity is missing.")
    if not str(payment_entity.get("order_id") or "").strip():
        raise HTTPException(status_code=400, detail="Webhook order ID is missing.")
    if event_type == "payment.captured" and not str(payment_entity.get("id") or "").strip():
        raise HTTPException(status_code=400, detail="Captured payment ID is missing.")

    db = None
    cursor = None
    try:
        db = get_db()
        cursor = db.cursor(dictionary=True)
        try:
            _process_verified_webhook_event(
                cursor,
                event_id=x_razorpay_event_id.strip(),
                event_type=event_type,
                payload_sha256=hashlib.sha256(raw_body).hexdigest(),
                payment_entity=payment_entity,
            )
            db.commit()
        except IntegrityError as duplicate_error:
            db.rollback()
            if getattr(duplicate_error, "errno", None) == 1062:
                # Razorpay retries webhook delivery. A committed event ID means
                # the original event transaction was already consumed.
                return {"success": True, "duplicate": True}
            raise
        return {"success": True, "processed": True}
    except HTTPException:
        if db:
            db.rollback()
        raise
    except Exception as error:
        if db:
            db.rollback()
        logger.exception("Razorpay webhook processing failed")
        # Non-2xx tells Razorpay to retry; do not swallow database failures.
        raise HTTPException(status_code=503, detail="Webhook processing failed; retry is required.") from error
    finally:
        if cursor:
            cursor.close()
        if db:
            db.close()
