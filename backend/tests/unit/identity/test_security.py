from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from teaching_learning.identity.security import (
    AccessTokenError,
    create_access_token,
    decode_access_token,
    digest_token,
    hash_password,
    verify_password,
)


def test_passwords_use_argon2id_and_verify_without_exposing_plaintext() -> None:
    password = "Correct-Horse-42"

    digest = hash_password(password)

    assert digest.startswith("$argon2id$")
    assert password not in digest
    assert verify_password(password, digest) is True
    assert verify_password("wrong-password", digest) is False


def test_access_token_round_trips_subject_and_rejects_tampering() -> None:
    subject = uuid4()
    token = create_access_token(
        subject,
        secret="unit-test-secret",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )

    assert decode_access_token(token, secret="unit-test-secret") == subject

    with pytest.raises(AccessTokenError):
        decode_access_token(f"{token}tampered", secret="unit-test-secret")


def test_access_token_rejects_expired_token() -> None:
    token = create_access_token(
        uuid4(),
        secret="unit-test-secret",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )

    with pytest.raises(AccessTokenError, match="expired"):
        decode_access_token(token, secret="unit-test-secret")


def test_refresh_token_digest_is_stable_and_one_way() -> None:
    token = "raw-refresh-token"

    digest = digest_token(token)

    assert digest == digest_token(token)
    assert digest != token
    assert len(digest) == 64
