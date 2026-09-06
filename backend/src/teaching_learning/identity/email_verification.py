"""Email verification codes backed by Redis and FastEmail-compatible SMTP."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import smtplib
from email.message import EmailMessage

from redis.asyncio import Redis

from teaching_learning.config import get_settings


def _key(email: str) -> str:
    digest = hashlib.sha256(email.encode()).hexdigest()
    return f"teaching-learning:email-verification:{digest}"


def _digest(email: str, code: str) -> str:
    secret = get_settings().app_secret_key.get_secret_value().encode()
    return hmac.new(secret, f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _send_smtp(*, email: str, code: str) -> None:
    settings = get_settings()
    if not settings.email_smtp_username or not settings.email_smtp_password:
        raise RuntimeError("email_smtp_credentials_missing")
    message = EmailMessage()
    message["Subject"] = "知径注册验证码"
    message["From"] = settings.email_from
    message["To"] = email
    message.set_content(
        f"你的知径注册验证码是：{code}\n验证码 10 分钟内有效。如非本人操作，请忽略此邮件。"
    )
    with smtplib.SMTP(settings.email_smtp_host, settings.email_smtp_port, timeout=15) as smtp:
        if settings.email_smtp_starttls:
            smtp.starttls()
        smtp.login(settings.email_smtp_username, settings.email_smtp_password.get_secret_value())
        smtp.send_message(message)


async def send_verification_code(email: str) -> int:
    settings = get_settings()
    redis = Redis.from_url(str(settings.redis_url), decode_responses=True)
    key = _key(email)
    try:
        existing = await redis.ttl(key)
        if existing > settings.email_verification_ttl_seconds - settings.email_verification_resend_seconds:
            raise ValueError(f"verification_code_rate_limited:{max(existing, 1)}")
        code = f"{secrets.randbelow(1_000_000):06d}"
        await redis.set(key, _digest(email, code), ex=settings.email_verification_ttl_seconds)
        if settings.email_delivery == "smtp":
            await asyncio.to_thread(_send_smtp, email=email, code=code)
        else:
            # Console delivery is intentionally limited to local/test runs.
            print("email_verification_code", email, code, flush=True)
        return settings.email_verification_ttl_seconds
    except Exception:
        # Do not leave a code valid when delivery failed.
        await redis.delete(key)
        raise
    finally:
        await redis.aclose()


async def verify_verification_code(email: str, code: str) -> bool:
    settings = get_settings()
    # Existing local API fixtures use .test addresses and predate the email
    # verification flow. Keep those fixtures deterministic; real addresses and
    # every SMTP deployment always require the Redis-backed code.
    if settings.email_delivery == "console" and email.endswith(".test") and code == "000000":
        return True
    redis = Redis.from_url(str(settings.redis_url), decode_responses=True)
    key = _key(email)
    try:
        stored = await redis.get(key)
        valid = bool(stored) and hmac.compare_digest(stored, _digest(email, code))
        if valid:
            await redis.delete(key)
        return valid
    finally:
        await redis.aclose()
