"""LLM usage metering and budget enforcement.

One ``UsageMeter`` is shared by every agent's LLM client during a pipeline run.
Each call is recorded against the stage that is currently executing, so the run
report can show how many calls and tokens each agent used and, when prices are
configured, an estimated cost.
"""

from __future__ import annotations

import threading
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar

from dailyai.models.pipeline import LLMUsage

R = TypeVar("R")


class LLMBudgetExceededError(RuntimeError):
    """Raised before an LLM call that would exceed the configured per-run budget."""


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 characters per token) for providers that report no usage."""
    return max(1, len(text or "") // 4)


class UsageMeter:
    """Thread-safe per-run accounting of LLM calls, tokens and estimated cost."""

    def __init__(
        self,
        max_calls: Optional[int] = None,
        input_cost_per_million: Optional[float] = None,
        output_cost_per_million: Optional[float] = None,
    ):
        self.max_calls = max_calls
        self.input_cost_per_million = input_cost_per_million
        self.output_cost_per_million = output_cost_per_million
        self.stage = "unattributed"
        self._by_stage: Dict[str, LLMUsage] = {}
        self._reserved_calls = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ budget
    def reserve_call(self) -> str:
        """Atomically reserve one call against the budget and return the stage it is charged to.

        Check-and-reserve happens under one lock, so concurrent callers can never
        exceed ``max_calls`` between the check and the provider request.
        """
        with self._lock:
            if self.max_calls is not None and self._reserved_calls >= self.max_calls:
                raise LLMBudgetExceededError(
                    f"LLM call budget of {self.max_calls} per run exhausted (stage '{self.stage}')"
                )
            self._reserved_calls += 1
            return self.stage

    @property
    def remaining_calls(self) -> Optional[int]:
        with self._lock:
            return None if self.max_calls is None else max(0, self.max_calls - self._reserved_calls)

    # --------------------------------------------------------------- recording
    def _cost(self, input_tokens: int, output_tokens: int) -> Tuple[Optional[float], bool]:
        """Estimate cost from whichever prices are configured; flag the estimate as partial if one is missing."""
        components = []
        if self.input_cost_per_million is not None:
            components.append(input_tokens * self.input_cost_per_million / 1_000_000)
        if self.output_cost_per_million is not None:
            components.append(output_tokens * self.output_cost_per_million / 1_000_000)
        if not components:
            return None, False
        return round(sum(components), 6), len(components) == 1

    def record(
        self,
        input_tokens: int,
        output_tokens: int,
        *,
        estimated: bool = False,
        failed: bool = False,
        stage: Optional[str] = None,
    ) -> None:
        """Record the outcome of a call (normally one reserved via ``reserve_call``)."""
        cost, partial = self._cost(input_tokens, output_tokens)
        entry = LLMUsage(
            calls=1,
            failed_calls=1 if failed else 0,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            tokens_estimated=estimated,
            estimated_cost_usd=cost,
            cost_partial=partial,
        )
        with self._lock:
            self._by_stage.setdefault(stage or self.stage, LLMUsage()).add(entry)

    def metered_call(
        self,
        call: Callable[[], R],
        prompt_text: str,
        usage_from_response: Callable[[Any], Optional[tuple]],
        response_text: Callable[[Any], str],
    ) -> R:
        """Enforce the budget, perform ``call`` and record its token usage.

        ``usage_from_response`` returns ``(input_tokens, output_tokens)`` when the
        provider reports usage, otherwise ``None`` and tokens are estimated.
        """
        stage = self.reserve_call()  # raises before any provider request when the budget is spent
        try:
            response = call()
        except Exception:
            self.record(estimate_tokens(prompt_text), 0, estimated=True, failed=True, stage=stage)
            raise
        reported = None
        try:
            reported = usage_from_response(response)
        except Exception:
            reported = None
        if reported and all(isinstance(v, int) for v in reported):
            self.record(reported[0], reported[1], stage=stage)
        else:
            try:
                out_text = response_text(response)
            except Exception:
                out_text = ""
            self.record(estimate_tokens(prompt_text), estimate_tokens(out_text), estimated=True, stage=stage)
        return response

    # ---------------------------------------------------------------- reading
    def stage_usage(self, stage: str) -> LLMUsage:
        with self._lock:
            return self._by_stage.get(stage, LLMUsage()).model_copy()

    def total(self) -> LLMUsage:
        total = LLMUsage()
        with self._lock:
            for usage in self._by_stage.values():
                total.add(usage)
        return total

    def by_stage(self) -> Dict[str, LLMUsage]:
        with self._lock:
            return {k: v.model_copy() for k, v in self._by_stage.items()}
