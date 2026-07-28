import json

import pytest
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import ValidationError

from teaching_learning.providers.chat import (
    ChatRateLimitError,
    ChatResponseError,
    ChatTimeoutError,
)
from teaching_learning.workflows.common.capabilities.understanding_graph import (
    build_understanding_graph,
)
from teaching_learning.workflows.common.contracts.schemas import (
    CourseChunk,
    UserSnapshot,
)


class FakeChat:
    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = responses
        self.calls: list[list[dict[str, str]]] = []

    async def ainvoke(self, messages):
        self.calls.append([dict(message) for message in messages])
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def valid_state(**updates):
    state = {
        "learning_goal": "Understand Newton's second law",
        "user_snapshot": UserSnapshot(grade="Grade 10", learning_level="foundation"),
        "course_chunks": [
            CourseChunk(text="Force equals mass times acceleration.", source="p. 2")
        ],
        "current_information_required": False,
    }
    state.update(updates)
    return state


def output(*, gaps=None):
    return json.dumps(
        {
            "outline": {
                "title": "Newton's second law",
                "learning_objectives": ["Apply F=ma"],
                "knowledge_points": [
                    {"name": "Force", "description": "A vector interaction"}
                ],
            },
            "gaps": gaps or [],
        }
    )


@pytest.mark.asyncio
async def test_understanding_returns_valid_structured_outline() -> None:
    chat = FakeChat([output()])
    result = await build_understanding_graph(chat).ainvoke(valid_state())
    assert result["outline"].knowledge_points[0].name == "Force"
    assert result["understanding_attempts"] == 1
    assert result["needs_attention"] is False
    assert result["needs_web_research"] is False


@pytest.mark.asyncio
async def test_understanding_derives_context_from_normal_task_input() -> None:
    chat = FakeChat([output()])

    result = await build_understanding_graph(chat).ainvoke(
        {
            "topic": "Newton's second law",
            "source_sections": [
                {"heading": "p. 2", "body": "Force equals mass times acceleration."}
            ],
            "authenticated_profile": {
                "grade": "Grade 10",
                "learning_level": "foundation",
            },
        }
    )

    assert result["needs_attention"] is False
    assert "Force equals mass" in chat.calls[0][1]["content"]


@pytest.mark.asyncio
async def test_understanding_injects_manual_review_feedback() -> None:
    chat = FakeChat([output()])

    await build_understanding_graph(chat).ainvoke(
        valid_state(manual_review_feedback="Keep every equation and retry.")
    )

    assert "Keep every equation and retry." in chat.calls[0][1]["content"]


@pytest.mark.asyncio
async def test_invalid_schema_gets_one_safe_repair_attempt() -> None:
    secret_payload = "raw-secret-payload"
    chat = FakeChat([secret_payload, output()])
    result = await build_understanding_graph(chat).ainvoke(valid_state())
    assert result["understanding_attempts"] == 2
    assert "raw-secret-payload" not in str(chat.calls[1])
    assert "valid JSON" in str(chat.calls[1])


@pytest.mark.asyncio
async def test_two_invalid_outputs_return_safe_attention_state() -> None:
    chat = FakeChat(["raw-secret-one", "raw-secret-two"])
    result = await build_understanding_graph(chat).ainvoke(valid_state())
    assert result["understanding_attempts"] == 2
    assert result["needs_attention"] is True
    assert result["error_summary"] == "understanding_output_invalid"
    assert "raw-secret" not in str(result)
    assert not any("response" in key or "payload" in key for key in result)


@pytest.mark.asyncio
async def test_provider_failures_are_safe_and_bounded() -> None:
    chat = FakeChat(
        [ChatTimeoutError("credential-secret"), ChatTimeoutError("other-secret")]
    )
    result = await build_understanding_graph(chat).ainvoke(valid_state())
    assert len(chat.calls) == 2
    assert result["error_summary"] == "understanding_provider_failed"
    assert "secret" not in str(result)
    assert not any(isinstance(value, Exception) for value in result.values())


@pytest.mark.asyncio
async def test_permanent_chat_failure_is_not_retried() -> None:
    chat = FakeChat([ChatResponseError("chat_provider_error")])
    result = await build_understanding_graph(chat).ainvoke(valid_state())
    assert len(chat.calls) == 1
    assert result["understanding_attempts"] == 1
    assert result["error_summary"] == "understanding_provider_failed"


@pytest.mark.asyncio
async def test_rate_limit_retries_with_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def record_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("asyncio.sleep", record_sleep)
    chat = FakeChat([ChatRateLimitError("chat_rate_limited"), output()])
    result = await build_understanding_graph(chat).ainvoke(valid_state())
    assert result["understanding_attempts"] == 2
    assert sleeps == [0.25]


@pytest.mark.asyncio
async def test_chat_provider_programming_error_propagates() -> None:
    chat = FakeChat([RuntimeError("provider bug")])
    with pytest.raises(RuntimeError, match="provider bug"):
        await build_understanding_graph(chat).ainvoke(valid_state())


@pytest.mark.asyncio
async def test_chat_provider_validation_error_propagates_without_retry() -> None:
    with pytest.raises(ValidationError) as created:
        CourseChunk(text="")
    provider_error = created.value
    chat = FakeChat([provider_error, output()])

    with pytest.raises(ValidationError) as raised:
        await build_understanding_graph(chat).ainvoke(valid_state())

    assert raised.value is provider_error
    assert len(chat.calls) == 1


@pytest.mark.asyncio
async def test_gaps_or_current_information_route_to_research() -> None:
    gap = {
        "knowledge_point": "Current applications",
        "reason": "Course content is incomplete",
        "requires_current_info": False,
    }
    with_gap = await build_understanding_graph(FakeChat([output(gaps=[gap])])).ainvoke(
        valid_state()
    )
    current = await build_understanding_graph(FakeChat([output()])).ainvoke(
        valid_state(current_information_required=True)
    )
    assert with_gap["needs_web_research"] is True
    assert current["needs_web_research"] is True


def test_course_chunk_fields_have_hard_limits() -> None:
    with pytest.raises(ValidationError):
        CourseChunk(text="x" * 50_001)
    with pytest.raises(ValidationError):
        CourseChunk(text="content", source="x" * 501)


@pytest.mark.asyncio
async def test_s3_revalidates_checkpointed_constructed_chunks() -> None:
    serializer = JsonPlusSerializer()
    state = valid_state(
        course_chunks=[CourseChunk.model_construct(text="ok", source="s" * 2_000_000)]
    )
    restored = serializer.loads_typed(serializer.dumps_typed(state))
    chat = FakeChat([output()])

    result = await build_understanding_graph(chat).ainvoke(restored)

    assert chat.calls == []
    assert result["needs_attention"] is True
    assert result["error_summary"] == "understanding_input_invalid"


@pytest.mark.asyncio
async def test_s3_rejects_too_many_chunks_before_chat_call() -> None:
    chat = FakeChat([output()])
    result = await build_understanding_graph(chat).ainvoke(
        valid_state(course_chunks=[CourseChunk(text="x")] * 101)
    )
    assert chat.calls == []
    assert result["needs_attention"] is True
    assert result["error_summary"] == "understanding_input_invalid"


@pytest.mark.asyncio
async def test_s3_rejects_excessive_total_chunk_text_before_chat_call() -> None:
    chat = FakeChat([output()])
    result = await build_understanding_graph(chat).ainvoke(
        valid_state(course_chunks=[CourseChunk(text="x" * 50_000)] * 5)
    )
    assert chat.calls == []
    assert result["needs_attention"] is True
    assert result["error_summary"] == "understanding_input_invalid"


@pytest.mark.asyncio
async def test_s3_total_budget_includes_chunk_sources() -> None:
    chat = FakeChat([output()])
    chunks = [CourseChunk(text="x" * 1_600, source="s" * 500) for _ in range(100)]

    result = await build_understanding_graph(chat).ainvoke(
        valid_state(course_chunks=chunks)
    )

    assert chat.calls == []
    assert result["needs_attention"] is True
    assert result["error_summary"] == "understanding_input_invalid"
