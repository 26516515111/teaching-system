"""Course-scoped RAG retrieval capability graph."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.knowledge.retrieval import retrieve_course_sections
from teaching_learning.providers.embeddings import EmbeddingProvider

CourseRetriever = Callable[..., Awaitable[list[dict[str, str]]]]


@dataclass(frozen=True)
class RetrievalDependencies:
    session: AsyncSession
    embedding_provider: EmbeddingProvider
    retriever: CourseRetriever = retrieve_course_sections


class RetrievalState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    material_version_ids: list[UUID] = Field(default_factory=list)
    knowledge_point_ids: list[UUID] = Field(default_factory=list)
    query: str
    top_k: int = 5
    max_total_chars: int = 12_000
    retrieved_chunks: list[dict[str, object]] = Field(default_factory=list)
    fingerprint: str | None = None
    status: Literal["pending", "completed", "failed"] = "pending"
    error_code: str | None = None


def _fingerprint(chunks: list[dict[str, str]]) -> str:
    payload = json.dumps(chunks, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


def build_retrieval_graph(dependencies: RetrievalDependencies) -> Any:
    """Compile bounded retrieval as an injectable common capability."""

    async def retrieve(state: RetrievalState) -> dict[str, object]:
        try:
            chunks = await dependencies.retriever(
                session=dependencies.session,
                course_id=state.course_id,
                query=state.query,
                embedding_provider=dependencies.embedding_provider,
                top_k=state.top_k,
                max_total_chars=state.max_total_chars,
            )
        except Exception:
            return {"status": "failed", "error_code": "retrieval_failed"}
        return {
            "retrieved_chunks": chunks,
            "fingerprint": _fingerprint(chunks),
            "status": "completed",
        }

    graph = StateGraph(RetrievalState)
    graph.add_node("retrieve_course_chunks", retrieve)
    graph.add_edge(START, "retrieve_course_chunks")
    graph.add_edge("retrieve_course_chunks", END)
    return graph.compile()


__all__ = ["RetrievalDependencies", "RetrievalState", "build_retrieval_graph"]
