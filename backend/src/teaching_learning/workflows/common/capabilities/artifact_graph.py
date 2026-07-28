"""Artifact export capability with a stable JSON-safe boundary."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict

ArtifactExporter = Callable[[UUID, dict[str, object]], Awaitable[dict[str, str]]]


class ArtifactState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID
    content: dict[str, object]
    format: Literal["docx"] = "docx"
    artifact_id: UUID | None = None
    file_name: str | None = None
    storage_uri: str | None = None
    status: Literal["pending", "completed", "failed"] = "pending"
    error_code: str | None = None


def build_artifact_graph(exporter: ArtifactExporter):  # type: ignore[no-untyped-def]
    async def export(state: ArtifactState) -> dict[str, object]:
        try:
            result = await exporter(state.version_id, state.content)
        except Exception:
            return {"status": "failed", "error_code": "artifact_export_failed"}
        return {**result, "status": "completed", "format": "docx"}

    graph = StateGraph(ArtifactState)
    graph.add_node("export_docx", export)
    graph.add_edge(START, "export_docx")
    graph.add_edge("export_docx", END)
    return graph.compile()
