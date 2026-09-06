"""Transactional version creation and role-owned approval decisions."""

import hashlib
import json
from dataclasses import dataclass
from typing import cast
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import (
    Approval,
    AuditEvent,
    ContentType,
    ContentVersion,
    ResumeOutboxEvent,
)
from teaching_learning.approvals.schemas import ApprovalRequest
from teaching_learning.assessments.models import Task
from teaching_learning.identity.models import User, UserRole
from teaching_learning.tasks.models import TaskProgressEvent
from teaching_learning.workflows.content_models import VersionedContent

MAX_CONTENT_JSON_BYTES = 262_144


class ApprovalTaskNotFoundError(LookupError):
    pass


class ApprovalStateError(ValueError):
    pass


class ApprovalConflictError(ValueError):
    pass


class ContentValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ApprovalResult:
    approval: Approval
    audit_event: AuditEvent
    outbox_event: ResumeOutboxEvent
    created: bool


@dataclass(frozen=True)
class ApprovalView:
    version: ContentVersion
    approval_result: ApprovalResult | None


def _advisory_lock_id(*parts: UUID) -> int:
    digest = hashlib.sha256(":".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


async def _lock(session: AsyncSession, *parts: UUID) -> None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_id)"),
        {"lock_id": _advisory_lock_id(*parts)},
    )


def _plain_payload(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python", warnings=False)
    return value


def _validate_content(
    content_type: ContentType, content: dict[str, object] | BaseModel
) -> dict[str, object]:
    try:
        rebuilt = VersionedContent.model_validate(
            {"content_type": content_type, "content": _plain_payload(content)}
        )
        normalized = rebuilt.content.model_dump(mode="json")
        encoded = json.dumps(
            normalized, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        ).encode("utf-8")
    except (TypeError, ValueError, ValidationError) as error:
        raise ContentValidationError("invalid_content") from error
    if len(encoded) > MAX_CONTENT_JSON_BYTES:
        raise ContentValidationError("content_too_large")
    return normalized


async def create_content_version(
    session: AsyncSession,
    *,
    task_id: UUID,
    content_type: ContentType,
    content: dict[str, object] | BaseModel,
    parent_version_id: UUID | None = None,
    audit_metadata: dict[str, object] | None = None,
) -> ContentVersion:
    """Allocate a task-local version number and atomically make it current."""

    # 节点生成的内容先经过 VersionedContent 校验，再以不可变版本保存；
    # 保存成功后才把任务推进到 waiting_approval。
    normalized = _validate_content(content_type, content)
    try:
        await _lock(session, task_id)
        task = await session.scalar(select(Task).where(Task.id == task_id))
        if task is None:
            raise ContentValidationError("task_not_found")
        expected_type = (
            ContentType.STUDENT_REVIEW
            if task.owner_role is UserRole.STUDENT
            else ContentType.TEACHER_MATERIAL
        )
        if content_type is not expected_type:
            raise ContentValidationError("content_owner_role_mismatch")
        if parent_version_id is not None:
            parent = await session.scalar(
                select(ContentVersion).where(
                    ContentVersion.id == parent_version_id,
                    ContentVersion.task_id == task_id,
                )
            )
            if parent is None:
                raise ContentValidationError("parent_version_not_found")
        latest = await session.scalar(
            select(func.max(ContentVersion.version_number)).where(
                ContentVersion.task_id == task_id
            )
        )
        version = ContentVersion(
            task_id=task_id,
            version_number=(latest or 0) + 1,
            content_type=content_type,
            content=normalized,
            audit_metadata=dict(audit_metadata or {}),
            parent_version_id=parent_version_id,
        )
        session.add(version)
        await session.flush()
        task.version_id = version.id
        task.status = "waiting_approval"
        await session.commit()
        return version
    except Exception:
        await session.rollback()
        raise


def _approval_hash(request: ApprovalRequest) -> str:
    canonical = json.dumps(
        request.model_dump(mode="json"),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _event_key(task_id: UUID, version_id: UUID, reviewer_id: UUID) -> str:
    value = f"approval.resume:{task_id}:{version_id}:{reviewer_id}"
    return hashlib.sha256(value.encode()).hexdigest()


async def _approval_evidence(
    session: AsyncSession, approval: Approval, *, created: bool
) -> ApprovalResult:
    audit = await session.scalar(
        select(AuditEvent).where(AuditEvent.approval_id == approval.id)
    )
    outbox = await session.scalar(
        select(ResumeOutboxEvent).where(ResumeOutboxEvent.approval_id == approval.id)
    )
    if audit is None or outbox is None:
        raise RuntimeError("approval_evidence_missing")
    return ApprovalResult(approval, audit, outbox, created)


async def _owned_task(session: AsyncSession, user: User, task_id: UUID) -> Task | None:
    return cast(
        Task | None,
        await session.scalar(
            select(Task).where(
                Task.id == task_id,
                Task.owner_id == user.id,
                Task.owner_role == user.role,
                Task.deleted_at.is_(None),
            )
        ),
    )


async def get_approval(
    session: AsyncSession, user: User, *, task_id: UUID
) -> ApprovalView:
    task = await _owned_task(session, user, task_id)
    if task is None:
        raise ApprovalTaskNotFoundError("task_not_found")
    if task.version_id is None:
        raise ApprovalStateError("task_not_waiting_approval")
    version = await session.scalar(
        select(ContentVersion).where(
            ContentVersion.id == task.version_id,
            ContentVersion.task_id == task.id,
        )
    )
    if version is None:
        raise ApprovalStateError("content_version_not_waiting_approval")
    approval = await session.scalar(
        select(Approval).where(
            Approval.task_id == task.id,
            Approval.content_version_id == version.id,
            Approval.reviewer_id == user.id,
        )
    )
    if task.status != "waiting_approval" and approval is None:
        raise ApprovalStateError("task_not_waiting_approval")
    evidence = (
        await _approval_evidence(session, approval, created=False)
        if approval is not None
        else None
    )
    return ApprovalView(version, evidence)


def _build_outbox(approval: Approval) -> ResumeOutboxEvent:
    # 审批决定和工作流恢复事件分开保存；outbox 让事务提交后再由 Celery 投递。
    event_id = uuid4()
    return ResumeOutboxEvent(
        id=event_id,
        approval_id=approval.id,
        task_id=approval.task_id,
        content_version_id=approval.content_version_id,
        event_type="approval.decision.resume_requested.v1",
        event_key=_event_key(
            approval.task_id, approval.content_version_id, approval.reviewer_id
        ),
        status="pending",
        payload={
            "kind": "approval_decision",
            "event_id": str(event_id),
            "approval_id": str(approval.id),
            "task_id": str(approval.task_id),
            "version_id": str(approval.content_version_id),
            "content_version_id": str(approval.content_version_id),
            "decision": approval.decision.value,
        },
    )


async def approve_content(
    session: AsyncSession,
    user: User,
    *,
    task_id: UUID,
    idempotency_key: str,
    request: ApprovalRequest,
) -> ApprovalResult:
    """Persist decision, audit, and pending resume event in one transaction."""

    # 审批、审计、恢复 outbox 和 queued 进度事件必须原子提交，
    # 这样工作流不会在审批记录缺失时被错误恢复。
    rebuilt = ApprovalRequest.model_validate(
        request.model_dump(mode="python", warnings=False)
    )
    request_hash = _approval_hash(rebuilt)
    try:
        await _lock(session, task_id)
        task = await _owned_task(session, user, task_id)
        if task is None:
            raise ApprovalTaskNotFoundError("task_not_found")
        version = await session.scalar(
            select(ContentVersion).where(
                ContentVersion.id == rebuilt.version_id,
                ContentVersion.task_id == task.id,
            )
        )
        if version is None:
            raise ApprovalTaskNotFoundError("content_version_not_found")

        existing = await session.scalar(
            select(Approval).where(
                Approval.task_id == task_id,
                Approval.content_version_id == rebuilt.version_id,
                Approval.reviewer_id == user.id,
            )
        )
        keyed = await session.scalar(
            select(Approval).where(
                Approval.task_id == task_id,
                Approval.reviewer_id == user.id,
                Approval.idempotency_key == idempotency_key,
            )
        )
        replay = existing or keyed
        if replay is not None:
            if replay.request_hash != request_hash:
                raise ApprovalConflictError("approval_payload_conflict")
            return await _approval_evidence(session, replay, created=False)

        if task.status != "waiting_approval" or task.version_id is None:
            raise ApprovalStateError("task_not_waiting_approval")
        if task.version_id != rebuilt.version_id:
            raise ApprovalStateError("content_version_not_waiting_approval")

        approval = Approval(
            task_id=task.id,
            content_version_id=version.id,
            reviewer_id=user.id,
            decision=rebuilt.decision,
            feedback=rebuilt.feedback,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        session.add(approval)
        await session.flush()
        audit = AuditEvent(
            approval_id=approval.id,
            actor_id=user.id,
            task_id=task.id,
            content_version_id=version.id,
            action="approval.decision_recorded",
            result="accepted",
            event_metadata={
                "actor_role": user.role.value,
                "decision": rebuilt.decision.value,
                "schema_version": 1,
            },
        )
        outbox = _build_outbox(approval)
        next_event_id = (
            await session.scalar(
                select(func.max(TaskProgressEvent.event_id)).where(
                    TaskProgressEvent.task_id == task.id
                )
            )
            or 0
        ) + 1
        task.status = "queued"
        task.error = None
        progress = TaskProgressEvent(
            task_id=task.id,
            event_id=next_event_id,
            kind="queued",
            data={"status": "queued", "reason": "approval_decision"},
        )
        session.add_all([audit, outbox, progress])
        await session.flush()
        await session.commit()
        return ApprovalResult(approval, audit, outbox, True)
    except Exception:
        await session.rollback()
        raise
