"""Deterministic assessment scoring and knowledge-point aggregation."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from teaching_learning.assessments.schemas import RubricScore


@dataclass(frozen=True)
class ScoreResult:
    score: Decimal
    method: Literal["rule", "rubric"]
    reason: str


@dataclass(frozen=True)
class AnswerScore:
    knowledge_point: str
    earned: Decimal
    possible: Decimal


@dataclass(frozen=True)
class WeaknessDraft:
    knowledge_point: str
    earned: Decimal
    possible: Decimal
    score_ratio: Decimal
    remediation: str


def _positive_decimal(value: object, *, field: str) -> Decimal:
    try:
        decimal = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"{field} must be a positive finite decimal") from error
    if not decimal.is_finite() or decimal <= 0:
        raise ValueError(f"{field} must be a positive finite decimal")
    return decimal


def _required_answer(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-blank string")
    return value.strip()


def score_objective(
    *, answer: object, expected: object, max_score: object
) -> ScoreResult:
    """Score an objective response by exact, case-sensitive string equality."""

    submitted = _required_answer(answer, field="answer")
    standard = _required_answer(expected, field="expected")
    possible = _positive_decimal(max_score, field="max_score")
    if submitted == standard:
        return ScoreResult(possible, "rule", "答案匹配")
    return ScoreResult(Decimal("0"), "rule", "答案不匹配")


def validate_rubric_score(
    score: RubricScore,
    *,
    expected_criteria: dict[str, Decimal],
    max_score: Decimal,
    answer: str | None = None,
) -> ScoreResult:
    """Bind a strict provider score to the exact persisted exercise rubric."""

    exercise_max = _positive_decimal(max_score, field="max_score")
    if not expected_criteria:
        raise ValueError("rubric criteria must not be empty")
    expected = {
        name: _positive_decimal(possible, field=f"criterion {name}")
        for name, possible in expected_criteria.items()
        if name.strip()
    }
    if (
        len(expected) != len(expected_criteria)
        or sum(expected.values()) != exercise_max
    ):
        raise ValueError("exercise rubric does not match maximum score")
    actual_names = [criterion.criterion for criterion in score.criteria]
    if len(actual_names) != len(set(actual_names)) or set(actual_names) != set(
        expected
    ):
        raise ValueError("rubric criteria do not exactly match exercise")
    for criterion in score.criteria:
        if criterion.max_score != expected[criterion.criterion]:
            raise ValueError("criterion maximum does not match exercise")
        if answer is not None:
            for evidence in criterion.evidence:
                offsets = evidence.reference.removeprefix("answer:").split("-")
                start, end = (int(offset) for offset in offsets)
                if (
                    start < 0
                    or end <= start
                    or end > len(answer)
                    or answer[start:end] != evidence.quote
                ):
                    raise ValueError("rubric evidence is not traceable to answer")
    earned = sum((criterion.score for criterion in score.criteria), Decimal("0"))
    if earned > exercise_max:
        raise ValueError("rubric score exceeds exercise maximum")
    return ScoreResult(earned, "rubric", score.reason)


def aggregate_weaknesses(answers: list[AnswerScore]) -> list[WeaknessDraft]:
    """Aggregate scores by knowledge point and return ratios strictly below 0.6."""

    totals: dict[str, tuple[Decimal, Decimal]] = {}
    for answer in answers:
        point = answer.knowledge_point.strip()
        if not point:
            raise ValueError("knowledge point must not be blank")
        if (
            not answer.earned.is_finite()
            or not answer.possible.is_finite()
            or answer.earned < 0
            or answer.possible < 0
            or answer.earned > answer.possible
        ):
            raise ValueError("answer score is outside its valid range")
        earned, possible = totals.get(point, (Decimal("0"), Decimal("0")))
        totals[point] = (earned + answer.earned, possible + answer.possible)

    weaknesses: list[WeaknessDraft] = []
    for point in sorted(totals):
        earned, possible = totals[point]
        if possible == 0:
            continue
        ratio = earned / possible
        if ratio < Decimal("0.6"):
            weaknesses.append(
                WeaknessDraft(
                    knowledge_point=point,
                    earned=earned,
                    possible=possible,
                    score_ratio=ratio,
                    remediation=f"复习 {point} 并完成针对性练习",
                )
            )
    return weaknesses
