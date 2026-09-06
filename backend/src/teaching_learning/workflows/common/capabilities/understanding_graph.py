"""S3 structured course-understanding LangGraph."""

from __future__ import annotations

import asyncio
import warnings
from typing import Annotated, TypedDict

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from pydantic import Field, TypeAdapter, ValidationError

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.providers.chat import (
    ChatProvider,
    ChatRateLimitError,
    ChatResponseError,
    ChatTransientError,
)
from teaching_learning.workflows.common.contracts.schemas import (
    CourseChunk,
    Gap,
    Outline,
    UnderstandingOutput,
    UserSnapshot,
)

_MAX_COURSE_CHUNKS = 100
_MAX_COURSE_CONTENT_LENGTH = 200_000
_COURSE_CHUNKS: TypeAdapter[list[CourseChunk]] = TypeAdapter(
    Annotated[list[CourseChunk], Field(max_length=_MAX_COURSE_CHUNKS)]
)


class UnderstandingState(TypedDict, total=False):
    topic: str
    learning_goal: str
    manual_review_feedback: str
    user_snapshot: UserSnapshot
    course_chunks: list[CourseChunk]
    current_information_required: bool
    outline: Outline
    gaps: list[Gap]
    understanding_attempts: int
    needs_web_research: bool
    needs_attention: bool
    error_summary: str | None
    authenticated_profile: dict[str, object]
    source_sections: list[dict[str, str]]


def _initial_prompt(
    state: UnderstandingState,
    course_chunks: list[CourseChunk],
    user_snapshot: UserSnapshot,
) -> str:
    snapshot = user_snapshot.model_dump_json()
    chunks = [chunk.model_dump() for chunk in course_chunks]
    goal = state.get("learning_goal") or state.get("topic") or "Course review"
    manual_review_feedback = state.get("manual_review_feedback")
    return (
        "Create a course understanding outline. Return only JSON matching "
        "{outline:{title,learning_objectives,knowledge_points:[{name,description}]},"
        "gaps:[{knowledge_point,reason,requires_current_info}]}. "
        f"Goal: {goal!r}; "
        f"learner: {snapshot}; chunks: {chunks!r}; "
        f"manual review feedback: {manual_review_feedback!r}"
    )


def _input_context(
    state: UnderstandingState,
) -> tuple[UserSnapshot, list[CourseChunk]]:
    user_snapshot = state.get("user_snapshot")
    if user_snapshot is None:
        authenticated = state.get("authenticated_profile", {})
        user_snapshot = UserSnapshot(
            grade=(
                authenticated.get("grade")
                if isinstance(authenticated, dict)
                and isinstance(authenticated.get("grade"), str)
                else None
            ),
            learning_level=(
                authenticated.get("learning_level")
                if isinstance(authenticated, dict)
                and isinstance(authenticated.get("learning_level"), str)
                else None
            ),
        )
    else:
        user_snapshot = UserSnapshot.model_validate(user_snapshot)
    course_chunks = state.get("course_chunks")
    if course_chunks is None:
        course_chunks = [
            CourseChunk(text=item["body"], source=item["heading"])
            for item in state.get("source_sections", [])
            if isinstance(item, dict)
            and isinstance(item.get("heading"), str)
            and isinstance(item.get("body"), str)
        ]
    parsed_chunks = _COURSE_CHUNKS.validate_python(course_chunks)
    return user_snapshot, parsed_chunks


def build_understanding_graph(chat_provider: ChatProvider):  # type: ignore[no-untyped-def]
    """Build an async graph with one bounded safe-repair attempt."""

    async def understand(state: UnderstandingState) -> UnderstandingState:
        # 在调用模型前统一旧格式课程片段，并限制输入总量；
        # 输入非法时不抛出到父图，而是返回需要人工关注的状态。
        try:
            user_snapshot, course_chunks = _input_context(state)
            if (
                sum(
                    len(chunk.text) + len(chunk.source or "") for chunk in course_chunks
                )
                > _MAX_COURSE_CONTENT_LENGTH
            ):
                raise ValueError("course_content_too_large")
        except (KeyError, ValueError, ValidationError):
            return {
                "understanding_attempts": 0,
                "needs_attention": True,
                "needs_web_research": False,
                "error_summary": "understanding_input_invalid",
            }
        messages: list[dict[str, str]] = [
            {"role": "system", "content": "Return validated structured JSON only."},
            {
                "role": "user",
                "content": _initial_prompt(state, course_chunks, user_snapshot),
            },
        ]
        # Provider 失败或 JSON 不合法时最多进行一次修复重试；
        # 节点通过路由字段返回结果，而不是直接向父图抛出异常。
        for attempt in range(1, 3):
            try:
                content = await chat_provider.ainvoke(messages)
            except ChatRateLimitError:
                if attempt == 1:
                    await asyncio.sleep(0.25)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Retry and return valid JSON matching the requested "
                                "schema."
                            ),
                        }
                    )
                    continue
                return {
                    "understanding_attempts": attempt,
                    "needs_attention": True,
                    "needs_web_research": False,
                    "error_summary": "understanding_provider_failed",
                }
            except ChatTransientError:
                if attempt == 1:
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Retry and return valid JSON matching the requested "
                                "schema."
                            ),
                        }
                    )
                    continue
                return {
                    "understanding_attempts": attempt,
                    "needs_attention": True,
                    "needs_web_research": False,
                    "error_summary": "understanding_provider_failed",
                }
            except ChatResponseError:
                return {
                    "understanding_attempts": attempt,
                    "needs_attention": True,
                    "needs_web_research": False,
                    "error_summary": "understanding_provider_failed",
                }
            try:
                parsed = UnderstandingOutput.model_validate_json(content)
            except ValidationError:
                if attempt == 1:
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "The prior answer was invalid. Return valid JSON "
                                "matching "
                                "the requested schema; do not include commentary."
                            ),
                        }
                    )
                    continue
                return {
                    "understanding_attempts": attempt,
                    "needs_attention": True,
                    "needs_web_research": False,
                    "error_summary": "understanding_output_invalid",
                }
            needs_research = bool(parsed.gaps) or state.get(
                "current_information_required", False
            )
            return {
                "outline": parsed.outline,
                "gaps": parsed.gaps,
                "understanding_attempts": attempt,
                "needs_attention": False,
                "needs_web_research": needs_research,
                "error_summary": None,
            }
        return {
            "understanding_attempts": 2,
            "needs_attention": True,
            "needs_web_research": False,
            "error_summary": "understanding_output_invalid",
        }

    # 这里有意只设置一个节点：Provider 和 Schema 重试在节点内部完成，
    # 下一条业务分支仍由父图负责决定。
    graph = StateGraph(UnderstandingState)
    graph.add_node("understand", understand)
    graph.add_edge(START, "understand")
    graph.add_edge("understand", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile()
