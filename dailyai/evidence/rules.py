"""Deterministic verdict rules (issue #5). No LLM is involved here.

The LLM's only input to these rules is a stance (supports / contradicts) for a
passage the pipeline retrieved itself, with a quote that code has checked
against that passage. Everything else (which sources count, how many, how old)
is decided here and documented in docs/VERIFICATION.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Sequence

from dailyai.evidence.sources import is_user_generated
from dailyai.models.evidence import (
    Claim,
    ClaimAssessment,
    ClaimVerdict,
    EvidenceOrigin,
    EvidenceRecord,
    EvidenceReport,
    IdentifierKind,
    SourceTier,
    Stance,
)
from dailyai.models.fact_check import VerificationStatus
from dailyai.temporal import parse_publication_date


def _independent_domains(records: Sequence[EvidenceRecord]) -> set:
    return {r.domain for r in records if not is_user_generated(r.domain)}


def _is_stale(records: Sequence[EvidenceRecord], now: datetime, max_age_days: int) -> bool:
    """True when every supporting non-registry record is dated and older than the window."""
    if any(r.origin is EvidenceOrigin.REGISTRY_LOOKUP for r in records):
        return False  # a registry record is valid support whatever its age
    cutoff = now - timedelta(days=max_age_days)
    dated = []
    for r in records:
        parsed = parse_publication_date(r.published_at) if r.published_at else None
        if parsed is None:
            return False  # an undated record cannot show the claim is old news
        dated.append(parsed)
    return bool(dated) and all(d < cutoff for d in dated)


def decide_claim(
    claim: Claim,
    evidence: Sequence[EvidenceRecord],
    *,
    sources_unavailable: bool,
    now: Optional[datetime] = None,
    max_age_days: int = 30,
) -> ClaimAssessment:
    """Decide a claim's verdict from retrieved evidence only."""
    now = now or datetime.now(timezone.utc)
    supports = [e for e in evidence if e.stance is Stance.SUPPORTS]
    contradicts = [e for e in evidence if e.stance is Stance.CONTRADICTS]
    primary_sup = [e for e in supports if e.tier is SourceTier.PRIMARY]
    primary_con = [e for e in contradicts if e.tier is SourceTier.PRIMARY]
    sup_domains = _independent_domains(supports)
    con_domains = _independent_domains(contradicts)

    def done(verdict: ClaimVerdict, rationale: str) -> ClaimAssessment:
        return ClaimAssessment(claim=claim, verdict=verdict, evidence=list(evidence), rationale=rationale)

    if primary_con and not primary_sup:
        names = ", ".join(sorted({e.publisher for e in primary_con}))
        return done(ClaimVerdict.CONTRADICTED, f"Contradicted by a primary source ({names}).")
    if primary_con and primary_sup:
        return done(ClaimVerdict.DISPUTED, "Primary sources disagree.")

    if primary_sup:
        names = ", ".join(sorted({e.publisher for e in primary_sup}))
        if _is_stale(supports, now, max_age_days):
            return done(ClaimVerdict.STALE, f"Supported only by sources older than {max_age_days} days ({names}).")
        note = " Some secondary sources disagree." if contradicts else ""
        return done(ClaimVerdict.CORROBORATED, f"Supported by a primary source ({names}).{note}")

    if contradicts and not supports:
        names = ", ".join(sorted({e.publisher for e in contradicts}))
        return done(ClaimVerdict.CONTRADICTED, f"Contradicted by {names}, and no source supports it.")
    if contradicts and supports:
        return done(
            ClaimVerdict.DISPUTED,
            f"Sources disagree: {len(sup_domains)} supporting, {len(con_domains)} contradicting; no primary source settles it.",
        )

    if supports:
        if _is_stale(supports, now, max_age_days):
            return done(ClaimVerdict.STALE, f"Supporting sources are all older than {max_age_days} days.")
        if len(sup_domains) >= 2:
            return done(
                ClaimVerdict.CORROBORATED,
                f"Supported by {len(sup_domains)} independent sources ({', '.join(sorted(sup_domains))}).",
            )
        only = supports[0].publisher
        return done(ClaimVerdict.SINGLE_SOURCE, f"Reported by one non-primary source only ({only}).")

    if sources_unavailable:
        return done(
            ClaimVerdict.SOURCE_UNAVAILABLE,
            "Sources needed to check this claim could not be reached; its status is unknown, not verified.",
        )
    return done(ClaimVerdict.UNSUPPORTED, "No retrieved source addresses this claim.")


@dataclass
class ArticleDecision:
    """The evidence stage's ceiling on an article's verification status."""

    status: VerificationStatus
    reasons: List[str] = field(default_factory=list)  # why it was rejected / held
    caveats: List[str] = field(default_factory=list)  # shown to readers when published


_LABEL = {
    ClaimVerdict.SINGLE_SOURCE: "reported by one source only",
    ClaimVerdict.DISPUTED: "disputed by other sources",
    ClaimVerdict.UNSUPPORTED: "not confirmed by any retrieved source",
    ClaimVerdict.STALE: "only supported by old sources",
    ClaimVerdict.SOURCE_UNAVAILABLE: "could not be checked (sources unavailable)",
}


def decide_article(report: EvidenceReport, *, strict: bool) -> ArticleDecision:
    """Turn claim verdicts and identifier checks into an approval ceiling for the article."""
    reasons: List[str] = []
    caveats: List[str] = []

    for ident in report.identifiers:
        if ident.kind is IdentifierKind.CVE and ident.registry_state == "REJECTED":
            reasons.append(f"{ident.identifier} was rejected by the CVE Program (not a valid vulnerability record).")
        elif ident.kind is IdentifierKind.CVE and ident.exists is False:
            caveats.append(f"{ident.identifier} has no published CVE record yet.")
        elif ident.format_valid and ident.exists is None:
            caveats.append(f"Could not confirm that {ident.identifier} exists ({ident.lookup_error or 'not checked'}).")

    for assessment in report.key_claims:
        if assessment.verdict is ClaimVerdict.CONTRADICTED:
            reasons.append(f'Key claim contradicted: "{assessment.claim.text}". {assessment.rationale}')

    if reasons:
        return ArticleDecision(VerificationStatus.REJECTED, reasons, caveats)

    for assessment in report.key_claims:
        label = _LABEL.get(assessment.verdict)
        if label:
            caveats.append(f'Not corroborated: "{assessment.claim.text}" ({label}).')

    corroborated = report.count(ClaimVerdict.CORROBORATED)
    if corroborated == 0:
        held = f"No key claim is corroborated by evidence ({report.summary})."
        if strict:
            return ArticleDecision(VerificationStatus.INSUFFICIENT_EVIDENCE, [held], caveats)
        caveats.insert(0, held)

    all_key_corroborated = corroborated == len(report.key_claims) and corroborated > 0
    status = (
        VerificationStatus.VERIFIED
        if all_key_corroborated and not caveats
        else VerificationStatus.VERIFIED_WITH_CAVEATS
    )
    return ArticleDecision(status, [], caveats)


_SEVERITY = {
    VerificationStatus.VERIFIED: 0,
    VerificationStatus.VERIFIED_WITH_CAVEATS: 1,
    VerificationStatus.INSUFFICIENT_EVIDENCE: 2,
    VerificationStatus.REJECTED: 3,
}


def stricter(a: VerificationStatus, b: VerificationStatus) -> VerificationStatus:
    """The more severe of two statuses: neither the LLM triage nor the evidence can loosen the other."""
    return a if _SEVERITY[a] >= _SEVERITY[b] else b
