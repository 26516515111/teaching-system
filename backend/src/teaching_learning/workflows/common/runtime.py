"""The single seam for architecture-version and role graph selection."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, cast

WorkflowRole = Literal["student", "teacher"]
GraphFactory = Callable[[Any], Any]


class CompiledWorkflowRuntime:
    """Select one precompiled graph without exposing factory details to runners."""

    def __init__(
        self,
        *,
        legacy_graph: Any | None,
        role_graphs: dict[WorkflowRole, Any],
    ) -> None:
        self._legacy_graph = legacy_graph
        self._role_graphs = role_graphs

    def graph(self, role: str | None, architecture_version: int | None) -> Any:
        if architecture_version == 2 and self._role_graphs:
            if role not in {"student", "teacher"}:
                raise ValueError("invalid_role_task")
            return self._role_graphs[cast(WorkflowRole, role)]
        if self._legacy_graph is None:
            raise ValueError("workflow_architecture_unavailable")
        return self._legacy_graph


class WorkflowRuntime:
    """Compile and select injected parent graphs behind one interface."""

    def __init__(
        self,
        *,
        legacy_factory: GraphFactory | None = None,
        teacher_factory: GraphFactory | None = None,
        student_factory: GraphFactory | None = None,
    ) -> None:
        if (teacher_factory is None) != (student_factory is None):
            raise ValueError("role_graph_factories_incomplete")
        if legacy_factory is None and teacher_factory is None:
            raise ValueError("graph_factory_required")
        self._legacy_factory = legacy_factory
        self._role_factories: dict[WorkflowRole, GraphFactory] = {}
        if teacher_factory is not None and student_factory is not None:
            self._role_factories = {
                "teacher": teacher_factory,
                "student": student_factory,
            }

    @classmethod
    def legacy(cls, factory: GraphFactory) -> "WorkflowRuntime":
        """Adapt the historical single-parent factory to the runtime seam."""

        return cls(legacy_factory=factory)

    def compile(self, checkpointer: Any) -> CompiledWorkflowRuntime:
        return CompiledWorkflowRuntime(
            legacy_graph=(
                self._legacy_factory(checkpointer)
                if self._legacy_factory is not None
                else None
            ),
            role_graphs={
                role: factory(checkpointer)
                for role, factory in self._role_factories.items()
            },
        )

    def build_graph(
        self,
        role: WorkflowRole,
        checkpointer: Any,
        *,
        architecture_version: int = 2,
    ) -> Any:
        """Compatibility helper for callers that build one graph directly."""

        return self.compile(checkpointer).graph(role, architecture_version)
