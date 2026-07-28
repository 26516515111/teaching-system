"""JSON-safe contracts shared by role-specific workflow graphs."""

from teaching_learning.workflows.common.contracts.capability import CapabilityResult
from teaching_learning.workflows.common.contracts.context import (
    WorkflowContext,
    WorkflowInvocation,
)
from teaching_learning.workflows.common.contracts.events import (
    ApprovalDecisionEnvelope,
    ResumeEvent,
    StrictResumeEnvelope,
)

__all__ = [
    "ApprovalDecisionEnvelope",
    "CapabilityResult",
    "ResumeEvent",
    "StrictResumeEnvelope",
    "WorkflowContext",
    "WorkflowInvocation",
]
