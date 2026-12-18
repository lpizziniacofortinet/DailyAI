"""Deterministic claim and article rules (issue #5 acceptance criteria)."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from dailyai.evidence.rules import decide_article, decide_claim, stricter
from dailyai.evidence.sources import classify_source, registrable_domain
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
from dailyai.models.fact_check import VerificationStatus

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)
CLAIM = Claim(id="c1", text="Contoso released fixed firmware for CVE-2026-31337.")


def ev(url, stance=Stance.SUPPORTS, tier=SourceTier.UNVERIFIED, origin=EvidenceOrigin.INDEPENDENT_SEARCH, published="2026-12-17"):
    return EvidenceRecord(
        url=url,
        publisher=registrable_domain(url),
        domain=registrable_domain(url),
        tier=tier,
        origin=origin,
        stance=stance,
        quote="quoted passage",
        published_at=published,
    )


def decide(evidence, unavailable=False):
    return decide_claim(CLAIM, evidence, sources_unavailable=unavailable, now=NOW, max_age_days=30)


# ------------------------------------------------------------------ verdicts
def test_corroborated_by_a_primary_source():
    a = decide([ev("https://psirt.contoso.example/x", tier=SourceTier.PRIMARY)])
    assert a.verdict is ClaimVerdict.CORROBORATED


def test_corroborated_by_two_independent_sources():
    a = decide([ev("https://news-one.example/a"), ev("https://news-two.example/b")])
    assert a.verdict is ClaimVerdict.CORROBORATED
    assert "2 independent sources" in a.rationale


def test_two_pages_on_one_site_are_one_source():
    a = decide([ev("https://news-one.example/a"), ev("https://blog.news-one.example/b")])
    assert a.verdict is ClaimVerdict.SINGLE_SOURCE


def test_social_media_does_not_count_towards_independence():
    a = decide([ev("https://news-one.example/a"), ev("https://www.reddit.com/r/x")])
    assert a.verdict is ClaimVerdict.SINGLE_SOURCE


def test_contradicted_by_a_primary_source():
    a = decide(
        [
            ev("https://news-one.example/a"),
            ev("https://cve.org/CVERecord?id=X", Stance.CONTRADICTS, SourceTier.PRIMARY, EvidenceOrigin.REGISTRY_LOOKUP),
        ]
    )
    assert a.verdict is ClaimVerdict.CONTRADICTED


def test_contradicted_with_no_support():
    a = decide([ev("https://news-one.example/a", Stance.CONTRADICTS)])
    assert a.verdict is ClaimVerdict.CONTRADICTED


def test_disputed_when_secondary_sources_disagree():
    a = decide([ev("https://news-one.example/a"), ev("https://news-two.example/b", Stance.CONTRADICTS)])
    assert a.verdict is ClaimVerdict.DISPUTED


def test_primary_support_outweighs_secondary_contradiction():
    a = decide(
        [ev("https://psirt.contoso.example/x", tier=SourceTier.PRIMARY), ev("https://news-two.example/b", Stance.CONTRADICTS)]
    )
    assert a.verdict is ClaimVerdict.CORROBORATED
    assert "disagree" in a.rationale


def test_unsupported_when_sources_were_reachable_but_silent():
    assert decide([]).verdict is ClaimVerdict.UNSUPPORTED


def test_unavailable_sources_mean_unknown_not_verified():
    a = decide([], unavailable=True)
    assert a.verdict is ClaimVerdict.SOURCE_UNAVAILABLE
    assert "unknown" in a.rationale


def test_stale_when_all_support_is_old():
    a = decide([ev("https://news-one.example/a", published="2025-01-10"), ev("https://news-two.example/b", published="2025-02-01")])
    assert a.verdict is ClaimVerdict.STALE


def test_undated_support_is_not_called_stale():
    a = decide([ev("https://news-one.example/a", published=None), ev("https://news-two.example/b", published="2025-02-01")])
    assert a.verdict is ClaimVerdict.CORROBORATED


def test_registry_records_are_never_stale():
    a = decide(
        [ev("https://cve.org/x", tier=SourceTier.PRIMARY, origin=EvidenceOrigin.REGISTRY_LOOKUP, published="2019-05-01")]
    )
    assert a.verdict is ClaimVerdict.CORROBORATED


# ------------------------------------------------- no verified without evidence
def test_a_claim_cannot_be_corroborated_without_evidence():
    with pytest.raises(ValidationError, match="without at least one supporting evidence"):
        ClaimAssessment(claim=CLAIM, verdict=ClaimVerdict.CORROBORATED, evidence=[], rationale="trust me")


def test_a_claim_cannot_be_corroborated_by_contradicting_evidence_only():
    with pytest.raises(ValidationError):
        ClaimAssessment(
            claim=CLAIM,
            verdict=ClaimVerdict.CORROBORATED,
            evidence=[ev("https://a.example", Stance.CONTRADICTS)],
            rationale="x",
        )


# ------------------------------------------------------------ article rules
def _report(*verdicts, identifiers=()):
    claims = []
    for i, verdict in enumerate(verdicts):
        evidence = []
        if verdict is ClaimVerdict.CORROBORATED:
            evidence = [ev("https://psirt.contoso.example/x", tier=SourceTier.PRIMARY)]
        elif verdict is ClaimVerdict.CONTRADICTED:
            evidence = [ev("https://a.example", Stance.CONTRADICTS)]
        claims.append(
            ClaimAssessment(claim=Claim(id=f"c{i}", text=f"claim {i}"), verdict=verdict, evidence=evidence, rationale="r")
        )
    return EvidenceReport(claims=claims, identifiers=list(identifiers))


def test_article_with_all_key_claims_corroborated_is_verified():
    d = decide_article(_report(ClaimVerdict.CORROBORATED, ClaimVerdict.CORROBORATED), strict=True)
    assert d.status is VerificationStatus.VERIFIED and not d.caveats


def test_contradicted_key_claim_rejects_the_article():
    d = decide_article(_report(ClaimVerdict.CORROBORATED, ClaimVerdict.CONTRADICTED), strict=True)
    assert d.status is VerificationStatus.REJECTED
    assert "contradicted" in d.reasons[0]


def test_partially_corroborated_article_gets_caveats():
    d = decide_article(_report(ClaimVerdict.CORROBORATED, ClaimVerdict.SINGLE_SOURCE), strict=True)
    assert d.status is VerificationStatus.VERIFIED_WITH_CAVEATS
    assert "one source only" in d.caveats[0]


def test_strict_mode_holds_articles_with_no_corroborated_claim():
    d = decide_article(_report(ClaimVerdict.SINGLE_SOURCE, ClaimVerdict.UNSUPPORTED), strict=True)
    assert d.status is VerificationStatus.INSUFFICIENT_EVIDENCE


def test_non_strict_mode_publishes_uncorroborated_articles_with_a_caveat():
    d = decide_article(_report(ClaimVerdict.SOURCE_UNAVAILABLE), strict=False)
    assert d.status is VerificationStatus.VERIFIED_WITH_CAVEATS
    assert "No key claim is corroborated" in d.caveats[0]


def test_rejected_cve_rejects_the_article():
    ident = IdentifierCheck(
        identifier="CVE-2026-40404", kind=IdentifierKind.CVE, format_valid=True, exists=True, registry_state="REJECTED"
    )
    d = decide_article(_report(ClaimVerdict.CORROBORATED, identifiers=[ident]), strict=True)
    assert d.status is VerificationStatus.REJECTED


def test_unknown_cve_existence_is_a_caveat_not_a_pass():
    ident = IdentifierCheck(
        identifier="CVE-2026-31337", kind=IdentifierKind.CVE, format_valid=True, exists=None, lookup_error="timeout"
    )
    d = decide_article(_report(ClaimVerdict.CORROBORATED, identifiers=[ident]), strict=True)
    assert d.status is VerificationStatus.VERIFIED_WITH_CAVEATS
    assert "Could not confirm" in d.caveats[0]


def test_format_and_existence_are_separate_fields():
    ident = IdentifierCheck(identifier="CVE-2026-31337", kind=IdentifierKind.CVE, format_valid=True)
    assert ident.exists is None and ident.status_label == "existence unknown"


def test_stricter_never_loosens():
    assert stricter(VerificationStatus.VERIFIED, VerificationStatus.REJECTED) is VerificationStatus.REJECTED
    assert stricter(VerificationStatus.VERIFIED_WITH_CAVEATS, VerificationStatus.VERIFIED) is VerificationStatus.VERIFIED_WITH_CAVEATS


# ------------------------------------------------------------- source tiers
def test_vendor_speaking_about_itself_is_primary_but_lookalikes_are_not():
    entities = ["Contoso PSIRT"]
    assert classify_source("https://psirt.contoso.example/a", about_entities=entities) is SourceTier.PRIMARY
    assert classify_source("https://contoso-security-update.example/a", about_entities=entities) is SourceTier.UNVERIFIED
    assert classify_source("https://contoso.attacker.example/a", about_entities=entities) is SourceTier.UNVERIFIED


def test_registries_and_outlets_have_fixed_tiers():
    assert classify_source("https://nvd.nist.gov/vuln/detail/CVE-2024-3400") is SourceTier.PRIMARY
    assert classify_source("https://www.bleepingcomputer.com/news/x") is SourceTier.AUTHORITATIVE_SECONDARY
    assert classify_source("https://random-blog.example/x") is SourceTier.UNVERIFIED


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://www.bbc.co.uk/news/x", "bbc.co.uk"),
        ("https://a.b.example.com/x", "example.com"),
        ("cveawg.mitre.org", "mitre.org"),
    ],
)
def test_registrable_domain(url, expected):
    assert registrable_domain(url) == expected
