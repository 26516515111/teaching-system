"""Teacher image, text, and course-material exercise workflow."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, model_validator


class TeacherExerciseState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    actor_id: UUID
    source_type: Literal["image", "text", "course_material"]
    image_uri: str | None = None
    image_name: str | None = None
    image_mime_type: str | None = None
    question_text: str | None = None
    teacher_answer: str | None = None
    material_ids: list[UUID] = Field(default_factory=list)
    retrieved_chunks: list[dict[str, object]] = Field(default_factory=list)
    questions: list[dict[str, object]] = Field(default_factory=list)
    student_delivery_mode: Literal["image", "text", "structured"] | None = None
    status: Literal["pending", "completed", "needs_attention"] = "pending"
    error_code: str | None = None

    @model_validator(mode="after")
    def validate_source(self) -> "TeacherExerciseState":
        if self.source_type == "image" and (
            not self.image_uri or not self.teacher_answer
        ):
            raise ValueError("image_question_and_answer_required")
        if self.source_type == "text" and (
            not self.question_text or not self.teacher_answer
        ):
            raise ValueError("text_question_and_answer_required")
        if self.source_type == "course_material" and not self.material_ids:
            raise ValueError("exercise_material_required")
        return self


def route_question_source(
    state: TeacherExerciseState,
) -> Literal["image", "text", "course_material"]:
    return state.source_type


def store_image_question(state: TeacherExerciseState) -> dict[str, object]:
    return {
        "questions": [
            {
                "question_type": "image",
                "image_uri": state.image_uri,
                "image_name": state.image_name,
                "image_mime_type": state.image_mime_type,
                "teacher_answer": state.teacher_answer,
                "created_by": str(state.actor_id),
            }
        ],
        "student_delivery_mode": "image",
        "status": "completed",
    }


def store_text_question(state: TeacherExerciseState) -> dict[str, object]:
    return {
        "questions": [
            {
                "question_type": "text",
                "prompt": state.question_text,
                "teacher_answer": state.teacher_answer,
                "created_by": str(state.actor_id),
            }
        ],
        "student_delivery_mode": "text",
        "status": "completed",
    }


def generate_material_questions(state: TeacherExerciseState) -> dict[str, object]:
    prompt = "Based on selected course materials, explain the central concept."
    return {
        "questions": [
            {
                "question_type": "structured",
                "prompt": prompt,
                "teacher_answer": "Use evidence from the selected course materials.",
                "material_ids": [str(item) for item in state.material_ids],
            }
        ],
        "student_delivery_mode": "structured",
        "status": "completed",
    }


def build_teacher_exercise_graph() -> Any:
    graph = StateGraph(TeacherExerciseState)
    graph.add_node("source", lambda _state: {})
    graph.add_node("store_image_question", store_image_question)
    graph.add_node("store_text_question", store_text_question)
    graph.add_node("generate_material_questions", generate_material_questions)
    graph.add_edge(START, "source")
    graph.add_conditional_edges(
        "source",
        route_question_source,
        {
            "image": "store_image_question",
            "text": "store_text_question",
            "course_material": "generate_material_questions",
        },
    )
    graph.add_edge("store_image_question", END)
    graph.add_edge("store_text_question", END)
    graph.add_edge("generate_material_questions", END)
    return graph.compile()
