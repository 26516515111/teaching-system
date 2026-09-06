"""Workflow invocation boundary and PostgreSQL checkpointer lifecycle."""

from __future__ import annotations

from copy import deepcopy
from types import TracebackType
from typing import Any, Literal, Self

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from pydantic import JsonValue, TypeAdapter

from teaching_learning.workflows.common.contracts.context import WorkflowInvocation
from teaching_learning.workflows.common.runtime import (
    CompiledWorkflowRuntime,
    GraphFactory,
    WorkflowRuntime,
)

_JSON: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)


def thread_config(thread_id: str) -> dict[str, dict[str, str]]:
    """Build the single checkpoint configuration used by invoke and resume."""

    # 输入外部 thread_id，输出 LangGraph checkpoint 配置；invoke/resume 共用同一线程。
    normalized = thread_id.strip()
    if not normalized:
        raise ValueError("thread_id_required")
    return {"configurable": {"thread_id": normalized}}


def snapshot_invocation(
    profile: dict[str, object],
    task_input: dict[str, object],
    *,
    branch_id: str | None = None,
    semantic_snapshot: dict[str, object] | None = None,
    retrieved_episodes: list[dict[str, object]] | None = None,
) -> dict[str, Any]:
    """Copy and validate authenticated identity plus caller task input once."""

    # 输入认证资料和任务快照，输出不可变 JSON 状态；下一跳进入角色父图校验节点。
    profile_snapshot = _JSON.validate_python(deepcopy(profile))
    task_snapshot = _JSON.validate_python(deepcopy(task_input))
    if not isinstance(profile_snapshot, dict) or not isinstance(task_snapshot, dict):
        raise ValueError("invalid_role_task")
    role = profile_snapshot.get("role")
    task_type = task_snapshot.get("task_type")
    state = {
        **task_snapshot,
        "role": role,
        "task_type": task_type,
        "authenticated_profile": profile_snapshot,
        "task_input": task_snapshot,
    }
    if branch_id is not None:
        snapshot = _JSON.validate_python(deepcopy(semantic_snapshot or {}))
        episodes = _JSON.validate_python(deepcopy(retrieved_episodes or []))
        if not isinstance(snapshot, dict) or not isinstance(episodes, list):
            raise ValueError("invalid_memory_snapshot")
        state.update(
            {
                "branch_id": branch_id,
                "user_memory_context": snapshot,
                "retrieved_guidance": snapshot.get("guidance", []),
                "retrieved_episode_context": episodes,
                "memory_snapshot_meta": {
                    "profile_revision": snapshot.get("profile_revision"),
                    "snapshot_hash": snapshot.get("snapshot_hash"),
                    "captured_at": snapshot.get("captured_at"),
                    "degraded": snapshot.get("degraded", False),
                },
            }
        )
    try:
        invocation = WorkflowInvocation.model_validate(
            {
                "role": role,
                "task_type": task_type,
                "authenticated_profile": profile_snapshot,
                "task_input": task_snapshot,
            }
        )
        invocation.validate_profile_role()
    except (TypeError, ValueError) as error:
        raise ValueError("invalid_role_task") from error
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
        branch_id: str | None = None,
        semantic_snapshot: dict[str, object] | None = None,
        retrieved_episodes: list[dict[str, object]] | None = None,
    ) -> dict[str, Any]:
        # 首次执行输入身份与任务，输出公开状态或等待能力；下一跳由图内路由决定。
        state = snapshot_invocation(
            profile,
            task_input,
            branch_id=branch_id,
            semantic_snapshot=semantic_snapshot,
            retrieved_episodes=retrieved_episodes,
        )
        result = await self._graph.ainvoke(state, config=thread_config(thread_id))
        return _surface_interrupt(result)

    async def resume(
        self, resume_payload: dict[str, object], *, thread_id: str
    ) -> dict[str, Any]:
        # 恢复输入服务端持久化事件，输出恢复后的公开状态；
        # 下一跳从 checkpoint 中断点继续。
        payload = _JSON.validate_python(deepcopy(resume_payload))
        result = await self._graph.ainvoke(
            Command(resume=payload), config=thread_config(thread_id)
        )
        return _surface_interrupt(result)


def _surface_interrupt(result: dict[str, Any]) -> dict[str, Any]:
    """Expose a nested subgraph wait as the parent task's public status."""

    # 输入可能嵌套的 interrupt，输出前端能力感知状态；下一跳等待对应 API 提交事件。
    raw_result = result
    interrupts = raw_result.get("__interrupt__")
    if not interrupts:
        return result
    latest = interrupts[-1]
    value = getattr(latest, "value", None)
    if not isinstance(value, dict):
        return result
    status_by_kind = {
        "answer_required": "waiting_answer",
        "homework_attempt_required": "waiting_answer",
        "self_exercise_attempt_required": "waiting_answer",
        "approval_required": "waiting_approval",
        "review_approval_required": "waiting_approval",
        "teacher_confirmation_required": "waiting_approval",
        "wrong_book_selection_required": "waiting_approval",
    }
    kind = value.get("kind")
    status = status_by_kind.get(kind) if isinstance(kind, str) else None
    if status is None:
        return result
    surfaced = dict(raw_result)
    surfaced.pop("__interrupt__", None)
    surfaced["status"] = status
    surfaced["waiting_reason"] = kind
    for key in ("task_id", "version_id"):
        if isinstance(value.get(key), str):
            surfaced[key] = value[key]
    wrong_question_ids = value.get("wrong_question_ids")
    if (
        kind == "wrong_book_selection_required"
        and isinstance(wrong_question_ids, list)
        and all(isinstance(item, str) for item in wrong_question_ids)
    ):
        surfaced["action_context"] = {
            "wrong_question_ids": wrong_question_ids,
        }
    return surfaced


class PostgresWorkflowRunner:
    """Own one PostgreSQL saver connection and close it deterministically."""

    def __init__(
        self,
        connection_string: str,
        runtime: WorkflowRuntime | GraphFactory,
        *,
        setup_on_open: bool = True,
    ) -> None:
        self._connection_string = connection_string
        self._runtime = (
            runtime
            if isinstance(runtime, WorkflowRuntime)
            else WorkflowRuntime.legacy(runtime)
        )
        self._setup_on_open = setup_on_open
        self._manager: Any | None = None
        self._compiled_runtime: CompiledWorkflowRuntime | None = None

    async def __aenter__(self) -> Self:
        self._manager = AsyncPostgresSaver.from_conn_string(self._connection_string)
        saver = await self._manager.__aenter__()
        if self._setup_on_open:
            await saver.setup()
        self._compiled_runtime = self._runtime.compile(saver)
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
            self._compiled_runtime = None
            self._manager = None

    def _require_runtime(self) -> CompiledWorkflowRuntime:
        if self._compiled_runtime is None:
            raise RuntimeError("runner_not_open")
        return self._compiled_runtime

    def _runner(
        self, role: str | None, architecture_version: int | None
    ) -> WorkflowRunner:
        # 输入持久化架构版本和角色，输出唯一编译图；旧任务仍走 legacy，新任务走 V2。
        graph = self._require_runtime().graph(role, architecture_version)
        return WorkflowRunner(graph)

    async def invoke(
        self,
        *,
        profile: dict[str, object],
        task_input: dict[str, object],
        thread_id: str,
        branch_id: str | None = None,
        semantic_snapshot: dict[str, object] | None = None,
        retrieved_episodes: list[dict[str, object]] | None = None,
    ) -> dict[str, Any]:
        role = profile.get("role")
        raw_version = task_input.get("workflow_architecture_version")
        architecture_version = raw_version if isinstance(raw_version, int) else None
        selected_runner = self._runner(
            role if isinstance(role, str) else None,
            architecture_version,
        )
        return await selected_runner.invoke(
            profile=profile,
            task_input=task_input,
            thread_id=thread_id,
            branch_id=branch_id,
            semantic_snapshot=semantic_snapshot,
            retrieved_episodes=retrieved_episodes,
        )

    async def resume(
        self,
        resume_payload: dict[str, object],
        *,
        thread_id: str,
        role: Literal["student", "teacher"] | None = None,
        architecture_version: int | None = None,
    ) -> dict[str, Any]:
        # 输入 outbox 恢复信封，按原任务版本选择图；
        # 下一跳从 PostgreSQL checkpoint 继续。
        return await self._runner(role, architecture_version).resume(
            resume_payload, thread_id=thread_id
        )
