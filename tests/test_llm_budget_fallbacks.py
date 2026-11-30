"""Budget exhaustion is terminal: provider fallbacks must never issue another request."""

from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from dailyai.services.llm.gemini import GeminiLLMClient
from dailyai.services.llm.openai_provider import OpenAILLMClient
from dailyai.services.llm.usage import LLMBudgetExceededError, UsageMeter


class Answer(BaseModel):
    value: str = ""


class Recorder:
    """Fake SDK endpoint that records every request and optionally fails."""

    def __init__(self, fail: bool = False):
        self.calls = 0
        self.fail = fail

    def __call__(self, **kwargs):
        self.calls += 1
        if self.fail:
            raise RuntimeError("provider error (e.g. structured outputs unsupported)")
        return SimpleNamespace(text='{"value": "ok"}', usage=None, usage_metadata=None, choices=[])


def _openai(parse: Recorder, create: Recorder, max_calls: int) -> OpenAILLMClient:
    client = OpenAILLMClient(api_key="test-key")
    client.client = SimpleNamespace(
        beta=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse))),
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
    )
    client.meter = UsageMeter(max_calls=max_calls)
    return client


def _gemini(generate: Recorder, max_calls: int) -> GeminiLLMClient:
    client = GeminiLLMClient(api_key="test-key")
    client.client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
    client.meter = UsageMeter(max_calls=max_calls)
    return client


def _exhaust(meter: UsageMeter) -> None:
    while meter.remaining_calls:
        meter.metered_call(lambda: "x", "p", lambda r: None, lambda r: r)


def test_openai_blocked_first_call_issues_no_request():
    parse, create = Recorder(), Recorder()
    client = _openai(parse, create, max_calls=1)
    _exhaust(client.meter)
    with pytest.raises(LLMBudgetExceededError):
        client.generate_structured("prompt", Answer)
    assert (parse.calls, create.calls) == (0, 0)


def test_openai_fallback_not_issued_when_budget_spent_by_first_call():
    parse, create = Recorder(fail=True), Recorder()
    client = _openai(parse, create, max_calls=1)
    with pytest.raises(LLMBudgetExceededError):
        client.generate_structured("prompt", Answer)
    assert parse.calls == 1  # the reserved call
    assert create.calls == 0  # the json_object fallback never reached the provider


def test_gemini_blocked_first_call_issues_no_request():
    generate = Recorder()
    client = _gemini(generate, max_calls=1)
    _exhaust(client.meter)
    with pytest.raises(LLMBudgetExceededError):
        client.generate_structured("prompt", Answer)
    assert generate.calls == 0


def test_gemini_fallback_not_issued_when_budget_spent_by_first_call():
    generate = Recorder(fail=True)
    client = _gemini(generate, max_calls=1)
    with pytest.raises(LLMBudgetExceededError):
        client.generate_structured("prompt", Answer)
    assert generate.calls == 1  # schema call only; the prompt-based fallback was blocked
