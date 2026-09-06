"""课程权限内的教案 AI 提示应用服务。"""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.courses.models import Course
from teaching_learning.identity.models import User, UserRole
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.providers.chat import ChatProvider
from teaching_learning.tasks.schemas import (
    LessonPlanSuggestionRequest,
    LessonPlanSuggestionResponse,
)
from teaching_learning.workflows.lesson_plan_suggestions import (
    generate_lesson_plan_suggestion,
)


class LessonPlanSuggestionNotFoundError(LookupError):
    pass


class LessonPlanSuggestionMaterialError(ValueError):
    pass


async def suggest_lesson_plan(
    session: AsyncSession,
    owner: User,
    request: LessonPlanSuggestionRequest,
    provider: ChatProvider,
) -> LessonPlanSuggestionResponse:
    """校验教师课程权限，并仅把所选已就绪资料发送给 Provider。"""

    course = await session.scalar(
        select(Course).where(
            Course.id == request.course_id,
            Course.teacher_id == owner.id,
        )
    )
    if course is None or owner.role is not UserRole.TEACHER:
        raise LessonPlanSuggestionNotFoundError("course_not_found")

    selected_materials: list[dict[str, str]] = []
    if request.material_ids:
        documents = list(
            await session.scalars(
                select(Document).where(
                    Document.course_id == course.id,
                    Document.id.in_(request.material_ids),
                    Document.state == DocumentState.READY,
                )
            )
        )
        if {item.id for item in documents} != set(request.material_ids):
            raise LessonPlanSuggestionMaterialError("lesson_material_not_ready")
        rows = (
            await session.execute(
                select(DocumentChunk, Document.original_filename)
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(Document.id.in_(request.material_ids))
                .order_by(Document.id, DocumentChunk.ordinal)
                .limit(20)
            )
        ).all()
        chunks_by_document: dict[UUID, list[str]] = defaultdict(list)
        filenames: dict[UUID, str] = {}
        for chunk, filename in rows:
            chunks_by_document[chunk.document_id].append(chunk.text)
            filenames[chunk.document_id] = filename
        selected_materials = [
            {
                "filename": filenames.get(document.id, document.original_filename),
                "content": "\n".join(chunks_by_document[document.id])[:20_000],
            }
            for document in documents
        ]

    return await generate_lesson_plan_suggestion(
        provider=provider,
        course={
            "name": course.name,
            "subject": course.subject,
            "grade": course.grade,
        },
        selected_materials=selected_materials,
        topic=request.topic,
        reference_content=request.reference_content,
    )
