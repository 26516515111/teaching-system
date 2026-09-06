"""Course RAG tool adapter; scope is injected by the server, never by the model."""

from __future__ import annotations

from typing import Any

from teaching_learning.workflows.common.contracts.rag import (
    CourseKnowledgeRetriever,
    CourseRagQuery,
    TrustedCourseKnowledgeScope,
)


def make_course_rag_tool(
    retriever: CourseKnowledgeRetriever, scope: TrustedCourseKnowledgeScope
):
    async def retrieve_course_knowledge(
        query: str, purpose: str = ""
    ) -> dict[str, Any]:
        request = CourseRagQuery(query=query, purpose=purpose)
        evidence = await retriever.retrieve(request, scope=scope)
        return {"evidence": [item.model_dump(mode="json") for item in evidence]}

    retrieve_course_knowledge.__name__ = "retrieve_course_knowledge"
    retrieve_course_knowledge.__doc__ = (
        "Search only READY documents in the server-authorized course scope."
    )
    return retrieve_course_knowledge
