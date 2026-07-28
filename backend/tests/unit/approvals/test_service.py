import asyncio
from uuid import uuid4

import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from tests.factories import create_waiting_approval_task

from teaching_learning.approvals import service as approval_service
from teaching_learning.approvals.models import (
    Approval,
    ApprovalDecision,
    AuditEvent,
    ContentType,
    ContentVersion,
    ResumeOutboxEvent,
)
from teaching_learning.approvals.schemas import ApprovalRequest
from teaching_learning.approvals.service import (
    ApprovalConflictError,
    ContentValidationError,
    approve_content,
    create_content_version,
)
from teaching_learning.assessments.models import Task
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import User, UserRole
from teaching_learning.workflows.content_models import (
    ContentSection,
    StudentReviewContent,
)


@pytest_asyncio.fixture(autouse=True)
async def clean_approval_tables() -> object:
    async def truncate() -> None:
        async with get_engine().begin() as connection:
            await connection.execute(
                text(
                    "TRUNCATE TABLE resume_outbox_events, audit_events, approvals, "
                    "content_versions, exercises, tasks, refresh_tokens, users CASCADE"
                )
            )

    await truncate()
    yield
    await truncate()


def student_content(title: str = "Vectors") -> dict[str, object]:
    return {
        "audience": "student",
        "title": title,
        "sections": [{"heading": "Summary", "body": "A vector has direction."}],
    }


def teacher_content() -> dict[str, object]:
    return {
        "audience": "teacher",
        "title": "Vector lesson",
        "sections": [{"heading": "Plan", "body": "Model vectors visually."}],
    }


async def persist_user(session: object, *, role: UserRole = UserRole.STUDENT) -> User:
    user = User(
        email=f"{uuid4().hex}@example.test",
        username=f"u_{uuid4().hex[:20]}",
        password_digest="digest",
        role=role,
        display_name="Approval Owner",
        grade="Grade 10" if role is UserRole.STUDENT else None,
        learning_level="foundation" if role is UserRole.STUDENT else None,
        subject="Physics" if role is UserRole.TEACHER else None,
        teaching_grade="Grade 10" if role is UserRole.TEACHER else None,
        teaching_style="guided" if role is UserRole.TEACHER else None,
    )
    session.add(user)  # type: ignore[attr-defined]
    await session.commit()  # type: ignore[attr-defined]
    return user


def test_approval_decisions_are_closed_and_rejection_feedback_is_trimmed() -> None:
    assert {decision.value for decision in ApprovalDecision} == {
        "approved",
        "rejected",
    }
    with pytest.raises(ValidationError):
        ApprovalRequest(version_id=uuid4(), decision="rejected", feedback="  ")
    request = ApprovalRequest(
        version_id=uuid4(), decision="rejected", feedback="  clarify step 2  "
    )
    assert request.feedback == "clarify step 2"
    assert ApprovalRequest(version_id=uuid4(), decision="approved").feedback is None


@pytest.mark.filterwarnings("ignore:The default value of `allowed_objects`")
def test_content_models_round_trip_through_jsonplus_serializer() -> None:
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from teaching_learning.workflows.content_models import VersionedContent

    content = VersionedContent.model_validate(
        {"content_type": "student_review", "content": student_content()}
    )
    serializer = JsonPlusSerializer()
    restored = serializer.loads_typed(serializer.dumps_typed(content))
    rebuilt = VersionedContent.model_validate(restored.model_dump(mode="python"))
    assert rebuilt == content


@pytest.mark.parametrize(
    "payload",
    [
        {"audience": "student", "title": "x", "sections": []},
        {
            "audience": "student",
            "title": "x",
            "sections": [{"heading": "h", "body": "x" * 100_001}],
        },
        {
            "audience": "student",
            "title": "x",
            "sections": [{"heading": "h", "body": "b", "secret": "no"}],
        },
    ],
)
async def test_content_creation_rejects_invalid_or_oversized_json(
    db_session: object, payload: dict[str, object]
) -> None:
    owner = await persist_user(db_session)
    task = Task(
        student_id=owner.id,
        owner_id=owner.id,
        owner_role=UserRole.STUDENT,
        status="draft",
    )
    db_session.add(task)
    await db_session.commit()

    with pytest.raises(ContentValidationError):
        await create_content_version(
            db_session,
            task_id=task.id,
            content_type=ContentType.STUDENT_REVIEW,
            content=payload,
        )


async def test_constructed_content_instance_is_deeply_revalidated(
    db_session: object,
) -> None:
    owner = await persist_user(db_session)
    task = Task(
        student_id=owner.id,
        owner_id=owner.id,
        owner_role=UserRole.STUDENT,
        status="draft",
    )
    db_session.add(task)
    await db_session.commit()
    constructed = StudentReviewContent.model_construct(
        audience="student", title="bypassed", sections=[]
    )

    with pytest.raises(ContentValidationError, match="invalid_content"):
        await create_content_version(
            db_session,
            task_id=task.id,
            content_type=ContentType.STUDENT_REVIEW,
            content=constructed,
        )


@pytest.mark.parametrize(
    "section",
    [
        ContentSection.model_construct(heading="", body=""),
        ContentSection.model_construct(heading=123, body="x" * 100_001),
    ],
)
async def test_nested_constructed_content_is_deeply_revalidated_before_write(
    db_session: object, section: ContentSection
) -> None:
    owner = await persist_user(db_session)
    task = Task(
        student_id=owner.id,
        owner_id=owner.id,
        owner_role=UserRole.STUDENT,
        status="draft",
    )
    db_session.add(task)
    await db_session.commit()

    with pytest.raises(ContentValidationError, match="invalid_content"):
        await create_content_version(
            db_session,
            task_id=task.id,
            content_type=ContentType.STUDENT_REVIEW,
            content={
                "audience": "student",
                "title": "Nested bypass",
                "sections": [section],
            },
        )
    assert await db_session.scalar(select(func.count(ContentVersion.id))) == 0


async def test_valid_nested_and_top_level_content_models_remain_supported(
    db_session: object,
) -> None:
    owner = await persist_user(db_session)
    task = Task(
        student_id=owner.id,
        owner_id=owner.id,
        owner_role=UserRole.STUDENT,
        status="draft",
    )
    db_session.add(task)
    await db_session.commit()
    section = ContentSection(heading="Summary", body="Valid nested content.")
    nested = await create_content_version(
        db_session,
        task_id=task.id,
        content_type=ContentType.STUDENT_REVIEW,
        content={
            "audience": "student",
            "title": "Nested model",
            "sections": [section],
        },
    )
    top_level = await create_content_version(
        db_session,
        task_id=task.id,
        content_type=ContentType.STUDENT_REVIEW,
        content=StudentReviewContent(
            audience="student", title="Top-level model", sections=[section]
        ),
        parent_version_id=nested.id,
    )

    assert nested.content["sections"] == [
        {"heading": "Summary", "body": "Valid nested content."}
    ]
    assert top_level.version_number == 2


async def test_versions_are_sequential_parent_owned_and_immutable(
    db_session: object,
) -> None:
    owner = await persist_user(db_session)
    first_task = Task(
        student_id=owner.id,
        owner_id=owner.id,
        owner_role=UserRole.STUDENT,
        status="draft",
    )
    second_task = Task(
        student_id=owner.id,
        owner_id=owner.id,
        owner_role=UserRole.STUDENT,
        status="draft",
    )
    db_session.add_all([first_task, second_task])
    await db_session.commit()
    first = await create_content_version(
        db_session,
        task_id=first_task.id,
        content_type=ContentType.STUDENT_REVIEW,
        content=student_content("v1"),
    )
    second = await create_content_version(
        db_session,
        task_id=first_task.id,
        content_type=ContentType.STUDENT_REVIEW,
        content=student_content("v2"),
        parent_version_id=first.id,
    )
    assert (first.version_number, second.version_number) == (1, 2)
    with pytest.raises(ContentValidationError, match="parent_version_not_found"):
        await create_content_version(
            db_session,
            task_id=second_task.id,
            content_type=ContentType.STUDENT_REVIEW,
            content=student_content(),
            parent_version_id=first.id,
        )

    second.content = student_content("tampered")
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_content_type_must_match_task_owner_role(db_session: object) -> None:
    teacher = await persist_user(db_session, role=UserRole.TEACHER)
    task = Task(
        student_id=None,
        owner_id=teacher.id,
        owner_role=UserRole.TEACHER,
        status="draft",
    )
    db_session.add(task)
    await db_session.commit()

    with pytest.raises(ContentValidationError, match="content_owner_role_mismatch"):
        await create_content_version(
            db_session,
            task_id=task.id,
            content_type=ContentType.STUDENT_REVIEW,
            content=student_content(),
        )


async def test_concurrent_content_creation_allocates_unique_version_numbers() -> None:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as setup:
        owner = await persist_user(setup)
        task = Task(
            student_id=owner.id,
            owner_id=owner.id,
            owner_role=UserRole.STUDENT,
            status="draft",
        )
        setup.add(task)
        await setup.commit()
    async with sessionmaker() as first, sessionmaker() as second:
        versions = await asyncio.gather(
            create_content_version(
                first,
                task_id=task.id,
                content_type=ContentType.STUDENT_REVIEW,
                content=student_content("one"),
            ),
            create_content_version(
                second,
                task_id=task.id,
                content_type=ContentType.STUDENT_REVIEW,
                content=student_content("two"),
            ),
        )
    assert sorted(version.version_number for version in versions) == [1, 2]


async def test_concurrent_approval_creates_one_audit_and_outbox() -> None:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as setup:
        owner = await persist_user(setup)
        task = await create_waiting_approval_task(setup, owner_id=owner.id)
    assert task.version_id is not None
    request = ApprovalRequest(
        version_id=task.version_id, decision="approved", feedback=None
    )
    async with sessionmaker() as first, sessionmaker() as second:
        first_owner = await first.get(User, owner.id)
        second_owner = await second.get(User, owner.id)
        assert first_owner is not None and second_owner is not None
        results = await asyncio.gather(
            approve_content(
                first,
                first_owner,
                task_id=task.id,
                idempotency_key="concurrent-a",
                request=request,
            ),
            approve_content(
                second,
                second_owner,
                task_id=task.id,
                idempotency_key="concurrent-b",
                request=request,
            ),
        )
    assert sorted(result.created for result in results) == [False, True]
    assert results[0].approval.id == results[1].approval.id
    async with get_engine().connect() as connection:
        counts = [
            await connection.scalar(select(func.count(model.id)))
            for model in (Approval, AuditEvent, ResumeOutboxEvent)
        ]
    assert counts == [1, 1, 1]


async def test_version_creation_cannot_commit_during_approval_decision() -> None:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as setup:
        owner = await persist_user(setup)
        task = await create_waiting_approval_task(setup, owner_id=owner.id)
    assert task.version_id is not None
    approval_reached_flush = asyncio.Event()
    version_committed = asyncio.Event()
    version_committed_before_approval: list[bool] = []

    async with sessionmaker() as approval_session, sessionmaker() as version_session:
        reviewer = await approval_session.get(User, owner.id)
        assert reviewer is not None
        original_flush = approval_session.flush
        flush_calls = 0

        async def controlled_flush(*args: object, **kwargs: object) -> None:
            nonlocal flush_calls
            await original_flush(*args, **kwargs)
            flush_calls += 1
            if flush_calls == 1:
                approval_reached_flush.set()
                try:
                    await asyncio.wait_for(version_committed.wait(), timeout=0.5)
                except TimeoutError:
                    version_committed_before_approval.append(False)
                else:
                    version_committed_before_approval.append(True)

        approval_session.flush = controlled_flush  # type: ignore[method-assign]

        async def create_racing_version() -> ContentVersion:
            await approval_reached_flush.wait()
            version = await create_content_version(
                version_session,
                task_id=task.id,
                content_type=ContentType.STUDENT_REVIEW,
                content=student_content("racing-v2"),
                parent_version_id=task.version_id,
            )
            version_committed.set()
            return version

        approval, version = await asyncio.gather(
            approve_content(
                approval_session,
                reviewer,
                task_id=task.id,
                idempotency_key="version-approval-race",
                request=ApprovalRequest(
                    version_id=task.version_id, decision="approved"
                ),
            ),
            create_racing_version(),
        )

    assert approval.approval.content_version_id == task.version_id
    assert version.version_number == 2
    assert version_committed_before_approval == [False]


async def test_constructed_invalid_request_is_revalidated_at_service_boundary(
    db_session: object,
) -> None:
    owner = await persist_user(db_session)
    task = await create_waiting_approval_task(db_session, owner_id=owner.id)
    assert task.version_id is not None
    request = ApprovalRequest.model_construct(
        version_id=task.version_id,
        decision=ApprovalDecision.REJECTED,
        feedback="",
    )
    with pytest.raises(ValidationError):
        await approve_content(
            db_session,
            owner,
            task_id=task.id,
            idempotency_key="constructed-invalid",
            request=request,
        )


async def test_conflicting_replay_is_stable_and_does_not_duplicate(
    db_session: object,
) -> None:
    owner = await persist_user(db_session)
    task = await create_waiting_approval_task(db_session, owner_id=owner.id)
    assert task.version_id is not None
    first = ApprovalRequest(version_id=task.version_id, decision="approved")
    await approve_content(
        db_session,
        owner,
        task_id=task.id,
        idempotency_key="first-key",
        request=first,
    )
    with pytest.raises(ApprovalConflictError, match="approval_payload_conflict"):
        await approve_content(
            db_session,
            owner,
            task_id=task.id,
            idempotency_key="second-key",
            request=ApprovalRequest(
                version_id=task.version_id,
                decision="rejected",
                feedback="revise",
            ),
        )

    counts = [
        await db_session.scalar(select(func.count(model.id)))
        for model in (Approval, AuditEvent, ResumeOutboxEvent)
    ]
    assert counts == [1, 1, 1]


async def test_approval_is_immutable_after_creation(db_session: object) -> None:
    owner = await persist_user(db_session)
    task = await create_waiting_approval_task(db_session, owner_id=owner.id)
    assert task.version_id is not None
    result = await approve_content(
        db_session,
        owner,
        task_id=task.id,
        idempotency_key="immutable-approval",
        request=ApprovalRequest(version_id=task.version_id, decision="approved"),
    )

    result.approval.feedback = "tampered"
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_unreferenced_content_version_cannot_be_deleted(
    db_session: object,
) -> None:
    owner = await persist_user(db_session)
    task = Task(
        student_id=owner.id,
        owner_id=owner.id,
        owner_role=UserRole.STUDENT,
        status="draft",
    )
    db_session.add(task)
    await db_session.commit()
    first = await create_content_version(
        db_session,
        task_id=task.id,
        content_type=ContentType.STUDENT_REVIEW,
        content=student_content("delete-v1"),
    )
    await create_content_version(
        db_session,
        task_id=task.id,
        content_type=ContentType.STUDENT_REVIEW,
        content=student_content("delete-v2"),
    )

    await db_session.delete(first)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.parametrize("evidence_name", ["audit_event", "outbox_event"])
async def test_approval_evidence_cannot_be_deleted(
    db_session: object, evidence_name: str
) -> None:
    owner = await persist_user(db_session)
    task = await create_waiting_approval_task(db_session, owner_id=owner.id)
    assert task.version_id is not None
    result = await approve_content(
        db_session,
        owner,
        task_id=task.id,
        idempotency_key=f"immutable-{evidence_name}",
        request=ApprovalRequest(version_id=task.version_id, decision="approved"),
    )

    await db_session.delete(getattr(result, evidence_name))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_outbox_constraint_failure_rolls_back_all_evidence(
    db_session: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await persist_user(db_session)
    task = await create_waiting_approval_task(db_session, owner_id=owner.id)
    assert task.version_id is not None
    original = approval_service._build_outbox

    def invalid_outbox(approval: Approval) -> ResumeOutboxEvent:
        event = original(approval)
        event.status = "invalid"
        return event

    monkeypatch.setattr(approval_service, "_build_outbox", invalid_outbox)
    with pytest.raises(IntegrityError):
        await approve_content(
            db_session,
            owner,
            task_id=task.id,
            idempotency_key="atomic-failure",
            request=ApprovalRequest(version_id=task.version_id, decision="approved"),
        )

    counts = [
        await db_session.scalar(select(func.count(model.id)))
        for model in (Approval, AuditEvent, ResumeOutboxEvent)
    ]
    assert counts == [0, 0, 0]
