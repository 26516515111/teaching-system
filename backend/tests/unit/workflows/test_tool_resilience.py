import pytest

from teaching_learning.workflows.common.tools.resilience import ToolCircuitBreaker


@pytest.mark.asyncio
async def test_tool_circuit_isolated_by_server_key_and_recovers() -> None:
    now = 0.0
    breaker = ToolCircuitBreaker(
        failure_threshold=1, recovery_seconds=60, clock=lambda: now
    )

    async def fail() -> None:
        raise TimeoutError("offline")

    assert (await breaker.call("plan:rag:course-a", fail))["error"] == "tool_failed"
    assert (await breaker.call("plan:rag:course-a", fail))[
        "error"
    ] == "tool_circuit_open"

    async def succeed() -> str:
        return "ok"

    assert await breaker.call("plan:rag:course-b", succeed) == "ok"
    now = 61.0
    assert await breaker.call("plan:rag:course-a", succeed) == "ok"
