"""Configuration management for DailyAI using Pydantic Settings."""

import json
from pathlib import Path
from typing import Annotated, List, Literal, Optional, Union
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    # --------------------------------------------------------------------------
    # 1. LLM Provider Configuration
    # --------------------------------------------------------------------------
    llm_provider: Literal["gemini", "openai", "mock"] = Field(
        default="gemini",
        description="LLM provider backend ('gemini', 'openai', or 'mock')",
    )

    # Google Gemini
    gemini_api_key: Optional[SecretStr] = Field(
        default=None,
        description="Google Gemini API key",
    )
    gemini_model: str = Field(
        default="gemini-2.5-flash",
        description="Gemini model identifier",
    )

    # OpenAI / Compatible
    openai_api_key: Optional[SecretStr] = Field(
        default=None,
        description="OpenAI API Key (or compatible provider)",
    )
    openai_model: str = Field(
        default="gpt-4o-mini",
        description="OpenAI model identifier",
    )
    openai_base_url: Optional[str] = Field(
        default=None,
        description="Custom OpenAI API base URL for compatible gateways",
    )

    # --------------------------------------------------------------------------
    # 2. Intelligence Gathering & Search
    # --------------------------------------------------------------------------
    search_provider: Literal["duckduckgo", "tavily", "serper", "rss_only", "mock"] = Field(
        default="duckduckgo",
        description="Web search engine provider",
    )
    tavily_api_key: Optional[SecretStr] = Field(
        default=None,
        description="Tavily API key",
    )
    serper_api_key: Optional[SecretStr] = Field(
        default=None,
        description="Google Serper API key",
    )

    search_queries_per_category: int = Field(
        default=4,
        ge=1,
        le=20,
        description="Number of search query patterns executed per domain",
    )
    max_search_results_per_query: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Maximum raw search hits retrieved per query",
    )
    lookback_hours: int = Field(
        default=24,
        ge=1,
        le=8760,
        description="Hours of history to consider for recent news (up to 365 days)",
    )
    enable_rss_feeds: bool = Field(
        default=True,
        description="Whether to ingest authoritative RSS feeds alongside search",
    )

    # --------------------------------------------------------------------------
    # 3. Agent 2: Fact-Checking & Quality Gate
    # --------------------------------------------------------------------------
    fact_check_strict_mode: bool = Field(
        default=True,
        description="Strict mode rejects articles lacking verifiable grounding",
    )
    min_confidence_score: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="Minimum credibility score required to pass verification",
    )
    evidence_verification: bool = Field(
        default=True,
        description="Check each article's key claims against retrieved evidence (issue #5)",
    )
    evidence_lookups: Literal["live", "mock", "off"] = Field(
        default="live",
        description="Identifier registry lookups: 'live' (CVE.org, CISA KEV), 'mock' (offline demo), 'off' (format only)",
    )
    evidence_max_claims: int = Field(default=4, ge=1, le=10, description="Claims checked per article")
    evidence_key_claims: int = Field(
        default=3, ge=1, le=10, description="How many of those claims are key (decide approval)"
    )
    evidence_search_results: int = Field(
        default=5, ge=0, le=20, description="Independent search results gathered per article (0 = none)"
    )
    evidence_max_age_days: int = Field(
        default=30, ge=1, description="Supporting sources older than this make a claim STALE (possibly recycled news)"
    )
    evidence_http_timeout_seconds: float = Field(default=10.0, gt=0, description="Timeout for registry lookups")
    flagged_content_policy: Literal["reject", "caveat"] = Field(
        default="reject",
        description=(
            "What to do with items containing generic instruction-like text (e.g. 'ignore previous "
            "instructions'): 'reject' never publishes them; 'caveat' allows publication with an explicit "
            "caveat and at most VERIFIED_WITH_CAVEATS. Pipeline-targeted payloads are always rejected."
        ),
    )
    max_articles_per_category: int = Field(
        default=4,
        ge=1,
        le=50,
        description="Maximum articles published per category in final newsletter",
    )

    llm_max_calls_per_run: Optional[int] = Field(
        default=None,
        ge=1,
        description="Hard cap on LLM requests per pipeline run (unset = unlimited)",
    )
    llm_input_cost_per_million_tokens: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Price per 1M input tokens in USD, used to estimate run cost (unset = cost not estimated)",
    )
    llm_output_cost_per_million_tokens: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Price per 1M output tokens in USD, used to estimate run cost",
    )

    # --------------------------------------------------------------------------
    # 4. Email Delivery & SMTP (Agent 3)
    # --------------------------------------------------------------------------
    email_enabled: bool = Field(
        default=False,
        description="Enable actual outbound email dispatch via SMTP",
    )
    smtp_host: str = Field(
        default="smtp.gmail.com",
        description="SMTP server hostname",
    )
    smtp_port: int = Field(
        default=587,
        ge=1,
        le=65535,
        description="SMTP port (e.g. 587 for STARTTLS, 465 for SSL)",
    )
    smtp_use_tls: bool = Field(
        default=True,
        description="Whether to use STARTTLS encryption",
    )
    smtp_use_ssl: bool = Field(
        default=False,
        description="Whether to use direct SSL/TLS wrapper",
    )
    smtp_username: str = Field(
        default="",
        description="SMTP authentication username",
    )
    smtp_password: Optional[SecretStr] = Field(
        default=None,
        description="SMTP authentication password / app password",
    )
    email_from: str = Field(
        default="DailyAI Intelligence <noreply@dailyai.local>",
        description="Sender email address",
    )
    # NoDecode: pydantic-settings would otherwise json.loads() list fields from env/.env,
    # so the documented comma-separated form ("a@x.com,b@x.com") crashed at startup.
    email_recipients: Annotated[List[str], NoDecode] = Field(
        default_factory=lambda: ["subscriber@example.com"],
        description="List of recipient email addresses",
    )
    email_subject_prefix: str = Field(
        default="[DailyAI Intelligence]",
        description="Subject prefix for newsletters",
    )
    output_dir: Path = Field(
        default=Path("output/newsletters"),
        description="Directory where newsletters and reports are archived",
    )

    # --------------------------------------------------------------------------
    # 5. Persistent Storage & Deduplication
    # --------------------------------------------------------------------------
    database_path: Path = Field(
        default=Path("data/dailyai.sqlite"),
        description="SQLite database path for URL deduplication and run logs",
    )

    # --------------------------------------------------------------------------
    # 6. Scheduling & Runtime Controls
    # --------------------------------------------------------------------------
    schedule_cron: str = Field(
        default="0 8 * * *",
        description="Standard 5-field cron expression for recurring runs",
    )
    schedule_interval_minutes: int = Field(
        default=1440,
        ge=1,
        description="Recurring run interval in minutes if cron is not used",
    )
    log_level: str = Field(
        default="INFO",
        description="Logging level",
    )
    dry_run: bool = Field(
        default=False,
        description="Dry-run mode skips sending email and permanent persistence",
    )

    # --------------------------------------------------------------------------
    # 7. Webhook Delivery (Slack / Teams / Discord)
    # --------------------------------------------------------------------------
    # Documented names are ENABLE_<CHANNEL>_DELIVERY; the legacy ENABLE_<CHANNEL>
    # names are still accepted for backward compatibility.
    enable_discord_delivery: bool = Field(
        default=False,
        validation_alias=AliasChoices("enable_discord_delivery", "enable_discord"),
        description="Enable Discord webhook delivery",
    )
    discord_webhook_url: Optional[SecretStr] = Field(
        default=None, description="Discord incoming webhook URL (contains a token)"
    )
    enable_slack_delivery: bool = Field(
        default=False,
        validation_alias=AliasChoices("enable_slack_delivery", "enable_slack"),
        description="Enable Slack webhook delivery",
    )
    slack_webhook_url: Optional[SecretStr] = Field(
        default=None, description="Slack incoming webhook URL (contains a token)"
    )
    enable_teams_delivery: bool = Field(
        default=False,
        validation_alias=AliasChoices("enable_teams_delivery", "enable_teams"),
        description="Enable Microsoft Teams webhook delivery",
    )
    teams_webhook_url: Optional[SecretStr] = Field(
        default=None, description="Teams incoming webhook URL (contains a token)"
    )

    @field_validator("discord_webhook_url", "slack_webhook_url", "teams_webhook_url")
    @classmethod
    def validate_webhook_url(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """Reject webhook URLs that are not absolute HTTPS URLs."""
        if v is None:
            return v
        raw = v.get_secret_value().strip()
        if not raw:
            return None
        if any(ch.isspace() or ord(ch) < 32 for ch in raw):
            raise ValueError("webhook URL must not contain whitespace or control characters")
        parts = urlsplit(raw)
        if parts.scheme.lower() != "https":
            raise ValueError("webhook URL must be an absolute https:// URL")
        try:
            hostname = parts.hostname
            _ = parts.port  # accessing .port raises ValueError for a malformed port
        except ValueError as exc:
            raise ValueError("webhook URL has an invalid host or port") from exc
        if not hostname or "." not in hostname or parts.username or parts.password:
            raise ValueError("webhook URL must have a fully qualified host and no embedded credentials")
        return SecretStr(raw)

    @model_validator(mode="after")
    def validate_enabled_channels(self) -> "Settings":
        """Fail fast at startup when a channel is enabled without its webhook URL."""
        for channel in ("discord", "slack", "teams"):
            if getattr(self, f"enable_{channel}_delivery") and getattr(self, f"{channel}_webhook_url") is None:
                raise ValueError(
                    f"{channel.upper()}_WEBHOOK_URL must be provided when "
                    f"ENABLE_{channel.upper()}_DELIVERY is true"
                )
        return self

    def webhook_secret_values(self) -> List[str]:
        """Return configured webhook URLs so they can be redacted from logs and errors."""
        values = []
        for field_name in ("discord_webhook_url", "slack_webhook_url", "teams_webhook_url"):
            secret = getattr(self, field_name)
            if secret is not None:
                values.append(secret.get_secret_value())
        return values

    @field_validator("email_recipients", mode="before")
    @classmethod
    def parse_email_recipients(cls, v: Union[str, List[str]]) -> List[str]:
        """Allow comma-separated strings or python lists for email recipients."""
        if isinstance(v, str):
            text = v.strip()
            if text.startswith("["):  # also accept a JSON list: ["a@x.com", "b@x.com"]
                try:
                    v = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError("EMAIL_RECIPIENTS looks like a JSON list but is not valid JSON") from exc
            else:
                parts = [addr.strip().strip('"').strip("'") for addr in text.split(",") if addr.strip()]
                return parts if parts else ["subscriber@example.com"]
        if isinstance(v, list):
            return [str(item).strip() for item in v if str(item).strip()]
        return ["subscriber@example.com"]

    @field_validator("database_path", "output_dir", mode="before")
    @classmethod
    def parse_path(cls, v: Union[str, Path]) -> Path:
        """Convert string paths to Path objects."""
        return Path(v)


_global_settings: Optional[Settings] = None


def get_settings() -> Settings:
    """Retrieve global cached settings instance."""
    global _global_settings
    if _global_settings is None:
        _global_settings = Settings()
    return _global_settings


def reset_settings(new_settings: Optional[Settings] = None) -> None:
    """Reset global settings (useful for tests)."""
    global _global_settings
    _global_settings = new_settings
