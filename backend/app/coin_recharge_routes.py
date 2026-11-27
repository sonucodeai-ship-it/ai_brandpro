from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import uuid
from typing import Any

import razorpay
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from mysql.connector import IntegrityError
from pydantic import BaseModel, Field

from app.auth import get_current_user_id
from app.coin_routes import _record_coin_transaction
from app.database import get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/coins/recharge", tags=["Coin Recharge"])

# Prices and coin quantities are intentionally server-controlled. Never accept
# amount/coins from the browser as authoritative values.
RECHARGE_PACKAGES: dict[str, dict[str, int | str]] = {
    "starter_10": {
        "package_code": "starter_10",
        "name": "Starter",
        "amount_paise": 10_00,
        "base_coins": 10,
        "bonus_coins": 0,
        "total_coins": 10,
    },
    "growth_200": {
        "package_code": "growth_200",
        "name": "Growth",
        "amount_paise": 20_000,
        "base_coins": 200,
        "bonus_coins": 0,
        "total_coins": 200,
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

    result: dict[str, Any] = {"matched": False, "credited": False}
    if payment_entity:
        order_id = str(payment_entity.get("order_id") or "")
        payment_id = str(payment_entity.get("id") or "")
        if order_id and event_type == "payment.captured":
            result = _credit_captured_payment(
                cursor,
                order_id=order_id,
                payment_id=payment_id,
                amount_paise=int(payment_entity.get("amount") or 0),
                currency=str(payment_entity.get("currency") or ""),
            )
        elif order_id and event_type == "payment.failed":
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
