"""Golden snapshot tests for the rendered newsletter.

The current newsletter is the first product and the regression target while
the architecture evolves (see docs/ACTION_PLAN.md, Phase 0). Any change to the
HTML or plain-text output makes these tests fail until the snapshot is
deliberately refreshed:

    UPDATE_SNAPSHOTS=1 pytest tests/test_newsletter_snapshot.py

Review the diff of tests/snapshots/ before committing a refresh.
"""

import os
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from dailyai.agents.newsletter_agent import NewsletterAgent
from dailyai.models.article import ArticleDraft, DomainType
from dailyai.models.evidence import (
    Claim,
    ClaimAssessment,
    ClaimVerdict,
    EvidenceOrigin,
    EvidenceRecord,
    EvidenceReport,
    IdentifierCheck,
    IdentifierKind,
    SourceTier,
    Stance,
)
from dailyai.models.fact_check import VerificationResult, VerificationStatus, VerifiedArticle
from dailyai.services.llm.mock import MockLLMClient

SNAPSHOT_DIR = Path(__file__).parent / "snapshots"
FIXED_TIME = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)


def _record(url, publisher, domain, tier, origin, quote, stance=Stance.SUPPORTS):
    return EvidenceRecord(
        url=url, publisher=publisher, domain=domain, tier=tier, origin=origin, stance=stance, quote=quote,
        retrieved_at=FIXED_TIME, published_at="2026-11-30",
    )


CONTOSO_EVIDENCE = EvidenceReport(
    claims=[
        ClaimAssessment(
            claim=Claim(id="c1", text="Contoso released fixed firmware for CVE-2026-31337."),
            verdict=ClaimVerdict.CORROBORATED,
            evidence=[
                _record("https://psirt.contoso.example/advisories/CVE-2026-31337", "Contoso PSIRT", "contoso.example",
                        SourceTier.PRIMARY, EvidenceOrigin.ITEM_SOURCE, "released fixed firmware for CVE-2026-31337"),
                _record("https://www.cve.org/CVERecord?id=CVE-2026-31337", "CVE Program (cve.org)", "cve.org",
                        SourceTier.PRIMARY, EvidenceOrigin.REGISTRY_LOOKUP, "Fixed firmware is available"),
            ],
            rationale="Supported by a primary source.",
        ),
        ClaimAssessment(
            claim=Claim(id="c2", text="Exploitation began two weeks ago."),
            verdict=ClaimVerdict.SINGLE_SOURCE,
            evidence=[
                _record("javascript:alert(1)", "Shady Wire", "shady.example", SourceTier.UNVERIFIED,
                        EvidenceOrigin.INDEPENDENT_SEARCH, "exploitation began two weeks ago"),
            ],
            rationale="Reported by one non-primary source only (Shady Wire).",
        ),
    ],
    identifiers=[
        IdentifierCheck(identifier="CVE-2026-31337", kind=IdentifierKind.CVE, format_valid=True, exists=True,
                        registry_state="PUBLISHED", in_kev=True),
    ],
)


def _article(domain, rank, title, summary, *, source, url, cves=(), standards=(), caveats=(), status=None, evidence=None):
    draft = ArticleDraft(
        id=f"draft-{domain.value}-{rank}",
        domain=domain,
        title=title,
        summary=summary,
        key_points=[summary],
        facts=[summary],
        source_url=url,
        original_source_name=source,
        published_date="2026-11-30",
        cve_identifiers=list(cves),
        standards_mentioned=list(standards),
        created_at=FIXED_TIME,
    )
    verification = VerificationResult(
        status=status or VerificationStatus.VERIFIED,
        confidence_score=0.9,
        quality_score=0.85,
    )
    return VerifiedArticle(
        draft=draft,
        verification=verification,
        final_headline=title,
        final_summary=summary,
        impact_analysis=f"Why it matters for {domain.value}: fixed snapshot text.",
        caveats_and_uncertainty=list(caveats),
        relevance_rank=rank,
        evidence=evidence,
        is_approved=True,
        verification_timestamp=FIXED_TIME,
    )


ARTICLES = [
    _article(
        DomainType.AI, 1,
        "Northwind Labs releases open-weight 14B reasoning model",
        "Weights, recipe and evaluation code are public.",
        source="Northwind Labs Blog", url="https://northwind-labs.example/blog/nw-reason-14b",
    ),
    _article(
        DomainType.AI, 2,
        "Study: assistants cite outdated API docs <script>alert(1)</script>",
        "21% of answers relied on deprecated documentation & old examples.",
        source="Halden Institute", url="https://halden-institute.example/papers/stale-docs",
        caveats=["Analysts expect vendors to add version-aware retrieval."],
        status=VerificationStatus.VERIFIED_WITH_CAVEATS,
    ),
    _article(
        DomainType.CYBERSECURITY, 1,
        "Contoso patches exploited VPN authentication bypass (CVE-2026-31337)",
        "Fixed firmware is available; limited exploitation confirmed.",
        source="Contoso PSIRT", url="https://psirt.contoso.example/advisories/CVE-2026-31337",
        cves=["CVE-2026-31337"],
        evidence=CONTOSO_EVIDENCE,
    ),
    _article(
        DomainType.V2X, 1,
        "Tailspin Mobility completes C-V2X roadside unit corridor trial",
        "18 roadside units and 60 trucks using 3GPP Release 16 sidelink.",
        source="Tailspin Mobility", url="https://tailspin-mobility.example/news/corridor-trial",
        standards=["3GPP Release 16"],
    ),
]


@pytest.fixture
def rendered(test_settings):
    agent = NewsletterAgent(settings=test_settings, llm_client=MockLLMClient(), delivery_channels=[])
    sections = agent._build_sections(ARTICLES)
    return agent._render_newsletter(
        newsletter_id="nl-snapshot",
        title="[DailyAI Intelligence] Snapshot edition",
        date_str="Monday, November 30, 2026",
        sections=sections,
        total_articles=len(ARTICLES),
    )


def _check(name: str, actual: str) -> None:
    path = SNAPSHOT_DIR / name
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not path.exists():
        SNAPSHOT_DIR.mkdir(exist_ok=True)
        path.write_text(actual, encoding="utf-8")
        if os.environ.get("UPDATE_SNAPSHOTS") != "1":
            pytest.fail(f"Snapshot {name} did not exist and was created; review and commit it.")
        return
    expected = path.read_text(encoding="utf-8")
    assert actual == expected, (
        f"Rendered output differs from tests/snapshots/{name}. If the change is intended, "
        "run UPDATE_SNAPSHOTS=1 pytest tests/test_newsletter_snapshot.py and review the diff."
    )


def test_html_newsletter_matches_snapshot(rendered):
    _check("newsletter.html", rendered[0])


def test_text_newsletter_matches_snapshot(rendered):
    _check("newsletter.txt", rendered[1])


def test_html_escapes_untrusted_headlines(rendered):
    html = rendered[0]
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_plain_text_is_not_html_escaped(rendered):
    text = rendered[1]
    assert "&amp;" not in text and "&lt;" not in text
    assert "deprecated documentation & old examples" in text


def test_no_numeric_score_is_presented_as_a_guarantee(rendered):
    html, text = rendered
    assert "Verification Score" not in html and "Verification:" not in text
    source_lines = [line for line in text.splitlines() if line.strip().startswith("Source:")]
    assert source_lines and not any(re.search(r"\d+%", line) for line in source_lines)


def test_evidence_links_support_the_key_claims(rendered):
    html, text = rendered
    assert "1 of 2 key claims corroborated" in html
    assert 'href="https://www.cve.org/CVERecord?id=CVE-2026-31337"' in html
    assert "(official registry)" in html and "(the organisation&#39;s own statement)" in html
    assert "CVE-2026-31337: exists, in CISA KEV" in text
    assert "Evidence: not checked" in text  # articles without evidence say so plainly


def test_untrusted_evidence_links_cannot_inject_javascript(rendered):
    html, text = rendered
    assert "javascript:" not in html and "javascript:" not in text
    assert 'href="#"' in html
