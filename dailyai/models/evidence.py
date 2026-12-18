"""Claim-level evidence models (issue #5).

A claim's verdict is decided by deterministic rules (``dailyai.evidence.rules``)
from evidence records that the pipeline retrieved itself. The LLM may say
whether a retrieved passage supports or contradicts a claim, and quote it, but
it can never supply a URL, a source, or a passage, and its quote is kept only
if it appears verbatim in the retrieved text.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class SourceTier(str, Enum):
    """How much a source can establish on its own (see docs/VERIFICATION.md)."""

    PRIMARY = "PRIMARY"
    """The authority for the fact: a registry (CVE.org, CISA KEV), a standards body,
    or the organisation the claim is about speaking for itself."""
    AUTHORITATIVE_SECONDARY = "AUTHORITATIVE_SECONDARY"
    """Established outlets with editorial standards reporting on the fact."""
    UNVERIFIED = "UNVERIFIED"
    """Anything else, including unknown sites, blogs and social media."""


class EvidenceOrigin(str, Enum):
    """How the evidence was obtained. Never 'the model said so'."""

    REGISTRY_LOOKUP = "REGISTRY_LOOKUP"  # deterministic API lookup (CVE.org, CISA KEV, standards catalogue)
    ITEM_SOURCE = "ITEM_SOURCE"  # the text of the item's own source
    INDEPENDENT_SEARCH = "INDEPENDENT_SEARCH"  # a separate search result about the same story


class Stance(str, Enum):
    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"


class EvidenceRecord(BaseModel):
    """One retrieved passage that supports or contradicts a claim."""

    url: str = Field(..., description="Canonical URL of the page or registry record the passage comes from")
    publisher: str = Field(..., description="Publisher or registry name")
    domain: str = Field(..., description="Registrable domain, used to judge independence between sources")
    tier: SourceTier
    origin: EvidenceOrigin
    stance: Stance
    quote: str = Field(..., description="Exact passage from the retrieved text (checked by code, not trusted from the LLM)")
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    published_at: Optional[str] = Field(default=None, description="Publication date of the source, if known")
    updated_at: Optional[str] = Field(default=None, description="Last update of the source, if known")

    @property
    def source_label(self) -> str:
        """What kind of source this is, in reader terms."""
        if self.origin is EvidenceOrigin.REGISTRY_LOOKUP:
            return "official registry"
        if self.tier is SourceTier.PRIMARY:
            return "the organisation's own statement" if self.origin is EvidenceOrigin.ITEM_SOURCE else "primary source"
        if self.tier is SourceTier.AUTHORITATIVE_SECONDARY:
            return "established outlet"
        return "other source"


class ClaimKind(str, Enum):
    EVENT = "EVENT"  # something happened / was released / was announced
    QUANTITATIVE = "QUANTITATIVE"  # contains figures that can be wrong
    IDENTIFIER = "IDENTIFIER"  # about a CVE or standard identifier


class Claim(BaseModel):
    """An atomic, checkable assertion taken from a draft."""

    id: str = Field(..., description="Stable id within the article, e.g. 'c1'")
    text: str
    kind: ClaimKind = ClaimKind.EVENT
    key: bool = Field(default=True, description="Key claims decide whether the article can be approved")


class ClaimVerdict(str, Enum):
    """Evidence-based verdicts. Only CORROBORATED counts as verified."""

    CORROBORATED = "CORROBORATED"  # a primary source, or two independent sources, support it
    SINGLE_SOURCE = "SINGLE_SOURCE"  # supported by one non-primary source only
    DISPUTED = "DISPUTED"  # independent sources disagree and no primary source settles it
    CONTRADICTED = "CONTRADICTED"  # a primary source, or sources with no support on the other side, contradict it
    UNSUPPORTED = "UNSUPPORTED"  # evidence was retrievable but none addresses the claim
    STALE = "STALE"  # all supporting evidence predates the reporting window (possibly recycled news)
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"  # sources could not be reached: unknown, never treated as verified


VERIFIED_VERDICTS = frozenset({ClaimVerdict.CORROBORATED})

VERDICT_LABELS = {
    ClaimVerdict.CORROBORATED: "Corroborated",
    ClaimVerdict.SINGLE_SOURCE: "Single source",
    ClaimVerdict.DISPUTED: "Disputed",
    ClaimVerdict.CONTRADICTED: "Contradicted",
    ClaimVerdict.UNSUPPORTED: "Not confirmed",
    ClaimVerdict.STALE: "Old sources only",
    ClaimVerdict.SOURCE_UNAVAILABLE: "Could not check",
}


class ClaimAssessment(BaseModel):
    """The evidence-based decision for one claim, with its rationale."""

    claim: Claim
    verdict: ClaimVerdict
    evidence: List[EvidenceRecord] = Field(default_factory=list)
    rationale: str = Field(..., description="Why the rules reached this verdict, in plain words")

    @model_validator(mode="after")
    def _verified_requires_evidence(self) -> ClaimAssessment:
        # Acceptance criterion of #5: a claim cannot be marked verified without evidence.
        if self.verdict in VERIFIED_VERDICTS and not any(e.stance is Stance.SUPPORTS for e in self.evidence):
            raise ValueError("a claim cannot be CORROBORATED without at least one supporting evidence record")
        if self.verdict is ClaimVerdict.CONTRADICTED and not any(e.stance is Stance.CONTRADICTS for e in self.evidence):
            raise ValueError("a claim cannot be CONTRADICTED without at least one contradicting evidence record")
        return self

    @property
    def verdict_label(self) -> str:
        return VERDICT_LABELS[self.verdict]

    @property
    def supporting(self) -> List[EvidenceRecord]:
        return [e for e in self.evidence if e.stance is Stance.SUPPORTS]

    @property
    def contradicting(self) -> List[EvidenceRecord]:
        return [e for e in self.evidence if e.stance is Stance.CONTRADICTS]


class IdentifierKind(str, Enum):
    CVE = "CVE"
    STANDARD = "STANDARD"


class IdentifierCheck(BaseModel):
    """Format validity and existence are separate questions with separate answers."""

    identifier: str
    kind: IdentifierKind
    format_valid: bool = Field(..., description="Matches the official identifier syntax")
    exists: Optional[bool] = Field(
        default=None,
        description="True/False from an authoritative lookup; None when unknown (not looked up or service unavailable)",
    )
    registry_state: Optional[str] = Field(
        default=None, description="Registry state, e.g. CVE 'PUBLISHED' or 'REJECTED', or 'NOT_FOUND'"
    )
    in_kev: Optional[bool] = Field(
        default=None, description="Listed in CISA KEV (known exploited); None when unknown"
    )
    lookup_error: Optional[str] = Field(default=None, description="Why existence could not be established")
    source_urls: List[str] = Field(default_factory=list, description="Registry pages consulted")

    @property
    def status_label(self) -> str:
        if not self.format_valid:
            return "malformed"
        if self.registry_state == "REJECTED":
            return "rejected by registry"
        if self.exists is True:
            return "exists" + (", in CISA KEV" if self.in_kev else "")
        if self.exists is False:
            return "no published record"
        return "existence unknown"


class Passage(BaseModel):
    """A piece of retrieved text offered to the comparison step. Provenance is set by code."""

    id: str = Field(..., description="Short id the comparison step must cite, e.g. 'p3'")
    url: str
    publisher: str
    domain: str
    tier: SourceTier
    origin: EvidenceOrigin
    text: str
    published_at: Optional[str] = None
    updated_at: Optional[str] = None
    owner_of: List[str] = Field(
        default_factory=list,
        description="Entities whose own domain this is; it is primary only for claims naming one of them",
    )


class PassageJudgement(BaseModel):
    """The comparison step's only output: does passage P support or contradict claim C, and where."""

    claim_id: str = Field(..., description="Id of the claim, e.g. 'c1'")
    passage_id: str = Field(..., description="Id of the passage, e.g. 'p2'")
    stance: Literal["SUPPORTS", "CONTRADICTS"]
    quote: str = Field(..., description="Exact words copied from the passage that support or contradict the claim")


class ComparisonResult(BaseModel):
    judgements: List[PassageJudgement] = Field(
        default_factory=list,
        description="Only pairs where the passage directly addresses the claim; omit unrelated passages",
    )


class EvidenceReport(BaseModel):
    """Everything the evidence stage established for one article."""

    claims: List[ClaimAssessment] = Field(default_factory=list)
    identifiers: List[IdentifierCheck] = Field(default_factory=list)
    sources_consulted: int = Field(default=0, description="Passages retrieved and offered for comparison")
    passages_discarded: List[str] = Field(
        default_factory=list,
        description="Passages excluded before comparison (e.g. injection markers), with the reason",
    )
    notes: List[str] = Field(default_factory=list, description="Degradations, such as a search or lookup failure")

    @property
    def key_claims(self) -> List[ClaimAssessment]:
        return [c for c in self.claims if c.claim.key]

    def count(self, verdict: ClaimVerdict, key_only: bool = True) -> int:
        pool = self.key_claims if key_only else self.claims
        return sum(1 for c in pool if c.verdict is verdict)

    @property
    def summary(self) -> str:
        """Short human summary, e.g. '2 of 3 key claims corroborated'."""
        key = self.key_claims
        if not key:
            return "no checkable claims"
        corroborated = self.count(ClaimVerdict.CORROBORATED)
        return f"{corroborated} of {len(key)} key claim{'s' if len(key) != 1 else ''} corroborated"
