"""工作流阶段的结构化日志，只记录诊断元数据。"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping

from teaching_learning.shared.logging import redact_sensitive

workflow_logger = logging.getLogger("teaching_learning.workflow")


def emit_workflow_event(
    event: str,
    *,
    task_id: object | None = None,
    details: Mapping[str, object] | None = None,
    level: int = logging.INFO,
    logger: logging.Logger = workflow_logger,
) -> None:
    """输入阶段与诊断元数据，输出脱敏 JSON 日志；不影响图主流程。"""

    try:
        payload: dict[str, object] = {"event": event}
        if task_id is not None:
            payload["task_id"] = str(task_id)
        if details:
            payload["details"] = dict(details)
        safe_payload = redact_sensitive(payload)
        logger.log(
            level,
            json.dumps(safe_payload, ensure_ascii=False, sort_keys=False),
        )
    except Exception:
        logging.getLogger(__name__).exception("workflow_event_emit_failed")
