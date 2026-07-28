"""Password hashing and signed opaque access-token primitives."""

import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()


class AccessTokenError(ValueError):
    """Raised when an access token cannot be trusted."""


def hash_password(password: str) -> str:
    """Hash a password with pwdlib's recommended Argon2id settings."""

    return password_hash.hash(password)


def verify_password(password: str, digest: str) -> bool:
    """Compare a password with an Argon2id digest."""

    return password_hash.verify(password, digest)


def new_random_token() -> str:
    """Return a high-entropy URL-safe session or CSRF token."""

    return secrets.token_urlsafe(48)


def digest_token(token: str) -> str:
    """Return the one-way digest persisted for a refresh token."""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _base64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _base64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(f"{value}{padding}")
    except (ValueError, TypeError) as error:
        raise AccessTokenError("invalid access token encoding") from error


def create_access_token(subject: UUID, *, secret: str, expires_at: datetime) -> str:
    """Create a compact HMAC-SHA256 access token."""

    if expires_at.tzinfo is None:
        raise ValueError("expires_at must be timezone-aware")
    payload = json.dumps(
        {"sub": str(subject), "exp": int(expires_at.timestamp())},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    encoded_payload = _base64url_encode(payload)
    signature = hmac.new(
        secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{encoded_payload}.{_base64url_encode(signature)}"


def decode_access_token(token: str, *, secret: str) -> UUID:
    """Validate a signed access token and return its user subject."""

    try:
        encoded_payload, encoded_signature = token.split(".")
    except ValueError as error:
        raise AccessTokenError("invalid access token") from error
    expected_signature = hmac.new(
        secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    supplied_signature = _base64url_decode(encoded_signature)
    if not hmac.compare_digest(supplied_signature, expected_signature):
        raise AccessTokenError("invalid access token signature")

    try:
        payload: Any = json.loads(_base64url_decode(encoded_payload))
        subject = UUID(payload["sub"])
        expires_at = int(payload["exp"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise AccessTokenError("invalid access token payload") from error
    if expires_at <= int(datetime.now(UTC).timestamp()):
        raise AccessTokenError("access token expired")
    return subject
