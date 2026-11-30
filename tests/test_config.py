"""Unit tests for configuration management."""

from pathlib import Path

import pytest
from pydantic import SecretStr

from dailyai.config import Settings, get_settings, reset_settings


def test_default_settings():
    """Verify default setting values and types."""
    settings = Settings()
    assert settings.llm_provider in ["gemini", "openai", "mock"]
    assert settings.lookback_hours >= 1
    assert settings.min_confidence_score == 0.75
    assert isinstance(settings.output_dir, Path)
    assert isinstance(settings.database_path, Path)


def test_recipients_parsing_from_string():
    """Verify email recipients validator parses comma-separated strings."""
    settings = Settings(email_recipients="alice@example.com, bob@example.com ,charlie@example.com")
    assert len(settings.email_recipients) == 3
    assert "alice@example.com" in settings.email_recipients
    assert "bob@example.com" in settings.email_recipients
    assert "charlie@example.com" in settings.email_recipients


def test_recipients_parsing_from_list():
    """Verify email recipients validator accepts list."""
    settings = Settings(email_recipients=["dev@dailyai.local", "ops@dailyai.local"])
    assert settings.email_recipients == ["dev@dailyai.local", "ops@dailyai.local"]


def test_secret_string_masking():
    """Verify API keys and passwords are masked by SecretStr."""
    settings = Settings(
        gemini_api_key=SecretStr("super-secret-key-12345"),
        smtp_password=SecretStr("smtp-secret-pass"),
    )
    assert "super-secret-key-12345" not in repr(settings.gemini_api_key)
    assert settings.gemini_api_key.get_secret_value() == "super-secret-key-12345"
    assert settings.smtp_password.get_secret_value() == "smtp-secret-pass"


def test_get_and_reset_settings():
    """Verify singleton get_settings and reset_settings."""
    custom = Settings(llm_provider="mock", lookback_hours=48)
    reset_settings(custom)
    retrieved = get_settings()
    assert retrieved.lookback_hours == 48
    assert retrieved.llm_provider == "mock"


# ---------------------------------------------------------------- .env loading
# These load settings through real .env files, the way users run the CLI.
REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "line, expected",
    [
        ("EMAIL_RECIPIENTS=a@x.com", ["a@x.com"]),
        ("EMAIL_RECIPIENTS=a@x.com,b@x.com", ["a@x.com", "b@x.com"]),
        ("EMAIL_RECIPIENTS=a@x.com, b@x.com ,", ["a@x.com", "b@x.com"]),
        ('EMAIL_RECIPIENTS="a@x.com,b@x.com"', ["a@x.com", "b@x.com"]),
        ('EMAIL_RECIPIENTS=["a@x.com", "b@x.com"]', ["a@x.com", "b@x.com"]),
    ],
)
def test_email_recipients_from_dotenv_file(tmp_path, monkeypatch, line, expected):
    monkeypatch.delenv("EMAIL_RECIPIENTS", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(line + "\n", encoding="utf-8")
    assert Settings(_env_file=env_file).email_recipients == expected


def test_email_recipients_from_environment_variable(monkeypatch):
    monkeypatch.setenv("EMAIL_RECIPIENTS", "a@x.com,b@x.com")
    assert Settings(_env_file=None).email_recipients == ["a@x.com", "b@x.com"]


def test_invalid_json_list_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.delenv("EMAIL_RECIPIENTS", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text('EMAIL_RECIPIENTS=["a@x.com",\n', encoding="utf-8")
    with pytest.raises(Exception, match="EMAIL_RECIPIENTS"):
        Settings(_env_file=env_file)


def test_shipped_env_example_loads(monkeypatch):
    """Copying .env.example to .env must give a working configuration."""
    for var in ("EMAIL_RECIPIENTS", "LLM_PROVIDER", "ENABLE_SLACK_DELIVERY", "ENABLE_TEAMS_DELIVERY", "ENABLE_DISCORD_DELIVERY"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings(_env_file=REPO_ROOT / ".env.example")
    assert settings.email_recipients == ["subscriber1@example.com", "subscriber2@example.com"]
