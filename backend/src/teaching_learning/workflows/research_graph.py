"""S5 bounded web-research LangGraph."""

from __future__ import annotations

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
    SearchResult,
    normalize_url,
)
from teaching_learning.workflows.schemas import (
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
    questions = [
        SearchQuestion(
            query=f"{gap.knowledge_point}: {gap.reason}",
            knowledge_point=gap.knowledge_point,
        )
        for gap in gaps[:limit]
    ]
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
        for attempt in range(1, 3):
            sources: list[WebSource] = []
            seen: set[str] = set()
            for question in questions:
                try:
                    raw_results = await search_provider.ainvoke(
                        question.query, max_results=max_results
                    )
                    validated = _RESULTS.validate_python(raw_results)[:max_results]
                    for result in validated:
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
                        seen.add(canonical)
                        sources.append(source)
                except (Exception, ValidationError):
                    # Provider details and payloads never enter graph state.
                    continue
            if sources:
                return {
                    "search_questions": questions,
                    "web_sources": sources,
                    "search_attempts": attempt,
                    "research_status": ResearchStatus.AVAILABLE,
                }
        return {
            "search_questions": questions,
            "web_sources": [],
            "search_attempts": 2,
            "research_status": ResearchStatus.UNAVAILABLE,
        }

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
