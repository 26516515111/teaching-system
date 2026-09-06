"""Stable tool input and output contracts."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")

    heading: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=50_000)


class SearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    url: HttpUrl
    snippet: str
    accessed_at: str


class ArtifactResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: str
    format: str
    filename: str
    path: str
    mime_type: str
    size_bytes: int
    sha256: str
