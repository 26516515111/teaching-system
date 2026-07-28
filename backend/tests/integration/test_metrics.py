"""Prometheus metrics endpoint and instrumentation contracts."""

from fastapi.testclient import TestClient

from teaching_learning.main import app
from teaching_learning.shared.metrics import (
    observe_approval_wait,
    observe_artifact_export,
    observe_task_duration,
    observe_workflow_node,
    record_model_call,
    record_task_delivery_retry,
    record_task_dispatch,
    record_task_failure,
    render_metrics,
    reset_metrics,
    set_outbox_pending,
)

EXPECTED_FAMILIES = (
    "teaching_learning_http_requests_total",
    "teaching_learning_http_request_duration_seconds",
    "teaching_learning_task_dispatches_total",
    "teaching_learning_task_delivery_retries_total",
    "teaching_learning_task_failures_total",
    "teaching_learning_task_duration_seconds",
    "teaching_learning_workflow_node_duration_seconds",
    "teaching_learning_model_calls_total",
    "teaching_learning_approval_wait_seconds",
    "teaching_learning_artifact_export_seconds",
    "teaching_learning_outbox_pending",
)


def test_metrics_endpoint_exposes_prometheus_text_without_auth() -> None:
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200

        response = client.get("/metrics", headers={"Origin": "https://evil.example"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    for family in EXPECTED_FAMILIES:
        assert family in body, family
    assert 'route="/api/health"' in body


def test_http_middleware_records_status_and_route_template() -> None:
    with TestClient(app) as client:
        response = client.get("/definitely-not-a-route")

    assert response.status_code == 404
    body = render_metrics().decode()
    assert 'status="404"' in body


def test_business_metric_helpers_render_expected_series() -> None:
    reset_metrics()
    record_task_dispatch(task_type="teacher_prep")
    record_task_delivery_retry()
    record_task_failure(task_type="student_review")
    observe_task_duration(task_type="teacher_prep", status="completed", seconds=1.5)
    observe_workflow_node(node="teacher_generation", seconds=0.25)
    record_model_call(provider="openai-compatible", operation="chat", status="ok")
    observe_approval_wait(12.5)
    observe_artifact_export(artifact_format="pdf", seconds=0.5)
    set_outbox_pending(3)

    body = render_metrics().decode()
    assert (
        'teaching_learning_task_dispatches_total{task_type="teacher_prep"} 1.0' in body
    )
    assert "teaching_learning_task_delivery_retries_total 1.0" in body
    assert (
        'teaching_learning_task_failures_total{task_type="student_review"} 1.0' in body
    )
    assert (
        'teaching_learning_task_duration_seconds_count{status="completed",'
        'task_type="teacher_prep"} 1.0' in body
    )
    assert (
        'teaching_learning_workflow_node_duration_seconds_count{node="teacher_generation"}'
        " 1.0" in body
    )
    assert (
        'teaching_learning_model_calls_total{operation="chat",'
        'provider="openai-compatible",status="ok"} 1.0' in body
    )
    assert "teaching_learning_approval_wait_seconds_count 1.0" in body
    assert (
        'teaching_learning_artifact_export_seconds_count{artifact_format="pdf"} 1.0'
        in body
    )
    assert "teaching_learning_outbox_pending 3.0" in body
