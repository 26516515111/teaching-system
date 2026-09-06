import pytest

from teaching_learning.providers.chat import ChatResponseError, ChatTransientError
from teaching_learning.providers.llm_factory import (
    ChatCircuitOpenError,
    CircuitBreaker,
    ResilientChatProvider,
)


class SequenceProvider:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = iter(outcomes)
        self.calls = 0

    async def ainvoke(self, _messages):  # type: ignore[no-untyped-def]
        self.calls += 1
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return str(outcome)


@pytest.mark.asyncio
async def test_transient_failures_use_bounded_exponential_backoff() -> None:
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)

    provider = SequenceProvider([ChatTransientError("down")] * 5 + ["ok"])
    resilient = ResilientChatProvider(provider, sleep=sleep)

    assert await resilient.ainvoke([]) == "ok"
    assert delays == [5.0, 10.0, 20.0, 40.0, 80.0]
    assert provider.calls == 6


@pytest.mark.asyncio
async def test_permanent_errors_are_not_retried() -> None:
    provider = SequenceProvider([ChatResponseError("bad request")])
    resilient = ResilientChatProvider(provider)

    with pytest.raises(ChatResponseError):
        await resilient.ainvoke([])
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_circuit_opens_and_allows_one_half_open_probe() -> None:
    now = 0.0
    breaker = CircuitBreaker(
        failure_threshold=1, recovery_seconds=60, clock=lambda: now
    )
    await breaker.before_call()
    await breaker.failure()
    with pytest.raises(ChatCircuitOpenError):
        await breaker.before_call()
    now = 61.0
    await breaker.before_call()
    with pytest.raises(ChatCircuitOpenError):
        await breaker.before_call()
    await breaker.success()
    assert breaker.state == "CLOSED"
