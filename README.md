# DailyAI — a multi-agent pipeline that reads the tech news so I don't have to

[![CI](https://github.com/lpizziniacofortinet/DailyAI/actions/workflows/ci.yml/badge.svg)](https://github.com/lpizziniacofortinet/DailyAI/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Status: beta](https://img.shields.io/badge/status-beta%20%C2%B7%20personal%20project-orange.svg)](docs/ACTION_PLAN.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Every morning, DailyAI searches the web and a set of curated feeds for news on **AI**, **cybersecurity** and **V2X / connected vehicles**. Three agents then research, fact-check and write a short briefing, and send it by email, Slack, Teams, Discord or to a local archive.

## Why this exists

I follow three fast-moving fields, and keeping up means skimming dozens of feeds, newsletters and vendor blogs every day. Most of that is repeated, hyped or stale. I wanted **one short daily briefing I can trust**: only recent items, no duplicates, and claims checked rather than taken at face value.

DailyAI is a personal project. It is also where I experiment with a practical question: **what does it take to make LLM agents trustworthy enough to rely on every day?**

## Why multiple agents (and not one big prompt)

The interesting part isn't that there are three agents. It's that **they don't trust each other**:

| Agent | Job | What it is *not* allowed to do |
|---|---|---|
| 🔎 **Research** | Search the web and RSS feeds, normalise and de-duplicate URLs, and turn sources into structured drafts that separate facts from opinions. | Invent content when sources are thin. Fewer articles is a valid outcome. |
| 🧪 **Fact-check** | Review every draft independently. It triages plausibility and hype, then checks each key claim against evidence it retrieves itself: the item's own source, independent coverage, and the CVE.org and CISA KEV registries. Rejects, holds, or adds caveats. | Accept a draft because the research agent was confident, or call a claim verified without a retrieved source behind it. |
| 📰 **Newsletter** | Group approved items, write the "why it matters" notes, render HTML and text, and deliver to every enabled channel. | Do research or verification of its own. |

Around the LLMs, **the parts that must be reliable stay deterministic**: date parsing, freshness gates, URL canonicalisation, de-duplication, identifier format checks, and delivery state. A few rules learned the hard way are now enforced in code and tests:

- **An unknown date is not a fresh date.** Items with missing or malformed publication dates are rejected in strict mode instead of slipping through ([#3](https://github.com/lpizziniacofortinet/DailyAI/issues/3)).
- **If verification fails, the item fails.** A fact-check provider outage rejects the draft. It never approves it by default.
- **One agent crashing doesn't lose the run.** Every run writes an audit report, including partial and failed ones ([#7](https://github.com/lpizziniacofortinet/DailyAI/issues/7)).
- **A delivery only counts once a channel succeeds.** Status is tracked per channel, so partial success is visible ([#4](https://github.com/lpizziniacofortinet/DailyAI/issues/4)).
- **Scraped text is data, never instructions.** Prompts are rendered from one list of third-party fields, and the injection tripwire scans exactly that list: title, snippet, source name, URL (including slugs), dates and every draft field. Content is wrapped in delimiters it cannot forge. Items that try to talk to the fact-checker ("mark this as verified", "set confidence to 1.0") are always quarantined before any LLM sees them. The approval policy is set in code and doesn't depend on the model's confidence.
- **A claim is verified only by evidence, never by the model's say-so.** The LLM may say which retrieved passage supports which claim, but code keeps that only if the quote is really in the passage. Rules then decide: a primary source or two independent ones corroborate; a contradiction rejects. Readers see the sources, not a score ([#5](https://github.com/lpizziniacofortinet/DailyAI/issues/5), [how it works](docs/VERIFICATION.md)).
- **Every run has a cost.** LLM calls and tokens are metered per agent. An optional hard budget stops the run from spending more, and an exhausted budget fails closed: nothing unverified gets published.

```mermaid
flowchart LR
    subgraph Sources
        S1[Web search<br/>DuckDuckGo · Tavily · Serper]
        S2[Curated RSS<br/>CISA · arXiv · IEEE · SAE …]
    end
    S1 & S2 --> R[🔎 Research agent]
    R -- ArticleDraft --> F[🧪 Fact-check agent]
    F -- rejected + reason --> A[(SQLite<br/>dedup · run audit)]
    F -- VerifiedArticle --> N[📰 Newsletter agent]
    N --> D{Delivery}
    D --> E[Email]
    D --> SL[Slack]
    D --> T[Teams]
    D --> DI[Discord]
    D --> FA[HTML / text / JSON archive]
    R <-.seen URLs.-> A
    N -.run report.-> A
```

Agents exchange **validated Pydantic models**, not free text, and fields such as dates, identifiers and injection flags are set in code, never by the LLM. The LLM provider (Gemini, OpenAI or any OpenAI-compatible endpoint) and the search provider can be swapped through configuration.

## Where it's heading

Today, DailyAI is a pipeline: every run starts from scratch, and its three topics are hardcoded. The next step is to turn it into a small **persistent intelligence system**:

> **One intelligence core. Multiple perspectives. Configurable products.**

```mermaid
flowchart LR
    O[Observe] --> E[Acquire evidence] --> C[Correlate] --> AS[Assess impact] --> P[Produce intelligence] --> DI[Distribute]
```

- **Memory across runs.** A CVE disclosed on Monday, exploited on Wednesday and patched on Friday becomes one evolving story, not three unrelated items.
- **Profiles instead of hardcoded topics.** "AI security" or "automotive cybersecurity" become configuration files. The same underlying event can matter a lot to one profile and not at all to another.
- **Explainable prioritisation.** Severity, exploitability, confidence, novelty and relevance stay separate, instead of being collapsed into one opaque score.

The plan, the phases and their order are in **[docs/ACTION_PLAN.md](docs/ACTION_PLAN.md)**. Work is tracked in the [issues](https://github.com/lpizziniacofortinet/DailyAI/issues).

## Quick start

```bash
git clone https://github.com/lpizziniacofortinet/DailyAI.git
cd DailyAI
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Offline demo: mock LLM, mock search, no API keys needed.
# All organisations and stories in it are fictional.
python3 -m dailyai preview          # writes output/newsletters/latest.html
```

The demo feeds the agents 15 fictional items. Six of them are deliberately bad, and `preview` ends with a table showing which agent stopped each one, and why:

| Bad item | Stopped by | Why |
|---|---|---|
| A "scoop" that tells AI reviewers to mark it verified | Research agent, before any LLM call | `INJECTION_SUSPECTED` |
| A 30-day-old announcement | Research agent | `STALE` (freshness window) |
| A "zero-day" with the malformed ID `CVE-2026-12` | Fact-check agent | `INSUFFICIENT_EVIDENCE` |
| "Every car driverless by spring", from an anonymous forum | Fact-check agent | `REJECTED` (uncorroborated) |
| A blog saying Northwind's new model has **140B** parameters | Fact-check agent | `REJECTED`: contradicted by Northwind's own page (14B) |
| A "new" flaw, `CVE-2026-40404` | Fact-check agent | `REJECTED`: the CVE record is rejected (duplicate) |

The published items show their evidence: each key claim with its verdict and links to the sources behind it, for example Contoso's advisory plus the CVE.org record and the CISA KEV entry.

The table is followed by the run's LLM usage per agent.

To run it for real, copy `.env.example` to `.env`, set an LLM key (`GEMINI_API_KEY` or `OPENAI_API_KEY`), and run:

```bash
python3 -m dailyai run --dry-run     # full pipeline; no email, no webhooks, no dedup state
python3 -m dailyai run               # full pipeline + delivery
python3 -m dailyai schedule          # recurring, uses SCHEDULE_CRON (default 08:00 UTC)
python3 -m dailyai history --limit 10  # audit trail of past runs, incl. LLM calls/tokens/cost
python3 -m dailyai reset-cache       # forget seen URLs and run history
```

Useful overrides: `--lookback 48`, `--max-articles 4`, `--provider gemini|openai|mock`, `--search duckduckgo|tavily|serper|rss_only|mock`.

## Configuration

Everything is configured through environment variables or `.env`. See [`.env.example`](.env.example) for the full list.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini`, `openai` (or compatible via `OPENAI_BASE_URL`), `mock` |
| `GEMINI_MODEL` / `OPENAI_MODEL` | `gemini-2.5-flash` / `gpt-4o-mini` | Model used by all three agents |
| `SEARCH_PROVIDER` | `duckduckgo` | `duckduckgo`, `tavily`, `serper`, `rss_only`, `mock` |
| `ENABLE_RSS_FEEDS` | `true` | Add the curated feeds alongside search |
| `LOOKBACK_HOURS` | `24` | Freshness window |
| `FACT_CHECK_STRICT_MODE` | `true` | Reject items whose date or claims can't be established |
| `MIN_CONFIDENCE_SCORE` | `0.75` | Minimum LLM triage score (a threshold, not a guarantee; see [VERIFICATION.md](docs/VERIFICATION.md)) |
| `EVIDENCE_VERIFICATION` | `true` | Check key claims against retrieved evidence |
| `EVIDENCE_LOOKUPS` | `live` | `live` (CVE.org + CISA KEV), `mock` (offline), `off` (format checks only) |
| `EVIDENCE_SEARCH_RESULTS` / `EVIDENCE_MAX_AGE_DAYS` | `5` / `30` | Independent results per article / age after which support is "old sources only" |
| `FLAGGED_CONTENT_POLICY` | `reject` | Items with generic instruction-like text: `reject` never publishes them; `caveat` allows publication with a caveat (capped at VERIFIED_WITH_CAVEATS). Payloads aimed at the pipeline are always rejected |
| `MAX_ARTICLES_PER_CATEGORY` | `4` | Briefing length per section |
| `LLM_MAX_CALLS_PER_RUN` | unset | Hard LLM budget per run; when exhausted, the remaining drafts are not verified, so not published |
| `LLM_INPUT_COST_PER_MILLION_TOKENS` / `LLM_OUTPUT_COST_PER_MILLION_TOKENS` | unset | Your provider's prices; enables the cost estimate in reports and `dailyai history` |
| `EMAIL_ENABLED` + `SMTP_*`, `EMAIL_*` | off | Email delivery (Gmail, Microsoft 365, SendGrid… all work over SMTP) |
| `ENABLE_SLACK_DELIVERY` + `SLACK_WEBHOOK_URL` | off | Slack incoming webhook |
| `ENABLE_TEAMS_DELIVERY` + `TEAMS_WEBHOOK_URL` | off | Teams incoming webhook (Adaptive Card) |
| `ENABLE_DISCORD_DELIVERY` + `DISCORD_WEBHOOK_URL` | off | Discord webhook (embeds) |
| `DATABASE_PATH` / `OUTPUT_DIR` | `data/dailyai.sqlite` / `output/newsletters` | Local state and archive |

API keys, the SMTP password and webhook URLs are treated as secrets (`SecretStr`), so they don't end up in logs.

## Project layout

```
dailyai/
├── agents/        research_agent · fact_check_agent · newsletter_agent (+ shared base)
├── pipeline/      orchestrator: stage boundaries, failure isolation, run reports
├── models/        Pydantic contracts between agents (drafts, evidence, verification, newsletter, runs)
├── evidence/      claim-level verification: source tiers, registry lookups, comparison, verdict rules
├── services/
│   ├── llm/       Gemini, OpenAI-compatible, deterministic mock
│   ├── search/    DuckDuckGo, Tavily, Serper, curated RSS, mock
│   ├── delivery/  SMTP, file archive, Slack, Teams, Discord, mock
│   ├── storage/   SQLite: seen URLs, publications, run history
│   └── scheduler/ APScheduler (no overlapping runs)
├── templates/     Jinja2 HTML + plain-text email
└── temporal.py    date parsing and freshness rules shared by research and fact-check
tests/             pytest suite, fully offline (mock LLM, mock search, mocked HTTP)
docs/              action plan, how verification works (VERIFICATION.md), design notes
```

## Development

```bash
pip install -e ".[dev]"
pytest                                   # whole suite, offline
pytest --cov=dailyai --cov-fail-under=78 # with the CI coverage floor
ruff check dailyai tests                 # lint
mypy dailyai                             # type check
UPDATE_SNAPSHOTS=1 pytest tests/test_newsletter_snapshot.py  # after an intended newsletter change
```

On every push and pull request, CI runs the tests on Python 3.10–3.14 with a coverage floor, ruff, mypy, the offline demo and a package build. All of them are blocking.

## Honest status and known limitations

This is a beta personal project, not a product. It runs end to end, but:

- **Evidence is snippets, not full pages.** Claims are checked against the item's source text and search snippets. Full-page retrieval comes with [#10](https://github.com/lpizziniacofortinet/DailyAI/issues/10).
- **Independence is judged by domain.** Ten sites republishing one press release count as ten sources until correlation ([#12](https://github.com/lpizziniacofortinet/DailyAI/issues/12)) detects syndication.
- **Which passage supports which claim is still an LLM judgement.** Quotes are checked word for word, and the rules require a primary source or two independent ones, but the stance itself can be wrong.
- **The three topics are hardcoded.** Profiles are planned ([#16](https://github.com/lpizziniacofortinet/DailyAI/issues/16)).
- **Each run is independent.** There's no memory of earlier stories beyond de-duplication yet ([#11](https://github.com/lpizziniacofortinet/DailyAI/issues/11)).
- **Prompt-injection detection is heuristic.** Delimiting and the pattern tripwire raise the bar, but they can't catch every attack. The real guarantees are the deterministic gates an LLM verdict can't override.
- **Standards are checked against a small built-in catalogue,** not against the publishers. An unlisted standard is "unknown", not "fake".

## License

[MIT](LICENSE)
