"""Input contract helpers for the future self-exercise capability."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from teaching_learning.memory.prompt_context import MemoryPromptContext
from teaching_learning.memory.schemas import RetrievedEpisode, SemanticSnapshot
from teaching_learning.workflows.common.contracts.events import ResumeEvent
from teaching_learning.workflows.common.contracts.exercises import (
    CourseContextLoader,
    ExerciseDraft,
    ExerciseSetStore,
    QuestionGenerator,
)
from teaching_learning.workflows.student.scoring_graph import ScoredAttemptResult
from teaching_learning.workflows.student.wrong_book_graph import (
    WrongQuestionSaver,
    build_wrong_book_graph,
)


class SelfExerciseConfig(BaseModel):
    """Options shared by every self-exercise question type."""

    model_config = ConfigDict(extra="forbid")

    material_ids: list[UUID] = Field(default_factory=list)
    knowledge_point_ids: list[UUID] = Field(default_factory=list)
    question_types: list[str] = Field(default_factory=list)
    difficulty: str = "medium"
    question_count: int = Field(default=10, ge=1, le=100)

    @model_validator(mode="after")
    def require_learning_context(self) -> "SelfExerciseConfig":
        if not self.material_ids and not self.knowledge_point_ids:
            raise ValueError("exercise_context_required")
        return self


def route_exercise_context(
    config: SelfExerciseConfig,
) -> Literal["build_context", "input_error"]:
    """Expose the one configuration branch used by the eventual capability."""

    return (
        "build_context"
        if config.material_ids or config.knowledge_point_ids
        else "input_error"
    )


class SelfExerciseState(SelfExerciseConfig):
    """自主习题状态：检索、生成、持久化、评分和错题选择跨 checkpoint 保存。"""

    thread_id: str
    task_id: UUID
    course_id: UUID
    actor_id: UUID
    version_id: UUID | None = None
    task_input: dict[str, object] = Field(default_factory=dict)
    user_memory_context: dict[str, object] = Field(default_factory=dict)
    retrieved_episode_context: list[dict[str, object]] = Field(default_factory=list)
    guidance: list[str] = Field(default_factory=list)
    context_chunks: list[dict[str, object]] = Field(default_factory=list)
    evidence_snapshot: list[dict[str, object]] = Field(default_factory=list)
    tool_audit: list[dict[str, object]] = Field(default_factory=list)
    prompt_messages: list[dict[str, object]] = Field(default_factory=list)
    question_drafts: list[dict[str, object]] = Field(default_factory=list)
    questions: list[dict[str, object]] = Field(default_factory=list)
    answers: dict[str, str] = Field(default_factory=dict)
    score: dict[str, object] | None = None
    wrong_question_ids: list[UUID] = Field(default_factory=list)
    selected_wrong_question_ids: list[UUID] = Field(default_factory=list)
    saved_wrong_question_ids: list[UUID] = Field(default_factory=list)
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal["pending", "waiting", "completed", "failed"] = "pending"
    generation_attempts: int = 0
    error_code: str | None = None


def wait_for_attempt(state: SelfExerciseState) -> dict[str, object]:
    # 生成题目持久化成功后才允许暂停；version_id 是后续评分恢复的并发令牌。
    if state.version_id is None:
        return {"status": "failed"}
    # 恢复只接受同线程、任务、版本、学生且未消费的评分事件；输出错题 ID。
    raw = interrupt(
        {
            "kind": "self_exercise_attempt_required",
            "thread_id": state.thread_id,
            "task_id": str(state.task_id),
            "version_id": str(state.version_id),
        }
    )
    event = ResumeEvent.model_validate(raw)
    if not event.matches(
        thread_id=state.thread_id,
        task_id=state.task_id,
        version_id=state.version_id,
        actor_id=state.actor_id,
        event_type="attempt_scored",
        processed_event_ids=state.processed_event_ids,
    ):
        return {"status": "waiting"}
    try:
        result = ScoredAttemptResult.model_validate(event.payload)
    except ValueError:
        return {"status": "waiting"}
    return {
        "score": {
            "attempt_id": str(result.attempt_id),
            "error_rate": float(result.error_rate),
        },
        "wrong_question_ids": result.wrong_question_ids,
        "processed_event_ids": [*state.processed_event_ids, event.event_id],
        "status": "completed",
    }


def route_self_wrong(
    state: SelfExerciseState,
) -> Literal["decision", "complete"]:
    # 输入服务端评分错题，输出选择/完成路由；有错题时下一跳等待学生决策。
    return "decision" if state.wrong_question_ids else "complete"


def await_self_wrong_selection(state: SelfExerciseState) -> dict[str, object]:
    # 输入评分错题集合，输出经过身份/版本/子集校验的选择；下一跳写入错题本。
    if state.version_id is None:
        return {"status": "failed"}
    raw = interrupt(
        {
            "kind": "wrong_book_selection_required",
            "thread_id": state.thread_id,
            "task_id": str(state.task_id),
            "version_id": str(state.version_id),
            "wrong_question_ids": [str(item) for item in state.wrong_question_ids],
        }
    )
    event = ResumeEvent.model_validate(raw)
    if not event.matches(
        thread_id=state.thread_id,
        task_id=state.task_id,
        version_id=state.version_id,
        actor_id=state.actor_id,
        event_type="wrong_book_selection",
        processed_event_ids=state.processed_event_ids,
    ):
        return {"status": "waiting"}
    selection = event.payload.get("selected_wrong_question_ids", [])
    if not isinstance(selection, list):
        return {"status": "waiting"}
    selected = [UUID(str(item)) for item in selection]
    if not set(selected).issubset(set(state.wrong_question_ids)):
        return {"status": "waiting"}
    return {
        "selected_wrong_question_ids": selected,
        "saved_wrong_question_ids": selected,
        "processed_event_ids": [*state.processed_event_ids, event.event_id],
        "status": "completed",
    }


def complete_self_exercise(_state: SelfExerciseState) -> dict[str, object]:
    return {"status": "completed"}


def build_self_exercise_graph(
    *,
    context_loader: CourseContextLoader,
    question_generator: QuestionGenerator,
    exercise_store: ExerciseSetStore,
    wrong_question_saver: WrongQuestionSaver,
) -> Any:
    wrong_book_graph = build_wrong_book_graph(wrong_question_saver)

    async def exercise_agent(state: SelfExerciseState) -> dict[str, object]:
        """Retrieve authorized course context and generate raw exercise drafts."""

        # RAG is an Agent-owned tool operation; it is intentionally not exposed
        # as a separate graph node.
        context_chunks = await context_loader(
            course_id=state.course_id,
            material_ids=state.material_ids,
            knowledge_point_ids=state.knowledge_point_ids,
        )

        if not context_chunks:
            return {
                "status": "failed",
                "error_code": "course_evidence_not_found",
                "generation_attempts": state.generation_attempts + 1,
            }
        context_chunks = [
            (
                {
                    **chunk,
                    "evidence_id": str(chunk.get("evidence_id") or f"ev-{index + 1}"),
                }
            )
            for index, chunk in enumerate(context_chunks)
        ]
        prompt_messages = [
            {
                "role": "system",
                "content": (
                    "你是学生自主练习 Agent。先调用 RAG 工具，"
                    "再仅依据授权课程证据命题。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"题型：{state.question_types}; 难度：{state.difficulty}; "
                    f"题量：{state.question_count}; 课程证据：{context_chunks}"
                ),
            },
        ]

        memory_context = MemoryPromptContext(max_chars=16_384).render(
            task_input=state.task_input,
            snapshot=SemanticSnapshot.from_state(state.user_memory_context),
            episodes=RetrievedEpisode.from_state_list(state.retrieved_episode_context),
        )
        drafts = await question_generator(
            context_chunks=context_chunks,
            question_types=state.question_types,
            difficulty=state.difficulty,
            question_count=state.question_count,
            memory_context=memory_context,
        )
        return {
            "context_chunks": context_chunks,
            "evidence_snapshot": context_chunks,
            "tool_audit": [
                {"tool_name": "course_rag_tool", "result_count": len(context_chunks)}
            ],
            "prompt_messages": prompt_messages,
            "question_drafts": [
                draft.model_dump(mode="json")
                if isinstance(draft, ExerciseDraft)
                else dict(draft)
                for draft in drafts
            ],
            "generation_attempts": state.generation_attempts + 1,
            "status": "pending",
            "error_code": None,
        }

    async def validate_exercise_format(state: SelfExerciseState) -> dict[str, object]:
        """Validate the agent contract before any exercise is persisted."""

        try:
            drafts = [
                ExerciseDraft.model_validate(item) for item in state.question_drafts
            ]
            evidence_ids = {
                str(item.get("evidence_id")) for item in state.evidence_snapshot
            }
            prompts = [" ".join(item.prompt.split()) for item in drafts]
            if len(drafts) != state.question_count:
                raise ValueError("question_count_mismatch")
            if any(
                state.question_types and item.exercise_type not in state.question_types
                for item in drafts
            ):
                raise ValueError("question_type_mismatch")
            if any(
                len(item.evidence_ids) == 0
                or not set(item.evidence_ids).issubset(evidence_ids)
                for item in drafts
            ):
                # Bind legacy deterministic output to server-owned evidence IDs.
                if evidence_ids:
                    drafts = [
                        item.model_copy(
                            update={"evidence_ids": [next(iter(evidence_ids))]}
                        )
                        for item in drafts
                    ]
                else:
                    raise ValueError("invalid_evidence_reference")
            if len(set(prompts)) != len(prompts):
                raise ValueError("duplicate_question_prompt")
        except Exception as error:
            return {
                "status": "failed",
                "error_code": str(error) or "exercise_format_invalid",
            }
        return {
            "question_drafts": [item.model_dump(mode="json") for item in drafts],
            "status": "pending",
            "error_code": None,
        }

    def route_validation(
        state: SelfExerciseState,
    ) -> Literal["persist", "retry", "fail"]:
        if state.status != "failed":
            return "persist"
        return "retry" if state.generation_attempts < 2 else "fail"

    async def finalize_questions_and_persist(
        state: SelfExerciseState,
    ) -> dict[str, object]:
        """Persist the validated final question set and expose its version."""

        drafts = [ExerciseDraft.model_validate(item) for item in state.question_drafts]
        persisted = await exercise_store.persist_generated_set(
            task_id=state.task_id,
            course_id=state.course_id,
            questions=drafts,
        )
        return {
            "version_id": persisted.version_id,
            "questions": [
                question.model_dump(mode="json") for question in persisted.questions
            ],
            "status": "waiting",
        }

    async def select_and_save_wrong_questions(
        state: SelfExerciseState,
    ) -> dict[str, object]:
        # 输入恢复事件中的学生选择；输出真正写入错题本的 ID；下一跳结束自主习题图。
        selection = await_self_wrong_selection(state)
        selected = selection.get("selected_wrong_question_ids")
        if not isinstance(selected, list):
            return selection
        saved = await wrong_book_graph.ainvoke(
            {
                "actor_id": state.actor_id,
                "task_id": state.task_id,
                "wrong_question_ids": state.wrong_question_ids,
                "selection": (
                    "all"
                    if set(selected) == set(state.wrong_question_ids)
                    else "partial"
                    if selected
                    else "none"
                ),
                "selected_wrong_question_ids": selected,
            }
        )
        return {
            **selection,
            "saved_wrong_question_ids": saved["saved_wrong_question_ids"],
        }

    graph = StateGraph(SelfExerciseState)
    graph.add_node("exercise_agent", exercise_agent)
    graph.add_node("validate_exercise_format", validate_exercise_format)
    graph.add_node("finalize_questions_and_persist", finalize_questions_and_persist)
    graph.add_node(
        "fail_exercise_generation",
        lambda state: {
            "status": "failed",
            "error_code": state.error_code or "exercise_format_invalid",
        },
    )
    graph.add_node(
        "complete_self_exercise",
        complete_self_exercise,  # type: ignore[arg-type]
    )
    graph.add_edge(START, "exercise_agent")
    graph.add_edge("exercise_agent", "validate_exercise_format")
    graph.add_conditional_edges(
        "validate_exercise_format",
        route_validation,
        {
            "persist": "finalize_questions_and_persist",
            "retry": "exercise_agent",
            "fail": "fail_exercise_generation",
        },
    )
    # 自主练习的生成线程只负责检索、生成和持久化题目；作答由课程作业区
    # 另行承载，避免生成任务被 interrupt 阻塞在“等待作答”。
    graph.add_edge("finalize_questions_and_persist", "complete_self_exercise")
    graph.add_edge("complete_self_exercise", END)
    graph.add_edge("fail_exercise_generation", END)
    return graph.compile()
