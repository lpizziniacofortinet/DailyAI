"""Smoke tests for the CLI, including the offline demo shown in the README."""

from click.testing import CliRunner

from dailyai.cli import cli


def test_preview_runs_offline_and_shows_every_safeguard(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no local .env, outputs stay in tmp
    monkeypatch.setenv("COLUMNS", "200")
    # Even if webhooks were enabled in the environment, preview must not contact them.
    monkeypatch.setenv("ENABLE_SLACK_DELIVERY", "true")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T0/B0/should-not-be-called")

    result = CliRunner().invoke(cli, ["--log-level", "WARNING", "preview"])

    assert result.exit_code == 0, result.output
    out = result.output
    assert "Agent decisions" in out
    assert "INJECTION_SUSPECTED" in out  # AI item addressing the fact-checker
    assert "STALE" in out  # 30-day-old V2X item
    assert "CVE-2026-12" in out  # malformed identifier
    assert "corroborated" in out  # unsupported forum claim
    assert "contradicted" in out.lower()  # 140B vs 14B, contradicted by Northwind's own page
    assert "CVE Program" in out  # CVE-2026-40404 rejected by the registry
    assert "LLM usage" in out
    assert (tmp_path / "output" / "newsletters" / "latest.html").exists()


def test_history_shows_usage_columns(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COLUMNS", "200")
    runner = CliRunner()
    assert runner.invoke(cli, ["--log-level", "WARNING", "preview"]).exit_code == 0
    result = runner.invoke(cli, ["history", "--limit", "1"])
    assert result.exit_code == 0, result.output
    assert "LLM calls" in result.output
