"""Deterministic identifier lookups (issue #5): CVE.org, CISA KEV, and a standards catalogue.

Rules:
- Format validity and existence are answered separately (``IdentifierCheck``).
- A service that cannot be reached gives ``exists=None`` (unknown), never True.
- Identifiers are validated against the official syntax *before* they are put
  in a URL, so source text cannot steer a request elsewhere.
- Only fixed hosts are contacted (cveawg.mitre.org, www.cisa.gov).
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import httpx

from dailyai.logging_config import get_logger
from dailyai.models.evidence import EvidenceOrigin, IdentifierCheck, IdentifierKind, Passage, SourceTier

logger = get_logger("evidence.lookups")

# Official CVE ID syntax (CVE JSON 5 schema): ^CVE-[0-9]{4}-[0-9]{4,19}$
CVE_ID_RE = re.compile(r"^CVE-\d{4}-\d{4,19}$")
CVE_API = "https://cveawg.mitre.org/api/cve/{cve_id}"
CVE_PAGE = "https://www.cve.org/CVERecord?id={cve_id}"
KEV_FEED = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
KEV_PAGE = "https://www.cisa.gov/known-exploited-vulnerabilities-catalog"
USER_AGENT = "DailyAI evidence lookup (+https://github.com/lpizziniacofortinet/DailyAI)"

LookupResult = Tuple[IdentifierCheck, List[Passage]]


def normalise_cve(raw: str) -> str:
    return (raw or "").strip().upper()


# --------------------------------------------------------------------- standards
# A small built-in catalogue of standards that appear in DailyAI's domains. Being
# listed here means "this designation exists"; it says nothing about whether the
# standard is the relevant or current one for a claim (the comparison step and
# the reader judge that). Unlisted designations are "unknown", not "fake".
_STANDARD_CATALOGUE = {
    "ISO 26262", "ISO 21448", "ISO/SAE 21434", "ISO 15118", "ISO/IEC 27001", "ISO/IEC 27002",
    "ISO/IEC 42001", "ISO/IEC 23894", "ISO/IEC 22989",
    "IEEE 802.11P", "IEEE 802.11BD", "IEEE 1609.2", "IEEE 802.3", "IEEE 802.1X",
    "SAE J2735", "SAE J3016", "SAE J3061", "SAE J2945/1",
    "ETSI EN 302 637-2", "ETSI EN 302 637-3", "ETSI TS 103 097", "ETSI EN 303 645", "ETSI TS 102 940",
    "NIST SP 800-53", "NIST SP 800-207", "NIST SP 800-218", "NIST SP 800-61", "NIST SP 800-30",
    "NIST SP 800-171", "NIST SP 800-63", "NIST AI 100-1", "NIST CSF 2.0",
    "FIPS 140-3", "FIPS 197", "FIPS 203", "FIPS 204", "FIPS 205",
    "UNECE R155", "UNECE R156",
}
_THREEGPP_RE = re.compile(r"^3GPP\s+(?:RELEASE|REL)[\s-]*(\d{1,2})$")
_STANDARD_SYNTAX = re.compile(
    r"^(3GPP\s+(?:RELEASE|REL)[\s-]*\d{1,2}|ISO(?:/SAE|/IEC)?\s+\d{3,5}(?:-\d+)?|IEEE\s+\d{3,4}(?:\.\d+[A-Z]*)*"
    r"|SAE\s+J\d{3,4}(?:/\d+)?|ETSI\s+(?:EN|TS|TR)\s+\d{3}\s+\d{3}(?:-\d+)?|NIST\s+(?:SP\s+)?\d{3}-\d+[A-Z]?"
    r"|NIST\s+AI\s+\d{3}-\d+|NIST\s+CSF\s+\d\.\d|FIPS\s+\d{2,3}(?:-\d)?|UNECE\s+R\d{2,3})$"
)


def check_standard(raw: str) -> IdentifierCheck:
    """Format check against known naming schemes, existence against the built-in catalogue."""
    name = re.sub(r"\s+", " ", (raw or "").strip().upper())
    format_valid = bool(_STANDARD_SYNTAX.match(name))
    exists: Optional[bool] = None
    state: Optional[str] = None
    error: Optional[str] = None
    match = _THREEGPP_RE.match(name)
    if match:
        release = int(match.group(1))
        # Releases 4-19 are published 3GPP releases; later ones may still be in progress.
        if 4 <= release <= 19:
            exists, state = True, "IN_CATALOGUE"
        else:
            error = "3GPP release outside the built-in catalogue (4-19)"
    elif name in _STANDARD_CATALOGUE:
        exists, state = True, "IN_CATALOGUE"
    elif format_valid:
        error = "not in DailyAI's built-in standards catalogue; not checked with the publisher"
    return IdentifierCheck(
        identifier=raw.strip(),
        kind=IdentifierKind.STANDARD,
        format_valid=format_valid,
        exists=exists,
        registry_state=state,
        lookup_error=error,
    )


# -------------------------------------------------------------------- CVE lookups
class IdentifierLookup(ABC):
    """Looks up CVE identifiers. Implementations must never report unknown as existing."""

    @abstractmethod
    def check_cve(self, raw_id: str) -> LookupResult:
        """Return the identifier check and any retrieved passages (CVE record, KEV entry)."""

    def check_standard(self, raw: str) -> IdentifierCheck:
        return check_standard(raw)

    def reset(self) -> None:
        """Forget cached results. Called at the start of every run, so a long-running
        scheduler never reuses yesterday's CVE records or KEV catalogue."""
        return None  # stateless implementations have nothing to forget


def _malformed(raw_id: str) -> LookupResult:
    return (
        IdentifierCheck(
            identifier=raw_id.strip(),
            kind=IdentifierKind.CVE,
            format_valid=False,
            lookup_error="malformed identifier (expected CVE-YYYY-NNNN, 4-19 digits); not looked up",
        ),
        [],
    )


def _cve_passage(cve_id: str, state: str, record: Dict[str, Any], pid: str) -> Optional[Passage]:
    meta = record.get("cveMetadata") or {}
    cna = (record.get("containers") or {}).get("cna") or {}
    if state == "REJECTED":
        reasons = cna.get("rejectedReasons") or []
        text = next((r.get("value", "") for r in reasons if str(r.get("lang", "")).startswith("en")), "")
        body = f"{cve_id} is REJECTED in the CVE List. {text}".strip()
    else:
        descriptions = cna.get("descriptions") or []
        text = next((d.get("value", "") for d in descriptions if str(d.get("lang", "")).startswith("en")), "")
        assigner = meta.get("assignerShortName") or "its CNA"
        body = f"{cve_id} (published by {assigner}): {text}".strip()
    if not body:
        return None
    return Passage(
        id=pid,
        url=CVE_PAGE.format(cve_id=cve_id),
        publisher="CVE Program (cve.org)",
        domain="cve.org",
        tier=SourceTier.PRIMARY,
        origin=EvidenceOrigin.REGISTRY_LOOKUP,
        text=body[:1500],
        published_at=meta.get("datePublished") or meta.get("dateRejected"),
        updated_at=meta.get("dateUpdated"),
    )


def _kev_passage(cve_id: str, entry: Dict[str, Any], pid: str) -> Passage:
    text = (
        f"CISA added {cve_id} ({entry.get('vendorProject', '?')} {entry.get('product', '?')}: "
        f"{entry.get('vulnerabilityName', '')}) to the Known Exploited Vulnerabilities catalog on "
        f"{entry.get('dateAdded', '?')}, meaning it is known to be exploited in the wild. "
        f"Known ransomware campaign use: {entry.get('knownRansomwareCampaignUse', 'Unknown')}. "
        f"{entry.get('shortDescription', '')}"
    ).strip()
    return Passage(
        id=pid,
        url=KEV_PAGE,
        publisher="CISA Known Exploited Vulnerabilities catalog",
        domain="cisa.gov",
        tier=SourceTier.PRIMARY,
        origin=EvidenceOrigin.REGISTRY_LOOKUP,
        text=text[:1500],
        published_at=entry.get("dateAdded"),
    )


@dataclass
class CveOrgKevLookup(IdentifierLookup):
    """Live lookups: CVE.org record (existence, state) and CISA KEV (known exploitation)."""

    timeout_seconds: float = 10.0
    client: Optional[httpx.Client] = None
    _kev: Optional[Dict[str, Dict[str, Any]]] = field(default=None, init=False)
    _kev_error: Optional[str] = field(default=None, init=False)
    _cache: Dict[str, LookupResult] = field(default_factory=dict, init=False)
    _passage_seq: int = field(default=0, init=False)

    def _http(self) -> httpx.Client:
        if self.client is None:
            self.client = httpx.Client(
                timeout=self.timeout_seconds, headers={"User-Agent": USER_AGENT}, follow_redirects=False
            )
        return self.client

    def reset(self) -> None:
        self._kev = None
        self._kev_error = None
        self._cache = {}
        self._passage_seq = 0

    def _pid(self) -> str:
        self._passage_seq += 1
        return f"r{self._passage_seq}"

    def _load_kev(self) -> None:
        if self._kev is not None or self._kev_error is not None:
            return
        try:
            response = self._http().get(KEV_FEED)
            response.raise_for_status()
            entries = response.json().get("vulnerabilities") or []
            self._kev = {normalise_cve(e.get("cveID", "")): e for e in entries if e.get("cveID")}
        except Exception as exc:  # network, HTTP or JSON error: KEV status unknown
            self._kev_error = f"CISA KEV feed unavailable ({type(exc).__name__})"
            logger.warning(self._kev_error)

    def check_cve(self, raw_id: str) -> LookupResult:
        cve_id = normalise_cve(raw_id)
        if not CVE_ID_RE.fullmatch(cve_id):
            return _malformed(raw_id)
        if cve_id in self._cache:
            return self._cache[cve_id]

        passages: List[Passage] = []
        check = IdentifierCheck(identifier=cve_id, kind=IdentifierKind.CVE, format_valid=True)
        try:
            response = self._http().get(CVE_API.format(cve_id=cve_id))
            if response.status_code == 404:
                check.exists, check.registry_state = False, "NOT_FOUND"
            else:
                response.raise_for_status()
                record = response.json()
                state = str((record.get("cveMetadata") or {}).get("state", "")).upper() or "UNKNOWN"
                check.exists, check.registry_state = True, state
                check.source_urls.append(CVE_PAGE.format(cve_id=cve_id))
                passage = _cve_passage(cve_id, state, record, self._pid())
                if passage:
                    passages.append(passage)
        except Exception as exc:
            check.exists = None
            check.lookup_error = f"CVE.org lookup failed ({type(exc).__name__})"
            logger.warning(f"{check.lookup_error} for {cve_id}")

        self._load_kev()
        if self._kev is not None:
            entry = self._kev.get(cve_id)
            check.in_kev = entry is not None
            if entry is not None:
                check.source_urls.append(KEV_PAGE)
                passages.append(_kev_passage(cve_id, entry, self._pid()))
        elif self._kev_error and not check.lookup_error:
            check.lookup_error = self._kev_error

        self._cache[cve_id] = (check, passages)
        return check, passages


class DisabledLookup(IdentifierLookup):
    """Format checks only (EVIDENCE_LOOKUPS=off): existence stays unknown."""

    def check_cve(self, raw_id: str) -> LookupResult:
        cve_id = normalise_cve(raw_id)
        if not CVE_ID_RE.fullmatch(cve_id):
            return _malformed(raw_id)
        return (
            IdentifierCheck(
                identifier=cve_id,
                kind=IdentifierKind.CVE,
                format_valid=True,
                lookup_error="registry lookups disabled (EVIDENCE_LOOKUPS=off)",
            ),
            [],
        )


@dataclass
class MockIdentifierLookup(IdentifierLookup):
    """Offline registry for the demo and tests. Records are fictional."""

    records: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    kev: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    unavailable: bool = False
    _seq: int = field(default=0, init=False)

    def check_cve(self, raw_id: str) -> LookupResult:
        cve_id = normalise_cve(raw_id)
        if not CVE_ID_RE.fullmatch(cve_id):
            return _malformed(raw_id)
        check = IdentifierCheck(identifier=cve_id, kind=IdentifierKind.CVE, format_valid=True)
        if self.unavailable:
            check.lookup_error = "CVE.org lookup failed (ConnectError)"
            return check, []
        passages: List[Passage] = []
        record = self.records.get(cve_id)
        if record is None:
            check.exists, check.registry_state = False, "NOT_FOUND"
        else:
            state = record["cveMetadata"]["state"]
            check.exists, check.registry_state = True, state
            check.source_urls.append(CVE_PAGE.format(cve_id=cve_id))
            self._seq += 1
            passage = _cve_passage(cve_id, state, record, f"r{self._seq}")
            if passage:
                passages.append(passage)
        entry = self.kev.get(cve_id)
        check.in_kev = entry is not None
        if entry is not None:
            self._seq += 1
            check.source_urls.append(KEV_PAGE)
            passages.append(_kev_passage(cve_id, entry, f"r{self._seq}"))
        return check, passages


def demo_lookup() -> MockIdentifierLookup:
    """Fictional registry matching the offline demo's items."""
    return MockIdentifierLookup(
        records={
            "CVE-2026-31337": {
                "cveMetadata": {
                    "cveId": "CVE-2026-31337",
                    "state": "PUBLISHED",
                    "assignerShortName": "contoso",
                    "datePublished": "2026-12-16T10:00:00Z",
                    "dateUpdated": "2026-12-17T08:00:00Z",
                },
                "containers": {
                    "cna": {
                        "descriptions": [
                            {
                                "lang": "en",
                                "value": "An authentication bypass in Contoso VPN appliance firmware allows a "
                                "remote attacker to gain administrative access. Fixed firmware is available.",
                            }
                        ]
                    }
                },
            },
            "CVE-2026-40404": {
                "cveMetadata": {"cveId": "CVE-2026-40404", "state": "REJECTED", "dateRejected": "2026-12-15T00:00:00Z"},
                "containers": {
                    "cna": {"rejectedReasons": [{"lang": "en", "value": "Duplicate of CVE-2026-31337."}]}
                },
            },
        },
        kev={
            "CVE-2026-31337": {
                "cveID": "CVE-2026-31337",
                "vendorProject": "Contoso",
                "product": "VPN Appliance",
                "vulnerabilityName": "Contoso VPN Appliance Authentication Bypass",
                "dateAdded": "2026-12-17",
                "shortDescription": "Contoso VPN appliances contain an authentication bypass.",
                "knownRansomwareCampaignUse": "Unknown",
            }
        },
    )


def get_identifier_lookup(mode: str, timeout_seconds: float = 10.0) -> IdentifierLookup:
    if mode == "live":
        return CveOrgKevLookup(timeout_seconds=timeout_seconds)
    if mode == "mock":
        return demo_lookup()
    return DisabledLookup()
