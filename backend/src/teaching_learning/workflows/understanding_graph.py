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
from teaching_learning.workflows.schemas import (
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
    learning_goal: str
    user_snapshot: UserSnapshot
    course_chunks: list[CourseChunk]
    current_information_required: bool
    outline: Outline
    gaps: list[Gap]
    understanding_attempts: int
    needs_web_research: bool
    needs_attention: bool
    error_summary: str | None


def _initial_prompt(state: UnderstandingState, course_chunks: list[CourseChunk]) -> str:
    snapshot = state["user_snapshot"].model_dump_json()
    chunks = [chunk.model_dump() for chunk in course_chunks]
    return (
        "Create a course understanding outline. Return only JSON matching "
        "{outline:{title,learning_objectives,knowledge_points:[{name,description}]},"
        "gaps:[{knowledge_point,reason,requires_current_info}]}. "
        f"Goal: {state['learning_goal']!r}; learner: {snapshot}; chunks: {chunks!r}"
    )


def build_understanding_graph(chat_provider: ChatProvider):  # type: ignore[no-untyped-def]
    """Build an async graph with one bounded safe-repair attempt."""

    async def understand(state: UnderstandingState) -> UnderstandingState:
        try:
            parsed_chunks = _COURSE_CHUNKS.validate_python(state["course_chunks"])
            course_chunks = [
                CourseChunk.model_validate(chunk.model_dump())
                for chunk in parsed_chunks
            ]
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
            {"role": "user", "content": _initial_prompt(state, course_chunks)},
        ]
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
