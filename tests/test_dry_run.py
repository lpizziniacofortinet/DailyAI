"""Dry-run must never contact real recipients: no email, no webhooks, no dedup writes."""

from unittest.mock import patch

from pydantic import SecretStr

from dailyai.agents.fact_check_agent import FactCheckAgent
from dailyai.agents.newsletter_agent import NewsletterAgent
from dailyai.agents.research_agent import ResearchAgent
from dailyai.pipeline.orchestrator import PipelineOrchestrator
from dailyai.services.delivery.email_smtp import SMTPEmailDelivery
from dailyai.services.llm.mock import MockLLMClient


def test_dry_run_skips_email_and_webhooks(test_settings, sqlite_store, mock_search):
    settings = test_settings.model_copy(
        update={
            "dry_run": True,
            "email_enabled": True,
            "enable_slack_delivery": True,
            "slack_webhook_url": SecretStr("https://hooks.slack.com/services/T0/B0/x"),
        }
    )
    llm = MockLLMClient()
    orch = PipelineOrchestrator(
        settings=settings,
        research_agent=ResearchAgent(settings=settings, llm_client=llm, search_engine=mock_search, storage=sqlite_store),
        fact_check_agent=FactCheckAgent(settings=settings, llm_client=llm, search_engine=mock_search),
        newsletter_agent=NewsletterAgent(settings=settings, llm_client=llm, storage=sqlite_store),
        storage=sqlite_store,
    )

    with patch.object(SMTPEmailDelivery, "deliver") as smtp_deliver, patch(
        "dailyai.pipeline.orchestrator.distribute_results"
    ) as webhooks:
        report, newsletter = orch.run()

    assert report.run_status == "SUCCESS"
    assert report.delivery_status == "SAVED_ONLY"
    smtp_deliver.assert_not_called()
    webhooks.assert_not_called()
    skipped = {o.channel: o for o in report.delivery_outcomes if o.status == "SKIPPED"}
    assert skipped["slack"].error == "dry run"
    assert any(o.error == "dry run" for o in report.delivery_outcomes if o.channel != "slack")
    # Nothing was marked as published, so a real run later can still send these items.
    assert newsletter is not None
    assert not sqlite_store.is_url_processed(newsletter.sections[0].articles[0].source_url)
