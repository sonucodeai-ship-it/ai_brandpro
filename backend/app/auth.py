"""Authentication helpers for AI BrandPlus.

This module deliberately does not import app.main. That avoids a circular
import when main.py imports authentication and feature routers.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from fastapi import Header, HTTPException
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.database import get_db

# Load the backend .env before reading authentication settings.
load_dotenv()

# =========================================================
# CONFIGURATION
# =========================================================

JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))

if not JWT_SECRET or len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET must be configured and contain at least 32 characters.")

if JWT_EXPIRE_MINUTES <= 0:
    raise RuntimeError("JWT_EXPIRE_MINUTES must be a positive integer.")

# =========================================================
# LOCAL UTC HELPERS
# =========================================================


def _now_utc() -> datetime:
    """Return timezone-aware current UTC time without importing app.main."""
    return datetime.now(timezone.utc)


def _ensure_utc(value: datetime | None) -> datetime | None:
    """Interpret naive MySQL datetimes as UTC and normalize aware values."""
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise TypeError("Expected a datetime value from the authentication database.")
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


# =========================================================
# PASSWORD HASHING
# =========================================================

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """Hash a plain-text password using bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against its stored bcrypt hash."""
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except (ValueError, TypeError):
        return False


# =========================================================
# JWT TOKEN MANAGEMENT
# =========================================================


def create_access_token(user_id: int) -> tuple[str, datetime]:
    """Create a signed JWT and return it with its UTC expiry datetime."""
    if int(user_id) <= 0:
        raise ValueError("user_id must be a positive integer.")

    expires_at = _now_utc() + timedelta(minutes=JWT_EXPIRE_MINUTES)
    payload = {"sub": str(int(user_id)), "exp": expires_at}
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return token, expires_at


def decode_access_token(token: str) -> int:
    """Decode a JWT and return its positive user ID."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        subject = payload.get("sub")
        if not subject:
            raise ValueError("Missing token subject.")
        user_id = int(subject)
        if user_id <= 0:
            raise ValueError("Invalid token subject.")
        return user_id
    except (JWTError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired authentication token.") from exc


# =========================================================
# CURRENT USER AUTHENTICATION
# =========================================================


def get_current_user_id(authorization: str = Header(...)) -> int:
    """Validate the Bearer JWT against ai_reviewer.auth_token and users."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required.")

    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Authentication token required.")

    user_id = decode_access_token(token)
    connection = None
    cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT u.user_id, u.is_active, t.is_revoked, t.expires_at
            FROM auth_token AS t
            INNER JOIN users AS u ON u.user_id = t.user_id
            WHERE t.jwt_token = %s AND t.user_id = %s
            LIMIT 1
            """,
            (token, user_id),
        )
        token_data = cursor.fetchone()

        if not token_data:
            raise HTTPException(status_code=401, detail="Authentication token not found.")
        if token_data["is_revoked"]:
            raise HTTPException(status_code=401, detail="Authentication token has been revoked.")
        if not token_data["is_active"]:
            raise HTTPException(status_code=401, detail="User account is inactive.")

        try:
            expires_at = _ensure_utc(token_data["expires_at"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=401, detail="Authentication token expiry is invalid.") from exc

        if expires_at is None or _now_utc() >= expires_at:
            raise HTTPException(status_code=401, detail="Authentication token has expired.")

        return user_id
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()


# =========================================================
# TOKEN REVOCATION / LOGOUT
# =========================================================


def revoke_token(token: str) -> None:
    """Revoke a JWT token in ai_reviewer.auth_token."""
    connection = None
    cursor = None
    try:
        connection = get_db()
        cursor = connection.cursor()
        cursor.execute("UPDATE auth_token SET is_revoked = TRUE WHERE jwt_token = %s", (token,))
        connection.commit()
    except Exception:
        if connection is not None:
            connection.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()
