"""Best-effort structured security audit events."""

from __future__ import annotations

import json
import logging
from uuid import UUID

from teaching_learning.shared.logging import redact_sensitive

audit_logger = logging.getLogger("teaching_learning.audit")


def emit_audit_event(
    *,
    action: str,
    outcome: str,
    actor_id: UUID | str,
    request_id: str,
    task_id: UUID | str | None = None,
    artifact_id: UUID | str | None = None,
    details: dict[str, object] | None = None,
    logger: logging.Logger = audit_logger,
) -> None:
    """Emit a redacted JSON audit record without affecting the business request."""

    try:
        event: dict[str, object] = {
            "action": action,
            "outcome": outcome,
            "actor_id": str(actor_id),
        }
        if task_id is not None:
            event["task_id"] = str(task_id)
        if artifact_id is not None:
            event["artifact_id"] = str(artifact_id)
        event["request_id"] = request_id
        if details is not None:
            event["details"] = details
        safe_event = redact_sensitive(event)
        logger.info(json.dumps(safe_event, ensure_ascii=False, sort_keys=False))
    except Exception:
        logging.getLogger(__name__).exception("audit_event_emit_failed")
