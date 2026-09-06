"""RBT mappings shared by Question Agent prompts and deterministic validation."""

RBT_LEVELS = ("Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create")
RBT_BY_DIFFICULTY = {
    "easy": {"objective": ("Remember", "Understand"), "subjective": ("Understand",)},
    "medium": {"objective": ("Apply", "Analyze"), "subjective": ("Apply", "Analyze")},
    "hard": {
        "objective": ("Analyze", "Evaluate"),
        "subjective": ("Evaluate", "Create"),
    },
}


def allowed_bloom_levels(difficulty: str, exercise_type: str) -> tuple[str, ...]:
    try:
        return RBT_BY_DIFFICULTY[difficulty][exercise_type]
    except KeyError as error:
        raise ValueError("invalid_difficulty_or_exercise_type") from error
