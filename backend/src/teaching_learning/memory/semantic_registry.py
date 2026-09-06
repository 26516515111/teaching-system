"""Allow-list of semantic profile keys and values."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SemanticDefinition:
    scopes: frozenset[str]
    values: frozenset[str]


SEMANTIC_REGISTRY = {
    "output.lesson_plan.verbosity": SemanticDefinition(
        scopes=frozenset({"lesson_plan", "teacher_prep"}),
        values=frozenset({"concise", "detailed"}),
    ),
    "output.exercise.difficulty": SemanticDefinition(
        scopes=frozenset({"teacher_exercise", "self_exercise"}),
        values=frozenset({"easy", "medium", "hard"}),
    ),
    # Review-material generation is a first-class student workflow.  Without
    # a semantic key scoped to it, a positive review could only create an
    # episodic record and could never produce a student profile label.
    "output.review_material.verbosity": SemanticDefinition(
        scopes=frozenset({"review_material"}),
        values=frozenset({"concise", "detailed"}),
    ),
}
