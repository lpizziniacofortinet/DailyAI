"""Source classification: tiers and independence (deterministic, documented in docs/VERIFICATION.md).

Tier lists are deliberately short and explicit. They are judgments, so they live
in one visible place instead of being implied by a prompt.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional
from urllib.parse import urlsplit

from dailyai.models.evidence import SourceTier

# Registries and standards bodies: the authority for the facts they publish.
PRIMARY_DOMAINS = frozenset(
    {
        "cve.org",
        "mitre.org",
        "nist.gov",  # NVD, NIST SP/FIPS
        "cisa.gov",  # KEV, advisories
        "first.org",  # CVSS / EPSS
        "3gpp.org",
        "etsi.org",
        "iso.org",
        "iec.ch",
        "ieee.org",
        "ietf.org",
        "rfc-editor.org",
        "sae.org",
        "w3.org",
        "arxiv.org",  # the paper itself, for claims about what the paper reports
    }
)

# Established outlets with editorial standards.
AUTHORITATIVE_SECONDARY_DOMAINS = frozenset(
    {
        "reuters.com",
        "apnews.com",
        "bbc.co.uk",
        "bbc.com",
        "ft.com",
        "bloomberg.com",
        "theregister.com",
        "arstechnica.com",
        "bleepingcomputer.com",
        "securityweek.com",
        "therecord.media",
        "darkreading.com",
        "thehackernews.com",
        "wired.com",
        "techcrunch.com",
        "theverge.com",
        "zdnet.com",
        "nature.com",
        "science.org",
        "heise.de",
    }
)

# User-generated or social platforms: never count towards independent corroboration.
USER_GENERATED_DOMAINS = frozenset(
    {
        "reddit.com",
        "x.com",
        "twitter.com",
        "facebook.com",
        "linkedin.com",
        "youtube.com",
        "medium.com",
        "substack.com",
        "mastodon.social",
        "bsky.app",
        "github.com",
        "news.ycombinator.com",
        "ycombinator.com",
    }
)

# Two-label public suffixes common in news URLs (e.g. bbc.co.uk -> registrable "bbc.co.uk").
_SECOND_LEVEL = frozenset({"co", "com", "org", "net", "gov", "ac", "edu", "ne", "or", "go"})


def registrable_domain(url_or_host: str) -> str:
    """Approximate registrable domain (eTLD+1) of a URL or host, lower-case, without 'www.'."""
    text = (url_or_host or "").strip().lower()
    host = urlsplit(text).hostname if "://" in text else text.split("/")[0]
    host = (host or "").rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    labels = [label for label in host.split(".") if label]
    if len(labels) <= 2:
        return ".".join(labels)
    if len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_user_generated(domain: str) -> bool:
    return domain in USER_GENERATED_DOMAINS


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _owns_domain(domain: str, entity: str) -> bool:
    """True if ``domain``'s own name is the entity's name (contoso.example <-> "Contoso").

    Compared on the registrable domain's first label only, so lookalikes such as
    contoso-security-update.example or contoso.attacker.example do not match.
    """
    label = _normalise(domain.split(".")[0])
    if len(label) < 3:
        return False
    words = [w for w in re.split(r"[^a-z0-9]+", entity.lower()) if w]
    candidates = {_normalise(entity)}
    candidates.update(words[:1])  # leading word: "Contoso" in "Contoso PSIRT"
    if len(words) >= 2:
        candidates.add("".join(words[:2]))  # "northwindlabs" for "Northwind Labs Blog"
    return label in candidates


def owned_entities(url: str, entities: Iterable[str]) -> list:
    """Entities whose own domain ``url`` is on (empty for registries and other sites)."""
    domain = registrable_domain(url)
    return [e for e in entities if e and _owns_domain(domain, e)]


def classify_source(url: str, *, about_entities: Optional[Iterable[str]] = None) -> SourceTier:
    """Tier of a source for claims about ``about_entities``.

    An organisation speaking about itself on its own domain (a vendor advisory,
    a project's release notes) is primary for claims about that organisation.
    """
    domain = registrable_domain(url)
    if domain in PRIMARY_DOMAINS:
        return SourceTier.PRIMARY
    if about_entities and any(_owns_domain(domain, e) for e in about_entities if e):
        return SourceTier.PRIMARY
    if domain in AUTHORITATIVE_SECONDARY_DOMAINS:
        return SourceTier.AUTHORITATIVE_SECONDARY
    return SourceTier.UNVERIFIED
