"""Durable Episode projection and current-Episode profile consolidation."""

from __future__ import annotations

import json
from uuid import UUID

from langchain_core.runnables.config import RunnableConfig
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import Task
from teaching_learning.config import get_settings
from teaching_learning.db import get_sessionmaker, utc_now
from teaching_learning.identity.models import User
from teaching_learning.memory.backend import OpenedMemoryBackend, build_memory_backend
from teaching_learning.memory.consolidation import (
    ConsolidationSource,
    PreferenceCandidate,
    PreferenceCandidateValue,
    ProfileConsolidationResult,
    apply_candidate,
)
from teaching_learning.memory.episode_projection import EpisodeFacts
from teaching_learning.memory.episodic import EpisodicMemory
from teaching_learning.memory.models import (
    MemoryWorkOutbox,
    TaskBranch,
    TaskFeedback,
    TaskRollbackRequest,
)
from teaching_learning.memory.retention import MemoryRetention
from teaching_learning.memory.rollback import fork_checkpoint
from teaching_learning.memory.schemas import CheckpointRef, EvidenceItem
from teaching_learning.memory.scope import AuthenticatedMemoryScopeFactory
from teaching_learning.memory.semantic import SemanticMemory
from teaching_learning.memory.semantic_registry import SEMANTIC_REGISTRY
from teaching_learning.memory.structured_chat import PydanticStructuredChatAdapter
from teaching_learning.providers.runtime import chat_provider
from teaching_learning.tasks.models import TaskDelivery


class RetryableMemoryWork(RuntimeError):
    pass


class MemoryIntegrityError(RuntimeError):
    pass


async def process_memory_work(outbox_id: UUID) -> None:
    settings = get_settings()
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        row = await session.scalar(
            select(MemoryWorkOutbox)
            .where(MemoryWorkOutbox.id == outbox_id)
            .with_for_update()
        )
        if row is None or row.status == "completed":
            return
        if row.status not in {"pending", "published", "blocked"}:
            raise MemoryIntegrityError("memory_work_not_runnable")
        try:
            backend = build_memory_backend(settings)
            async with backend.open(setup=False) as opened:
                if row.kind == "episode_project":
                    await _project_episode(session, row, opened)
                elif row.kind == "profile_consolidate":
                    await _consolidate_profile(session, row, opened)
                elif row.kind == "checkpoint_rollback":
                    await _execute_rollback(session, row, opened)
                else:
                    raise MemoryIntegrityError("unknown_memory_work_kind")
            row.status = "completed"
            row.completed_at = utc_now()
            row.last_error = None
            await session.commit()
        except Exception as error:
            await session.rollback()
            failed = await session.get(MemoryWorkOutbox, outbox_id)
            if failed is not None:
                failed.attempts += 1
                failed.status = "pending" if failed.attempts < 5 else "failed"
                failed.last_error = (str(error) or error.__class__.__name__)[:4000]
                await session.commit()
            raise


async def _project_episode(
    session: AsyncSession,
    row: MemoryWorkOutbox,
    opened: OpenedMemoryBackend,
) -> None:
    task = await session.get(Task, row.task_id)
    owner = await session.get(User, row.user_id)
    if task is None or owner is None or row.branch_id is None or task.task_type is None:
        raise MemoryIntegrityError("episode_business_facts_missing")
    feedback = (
        await session.get(TaskFeedback, row.feedback_id)
        if row.feedback_id is not None
        else None
    )
    delivery = await session.scalar(
        select(TaskDelivery)
        .where(TaskDelivery.task_id == task.id)
        .order_by(TaskDelivery.completed_at.desc(), TaskDelivery.delivery_id.desc())
        .limit(1)
    )
    task_input = dict(task.input_snapshot or {})
    result = delivery.result if delivery is not None and delivery.result else {}
    scope = AuthenticatedMemoryScopeFactory().from_user(owner, untrusted=None)
    intent = str(
        task_input.get("learning_goal") or task_input.get("topic") or task.task_type
    )
    constraints = [
        f"{key}={task_input[key]}"
        for key in ("verbosity", "difficulty", "question_count")
        if key in task_input
    ]
    evidence = [
        EvidenceItem(
            evidence_id="actual_result",
            type="actual_result",
            value=json.dumps(
                {key: result.get(key) for key in ("status", "version_id")},
                ensure_ascii=False,
            ),
            eligible_for_consolidation=True,
        )
    ]
    if feedback is not None:
        evidence.append(
            EvidenceItem(
                evidence_id=f"feedback:{feedback.id}",
                type="user_feedback",
                value=feedback.rating,
                eligible_for_consolidation=feedback.rating == "positive",
            )
        )
    config: RunnableConfig = {"configurable": {"thread_id": task.thread_id or ""}}
    checkpoint = await opened.saver.aget_tuple(config)
    refs: dict[str, CheckpointRef | None] = {"terminal": None}
    if checkpoint is not None:
        configurable = checkpoint.config.get("configurable", {})
        checkpoint_id = configurable.get("checkpoint_id")
        if isinstance(checkpoint_id, str):
            refs["terminal"] = CheckpointRef(
                thread_id=task.thread_id or "",
                checkpoint_ns=str(configurable.get("checkpoint_ns", "")),
                checkpoint_id=checkpoint_id,
            )
    outcome = (
        task.status
        if task.status in {"completed", "failed", "needs_attention"}
        else "failed"
    )
    facts = EpisodeFacts(
        scope=scope,
        task_id=task.id,
        branch_id=row.branch_id,
        task_type=task.task_type,
        intent=intent,
        constraints=constraints,
        interventions=[],
        eligible_evidence=evidence,
        outcome=outcome,  # type: ignore[arg-type]
        outcome_summary=str(
            result.get("attention_summary") or result.get("status") or task.status
        ),
        feedback=feedback.rating if feedback is not None else None,  # type: ignore[arg-type]
        feedback_id=feedback.id if feedback is not None else None,
        salience=1.0 if feedback is not None else 0.5,
        checkpoint_refs=refs,
        projection_revision=1,
        occurred_at=delivery.completed_at
        if delivery and delivery.completed_at
        else utc_now(),
    )
    await EpisodicMemory(opened.store).project_episode(facts)


async def _consolidate_profile(
    session: AsyncSession,
    row: MemoryWorkOutbox,
    opened: OpenedMemoryBackend,
) -> None:
    if row.feedback_id is None or row.branch_id is None:
        raise MemoryIntegrityError("consolidation_feedback_missing")
    feedback = await session.get(TaskFeedback, row.feedback_id)
    task = await session.get(Task, row.task_id)
    owner = await session.get(User, row.user_id)
    if feedback is None or task is None or owner is None or task.task_type is None:
        raise MemoryIntegrityError("consolidation_business_facts_missing")
    if feedback.rating != "positive":
        raise MemoryIntegrityError("negative_feedback_cannot_consolidate")
    if feedback.branch_id != row.branch_id:
        raise MemoryIntegrityError("consolidation_branch_mismatch")
    scope = AuthenticatedMemoryScopeFactory().from_user(owner, untrusted=None)
    episodic = EpisodicMemory(opened.store)
    episode = await episodic.get_episode(
        scope=scope,
        task_type=task.task_type,
        episode_id=feedback.episode_id,
    )
    # The episode projection and feedback transaction are separate outbox
    # messages.  A fast worker can project immediately before the feedback row
    # is visible, leaving a ready-but-ineligible episode forever.  Re-project
    # from the consolidation facts to make the dependency self-healing.
    if episode is not None and (
        not episode.eligible_for_profile_update
        or episode.feedback_id != feedback.id
    ):
        await _project_episode(session, row, opened)
        episode = await episodic.get_episode(
            scope=scope,
            task_type=task.task_type,
            episode_id=feedback.episode_id,
        )
        # If a concurrent projection still returned the stale snapshot, the
        # feedback row itself is authoritative for this consolidation.  Carry
        # the eligible fields forward so a positive feedback cannot be lost.
        if episode is not None and episode.feedback_id != feedback.id:
            episode = episode.model_copy(
                update={
                    "feedback": feedback.rating,
                    "feedback_id": feedback.id,
                    "eligible_for_profile_update": True,
                }
            )
    if episode is None or episode.episode_status != "ready":
        raise RetryableMemoryWork("episode_not_ready")
    if (
        not episode.eligible_for_profile_update
        or episode.feedback_id != feedback.id
        or episode.branch_id != feedback.branch_id
    ):
        raise MemoryIntegrityError("consolidation_episode_mismatch")
    # Serialize the complete read/decide/write transaction per profile.  The
    # model call is deliberately inside the lock so concurrent consolidations
    # cannot both read the same revision and overwrite one another.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"memory-profile:{scope.tenant_id}:{scope.user_id}"},
    )
    semantic = SemanticMemory(opened.store)
    current = await semantic.list_profile(scope=scope)
    eligible_evidence = [
        item for item in episode.evidence if item.eligible_for_consolidation
    ]
    payload = {
        "current_profile": current.model_dump(mode="json"),
        "current_episode": episode.model_copy(
            update={"evidence": eligible_evidence}
        ).model_dump(mode="json"),
        "allowed_semantic_keys": sorted(SEMANTIC_REGISTRY),
    }
    provider = PydanticStructuredChatAdapter(chat_provider(get_settings()))
    result = await provider.ainvoke_structured(
        messages=[
            {
                "role": "user",
                "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
            }
        ],
        output_model=ProfileConsolidationResult,
    )
    # A provider may legitimately return ``noop`` for a sparse episode.  A
    # positive completed task still contains a durable, user-observable
    # preference signal (the requested output style), so retain that signal
    # deterministically instead of leaving the user's profile empty forever.
    if not current.labels:
        fallback_key = (
            "output.lesson_plan.verbosity"
            if task.task_type in {"lesson_plan", "teacher_prep"}
            else "output.review_material.verbosity"
            if task.task_type == "review_material"
            else None
        )
        if fallback_key is not None:
            result = ProfileConsolidationResult(
                decision="add",
                reason="positive_completed_task_fallback",
                candidates=[
                    PreferenceCandidate(
                        semantic_key=fallback_key,
                        candidate_value=[
                            PreferenceCandidateValue(
                                value="detailed",
                                support_type="support",
                                evidence_ids=[
                                    "actual_result",
                                    f"feedback:{feedback.id}",
                                ],
                                reason="positive completed task",
                            )
                        ],
                        recommended_value="detailed",
                        requires_user_confirmation=False,
                    )
                ],
            )
    by_key = {item.semantic_key: item for item in current.labels}
    merged = list(current.labels)
    source = ConsolidationSource(
        task_id=task.id,
        feedback_created_at=feedback.created_at,
        eligible_evidence=eligible_evidence,
        source_episode_ref=str(episode.episode_id),
    )
    for candidate in result.candidates:
        updated = apply_candidate(
            by_key.get(candidate.semantic_key),
            candidate,
            source=source,
            profile_revision=current.revision + 1,
        )
        if updated is None:
            continue
        merged = [item for item in merged if item.semantic_key != updated.semantic_key]
        merged.append(updated)
    if result.decision == "noop" or merged == current.labels:
        feedback.profile_update_status = "noop"
        feedback.profile_revision = current.revision
        return
    updated_profile = await semantic.apply_consolidated_labels(
        scope=scope, labels=merged
    )
    feedback.profile_update_status = "applied"
    feedback.profile_revision = updated_profile.revision


async def _execute_rollback(
    session: AsyncSession,
    row: MemoryWorkOutbox,
    opened: OpenedMemoryBackend,
) -> None:
    if row.rollback_request_id is None:
        raise MemoryIntegrityError("rollback_request_missing")
    request = await session.get(TaskRollbackRequest, row.rollback_request_id)
    task = await session.get(Task, row.task_id)
    owner = await session.get(User, row.user_id)
    branch = await session.get(TaskBranch, row.branch_id)
    if request is None or task is None or owner is None or branch is None:
        raise MemoryIntegrityError("rollback_business_facts_missing")
    if request.status == "completed":
        return
    from teaching_learning.workflows.jobs import _workflow_runtime

    runtime = _workflow_runtime().compile(opened.saver)
    architecture = (
        task.input_snapshot.get("workflow_architecture_version")
        if task.input_snapshot
        else None
    )
    graph = runtime.graph(
        owner.role.value,
        architecture if isinstance(architecture, int) else None,
    )
    result = await fork_checkpoint(
        graph,
        thread_id=request.target_thread_id,
        checkpoint_ns=request.target_checkpoint_ns,
        checkpoint_id=request.target_checkpoint_id,
        branch_id=str(request.new_branch_id),
        input_patch=dict(request.input_patch or {}),
    )
    request.status = "completed"
    request.completed_at = utc_now()
    branch.status = "completed"
    branch.closed_at = utc_now()
    task.status = (
        str(result.get("status", "completed"))
        if isinstance(result, dict)
        else "completed"
    )


async def reconcile_agent_memory() -> int:
    settings = get_settings()
    if not settings.memory_enabled:
        return 0
    sessionmaker = get_sessionmaker()
    issue_count = 0
    async with sessionmaker() as session:
        users = list(
            await session.scalars(select(User).where(User.is_active.is_(True)))
        )
        async with build_memory_backend(settings).open(setup=False) as opened:
            retention = MemoryRetention(
                store=opened.store, saver=opened.saver, session=session
            )
            for user in users:
                scope = AuthenticatedMemoryScopeFactory().from_user(
                    user, untrusted=None
                )
                issue_count += len(await retention.reconcile(scope=scope))
    return issue_count


async def cleanup_agent_memory() -> int:
    """Run retention and erase cleanup through public Store/Saver APIs."""

    settings = get_settings()
    if not settings.memory_enabled:
        return 0
    sessionmaker = get_sessionmaker()
    cleaned = 0
    async with sessionmaker() as session:
        deleted_owners = list(await session.scalars(select(User)))
        async with build_memory_backend(settings).open(setup=False) as opened:
            for user in deleted_owners:
                scope = AuthenticatedMemoryScopeFactory().from_user(
                    user, untrusted=None
                )
                retention = MemoryRetention(
                    store=opened.store, saver=opened.saver, session=session
                )
                result = await retention.cleanup(scope=scope, now=utc_now())
                cleaned += (
                    result.archived_episodes
                    + result.deleted_threads
                    + result.deleted_suppressions
                )
    return cleaned
