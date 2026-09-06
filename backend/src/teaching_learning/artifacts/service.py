"""Approval-aware artifact rendering and SQLAlchemy persistence."""

from __future__ import annotations

import hashlib
import time
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import (
    Approval,
    ApprovalDecision,
    ContentVersion,
)
from teaching_learning.artifacts.docx import DocxRenderer
from teaching_learning.artifacts.markdown import MarkdownRenderer
from teaching_learning.artifacts.models import (
    FORMAT_EXTENSIONS,
    FORMAT_MIME_TYPES,
    ROLE_FORMATS,
    ApprovedContent,
    Artifact,
    ArtifactFormat,
    CitationResolutionError,
)
from teaching_learning.artifacts.pdf import WeasyPrintRenderer
from teaching_learning.artifacts.pptx import PptxRenderer
from teaching_learning.assessments.models import Task
from teaching_learning.identity.models import User
from teaching_learning.providers.storage import ObjectStorage
from teaching_learning.shared.metrics import observe_artifact_export
from teaching_learning.workflows.content_models import VersionedContent

__all__ = [
    "ApprovedContent",
    "ArtifactService",
    "CitationResolutionError",
    "SqlAlchemyArtifactRepository",
]


class ArtifactNotFoundError(LookupError):
    """Hide unknown, unauthorized, and unapproved artifact identities."""


class ArtifactRenderer(Protocol):
    def render(self, approved: ApprovedContent) -> bytes: ...


class ArtifactRepository(Protocol):
    async def get_approved_content(
        self, source_version_id: UUID, actor_id: UUID
    ) -> ApprovedContent | None: ...

    async def find_artifact(
        self, source_version_id: UUID, artifact_format: ArtifactFormat
    ) -> Artifact | None: ...

    async def save_artifact(self, artifact: Artifact) -> Artifact: ...


RENDERERS: dict[ArtifactFormat, ArtifactRenderer] = {
    ArtifactFormat.MARKDOWN: MarkdownRenderer(),
    ArtifactFormat.PDF: WeasyPrintRenderer(),
    ArtifactFormat.DOCX: DocxRenderer(),
    ArtifactFormat.PPTX: PptxRenderer(),
}


class ArtifactService:
    """Render only the exact version proven approved for the owning actor."""

    def __init__(
        self,
        repository: ArtifactRepository,
        storage: ObjectStorage,
        renderers: dict[ArtifactFormat, ArtifactRenderer] | None = None,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.renderers = renderers or RENDERERS

    async def render_approved(
        self, source_version_id: UUID, actor_id: UUID
    ) -> list[Artifact]:
        # 制品生成只接受已审批且属于当前用户的版本；工作流生成的草稿不能直接导出。
        approved = await self.repository.get_approved_content(
            source_version_id, actor_id
        )
        if approved is None:
            raise ArtifactNotFoundError("approved_content_not_found")
        artifacts: list[Artifact] = []
        for artifact_format in ROLE_FORMATS[approved.owner_role]:
            existing = await self.repository.find_artifact(
                source_version_id, artifact_format
            )
            if existing is not None:
                artifacts.append(existing)
                continue
            render_started = time.perf_counter()
            rendered = self.renderers[artifact_format].render(approved)
            observe_artifact_export(
                artifact_format=artifact_format.value,
                seconds=time.perf_counter() - render_started,
            )
            if not rendered:
                raise ValueError("renderer_produced_empty_artifact")
            filename = (
                f"artifact-{source_version_id}.{FORMAT_EXTENSIONS[artifact_format]}"
            )
            stored_key = self.storage.put_bytes(filename, rendered)
            artifact = Artifact(
                id=uuid4(),
                source_version_id=source_version_id,
                format=artifact_format,
                storage_key=stored_key,
                sha256=hashlib.sha256(rendered).hexdigest(),
                mime_type=FORMAT_MIME_TYPES[artifact_format],
                size_bytes=len(rendered),
            )
            # Never compensate with object deletion: a concurrent database winner can
            # reference the same content-addressed key. Unreferenced objects are safe
            # for a later storage garbage-collection pass.
            persisted = await self.repository.save_artifact(artifact)
            artifacts.append(persisted)
        return artifacts


class SqlAlchemyArtifactRepository:
    """Repository whose joins are the authorization and approval boundary."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_approved_content(
        self, source_version_id: UUID, actor_id: UUID
    ) -> ApprovedContent | None:
        # 这组 join 同时完成所有权、审批状态和版本匹配，是工作流结果进入下载层的安全边界。
        row = (
            await self.session.execute(
                select(ContentVersion, Task.owner_role)
                .join(Task, Task.id == ContentVersion.task_id)
                .join(User, User.id == Task.owner_id)
                .join(
                    Approval,
                    (Approval.content_version_id == ContentVersion.id)
                    & (Approval.task_id == Task.id),
                )
                .where(
                    ContentVersion.id == source_version_id,
                    Task.owner_id == actor_id,
                    User.role == Task.owner_role,
                    Approval.reviewer_id == actor_id,
                    Approval.decision == ApprovalDecision.APPROVED,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        version, owner_role = row
        try:
            validated = VersionedContent.model_validate(
                {"content_type": version.content_type, "content": version.content}
            )
        except ValidationError:
            return None
        return ApprovedContent.from_version(
            version.id, validated, owner_role=owner_role
        )

    async def find_artifact(
        self, source_version_id: UUID, artifact_format: ArtifactFormat
    ) -> Artifact | None:
        result = await self.session.scalar(
            select(Artifact).where(
                Artifact.source_version_id == source_version_id,
                Artifact.format == artifact_format,
            )
        )
        return result

    async def save_artifact(self, artifact: Artifact) -> Artifact:
        self.session.add(artifact)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            winner = await self.find_artifact(
                artifact.source_version_id, artifact.format
            )
            if winner is None:
                raise
            return winner
        except BaseException:
            await self.session.rollback()
            raise
        return artifact

    async def get_downloadable_artifact(
        self, artifact_id: UUID, actor_id: UUID
    ) -> Artifact | None:
        result = await self.session.scalar(
            select(Artifact)
            .join(ContentVersion, ContentVersion.id == Artifact.source_version_id)
            .join(Task, Task.id == ContentVersion.task_id)
            .join(User, User.id == Task.owner_id)
            .join(
                Approval,
                (Approval.content_version_id == ContentVersion.id)
                & (Approval.task_id == Task.id),
            )
            .where(
                Artifact.id == artifact_id,
                Task.owner_id == actor_id,
                User.role == Task.owner_role,
                Approval.reviewer_id == actor_id,
                Approval.decision == ApprovalDecision.APPROVED,
            )
        )
        return result

    async def list_downloadable_artifacts(
        self, source_version_id: UUID, actor_id: UUID
    ) -> list[Artifact]:
        return list(
            await self.session.scalars(
                select(Artifact)
                .join(ContentVersion, ContentVersion.id == Artifact.source_version_id)
                .join(Task, Task.id == ContentVersion.task_id)
                .join(User, User.id == Task.owner_id)
                .join(
                    Approval,
                    (Approval.content_version_id == ContentVersion.id)
                    & (Approval.task_id == Task.id),
                )
                .where(
                    Artifact.source_version_id == source_version_id,
                    Task.owner_id == actor_id,
                    User.role == Task.owner_role,
                    Approval.reviewer_id == actor_id,
                    Approval.decision == ApprovalDecision.APPROVED,
                )
                .order_by(Artifact.format, Artifact.id)
            )
        )
