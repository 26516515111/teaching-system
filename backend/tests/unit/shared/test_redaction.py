"""Sensitive-value redaction and structured audit contracts."""

import json
import logging
from uuid import uuid4

from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.logging import redact_sensitive
from teaching_learning.shared.workflow_logging import emit_workflow_event


def test_recursive_redaction_handles_key_variants_without_mutating_input() -> None:
    payload = {
        "Password": "secret",
        "api-key": "key",
        "Authorization": "Bearer token",
        "nested": [
            {"set_cookie": "session=secret", "refreshToken": "refresh"},
            {
                "access-token": "access",
                "document_text": "private lesson",
                "studentAnswers": [{"answer": "private answer"}],
            },
        ],
        "safe": "visible",
    }

    redacted = redact_sensitive(payload)

    assert redacted == {
        "Password": "[REDACTED]",
        "api-key": "[REDACTED]",
        "Authorization": "[REDACTED]",
        "nested": [
            {"set_cookie": "[REDACTED]", "refreshToken": "[REDACTED]"},
            {
                "access-token": "[REDACTED]",
                "document_text": "[REDACTED]",
                "studentAnswers": "[REDACTED]",
            },
        ],
        "safe": "visible",
    }
    assert payload["Password"] == "secret"
    assert payload["nested"][0]["set_cookie"] == "session=secret"  # type: ignore[index]


def test_audit_event_is_structured_and_redacted(caplog: object) -> None:
    actor_id = uuid4()
    task_id = uuid4()
    logger = logging.getLogger("teaching_learning.audit.test")
    caplog.set_level(logging.INFO, logger=logger.name)  # type: ignore[attr-defined]

    emit_audit_event(
        action="answer.submit",
        outcome="success",
        actor_id=actor_id,
        task_id=task_id,
        request_id="request-17",
        details={
            "answer": "never log me",
            "Cookie": "session=secret",
            "attempt_id": "attempt-1",
        },
        logger=logger,
    )

    record = caplog.records[-1]  # type: ignore[attr-defined]
    event = json.loads(record.getMessage())
    assert event == {
        "action": "answer.submit",
        "outcome": "success",
        "actor_id": str(actor_id),
        "task_id": str(task_id),
        "request_id": "request-17",
        "details": {
            "answer": "[REDACTED]",
            "Cookie": "[REDACTED]",
            "attempt_id": "attempt-1",
        },
    }


def test_audit_sink_failure_does_not_escape(caplog: object) -> None:
    class FailingLogger(logging.Logger):
        def info(self, msg: object, *args: object, **kwargs: object) -> None:
            del msg, args, kwargs
            raise OSError("audit sink unavailable")

    caplog.set_level(logging.ERROR)  # type: ignore[attr-defined]

    emit_audit_event(
        action="artifact.download",
        outcome="success",
        actor_id=uuid4(),
        artifact_id=uuid4(),
        request_id="request-17",
        logger=FailingLogger("failing-audit-sink"),
    )

    assert "audit_event_emit_failed" in caplog.text  # type: ignore[attr-defined]


def test_workflow_event_is_structured_and_redacts_content(caplog: object) -> None:
    logger = logging.getLogger("teaching_learning.workflow.test")
    caplog.set_level(logging.INFO, logger=logger.name)  # type: ignore[attr-defined]

    emit_workflow_event(
        "teacher.quality.checked",
        task_id="task-17",
        details={
            "quality_issues": ["slide_bullet_too_long"],
            "answer": "private content",
            "document_text": "private document",
        },
        logger=logger,
    )

    event = json.loads(caplog.records[-1].getMessage())  # type: ignore[attr-defined]
    assert event == {
        "event": "teacher.quality.checked",
        "task_id": "task-17",
        "details": {
            "quality_issues": ["slide_bullet_too_long"],
            "answer": "[REDACTED]",
            "document_text": "[REDACTED]",
        },
    }
