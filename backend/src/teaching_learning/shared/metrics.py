"""Prometheus metrics registry, HTTP middleware, and business instrumentation."""

from __future__ import annotations

import time
from typing import Final

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

METRICS_CONTENT_TYPE: Final[str] = CONTENT_TYPE_LATEST

_http_requests_total = Counter(
    "teaching_learning_http_requests_total",
    "HTTP requests handled by the API process.",
    ("method", "route", "status"),
)
_http_request_duration_seconds = Histogram(
    "teaching_learning_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ("method", "route"),
)
_task_dispatches_total = Counter(
    "teaching_learning_task_dispatches_total",
    "Tasks handed to the dispatch outbox.",
    ("task_type",),
)
_task_delivery_retries_total = Counter(
    "teaching_learning_task_delivery_retries_total",
    "Worker deliveries retried after a failed or ambiguous attempt.",
)
_task_failures_total = Counter(
    "teaching_learning_task_failures_total",
    "Task deliveries ending in failure.",
    ("task_type",),
)
_task_duration_seconds = Histogram(
    "teaching_learning_task_duration_seconds",
    "End-to-end delivery duration in seconds.",
    ("task_type", "status"),
)
_workflow_node_duration_seconds = Histogram(
    "teaching_learning_workflow_node_duration_seconds",
    "Workflow node execution time in seconds.",
    ("node",),
)
_model_calls_total = Counter(
    "teaching_learning_model_calls_total",
    "External model/provider calls.",
    ("provider", "operation", "status"),
)
_approval_wait_seconds = Histogram(
    "teaching_learning_approval_wait_seconds",
    "Time a task spent waiting for an approval decision.",
)
_artifact_export_seconds = Histogram(
    "teaching_learning_artifact_export_seconds",
    "Artifact rendering time in seconds.",
    ("artifact_format",),
)
_outbox_pending = Gauge(
    "teaching_learning_outbox_pending",
    "Pending task dispatch outbox rows.",
)


class MetricsMiddleware:
    """Pure ASGI middleware recording request counts and latency by route."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            route_path = getattr(route, "path", None) or "unmatched"
            method = str(scope["method"])
            elapsed = time.perf_counter() - start
            _http_requests_total.labels(
                method=method, route=route_path, status=str(status_code)
            ).inc()
            _http_request_duration_seconds.labels(
                method=method, route=route_path
            ).observe(elapsed)


def record_task_dispatch(*, task_type: str) -> None:
    _task_dispatches_total.labels(task_type=task_type).inc()


def record_task_delivery_retry() -> None:
    _task_delivery_retries_total.inc()


def record_task_failure(*, task_type: str) -> None:
    _task_failures_total.labels(task_type=task_type).inc()


def observe_task_duration(*, task_type: str, status: str, seconds: float) -> None:
    _task_duration_seconds.labels(task_type=task_type, status=status).observe(
        max(seconds, 0.0)
    )


def observe_workflow_node(*, node: str, seconds: float) -> None:
    _workflow_node_duration_seconds.labels(node=node).observe(max(seconds, 0.0))


def record_model_call(*, provider: str, operation: str, status: str) -> None:
    _model_calls_total.labels(
        provider=provider, operation=operation, status=status
    ).inc()


def observe_approval_wait(seconds: float) -> None:
    _approval_wait_seconds.observe(max(seconds, 0.0))


def observe_artifact_export(*, artifact_format: str, seconds: float) -> None:
    _artifact_export_seconds.labels(artifact_format=artifact_format).observe(
        max(seconds, 0.0)
    )


def set_outbox_pending(count: int) -> None:
    _outbox_pending.set(max(count, 0))


def render_metrics() -> bytes:
    return generate_latest()
