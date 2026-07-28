"""教师和学生角色父图共享的校验、路由与结果投影。"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from typing import Any, Literal, cast

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from pydantic import JsonValue

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.workflows.common.contracts.context import WorkflowInvocation

Role = Literal["student", "teacher"]


def build_role_parent_graph(
    *,
    state_schema: Any,
    role: Role,
    mode_by_task: Mapping[str, str],
    capability_graphs: Mapping[str, Any],
    output_keys: Sequence[str],
    checkpointer: Any | None = None,
) -> Any:
    """从角色声明编译父图，隐藏重复的上下文校验和最终结果聚合。"""

    def validate_context(state: dict[str, object]) -> dict[str, object]:
        # 输入 API 注入的角色、任务和认证资料；输出可信 mode；下一跳仅运行该能力图。
        context = WorkflowInvocation.model_validate(
            {
                "role": state.get("role"),
                "task_type": state.get("task_type"),
                "authenticated_profile": state.get("authenticated_profile"),
                "task_input": state.get("task_input"),
            }
        )
        context.validate_profile_role()
        mode = mode_by_task.get(context.task_type)
        if context.role != role or mode not in capability_graphs:
            raise ValueError("invalid_role_task")
        return {
            "role": role,
            "task_type": context.task_type,
            "mode": mode,
            "authenticated_profile": context.authenticated_profile,
            "task_input": context.task_input,
        }

    def route_mode(state: dict[str, object]) -> str:
        # 输入已校验父图状态；输出唯一能力名；下一跳由 capability_graphs 映射决定。
        return str(state["mode"])

    def finalize(state: dict[str, object]) -> dict[str, object]:
        # 输入能力图公开结果；输出稳定 final_output；下一跳结束，不泄露内部状态。
        output: dict[str, JsonValue] = {}
        for key in output_keys:
            value = state.get(key)
            if value is not None:
                output[key] = cast(JsonValue, value)
        return {"visited_nodes": ["final_output"], "final_output": output}

    graph = StateGraph(state_schema)
    graph.add_node(f"validate_{role}_context", cast(Any, validate_context))
    for mode, capability in capability_graphs.items():
        graph.add_node(mode, capability)
    graph.add_node("final_output", cast(Any, finalize))
    graph.add_edge(START, f"validate_{role}_context")
    graph.add_conditional_edges(
        f"validate_{role}_context",
        route_mode,
        {mode: mode for mode in capability_graphs},
    )
    for mode in capability_graphs:
        graph.add_edge(mode, "final_output")
    graph.add_edge("final_output", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile(checkpointer=checkpointer)
