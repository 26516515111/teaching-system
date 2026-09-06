"""Workflow package layout, dependency boundaries, and compatibility contracts."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from teaching_learning.workflows import jobs
from teaching_learning.workflows.common.jobs import (
    publish_outbox_batch,
    run_workflow_delivery,
)
from teaching_learning.workflows.common.runtime import WorkflowRuntime

WORKFLOWS_ROOT = Path(__file__).parents[3] / "src" / "teaching_learning" / "workflows"

REQUIRED_MODULES = (
    "common.capabilities.ingestion_graph",
    "common.capabilities.retrieval_graph",
    "common.capabilities.understanding_graph",
    "common.capabilities.research_graph",
    "common.capabilities.approval_graph",
    "common.capabilities.artifact_graph",
    "common.contracts.context",
    "common.contracts.capability",
    "common.contracts.events",
    "common.contracts.schemas",
    "common.runtime",
    "common.runner",
    "common.jobs",
    "legacy.parent_graph",
    "legacy.parent_state",
    "legacy.generators",
    "legacy.student_review_graph",
    "legacy.student_nodes",
    "legacy.student_state",
    "legacy.teacher_preparation_graph",
    "legacy.teacher_nodes",
    "legacy.teacher_state",
    "teacher.teacher_parent_graph",
    "teacher.teacher_state",
    "teacher.lesson_plan_graph",
    "teacher.teacher_quality_graph",
    "teacher.human_intervention_graph",
    "teacher.word_artifact_graph",
    "teacher.exercise_graph",
    "student.student_parent_graph",
    "student.student_state",
    "student.review_content_graph",
    "student.teacher_homework_graph",
    "student.self_exercise_graph",
    "student.exercise_guidance_graph",
    "student.scoring_graph",
    "student.wrong_book_graph",
)


@pytest.mark.parametrize("module_name", REQUIRED_MODULES)
def test_required_workflow_module_imports(module_name: str) -> None:
    importlib.import_module(f"teaching_learning.workflows.{module_name}")


def _absolute_imports(package: str) -> set[str]:
    imports: set[str] = set()
    for path in (WORKFLOWS_ROOT / package).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
    return imports


def test_common_does_not_depend_on_role_packages() -> None:
    imports = _absolute_imports("common")
    assert not any(
        name.startswith(
            (
                "teaching_learning.workflows.teacher",
                "teaching_learning.workflows.student",
            )
        )
        for name in imports
    )


def test_teacher_and_student_do_not_cross_import() -> None:
    assert not any(
        name.startswith("teaching_learning.workflows.student")
        for name in _absolute_imports("teacher")
    )


def test_v2_packages_do_not_depend_on_legacy() -> None:
    for package in ("common", "teacher", "student"):
        assert not any(
            name.startswith("teaching_learning.workflows.legacy")
            for name in _absolute_imports(package)
        )


def test_only_runtime_assembly_imports_legacy_outside_legacy_package() -> None:
    imports_by_file: dict[str, set[str]] = {}
    for path in WORKFLOWS_ROOT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imports = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        imports_by_file[path.name] = imports
    legacy_consumers = {
        filename
        for filename, imports in imports_by_file.items()
        if any(
            name.startswith("teaching_learning.workflows.legacy") for name in imports
        )
    }
    assert legacy_consumers == {"jobs.py"}
    assert not any(
        name.startswith("teaching_learning.workflows.teacher")
        for name in _absolute_imports("student")
    )


@pytest.mark.parametrize(
    "retired_module",
    [
        "teaching_learning.knowledge.ingestion_graph",
        "teaching_learning.workflows.runner",
        "teaching_learning.workflows.research_graph",
        "teaching_learning.workflows.understanding_graph",
        "teaching_learning.workflows.parent_graph",
        "teaching_learning.workflows.student_graph",
        "teaching_learning.workflows.student_nodes",
        "teaching_learning.workflows.student_state",
        "teaching_learning.workflows.teacher_graph",
        "teaching_learning.workflows.teacher_nodes",
        "teaching_learning.workflows.teacher_state",
        "teaching_learning.workflows.llm_generators",
    ],
)
def test_retired_compatibility_modules_are_absent(retired_module: str) -> None:
    assert importlib.util.find_spec(retired_module) is None


class RecordingRunner:
    async def invoke(
        self,
        *,
        profile: dict[str, object],
        task_input: dict[str, object],
        thread_id: str,
    ) -> object:
        return {"profile": profile, "task_input": task_input, "thread_id": thread_id}

    async def resume(
        self,
        resume_payload: dict[str, object],
        *,
        thread_id: str,
        role: str | None = None,
        architecture_version: int | None = None,
    ) -> object:
        return {
            "resume_payload": resume_payload,
            "thread_id": thread_id,
            "role": role,
            "architecture_version": architecture_version,
        }


async def test_common_delivery_adapter_is_role_neutral() -> None:
    result = await run_workflow_delivery(
        RecordingRunner(),
        profile={"role": "teacher"},
        task_input={"task_type": "lesson_plan"},
        thread_id="thread-1",
    )

    assert result == {
        "profile": {"role": "teacher"},
        "task_input": {"task_type": "lesson_plan"},
        "thread_id": "thread-1",
    }


def test_common_outbox_adapter_publishes_each_item_once() -> None:
    published: list[int] = []
    marked: list[int] = []

    sent = publish_outbox_batch(
        [1, 2, 3],
        publish=published.append,
        mark_published=marked.append,
    )

    assert sent == 3
    assert published == [1, 2, 3]
    assert marked == [1, 2, 3]


def test_runtime_is_the_only_architecture_and_role_selection_seam() -> None:
    runtime = WorkflowRuntime(
        legacy_factory=lambda _checkpointer: "legacy",
        teacher_factory=lambda _checkpointer: "teacher-v2",
        student_factory=lambda _checkpointer: "student-v2",
    )
    compiled = runtime.compile(object())

    assert compiled.graph("teacher", 2) == "teacher-v2"
    assert compiled.graph("student", 2) == "student-v2"
    assert compiled.graph("teacher", 1) == "legacy"
    assert compiled.graph(None, None) == "legacy"

    with pytest.raises(ValueError, match="invalid_role_task"):
        compiled.graph("admin", 2)


def test_runtime_rejects_partial_role_factory_configuration() -> None:
    with pytest.raises(ValueError, match="role_graph_factories_incomplete"):
        WorkflowRuntime(teacher_factory=lambda _checkpointer: object())


def test_legacy_and_v2_teacher_runtime_share_real_llm_generator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = object()
    generator = object()
    settings = type("SettingsStub", (), {"fake_providers": False})()
    monkeypatch.setattr(jobs, "chat_provider", lambda _settings: provider)
    monkeypatch.setattr(
        jobs, "make_teacher_content_generator", lambda value: generator
    )

    selected, llm_invoked = jobs._teacher_generation_runtime(settings)

    assert selected is generator
    assert llm_invoked is True
