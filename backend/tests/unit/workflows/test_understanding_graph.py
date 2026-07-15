import json

import pytest

from teaching_learning.workflows.schemas import CourseChunk, UserSnapshot
from teaching_learning.workflows.understanding_graph import build_understanding_graph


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
    chat = FakeChat([RuntimeError("credential-secret"), RuntimeError("other-secret")])
    result = await build_understanding_graph(chat).ainvoke(valid_state())
    assert len(chat.calls) == 2
    assert result["error_summary"] == "understanding_provider_failed"
    assert "secret" not in str(result)
    assert not any(isinstance(value, Exception) for value in result.values())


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
