from decimal import Decimal

import pytest
from pydantic import ValidationError

from teaching_learning.assessments.schemas import (
    CriterionScore,
    RubricEvidence,
    RubricScore,
)
from teaching_learning.assessments.scoring import (
    AnswerScore,
    ScoreResult,
    aggregate_weaknesses,
    score_objective,
    validate_rubric_score,
)


def test_objective_answer_is_scored_without_model() -> None:
    score = score_objective(answer="B", expected="B", max_score=5)

    assert score == ScoreResult(score=Decimal("5"), method="rule", reason="答案匹配")


def test_objective_answer_mismatch_has_stable_zero_result() -> None:
    score = score_objective(answer="b", expected="B", max_score=5)

    assert score == ScoreResult(score=Decimal("0"), method="rule", reason="答案不匹配")


def test_objective_answer_trims_outer_whitespace_only() -> None:
    assert score_objective(
        answer=" B ", expected="B", max_score="2.5"
    ).score == Decimal("2.5")
    assert score_objective(answer="B C", expected="BC", max_score=2).score == 0


@pytest.mark.parametrize(
    ("answer", "expected", "max_score"),
    [
        ("", "B", 5),
        ("   ", "B", 5),
        (1, "B", 5),
        ("B", "", 5),
        ("B", "B", 0),
        ("B", "B", -1),
        ("B", "B", "NaN"),
        ("B", "B", "Infinity"),
    ],
)
def test_objective_scoring_rejects_invalid_boundaries(
    answer: object, expected: object, max_score: object
) -> None:
    with pytest.raises(ValueError):
        score_objective(answer=answer, expected=expected, max_score=max_score)


def valid_rubric_score() -> RubricScore:
    return RubricScore(
        criteria=[
            CriterionScore(
                criterion="reasoning",
                score=Decimal("2"),
                max_score=Decimal("3"),
                reason="推导缺少一个中间步骤",
                evidence=[
                    RubricEvidence(reference="answer:1-12", quote="由 F=ma 可知加速度")
                ],
            ),
            CriterionScore(
                criterion="conclusion",
                score=Decimal("2"),
                max_score=Decimal("2"),
                reason="结论正确",
                evidence=[RubricEvidence(reference="answer:13-18", quote="a=2")],
            ),
        ],
        reason="推导基本正确",
    )


def test_subjective_rubric_requires_complete_traceable_criteria() -> None:
    result = validate_rubric_score(
        valid_rubric_score(),
        expected_criteria={"reasoning": Decimal("3"), "conclusion": Decimal("2")},
        max_score=Decimal("5"),
    )

    assert result.score == Decimal("4")
    assert result.method == "rubric"
    assert result.reason == "推导基本正确"


def test_subjective_rubric_evidence_must_trace_exact_submitted_answer() -> None:
    with pytest.raises(ValueError, match="evidence"):
        validate_rubric_score(
            valid_rubric_score(),
            expected_criteria={
                "reasoning": Decimal("3"),
                "conclusion": Decimal("2"),
            },
            max_score=Decimal("5"),
            answer="different submitted text",
        )


@pytest.mark.parametrize(
    "criteria",
    [
        [
            CriterionScore(
                criterion="reasoning",
                score=2,
                max_score=3,
                reason="ok",
                evidence=[RubricEvidence(reference="answer:0-4", quote="text")],
            )
        ],
        [
            CriterionScore(
                criterion="reasoning",
                score=2,
                max_score=3,
                reason="ok",
                evidence=[RubricEvidence(reference="answer:0-4", quote="text")],
            ),
            CriterionScore(
                criterion="reasoning",
                score=1,
                max_score=3,
                reason="duplicate",
                evidence=[RubricEvidence(reference="answer:0-4", quote="text")],
            ),
        ],
        [
            CriterionScore(
                criterion="reasoning",
                score=2,
                max_score=4,
                reason="wrong maximum",
                evidence=[RubricEvidence(reference="answer:0-4", quote="text")],
            ),
            CriterionScore(
                criterion="conclusion",
                score=2,
                max_score=2,
                reason="ok",
                evidence=[RubricEvidence(reference="answer:0-4", quote="text")],
            ),
        ],
    ],
)
def test_subjective_rubric_rejects_missing_duplicate_or_mismatched_criteria(
    criteria: list[CriterionScore],
) -> None:
    rubric = RubricScore(criteria=criteria, reason="invalid")

    with pytest.raises(ValueError):
        validate_rubric_score(
            rubric,
            expected_criteria={
                "reasoning": Decimal("3"),
                "conclusion": Decimal("2"),
            },
            max_score=Decimal("5"),
        )


def test_rubric_schema_rejects_score_over_maximum_and_untraceable_evidence() -> None:
    with pytest.raises(ValidationError):
        CriterionScore(
            criterion="reasoning",
            score=4,
            max_score=3,
            reason="too high",
            evidence=[RubricEvidence(reference="answer:0-4", quote="text")],
        )
    with pytest.raises(ValidationError):
        RubricEvidence(reference="   ", quote="text")
    with pytest.raises(ValidationError):
        RubricEvidence(reference="source:1-2", quote="text")
    with pytest.raises(ValidationError):
        CriterionScore(
            criterion="reasoning",
            score=2,
            max_score=3,
            reason="no evidence",
            evidence=[],
        )


def test_weaknesses_aggregate_by_knowledge_point_and_sort_deterministically() -> None:
    weaknesses = aggregate_weaknesses(
        [
            AnswerScore("vectors", Decimal("1"), Decimal("4")),
            AnswerScore("algebra", Decimal("0"), Decimal("2")),
            AnswerScore("vectors", Decimal("2"), Decimal("2")),
            AnswerScore("ignored", Decimal("0"), Decimal("0")),
        ]
    )

    assert [
        (item.knowledge_point, item.earned, item.possible) for item in weaknesses
    ] == [
        ("algebra", Decimal("0"), Decimal("2")),
        ("vectors", Decimal("3"), Decimal("6")),
    ]
    assert weaknesses[0].remediation == "复习 algebra 并完成针对性练习"


def test_weakness_ratio_at_exact_threshold_is_not_included() -> None:
    assert (
        aggregate_weaknesses([AnswerScore("boundary", Decimal("0.3"), Decimal("0.5"))])
        == []
    )
    below = aggregate_weaknesses(
        [
            AnswerScore(
                "decimal-boundary",
                Decimal("0.599999999999"),
                Decimal("1"),
            )
        ]
    )
    assert [item.knowledge_point for item in below] == ["decimal-boundary"]


@pytest.mark.parametrize(
    "answer",
    [
        AnswerScore("", Decimal("0"), Decimal("1")),
        AnswerScore("topic", Decimal("-1"), Decimal("1")),
        AnswerScore("topic", Decimal("2"), Decimal("1")),
    ],
)
def test_weakness_aggregation_rejects_invalid_score_inputs(answer: AnswerScore) -> None:
    with pytest.raises(ValueError):
        aggregate_weaknesses([answer])
