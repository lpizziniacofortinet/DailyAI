"""Tests for LLM usage metering, cost estimation and per-run budgets."""

from types import SimpleNamespace

import pytest

from dailyai.agents.fact_check_agent import FactCheckAgent
from dailyai.agents.newsletter_agent import NewsletterAgent
from dailyai.agents.research_agent import ResearchAgent
from dailyai.models.pipeline import LLMUsage
from dailyai.pipeline.orchestrator import PipelineOrchestrator
from dailyai.services.delivery.mock import MockDeliveryChannel
from dailyai.services.llm.mock import MockLLMClient
from dailyai.services.llm.usage import LLMBudgetExceededError, UsageMeter


def _reported(inp, out):
    return SimpleNamespace(usage=(inp, out), text="ok")


def test_meter_records_reported_tokens_per_stage():
    meter = UsageMeter()
    meter.stage = "research"
    meter.metered_call(lambda: _reported(100, 20), "prompt", lambda r: r.usage, lambda r: r.text)
    meter.stage = "fact_check"
    meter.metered_call(lambda: _reported(50, 10), "prompt", lambda r: r.usage, lambda r: r.text)

    assert meter.stage_usage("research").input_tokens == 100
    total = meter.total()
    assert (total.calls, total.input_tokens, total.output_tokens) == (2, 150, 30)
    assert total.tokens_estimated is False
    assert total.estimated_cost_usd is None  # no prices configured


def test_meter_estimates_tokens_when_provider_reports_none():
    meter = UsageMeter()
    meter.metered_call(lambda: "x" * 400, "y" * 800, lambda r: None, lambda r: r)
    usage = meter.total()
    assert usage.tokens_estimated is True
    assert (usage.input_tokens, usage.output_tokens) == (200, 100)


def test_meter_estimates_cost_from_configured_prices():
    meter = UsageMeter(input_cost_per_million=2.0, output_cost_per_million=10.0)
    meter.metered_call(lambda: _reported(1_000_000, 100_000), "p", lambda r: r.usage, lambda r: r.text)
    assert meter.total().estimated_cost_usd == pytest.approx(3.0)


def test_failed_call_is_counted():
    meter = UsageMeter()

    def boom():
        raise RuntimeError("provider down")

    with pytest.raises(RuntimeError):
        meter.metered_call(boom, "prompt", lambda r: None, lambda r: "")
    assert meter.total().calls == 1
    assert meter.total().failed_calls == 1


def test_budget_blocks_calls_beyond_limit():
    meter = UsageMeter(max_calls=2)
    for _ in range(2):
        meter.metered_call(lambda: _reported(1, 1), "p", lambda r: r.usage, lambda r: r.text)
    with pytest.raises(LLMBudgetExceededError):
        meter.metered_call(lambda: _reported(1, 1), "p", lambda r: r.usage, lambda r: r.text)
    assert meter.total().calls == 2


def test_usage_add_keeps_cost_unknown_when_no_prices():
    usage = LLMUsage()
    usage.add(LLMUsage(calls=1, input_tokens=5))
    assert usage.estimated_cost_usd is None and usage.calls == 1


def _orchestrator(settings, sqlite_store, mock_search):
    llm = MockLLMClient()
    return PipelineOrchestrator(
        settings=settings,
        research_agent=ResearchAgent(settings=settings, llm_client=llm, search_engine=mock_search, storage=sqlite_store),
        fact_check_agent=FactCheckAgent(settings=settings, llm_client=llm, search_engine=mock_search),
        newsletter_agent=NewsletterAgent(
            settings=settings, llm_client=llm, delivery_channels=[MockDeliveryChannel()], storage=sqlite_store
        ),
        storage=sqlite_store,
    )


def test_run_report_includes_usage_per_stage_and_persists(test_settings, sqlite_store, mock_search):
    report, _ = _orchestrator(test_settings, sqlite_store, mock_search).run()

    assert report.llm_usage.calls > 0
    assert set(report.llm_usage_by_stage) >= {"research", "fact_check"}
    assert sum(u.calls for u in report.llm_usage_by_stage.values()) == report.llm_usage.calls

    stored = sqlite_store.get_recent_runs(limit=1)[0]
    assert stored["llm_usage"]["calls"] == report.llm_usage.calls


def test_each_run_starts_with_a_fresh_meter(test_settings, sqlite_store, mock_search):
    orch = _orchestrator(test_settings, sqlite_store, mock_search)
    first, _ = orch.run()
    second, _ = orch.run()
    # The second run sees no new articles (dedup), so it cannot have accumulated the first run's calls.
    assert second.llm_usage.calls <= first.llm_usage.calls


def test_exhausted_budget_never_approves_unverified_drafts(test_settings, sqlite_store, mock_search):
    settings = test_settings.model_copy(update={"llm_max_calls_per_run": 9})
    report, newsletter = _orchestrator(settings, sqlite_store, mock_search).run()

    assert report.llm_usage.calls <= 9
    # Research used the whole budget, so fact-checking could not run: nothing may be approved.
    assert report.articles_verified == 0
    assert newsletter is None or newsletter.total_articles == 0


def test_budget_is_atomic_under_concurrency():
    """Concurrent callers at the boundary must never push provider calls past max_calls."""
    import threading
    import time

    max_calls, workers = 5, 20
    meter = UsageMeter(max_calls=max_calls)
    barrier = threading.Barrier(workers)
    provider_hits = []
    hits_lock = threading.Lock()
    blocked = []

    def provider():
        with hits_lock:
            provider_hits.append(1)
        time.sleep(0.01)  # widen the race window between reserve and record
        return _reported(1, 1)

    def worker():
        barrier.wait()
        try:
            meter.metered_call(provider, "p", lambda r: r.usage, lambda r: r.text)
        except LLMBudgetExceededError:
            blocked.append(1)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(provider_hits) == max_calls
    assert len(blocked) == workers - max_calls
    assert meter.total().calls == max_calls
    assert meter.remaining_calls == 0


def test_failed_call_still_consumes_its_reservation():
    meter = UsageMeter(max_calls=1)

    def boom():
        raise RuntimeError("provider down")

    with pytest.raises(RuntimeError):
        meter.metered_call(boom, "p", lambda r: None, lambda r: "")
    with pytest.raises(LLMBudgetExceededError):
        meter.metered_call(lambda: _reported(1, 1), "p", lambda r: r.usage, lambda r: r.text)


def test_usage_is_charged_to_the_stage_that_reserved_the_call():
    meter = UsageMeter()
    meter.stage = "research"

    def provider():
        meter.stage = "fact_check"  # stage switches while the call is in flight
        return _reported(10, 1)

    meter.metered_call(provider, "p", lambda r: r.usage, lambda r: r.text)
    assert meter.stage_usage("research").calls == 1
    assert meter.stage_usage("fact_check").calls == 0


def test_cost_uses_whichever_price_is_configured_and_flags_partial():
    meter = UsageMeter(input_cost_per_million=2.0)
    meter.metered_call(lambda: _reported(1_000_000, 500_000), "p", lambda r: r.usage, lambda r: r.text)
    usage = meter.total()
    assert usage.estimated_cost_usd == pytest.approx(2.0)
    assert usage.cost_partial is True

    full = UsageMeter(input_cost_per_million=2.0, output_cost_per_million=10.0)
    full.metered_call(lambda: _reported(1_000_000, 100_000), "p", lambda r: r.usage, lambda r: r.text)
    assert full.total().cost_partial is False
