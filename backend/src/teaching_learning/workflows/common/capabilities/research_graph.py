"""S5 bounded web-research LangGraph."""

from __future__ import annotations

import asyncio
import warnings
from typing import TypedDict

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from pydantic import TypeAdapter, ValidationError

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.providers.search import (
    SearchProvider,
    SearchRateLimitError,
    SearchResponseError,
    SearchResult,
    SearchTransientError,
    normalize_url,
)
from teaching_learning.workflows.common.contracts.schemas import (
    Gap,
    ResearchStatus,
    SearchQuestion,
    WebSource,
)

_RESULTS = TypeAdapter(list[SearchResult])


class ResearchState(TypedDict, total=False):
    gaps: list[Gap]
    learning_goal: str
    current_information_required: bool
    search_questions: list[SearchQuestion]
    web_sources: list[WebSource]
    search_attempts: int
    research_status: ResearchStatus


def _questions(state: ResearchState, limit: int) -> list[SearchQuestion]:
    gaps = state.get("gaps", [])
    questions: list[SearchQuestion] = []
    for gap in gaps[:limit]:
        knowledge_point = " ".join(gap.knowledge_point.split())[:200] or "unknown"
        reason_length = 500 - len(knowledge_point) - 2
        reason = " ".join(gap.reason.split())[:reason_length] or "missing evidence"
        questions.append(
            SearchQuestion(
                query=f"{knowledge_point}: {reason}",
                knowledge_point=knowledge_point,
            )
        )
    if state.get("current_information_required", False):
        goal = " ".join(state.get("learning_goal", "").split())[:400]
        current_question = SearchQuestion(
            query=f"Current information: {goal or 'learning goal'}",
            knowledge_point="current_information",
        )
        if len(questions) < limit:
            questions.append(current_question)
        elif questions:
            questions[-1] = current_question
    return questions


def build_research_graph(  # type: ignore[no-untyped-def]
    search_provider: SearchProvider,
    *,
    max_questions: int = 5,
    max_results: int = 3,
):
    """Build bounded research with one whole-round retry on empty results."""

    if max_questions <= 0 or max_questions > 5 or max_results <= 0 or max_results > 3:
        raise ValueError("invalid_research_limits")

    async def research(state: ResearchState) -> ResearchState:
        questions = _questions(state, max_questions)
        if not questions:
            return {
                "search_questions": [],
                "web_sources": [],
                "search_attempts": 0,
                "research_status": ResearchStatus.NOT_REQUIRED,
            }
        # 只重试限流、临时错误或空结果的问题；
        # Provider 的永久性错误不会触发新一轮完整检索。
        pending_questions = questions
        for attempt in range(1, 3):
            sources: list[WebSource] = []
            seen: set[str] = set()
            retryable_questions: list[SearchQuestion] = []
            saw_rate_limit = False
            for question in pending_questions:
                try:
                    raw_results = await search_provider.ainvoke(
                        question.query, max_results=max_results
                    )
                except SearchRateLimitError:
                    saw_rate_limit = True
                    if attempt == 1:
                        retryable_questions.append(question)
                    continue
                except SearchTransientError:
                    if attempt == 1:
                        retryable_questions.append(question)
                    continue
                except SearchResponseError:
                    continue
                try:
                    validated = _RESULTS.validate_python(raw_results[:max_results])
                except ValidationError:
                    continue
                if not validated:
                    if attempt == 1:
                        retryable_questions.append(question)
                    continue
                for result in validated:
                    try:
                        canonical = normalize_url(str(result.url))
                        if canonical in seen:
                            continue
                        source = WebSource(
                            title=result.title,
                            snippet=result.snippet,
                            url=canonical,
                            accessed_at=result.accessed_at,
                            knowledge_point=question.knowledge_point,
                        )
                    except (ValueError, ValidationError):
                        continue
                    else:
                        seen.add(canonical)
                        sources.append(source)
            if sources:
                return {
                    "search_questions": questions,
                    "web_sources": sources,
                    "search_attempts": attempt,
                    "research_status": ResearchStatus.AVAILABLE,
                }
            if not retryable_questions:
                return {
                    "search_questions": questions,
                    "web_sources": [],
                    "search_attempts": attempt,
                    "research_status": ResearchStatus.UNAVAILABLE,
                }
            if saw_rate_limit:
                await asyncio.sleep(0.25)
            pending_questions = retryable_questions
        return {
            "search_questions": questions,
            "web_sources": [],
            "search_attempts": 2,
            "research_status": ResearchStatus.UNAVAILABLE,
        }

    # 研究图是有上限的资料补充子图；即使没有可用来源，
    # 也会正常返回父图的 task_type 路由节点。
    graph = StateGraph(ResearchState)
    graph.add_node("research", research)
    graph.add_edge(START, "research")
    graph.add_edge("research", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile()
