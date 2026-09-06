"""Offline, repeatable performance and contract evaluation for project agents.

The suite deliberately uses the repository's deterministic provider and validators.
It measures implementation contracts and local latency; it does not claim to measure
the semantic quality, cost, or throughput of a remote LLM.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from teaching_learning.workflows.common.contracts.exercises import ExerciseDraft  # noqa: E402
from teaching_learning.workflows.content_models import (  # noqa: E402
    LessonSection,
    TeacherMaterialContent,
)  # noqa: E402
from teaching_learning.workflows.student.review_agent import (  # noqa: E402
    deterministic_review_generator,
)
from teaching_learning.workflows.teacher.lesson_plan_validation import (  # noqa: E402
    LessonPlanValidator,
)
from teaching_learning.workflows.teacher.question_agent import GeneratedExerciseSet  # noqa: E402
from teaching_learning.workflows.teacher.question_validation import (  # noqa: E402
    QuestionSetValidator,
)


@dataclass(frozen=True)
class CaseResult:
    suite: str
    case_id: str
    passed: bool
    latency_ms: float
    metrics: dict[str, float]
    issues: tuple[str, ...] = ()


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((percentile / 100) * (len(ordered) - 1)))
    return ordered[index]


async def _student_case(case: dict[str, Any], repetitions: int) -> CaseResult:
    payload = {"learning_goal": case["learning_goal"], "evidence": case["evidence"]}
    latencies: list[float] = []
    first = None
    for _ in range(repetitions):
        started = time.perf_counter()
        result = await deterministic_review_generator(**payload)
        latencies.append((time.perf_counter() - started) * 1000)
        first = result if first is None else first
    second = await deterministic_review_generator(**payload)
    expected = int(case["expected_section_count"])
    actual = len(first.sections) if first is not None else 0
    evidence_count = len(case["evidence"])
    grounding = actual / evidence_count if evidence_count else (1.0 if actual == 0 else 0.0)
    issues: list[str] = []
    if first != second:
        issues.append("nondeterministic_output")
    if actual != expected:
        issues.append("section_count_mismatch")
    return CaseResult(
        "student_review", case["id"], not issues,
        statistics.mean(latencies),
        {"schema_valid": 1.0, "deterministic": float(first == second), "grounding": grounding},
        tuple(issues),
    )


def _lesson_plan(case: dict[str, Any]) -> TeacherMaterialContent:
    evidence_id = case["evidence_ids"][0]
    sections = [LessonSection(heading=h, body=f"{h}阶段内容", objectives=["理解课程目标"], citations=[evidence_id]) for h in case["headings"]]
    return TeacherMaterialContent(
        audience="teacher", title="离线评测教案", objectives=["理解课程目标"],
        lesson={"sections": sections},
        slides=[{"title": "课程", "bullets": ["课程要点"], "speaker_notes": "讲解", "lesson_section": sections[0].heading, "citations": [evidence_id]}],
        citations=[{"id": evidence_id, "source": "评测资料", "locator": "case"}],
    )


def _question_set(case: dict[str, Any]) -> GeneratedExerciseSet:
    question = ExerciseDraft(
        exercise_type="objective", prompt="下列哪项符合题干？", options=["正确", "错误"],
        standard_answer="正确", knowledge_point="评测知识点", max_score=10,
        bloom_level=case["bloom_level"], evidence_ids=case["evidence_ids"],
    )
    return GeneratedExerciseSet(questions=[question])


def _sync_case(suite: str, case: dict[str, Any]) -> CaseResult:
    started = time.perf_counter()
    authorized_ids = case.get("authorized_evidence_ids", case["evidence_ids"])
    evidence = [{"evidence_id": value} for value in authorized_ids]
    if suite == "lesson_plan":
        report = LessonPlanValidator().validate(_lesson_plan(case), evidence=evidence)
    else:
        report = QuestionSetValidator().validate(
            _question_set(case), question_count=case["question_count"],
            question_types=case["question_types"], difficulty=case["difficulty"], evidence=evidence,
        )
    expected = bool(case["expected_valid"])
    issues = (
        ("unexpected_validity", *report.issues)
        if report.valid != expected
        else ()
    )
    return CaseResult(suite, case["id"], not issues, (time.perf_counter() - started) * 1000,
                      {"contract_valid": float(report.valid == expected), "reported_issues": float(len(report.issues))}, issues)


async def evaluate(cases: dict[str, Any], repetitions: int) -> dict[str, Any]:
    results: list[CaseResult] = []
    results.extend(await asyncio.gather(*(_student_case(c, repetitions) for c in cases["student_review_cases"])))
    for suite in ("lesson_plan", "question"):
        results.extend(_sync_case(suite, c) for c in cases[f"{suite}_cases"])
    latencies = [item.latency_ms for item in results]
    pass_rate = sum(item.passed for item in results) / len(results) if results else 0.0
    thresholds = cases["thresholds"]
    p95 = _percentile(latencies, 95)
    summary = {"total_cases": len(results), "passed_cases": sum(item.passed for item in results),
               "pass_rate": pass_rate, "mean_latency_ms": statistics.mean(latencies) if latencies else 0.0,
               "p95_latency_ms": p95, "thresholds_met": pass_rate >= thresholds["minimum_pass_rate"] and p95 <= thresholds["maximum_p95_ms"]}
    return {"summary": summary, "thresholds": thresholds, "cases": [asdict(item) for item in results]}


def _markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = ["# Agent Evaluation Report", "", f"- Pass rate: **{s['pass_rate']:.1%}** ({s['passed_cases']}/{s['total_cases']})", f"- Mean latency: **{s['mean_latency_ms']:.3f} ms**", f"- P95 latency: **{s['p95_latency_ms']:.3f} ms**", f"- Thresholds met: **{s['thresholds_met']}**", "", "| Suite | Case | Pass | Latency (ms) | Issues |", "|---|---|---:|---:|---|"]
    lines.extend(f"| {c['suite']} | {c['case_id']} | {'PASS' if c['passed'] else 'FAIL'} | {c['latency_ms']:.3f} | {', '.join(c['issues']) or '-'} |" for c in report["cases"])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deterministic offline Agent evaluation")
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("cases.json"))
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).with_name("results"))
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be >= 1")
    report = asyncio.run(evaluate(json.loads(args.cases.read_text(encoding="utf-8")), args.repetitions))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "latest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output_dir / "latest.md").write_text(_markdown(report), encoding="utf-8")
    print(_markdown(report), end="")
    return 0 if report["summary"]["thresholds_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
