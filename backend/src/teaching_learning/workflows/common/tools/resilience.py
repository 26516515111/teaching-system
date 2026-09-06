"""Tool-level circuit breaking with stable, model-readable failures."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any


class ToolCircuitOpenError(RuntimeError):
    pass


@dataclass
class _ToolState:
    failures: int = 0
    opened_at: float | None = None
    probe_in_flight: bool = False


class ToolCircuitBreaker:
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
        self._states: dict[str, _ToolState] = {}
        self._lock = asyncio.Lock()

    async def call(self, key: str, operation: Callable[[], Awaitable[Any]]) -> Any:
        async with self._lock:
            state = self._states.setdefault(key, _ToolState())
            if state.opened_at is not None:
                if (
                    self.clock() - state.opened_at < self.recovery_seconds
                    or state.probe_in_flight
                ):
                    return {"error": "tool_circuit_open", "tool": key}
                state.probe_in_flight = True
        try:
            result = await operation()
        except Exception as error:
            async with self._lock:
                state = self._states[key]
                state.failures += 1
                state.probe_in_flight = False
                if state.failures >= self.failure_threshold:
                    state.opened_at = self.clock()
            return {"error": "tool_failed", "tool": key, "detail": str(error)[:500]}
        async with self._lock:
            self._states[key] = _ToolState()
        return result


def guarded_tool(
    breaker: ToolCircuitBreaker, *, key: str, operation: Callable[..., Awaitable[Any]]
) -> Callable[..., Awaitable[Any]]:
    async def invoke(**kwargs: Any) -> Any:
        return await breaker.call(key, lambda: operation(**kwargs))

    return invoke
