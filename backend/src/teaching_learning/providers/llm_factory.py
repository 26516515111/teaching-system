"""Shared retry and model-level circuit breaking for chat providers."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from teaching_learning.providers.chat import ChatProvider, ChatTransientError


class ChatCircuitOpenError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("chat_circuit_open")


@dataclass
class _Circuit:
    failures: int = 0
    opened_at: float | None = None
    probe_in_flight: bool = False


class CircuitBreaker:
    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        recovery_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self.clock = clock
        self._state = _Circuit()
        self._lock = asyncio.Lock()

    async def before_call(self) -> None:
        async with self._lock:
            if self._state.opened_at is None:
                return
            if self.clock() - self._state.opened_at < self.recovery_seconds:
                raise ChatCircuitOpenError()
            if self._state.probe_in_flight:
                raise ChatCircuitOpenError()
            self._state.probe_in_flight = True

    async def success(self) -> None:
        async with self._lock:
            self._state = _Circuit()

    async def failure(self) -> None:
        async with self._lock:
            self._state.probe_in_flight = False
            self._state.failures += 1
            if self._state.failures >= self.failure_threshold:
                self._state.opened_at = self.clock()

    @property
    def state(self) -> str:
        if self._state.opened_at is None:
            return "CLOSED"
        if self.clock() - self._state.opened_at < self.recovery_seconds:
            return "OPEN"
        return "HALF_OPEN"


class ResilientChatProvider:
    def __init__(
        self,
        provider: ChatProvider,
        *,
        max_retries: int = 5,
        initial_delay: float = 5.0,
        backoff_multiplier: float = 2.0,
        max_delay: float = 80.0,
        breaker: CircuitBreaker | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self.provider = provider
        self.max_retries = max(0, max_retries)
        self.initial_delay = initial_delay
        self.backoff_multiplier = backoff_multiplier
        self.max_delay = max_delay
        self.breaker = breaker or CircuitBreaker()
        self.sleep = sleep

    async def ainvoke(self, messages: Sequence[Mapping[str, str]]) -> str:
        await self.breaker.before_call()
        for retry_index in range(self.max_retries + 1):
            try:
                result = await self.provider.ainvoke(messages)
            except ChatTransientError:
                if retry_index >= self.max_retries:
                    await self.breaker.failure()
                    raise
                await self.sleep(
                    min(
                        self.max_delay,
                        self.initial_delay * self.backoff_multiplier**retry_index,
                    )
                )
            except Exception:
                await self.breaker.failure()
                raise
            else:
                await self.breaker.success()
                return result
        raise AssertionError("unreachable")


class LLMFactory:
    """Build resilient providers while isolating breaker state by model key."""

    def __init__(
        self, *, provider_builder: Callable[[], ChatProvider], **kwargs: Any
    ) -> None:
        self.provider_builder = provider_builder
        self.kwargs = kwargs
        self._breakers: dict[str, CircuitBreaker] = {}

    def build(self, model_key: str) -> ResilientChatProvider:
        breaker = self._breakers.setdefault(
            model_key,
            CircuitBreaker(
                failure_threshold=self.kwargs.get("failure_threshold", 5),
                recovery_seconds=self.kwargs.get("recovery_seconds", 60.0),
            ),
        )
        return ResilientChatProvider(
            self.provider_builder(),
            breaker=breaker,
            **{
                key: self.kwargs[key]
                for key in (
                    "max_retries",
                    "initial_delay",
                    "backoff_multiplier",
                    "max_delay",
                    "sleep",
                )
                if key in self.kwargs
            },
        )
