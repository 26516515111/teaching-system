"""Teacher Word-only artifact state and graph adapter."""

from teaching_learning.workflows.common.capabilities.artifact_graph import (
    ArtifactExporter,
    ArtifactState,
    build_artifact_graph,
)

WordArtifactState = ArtifactState


def build_word_artifact_graph(exporter: ArtifactExporter):  # type: ignore[no-untyped-def]
    return build_artifact_graph(exporter)


__all__ = ["WordArtifactState", "build_word_artifact_graph"]
