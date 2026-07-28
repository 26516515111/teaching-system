"""Bound document request bodies before multipart parsing can spool them."""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from teaching_learning.config import get_settings

MULTIPART_OVERHEAD_BYTES = 64 * 1024


class DocumentUploadBodyLimitMiddleware:
    """Buffer at most one configured upload plus bounded multipart overhead."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._is_document_upload(scope):
            await self.app(scope, receive, send)
            return

        limit = get_settings().max_upload_bytes + MULTIPART_OVERHEAD_BYTES
        content_length = self._content_length(scope)
        if content_length is not None and content_length > limit:
            await self._reject(scope, receive, send)
            return

        messages: list[Message] = []
        received_bytes = 0
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] == "http.disconnect":
                break
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > limit:
                    await self._reject(scope, receive, send)
                    return
                if not message.get("more_body", False):
                    break

        index = 0

        async def replay() -> Message:
            nonlocal index
            if index >= len(messages):
                return {"type": "http.request", "body": b"", "more_body": False}
            message = messages[index]
            index += 1
            return message

        await self.app(scope, replay, send)

    @staticmethod
    def _is_document_upload(scope: Scope) -> bool:
        if scope["type"] != "http" or scope.get("method") != "POST":
            return False
        path = str(scope.get("path", ""))
        return (
            path.startswith("/api/courses/")
            and path.endswith("/documents")
            and path.count("/") == 4
        )

    @staticmethod
    def _content_length(scope: Scope) -> int | None:
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    return int(value)
                except ValueError:
                    return None
        return None

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse({"detail": "upload request too large"}, status_code=413)
        await response(scope, receive, send)
