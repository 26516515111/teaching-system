"""Stable Problem Details responses and request correlation."""

from __future__ import annotations

import re
from contextvars import ContextVar, Token
from http import HTTPStatus
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

_REQUEST_ID = ContextVar("request_id", default="")
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def select_request_id(value: str | None) -> str:
    """Accept a bounded visible correlation ID, otherwise generate a UUID."""

    if value is not None and _VALID_REQUEST_ID.fullmatch(value):
        return value
    return str(uuid4())


def set_request_id(value: str) -> Token[str]:
    return _REQUEST_ID.set(value)


def reset_request_id(token: Token[str]) -> None:
    _REQUEST_ID.reset(token)


def get_request_id() -> str:
    return _REQUEST_ID.get() or str(uuid4())


def _code_from_detail(detail: object, status_code: int) -> str:
    if isinstance(detail, str):
        code = re.sub(r"[^a-z0-9]+", "_", detail.casefold()).strip("_")
        if code:
            return code
    return f"http_{status_code}"


def problem_response(
    *,
    status_code: int,
    detail: str,
    code: str,
    request_id: str,
    title: str | None = None,
) -> JSONResponse:
    """Build the MVP Problem Details shape with correlation metadata."""

    resolved_title = title or HTTPStatus(status_code).phrase
    return JSONResponse(
        status_code=status_code,
        media_type="application/problem+json",
        content={
            "type": "about:blank",
            "title": resolved_title,
            "status": status_code,
            "detail": detail,
            "code": code,
            "request_id": request_id,
        },
    )


async def http_exception_handler(
    request: Request, exception: Exception
) -> JSONResponse:
    """Render application and framework HTTP errors without leaking internals."""

    assert isinstance(exception, HTTPException)
    detail = exception.detail if isinstance(exception.detail, str) else "Request failed"
    return problem_response(
        status_code=exception.status_code,
        detail=detail,
        code=_code_from_detail(exception.detail, exception.status_code),
        request_id=request.state.request_id,
    )


async def validation_exception_handler(
    request: Request, exception: Exception
) -> JSONResponse:
    """Render validation failures without echoing rejected input values."""

    assert isinstance(exception, RequestValidationError)
    del exception
    return problem_response(
        status_code=422,
        detail="Request validation failed",
        code="request_validation_error",
        request_id=request.state.request_id,
    )
