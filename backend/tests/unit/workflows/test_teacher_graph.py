"""Focused behavior tests for the teacher preparation subgraph."""

from collections.abc import Iterable
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import ValidationError

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.content_models import (
    CitationRef,
    ContentSection,
    LessonPlan,
    LessonSection,
    Slide,
    TeacherMaterialContent,
)
from teaching_learning.workflows.legacy.teacher_nodes import (
    generate_teacher_content,
    quality_check,
)
from teaching_learning.workflows.legacy.teacher_preparation_graph import (
    build_teacher_preparation_graph,
)
from tests.factories import approval_event, teacher_input, thread_config
from tests.workflow_helpers import FakeTeacherMaterialPersistence


def teacher_content(
    *, valid: bool = True, marker: str = "initial"
) -> TeacherMaterialContent:
    citation_id = "course-1"
    objective = "Explain force and acceleration"
    return TeacherMaterialContent(
        audience="teacher",
        title=f"Newton lesson ({marker})",
        objectives=[objective],
        lesson=LessonPlan(
            sections=[
                LessonSection(
                    heading="Direct instruction",
                    body="Connect force, mass, and acceleration.",
                    objectives=[objective] if valid else [],
                    citations=[citation_id],
                )
            ]
        ),
        slides=[
            Slide(
                title="Force and acceleration",
                bullets=["F = ma"],
                speaker_notes="Model a worked example.",
                lesson_section="Direct instruction" if valid else "Missing section",
                citations=[citation_id],
            )
        ],
        citations=[
            CitationRef(id=citation_id, source="Course notes", locator="page 2")
        ],
    )


def sequence_generator(contents: Iterable[TeacherMaterialContent]):
    remaining = iter(contents)

    async def generate(state):  # type: ignore[no-untyped-def]
        return next(remaining)

    return generate


async def reject(graph, state, config, feedback: str):  # type: ignore[no-untyped-def]
    return await graph.ainvoke(
        Command(
            resume=approval_event(
                "rejected",
                task_id=state["task_id"],
                version_id=state["version_id"],
                feedback=feedback,
            )
        ),
        config=config,
    )


def test_legacy_teacher_sections_are_upgraded_to_unified_content() -> None:
    content = TeacherMaterialContent(
        audience="teacher",
        title="Legacy plan",
        sections=[ContentSection(heading="Plan", body="Teach vectors visually.")],
    )

    assert content.lesson.sections
    assert content.slides[0].speaker_notes
    assert content.citations
    assert "sections" not in content.model_dump()


@pytest.mark.parametrize("body_length", [2001, 99_999])
@pytest.mark.asyncio
async def test_long_legacy_and_generated_sections_share_safe_slide_text(
    body_length: int,
) -> None:
    body = "x" * body_length
    legacy = TeacherMaterialContent(
        audience="teacher",
        title="Long legacy plan",
        sections=[ContentSection(heading="Plan", body=body)],
    )
    generated = await generate_teacher_content(
        {
            "task_id": str(uuid4()),
            "topic": "Long generated plan",
            "source_sections": [{"heading": "Plan", "body": body}],
        }
    )

    legacy_slide = legacy.slides[0]
    generated_slide = generated.slides[0]
    assert legacy_slide.bullets == generated_slide.bullets
    assert legacy_slide.speaker_notes == generated_slide.speaker_notes
    assert len(legacy_slide.bullets) <= 20
    assert all(len(bullet) <= 2000 for bullet in legacy_slide.bullets)
    assert len(legacy_slide.speaker_notes) <= 10_000
    assert len(legacy.lesson.sections[0].body) <= 20_000
    if body_length == 2001:
        assert "".join(legacy_slide.bullets) == body
        assert legacy_slide.speaker_notes == body
    else:
        assert "truncated" in legacy.lesson.sections[0].body
        assert "truncated" in legacy_slide.bullets[-1]
        assert str(body_length) in legacy_slide.bullets[-1]
        assert "truncated" in legacy_slide.speaker_notes


def test_teacher_content_rejects_unbounded_nested_text() -> None:
    payload = teacher_content().model_dump()
    payload["objectives"] = ["x" * 501]

    with pytest.raises(ValidationError):
        TeacherMaterialContent.model_validate(payload)


def test_quality_check_is_pure_and_checks_all_three_contracts() -> None:
    content = teacher_content()
    before = content.model_dump()

    report = quality_check(content)

    assert report.objectives_covered
    assert report.citations_resolve
    assert report.lesson_slide_consistent
    assert report.passed
    assert content.model_dump() == before


def test_quality_allows_multiple_slides_for_each_lesson_section() -> None:
    content = teacher_content()
    first_section = content.lesson.sections[0]
    first_slide = content.slides[0]
    second_heading = "Guided practice"
    second_section = LessonSection(
        heading=second_heading,
        body="Students solve a second example.",
        objectives=list(first_section.objectives),
        citations=list(first_section.citations),
    )
    second_slide = Slide(
        title="Second example",
        bullets=["Apply F = ma"],
        speaker_notes="Prompt students before revealing the answer.",
        lesson_section=second_heading,
        citations=list(first_slide.citations),
    )
    extra_slide = first_slide.model_copy(update={"title": "Worked example"})
    valid = content.model_copy(
        update={
            "lesson": LessonPlan(sections=[first_section, second_section]),
            "slides": [second_slide, first_slide, extra_slide],
        }
    )

    report = quality_check(valid)
    assert report.lesson_slide_consistent
    assert report.passed


def test_quality_reports_missing_and_unknown_slide_sections() -> None:
    content = teacher_content()
    missing = LessonSection(
        heading="Guided practice",
        body="Students solve an example.",
        objectives=list(content.objectives),
        citations=["course-1"],
    )
    unknown_slide = content.slides[0].model_copy(
        update={"lesson_section": "Unknown section"}
    )
    invalid = content.model_copy(
        update={
            "lesson": LessonPlan(sections=[*content.lesson.sections, missing]),
            "slides": [unknown_slide],
        }
    )

    report = quality_check(invalid)

    assert "lesson_section_without_slide" in report.issue_codes
    assert "slide_section_unknown" in report.issue_codes
    assert report.summary.startswith("草稿质量检查未通过")


def test_quality_does_not_accept_blank_or_partial_objective_matches() -> None:
    content = teacher_content()
    blank = content.model_copy(update={"objectives": [" "]})
    partial = content.model_copy(update={"objectives": ["Explain"]})

    assert "objectives_not_covered" in quality_check(blank).issue_codes
    assert "objectives_not_covered" in quality_check(partial).issue_codes


def test_quality_reports_word_and_presentation_density_violations() -> None:
    content = teacher_content()
    sparse_section = content.lesson.sections[0].model_copy(update={"body": "简短"})
    dense_slide = content.slides[0].model_copy(
        update={"bullets": ["要点" for _ in range(6)]}
    )
    long_bullet_slide = content.slides[0].model_copy(update={"bullets": ["要" * 81]})
    invalid = content.model_copy(
        update={
            "lesson": LessonPlan(sections=[sparse_section]),
            "slides": [dense_slide, long_bullet_slide],
        }
    )

    report = quality_check(invalid)

    assert "lesson_section_body_insufficient" in report.issue_codes
    assert "slide_bullet_count_exceeded" in report.issue_codes
    assert "slide_bullet_too_long" in report.issue_codes
    assert not report.passed


@pytest.mark.asyncio
async def test_approved_unified_version_awaits_async_boundaries() -> None:
    calls: list[str] = []

    async def generator(state):  # type: ignore[no-untyped-def]
        calls.append(f"generate:{state['task_id']}")
        return teacher_content()

    class AsyncPersistence(FakeTeacherMaterialPersistence):
        async def create_version(self, **kwargs):  # type: ignore[no-untyped-def]
            calls.append(f"persist:{kwargs['task_id']}")
            assert kwargs["content_type"] is ContentType.TEACHER_MATERIAL
            return await super().create_version(**kwargs)

    persistence = AsyncPersistence()
    graph = build_teacher_preparation_graph(
        persistence, checkpointer=InMemorySaver(), generator=generator
    )
    config = thread_config("teacher-async")
    waiting = await graph.ainvoke(teacher_input(), config=config)
    assert isinstance(waiting["draft_content"], dict)
    final = await graph.ainvoke(
        Command(
            resume=approval_event(
                "approved",
                task_id=waiting["task_id"],
                version_id=waiting["version_id"],
            )
        ),
        config=config,
    )

    assert calls == [f"generate:{waiting['task_id']}", f"persist:{waiting['task_id']}"]
    assert final["status"] == "approved"
    assert final["approved_content"]["lesson"]["sections"]
    assert final["approved_content"]["slides"][0]["speaker_notes"]
    assert final["approved_content"]["citations"]


@pytest.mark.asyncio
async def test_two_quality_failures_stop_without_persisting_invalid_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted_events: list[str] = []

    monkeypatch.setattr(
        "teaching_learning.workflows.legacy.teacher_nodes.emit_workflow_event",
        lambda event, **_kwargs: emitted_events.append(event),
    )
    persistence = FakeTeacherMaterialPersistence()
    graph = build_teacher_preparation_graph(
        persistence,
        checkpointer=InMemorySaver(),
        generator=sequence_generator(
            [
                teacher_content(valid=False, marker="one"),
                teacher_content(valid=False, marker="two"),
            ]
        ),
    )

    result = await graph.ainvoke(
        teacher_input(), config=thread_config("teacher-quality-fail")
    )

    assert result["status"] == "needs_attention"
    assert result["quality_attempts"] == 2
    assert "objectives_not_covered" in result["quality_issues"]
    assert result["attention_summary"].startswith("草稿质量检查未通过")
    assert persistence.versions == []
    assert "teacher.quality.checked" in emitted_events
    assert "teacher.needs_attention" in emitted_events


@pytest.mark.asyncio
async def test_rejection_feedback_lineage_cap_and_quality_reset_each_revision() -> None:
    persistence = FakeTeacherMaterialPersistence()
    seen_feedback: list[str | None] = []
    seen_quality_attempts: list[int] = []

    async def generator(state):  # type: ignore[no-untyped-def]
        seen_feedback.append(state.get("rejection_feedback"))
        seen_quality_attempts.append(state.get("quality_attempts", 0))
        return teacher_content(marker=str(len(seen_feedback)))

    graph = build_teacher_preparation_graph(
        persistence, checkpointer=InMemorySaver(), generator=generator
    )
    config = thread_config("teacher-revisions")
    state = await graph.ainvoke(teacher_input(), config=config)
    state = await reject(graph, state, config, "add an example")
    state = await reject(graph, state, config, "clarify assessment")
    state = await reject(graph, state, config, "third rejection")

    assert state["status"] == "needs_attention"
    assert state["revision_count"] == 2
    assert seen_feedback == [None, "add an example", "clarify assessment"]
    assert seen_quality_attempts == [0, 0, 0]
    assert len(persistence.versions) == 3
    assert [item.parent_version_id for item in persistence.versions] == [
        None,
        persistence.versions[0].id,
        persistence.versions[1].id,
    ]


@pytest.mark.asyncio
async def test_invalid_and_duplicate_approval_events_are_not_consumed() -> None:
    persistence = FakeTeacherMaterialPersistence()
    graph = build_teacher_preparation_graph(
        persistence,
        checkpointer=InMemorySaver(),
        generator=sequence_generator([teacher_content()]),
    )
    duplicate_id = uuid4()
    graph_input = teacher_input()
    graph_input["processed_event_ids"] = [str(duplicate_id)]
    config = thread_config("teacher-events")
    state = await graph.ainvoke(graph_input, config=config)
    wrong = approval_event(
        "approved", task_id=str(uuid4()), version_id=state["version_id"]
    )
    state = await graph.ainvoke(Command(resume=wrong), config=config)
    assert state["status"] == "waiting_approval"
    assert wrong["event_id"] not in state["processed_event_ids"]

    duplicate = approval_event(
        "approved",
        event_id=duplicate_id,
        task_id=state["task_id"],
        version_id=state["version_id"],
    )
    state = await graph.ainvoke(Command(resume=duplicate), config=config)
    assert state["status"] == "waiting_approval"
    assert state["processed_event_ids"].count(str(duplicate_id)) == 1
