"""Workflow invocation boundary and PostgreSQL checkpointer lifecycle."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from types import TracebackType
from typing import Any, Self, cast

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from pydantic import JsonValue, TypeAdapter

from teaching_learning.workflows.state import ParentState, validate_parent_invocation

_JSON: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)


def thread_config(thread_id: str) -> dict[str, dict[str, str]]:
    """Build the single checkpoint configuration used by invoke and resume."""

    normalized = thread_id.strip()
    if not normalized:
        raise ValueError("thread_id_required")
    return {"configurable": {"thread_id": normalized}}


def snapshot_invocation(
    profile: dict[str, object], task_input: dict[str, object]
) -> ParentState:
    """Copy and validate authenticated identity plus caller task input once."""

    profile_snapshot = _JSON.validate_python(deepcopy(profile))
    task_snapshot = _JSON.validate_python(deepcopy(task_input))
    if not isinstance(profile_snapshot, dict) or not isinstance(task_snapshot, dict):
        raise ValueError("invalid_role_task")
    role = profile_snapshot.get("role")
    task_type = task_snapshot.get("task_type")
    state = cast(
        ParentState,
        {
            **task_snapshot,
            "role": role,
            "task_type": task_type,
            "authenticated_profile": profile_snapshot,
            "task_input": task_snapshot,
        },
    )
    validate_parent_invocation(state)
    return state


class WorkflowRunner:
    """Invoke and resume one compiled graph with a consistent thread config."""

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    async def invoke(
        self,
        *,
        profile: dict[str, object],
        task_input: dict[str, object],
        thread_id: str,
    ) -> ParentState:
        state = snapshot_invocation(profile, task_input)
        result = await self._graph.ainvoke(state, config=thread_config(thread_id))
        return _surface_interrupt(result)

    async def resume(
        self, resume_payload: dict[str, object], *, thread_id: str
    ) -> ParentState:
        payload = _JSON.validate_python(deepcopy(resume_payload))
        result = await self._graph.ainvoke(
            Command(resume=payload), config=thread_config(thread_id)
        )
        return _surface_interrupt(result)


def _surface_interrupt(result: ParentState) -> ParentState:
    """Expose a nested subgraph wait as the parent task's public status."""

    raw_result = cast(dict[str, Any], result)
    interrupts = raw_result.get("__interrupt__")
    if not interrupts:
        return result
    latest = interrupts[-1]
    value = getattr(latest, "value", None)
    if not isinstance(value, dict):
        return result
    status_by_kind = {
        "answer_required": "waiting_answer",
        "approval_required": "waiting_approval",
    }
    kind = value.get("kind")
    status = status_by_kind.get(kind) if isinstance(kind, str) else None
    if status is None:
        return result
    surfaced = dict(raw_result)
    surfaced.pop("__interrupt__", None)
    surfaced["status"] = status
    for key in ("task_id", "version_id"):
        if isinstance(value.get(key), str):
            surfaced[key] = value[key]
    return cast(ParentState, surfaced)


GraphFactory = Callable[[AsyncPostgresSaver], Any]


class PostgresWorkflowRunner:
    """Own one PostgreSQL saver connection and close it deterministically."""

    def __init__(self, connection_string: str, graph_factory: GraphFactory) -> None:
        self._connection_string = connection_string
        self._graph_factory = graph_factory
        self._manager: Any | None = None
        self._runner: WorkflowRunner | None = None

    async def __aenter__(self) -> Self:
        self._manager = AsyncPostgresSaver.from_conn_string(self._connection_string)
        saver = await self._manager.__aenter__()
        await saver.setup()
        self._runner = WorkflowRunner(self._graph_factory(saver))
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if self._manager is not None:
                await self._manager.__aexit__(exc_type, exc_value, traceback)
        finally:
            self._runner = None
            self._manager = None

    def _require_runner(self) -> WorkflowRunner:
        if self._runner is None:
            raise RuntimeError("runner_not_open")
        return self._runner

    async def invoke(
        self,
        *,
        profile: dict[str, object],
        task_input: dict[str, object],
        thread_id: str,
    ) -> ParentState:
        return await self._require_runner().invoke(
            profile=profile, task_input=task_input, thread_id=thread_id
        )

    async def resume(
        self, resume_payload: dict[str, object], *, thread_id: str
    ) -> ParentState:
        return await self._require_runner().resume(resume_payload, thread_id=thread_id)
