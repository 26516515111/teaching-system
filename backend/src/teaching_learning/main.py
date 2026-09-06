import asyncio
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from teaching_learning.approvals.router import router as approvals_router
from teaching_learning.artifacts.router import router as artifacts_router
from teaching_learning.assessments.router import router as assessments_router
from teaching_learning.config import get_settings
from teaching_learning.courses.router import router as courses_router
from teaching_learning.identity.router import router as identity_router
from teaching_learning.knowledge.router import router as knowledge_router
from teaching_learning.knowledge.upload_limit import DocumentUploadBodyLimitMiddleware
from teaching_learning.memory.backend import build_memory_backend
from teaching_learning.memory.router import router as memory_router
from teaching_learning.providers.chat import ChatResponseError
from teaching_learning.providers.runtime import chat_provider
from teaching_learning.shared.metrics import (
    METRICS_CONTENT_TYPE,
    MetricsMiddleware,
    render_metrics,
)
from teaching_learning.shared.problems import (
    http_exception_handler,
    problem_response,
    reset_request_id,
    select_request_id,
    set_request_id,
    validation_exception_handler,
)
from teaching_learning.tasks.router import router as tasks_router

app = FastAPI(title="TeachingLearning API", version="0.1.0")


@app.on_event("startup")
async def initialize_memory_backend() -> None:
    """Create LangGraph memory tables when the feature is enabled."""
    if not get_settings().memory_enabled:
        return
    try:
        async with build_memory_backend(get_settings()).open(setup=True):
            pass
    except Exception:
        # The API remains available for courses/tasks; the health endpoint exposes
        # memory as unavailable until its backing store can be initialized.
        return


app.add_middleware(MetricsMiddleware)
app.add_middleware(DocumentUploadBodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(get_settings().trusted_origins),
    allow_credentials=True,
    allow_methods=["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "Idempotency-Key",
        "Last-Event-ID",
        "X-CSRF-Token",
        "X-Request-ID",
    ],
    expose_headers=["X-Request-ID"],
)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _origin_value(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


@app.middleware("http")
async def enforce_origin_and_request_id(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Correlate requests and reject browser unsafe cross-origin calls early."""

    request_id = select_request_id(request.headers.get("X-Request-ID"))
    request.state.request_id = request_id
    token = set_request_id(request_id)
    try:
        response: Response
        origin = request.headers.get("Origin")
        if origin is not None and request.method in _UNSAFE_METHODS:
            same_origin = _origin_value(str(request.base_url))
            if origin == "null" or origin.rstrip("/") not in {
                same_origin,
                *get_settings().trusted_origins,
            }:
                response = problem_response(
                    status_code=403,
                    detail="Origin is not allowed",
                    code="origin_not_allowed",
                    request_id=request_id,
                )
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        reset_request_id(token)


app.include_router(approvals_router)
app.include_router(artifacts_router)
app.include_router(assessments_router)
app.include_router(identity_router)
app.include_router(courses_router)
app.include_router(knowledge_router)
app.include_router(tasks_router)
app.include_router(memory_router)


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "teaching-learning-api"}


@app.get("/api/health/llm", tags=["system"])
async def llm_health() -> dict[str, str]:
    """Probe chat provider without exposing credentials or prompt data."""
    settings = get_settings()
    provider = None
    try:
        provider = chat_provider(settings)
        await asyncio.wait_for(
            provider.ainvoke([{"role": "user", "content": "回复 OK"}]), timeout=8
        )
        return {
            "status": "ok",
            "provider": "fake" if settings.fake_providers else "openai-compatible",
            "model": settings.chat_model,
        }
    except asyncio.TimeoutError:
        return {"status": "timeout", "provider": "openai-compatible"}
    except ChatResponseError as error:
        return {"status": "error", "provider": "openai-compatible", "error": str(error)}
    except Exception as error:
        return {
            "status": "error",
            "provider": "openai-compatible",
            "error": error.__class__.__name__,
        }
    finally:
        close = getattr(provider, "aclose", None)
        if close is not None:
            await close()


@app.get("/api/health/memory", tags=["system"])
async def memory_health() -> dict[str, str]:
    settings = get_settings()
    if not settings.memory_enabled:
        return {
            "status": "disabled",
            "store": "disabled",
            "saver": "disabled",
            "vector": "disabled",
        }
    namespace = ("memory", "health", uuid4().hex)
    key = "probe"
    try:
        async with build_memory_backend(settings).open(setup=False) as opened:
            await opened.store.aput(
                namespace,
                key,
                {"text": "agent memory health probe"},
                index=["text"],
            )
            stored = await opened.store.aget(namespace, key)
            vector = await opened.store.asearch(
                namespace, query="health probe", limit=1
            )
            await opened.store.adelete(namespace, key)
            await opened.saver.aget_tuple(
                {"configurable": {"thread_id": f"health-{uuid4()}"}}
            )
        if stored is None or not vector:
            raise RuntimeError("memory_health_probe_failed")
        return {"status": "ok", "store": "ok", "saver": "ok", "vector": "ok"}
    except Exception:
        return {
            "status": "unavailable",
            "store": "error",
            "saver": "error",
            "vector": "error",
        }


@app.get("/metrics", include_in_schema=False, tags=["system"])
def metrics() -> Response:
    return Response(content=render_metrics(), media_type=METRICS_CONTENT_TYPE)
