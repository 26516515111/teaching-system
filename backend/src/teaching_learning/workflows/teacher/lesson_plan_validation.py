"""Deterministic semantic validation for parsed lesson plans."""

from dataclasses import dataclass

from teaching_learning.workflows.content_models import TeacherMaterialContent


@dataclass(frozen=True)
class FormatReport:
    valid: bool
    issues: tuple[str, ...] = ()


class LessonPlanValidator:
    def validate(
        self,
        plan: TeacherMaterialContent,
        *,
        options: dict[str, str] | None = None,
        evidence: list[dict[str, object]] | None = None,
    ) -> FormatReport:
        issues: list[str] = []
        headings = {section.heading.lower() for section in plan.lesson.sections}
        for stage in ("engage", "explore", "explain", "elaborate", "evaluate"):
            if not any(stage in heading for heading in headings):
                issues.append(f"missing_5e_stage:{stage}")
        evidence_ids = {str(item.get("evidence_id")) for item in (evidence or [])}
        cited = {
            citation
            for section in plan.lesson.sections
            for citation in section.citations
        }
        if evidence_ids and not cited.issubset(evidence_ids):
            issues.append("unknown_evidence_reference")
        return FormatReport(not issues, tuple(issues))
