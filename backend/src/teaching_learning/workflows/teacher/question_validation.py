"""Deterministic business validation for parsed generated question sets."""

from dataclasses import dataclass

from .question_agent import GeneratedExerciseSet
from .question_constraints import allowed_bloom_levels


@dataclass(frozen=True)
class QuestionFormatReport:
    valid: bool
    issues: tuple[str, ...] = ()


class QuestionSetValidator:
    def validate(
        self,
        question_set: GeneratedExerciseSet,
        *,
        question_count: int,
        question_types: list[str],
        difficulty: str,
        evidence: list[dict[str, object]],
    ) -> QuestionFormatReport:
        issues: list[str] = []
        if len(question_set.questions) != question_count:
            issues.append("question_count_mismatch")
        evidence_ids = {str(item.get("evidence_id")) for item in evidence}
        for question in question_set.questions:
            if question.exercise_type not in question_types:
                issues.append("question_type_mismatch")
            if question.bloom_level not in allowed_bloom_levels(
                difficulty, question.exercise_type
            ):
                issues.append("bloom_level_mismatch")
            if not question.evidence_ids or not set(question.evidence_ids).issubset(
                evidence_ids
            ):
                issues.append("invalid_evidence_reference")
        return QuestionFormatReport(not issues, tuple(dict.fromkeys(issues)))
