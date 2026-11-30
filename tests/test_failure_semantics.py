"""Failure semantics: budget exhaustion is terminal; provider failures yield explicitly degraded drafts."""

from datetime import datetime, timezone

from dailyai.agents.fact_check_agent import FactCheckAgent
from dailyai.agents.newsletter_agent import NewsletterAgent
from dailyai.agents.research_agent import ResearchAgent
from dailyai.models.article import ArticleDraft, DomainType
from dailyai.models.fact_check import VerificationStatus
from dailyai.pipeline.orchestrator import PipelineOrchestrator
from dailyai.services.delivery.mock import MockDeliveryChannel
from dailyai.services.llm.mock import MockLLMClient
from dailyai.services.llm.usage import LLMBudgetExceededError

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)


class FailingSynthesisLLM(MockLLMClient):
    """Research synthesis fails; everything else behaves like the mock."""

    def __init__(self, error: Exception):
        super().__init__()
        self.error = error

    def generate_structured(self, prompt, response_model, system_instruction=None, temperature=0.1):
        if response_model is ArticleDraft:
            raise self.error
        return super().generate_structured(prompt, response_model, system_instruction, temperature)


def _research(settings, store, search, llm):
    return ResearchAgent(settings=settings, llm_client=llm, search_engine=search, storage=store)


def test_budget_exhaustion_fails_research_instead_of_building_drafts(test_settings, sqlite_store, mock_search):
    agent = _research(test_settings, sqlite_store, mock_search, FailingSynthesisLLM(LLMBudgetExceededError("budget of 3 exhausted")))
    result = agent.execute(None)
    assert result.record.status == "FAILED"
    assert result.output is None
    assert any("budget" in e for e in result.record.errors)


def test_provider_failure_yields_explicitly_degraded_drafts(test_settings, sqlite_store, mock_search):
    agent = _research(test_settings, sqlite_store, mock_search, FailingSynthesisLLM(RuntimeError("503 from provider")))
    result = agent.execute(None)

    assert result.record.status == "PARTIAL_SUCCESS"
    assert result.output and all(d.synthesis_degraded for d in result.output)
    assert all("RuntimeError" in d.degradation_reason for d in result.output)
    assert any("Degraded draft" in e for e in result.record.errors)
    assert result.record.metadata["degraded_draft_count"] == str(len(result.output))


def _degraded_draft() -> ArticleDraft:
    return ArticleDraft(
        id="d1",
        domain=DomainType.AI,
        title="Northwind Labs releases evaluation harness",
        summary="Raw snippet text.",
        source_url="https://northwind-labs.example/x",
        original_source_name="Northwind Labs Blog",
        published_date=NOW.date().isoformat(),
        synthesis_degraded=True,
        degradation_reason="LLM synthesis failed (RuntimeError): 503",
    )


def test_strict_mode_does_not_approve_degraded_drafts(test_settings):
    agent = FactCheckAgent(settings=test_settings, llm_client=MockLLMClient(), clock=lambda: NOW)
    verification = agent._cross_check_and_verify(_degraded_draft())
    assert verification.status == VerificationStatus.INSUFFICIENT_EVIDENCE
    assert "synthesis failed" in verification.rejection_reason


def test_non_strict_mode_publishes_degraded_drafts_only_with_a_caveat(test_settings):
    settings = test_settings.model_copy(update={"fact_check_strict_mode": False})
    agent = FactCheckAgent(settings=settings, llm_client=MockLLMClient(), clock=lambda: NOW)
    draft = _degraded_draft()
    article = agent._generate_verified_article(draft, agent._cross_check_and_verify(draft))
    assert any("summary unavailable" in c for c in article.caveats_and_uncertainty)


def _orchestrator(settings, store, search, research_llm):
    llm = MockLLMClient()
    return PipelineOrchestrator(
        settings=settings,
        research_agent=_research(settings, store, search, research_llm),
        fact_check_agent=FactCheckAgent(settings=settings, llm_client=llm, search_engine=search),
        newsletter_agent=NewsletterAgent(
            settings=settings, llm_client=llm, delivery_channels=[MockDeliveryChannel()], storage=store
        ),
        storage=store,
    )


def test_run_report_preserves_degraded_research_and_publishes_nothing_unanalysed(
    test_settings, sqlite_store, mock_search
):
    orch = _orchestrator(test_settings, sqlite_store, mock_search, FailingSynthesisLLM(RuntimeError("503")))
    report, _ = orch.run()

    research = next(r for r in report.agent_records if r.metadata.get("stage") == "research")
    assert research.status == "PARTIAL_SUCCESS"
    assert int(research.metadata["degraded_draft_count"]) > 0
    assert report.run_status != "SUCCESS"
    assert report.articles_verified == 0  # strict mode: degraded drafts are never approved
    assert any(i["status"] == "INSUFFICIENT_EVIDENCE" for i in report.quarantined_items)


def test_budget_exhaustion_is_visible_as_a_failed_run(test_settings, sqlite_store, mock_search):
    settings = test_settings.model_copy(update={"llm_max_calls_per_run": 4})
    llm = MockLLMClient()
    orch = PipelineOrchestrator(
        settings=settings,
        research_agent=_research(settings, sqlite_store, mock_search, llm),
        fact_check_agent=FactCheckAgent(settings=settings, llm_client=llm, search_engine=mock_search),
        newsletter_agent=NewsletterAgent(settings=settings, llm_client=llm, delivery_channels=[], storage=sqlite_store),
        storage=sqlite_store,
    )
    report, newsletter = orch.run()

    assert report.llm_usage.calls == 4
    assert report.run_status == "FAILED"
    assert newsletter is None
    assert any("budget" in e for e in report.errors)
