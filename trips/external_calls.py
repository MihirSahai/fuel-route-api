"""Count, time and cap the external calls one request makes (spec 00, N3 and D-08)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from trips.errors import CallBudgetExceeded


@dataclass(frozen=True, slots=True)
class ExternalCall:
    service: str
    purpose: str
    duration_ms: float
    outcome: str  # "ok" or the error type


class CallBudget:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.calls: list[ExternalCall] = []

    @property
    def remaining(self) -> int:
        return self.limit - len(self.calls)

    @contextmanager
    def call(self, service: str, purpose: str) -> Iterator[None]:
        """Wrap exactly one outgoing request. Refuses to start it if the budget is spent."""
        if self.remaining <= 0:
            raise CallBudgetExceeded(
                f"Refusing a {purpose} call to {service}: this request already made {len(self.calls)} "
                f"external calls (limit {self.limit})."
            )
        started = time.perf_counter()
        outcome = "ok"
        try:
            yield
        except Exception as error:
            outcome = type(error).__name__
            raise
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            self.calls.append(ExternalCall(service, purpose, round(elapsed, 1), outcome))

    def total_ms(self) -> float:
        return round(sum(c.duration_ms for c in self.calls), 1)
