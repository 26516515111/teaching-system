from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from teaching_learning.workflows.common.contracts.exercises import ExerciseDraft
from teaching_learning.workflows.exercise_generation import ChatExerciseGenerator


class RepairAwareExerciseProvider:
    def __init__(self) -> None:
        self.calls: list[Sequence[Mapping[str, str]]] = []

    async def ainvoke(self, messages: Sequence[Mapping[str, str]]) -> str:
        self.calls.append(messages)
        if len(self.calls) == 1:
            return _legacy_alias_response()
        repair = messages[-1]["content"]
        required_fields = (
            "exercise_type",
            "prompt",
            "knowledge_point",
            "max_score",
        )
        if all(field in repair for field in required_fields) and "2" in repair:
            return json.dumps(
                {
                    "questions": [
                        {
                            "exercise_type": "objective",
                            "prompt": "Which statement is correct?",
                            "options": ["A", "B"],
                            "standard_answer": "A",
                            "knowledge_point": "USART",
                            "max_score": 5,
                        },
                        {
                            "exercise_type": "subjective",
                            "prompt": "Explain the receive interrupt.",
                            "standard_answer": "RXNE signals received data.",
                            "rubric": {"criteria": ["RXNE", "interrupt"]},
                            "knowledge_point": "USART",
                            "max_score": 10,
                        },
                    ]
                }
            )
        return _legacy_alias_response()


def _legacy_alias_response() -> str:
    return json.dumps(
        {
            "questions": [
                {
                    "type": "objective",
                    "question": "Which statement is correct?",
                    "options": ["A", "B"],
                    "answer": "A",
                }
            ]
        }
    )


async def test_exercise_repair_prompt_supplies_the_exact_output_contract() -> None:
    provider = RepairAwareExerciseProvider()
    generator = ChatExerciseGenerator(provider)

    result = await generator(
        context_chunks=[{"heading": "lesson.pptx #1", "body": "USART RXNE"}],
        question_types=["objective", "subjective"],
        difficulty="medium",
        question_count=2,
    )

    assert [item.exercise_type for item in result] == ["objective", "subjective"]
    assert len(provider.calls) == 2


def test_objective_letter_answer_is_normalized_to_full_option() -> None:
    draft = ExerciseDraft(
        exercise_type="objective",
        prompt="选择正确答案",
        options=["A. 正确", "B. 错误"],
        standard_answer="A",
        knowledge_point="测试",
        max_score=5,
    )
    assert draft.standard_answer == "A. 正确"
