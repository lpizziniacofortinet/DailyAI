"""Tests for webhook delivery configuration injected through Settings (issue #6)."""

import pytest
from pydantic import ValidationError

from dailyai.config import Settings
from dailyai.pipeline.orchestrator import DeliveryFactory, PipelineOrchestrator, redact_secrets
from dailyai.services.delivery import DiscordDeliveryService, SlackDeliveryService, TeamsDeliveryService

SLACK_URL = "https://hooks.slack.com/services/T000/B000/secret-token-1"
DISCORD_URL = "https://discord.com/api/webhooks/123/secret-token-2"
TEAMS_URL = "https://tenant.webhook.office.com/webhookb2/secret-token-3"


def _settings(**overrides) -> Settings:
    # _env_file=None keeps a developer's local .env out of the test.
    return Settings(_env_file=None, **overrides)


def test_no_channels_enabled_by_default():
    assert DeliveryFactory.get_enabled_services(_settings()) == []


def test_enabled_channels_build_matching_services():
    settings = _settings(
        enable_slack_delivery=True,
        slack_webhook_url=SLACK_URL,
        enable_discord_delivery=True,
        discord_webhook_url=DISCORD_URL,
        enable_teams_delivery=True,
        teams_webhook_url=TEAMS_URL,
    )
    services = DeliveryFactory.get_enabled_services(settings)
    assert {type(s) for s in services} == {
        SlackDeliveryService,
        DiscordDeliveryService,
        TeamsDeliveryService,
    }


def test_url_without_enable_flag_does_not_activate_channel():
    settings = _settings(slack_webhook_url=SLACK_URL)
    assert DeliveryFactory.get_enabled_services(settings) == []


@pytest.mark.parametrize("channel", ["slack", "discord", "teams"])
def test_enabled_channel_without_url_fails_fast(channel):
    with pytest.raises(ValidationError, match=f"{channel.upper()}_WEBHOOK_URL"):
        _settings(**{f"enable_{channel}_delivery": True})


def test_non_https_webhook_url_is_rejected():
    with pytest.raises(ValidationError, match="https"):
        _settings(enable_slack_delivery=True, slack_webhook_url="http://hooks.slack.com/x")


def test_documented_env_variable_names_are_honoured(monkeypatch):
    monkeypatch.setenv("ENABLE_SLACK_DELIVERY", "true")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", SLACK_URL)
    settings = _settings()
    assert settings.enable_slack_delivery is True
    assert [type(s) for s in DeliveryFactory.get_enabled_services(settings)] == [SlackDeliveryService]


def test_legacy_env_variable_names_still_work(monkeypatch):
    monkeypatch.setenv("ENABLE_DISCORD", "true")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", DISCORD_URL)
    assert _settings().enable_discord_delivery is True


def test_two_orchestrators_do_not_share_delivery_configuration(temp_db_path, tmp_path):
    with_slack = _settings(
        llm_provider="mock",
        search_provider="mock",
        database_path=temp_db_path,
        output_dir=tmp_path / "a",
        enable_slack_delivery=True,
        slack_webhook_url=SLACK_URL,
    )
    without_webhooks = _settings(
        llm_provider="mock",
        search_provider="mock",
        database_path=temp_db_path,
        output_dir=tmp_path / "b",
    )
    orch_a = PipelineOrchestrator(settings=with_slack)
    orch_b = PipelineOrchestrator(settings=without_webhooks)

    assert len(DeliveryFactory.get_enabled_services(orch_a.settings)) == 1
    assert DeliveryFactory.get_enabled_services(orch_b.settings) == []


def test_webhook_urls_are_secret_and_redacted():
    settings = _settings(enable_teams_delivery=True, teams_webhook_url=TEAMS_URL)
    assert "secret-token-3" not in repr(settings)
    message = f"POST {TEAMS_URL} failed"
    assert "secret-token-3" not in redact_secrets(message, settings)
    # Pattern-based redaction also covers URLs that are not configured.
    assert "secret-token-1" not in redact_secrets(f"error at {SLACK_URL}")


@pytest.mark.parametrize(
    "url",
    [
        "https://",
        "https:///services/x",
        "https://hooks.slack.com/services/a b",
        "https://localhost/hook",
        "https://user:pass@hooks.slack.com/services/x",
        "https://hooks.slack.com:99999/services/x",
        "ftp://hooks.slack.com/services/x",
    ],
)
def test_malformed_webhook_urls_are_rejected(url):
    with pytest.raises(ValidationError):
        _settings(enable_slack_delivery=True, slack_webhook_url=url)
