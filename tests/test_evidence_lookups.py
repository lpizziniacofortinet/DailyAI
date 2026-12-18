"""Deterministic identifier lookups: CVE.org, CISA KEV, standards catalogue (mocked HTTP)."""

import httpx
import pytest
import respx

from dailyai.evidence.lookups import (
    CVE_API,
    KEV_FEED,
    CveOrgKevLookup,
    DisabledLookup,
    check_standard,
    demo_lookup,
)
from dailyai.models.evidence import EvidenceOrigin, SourceTier

CVE = "CVE-2024-3400"
PUBLISHED = {
    "cveMetadata": {
        "cveId": CVE,
        "state": "PUBLISHED",
        "assignerShortName": "palo_alto",
        "datePublished": "2024-04-12T08:00:00Z",
        "dateUpdated": "2024-05-01T00:00:00Z",
    },
    "containers": {"cna": {"descriptions": [{"lang": "en", "value": "A command injection in GlobalProtect."}]}},
}
KEV = {
    "catalogVersion": "2026.12.18",
    "count": 1,
    "vulnerabilities": [
        {
            "cveID": CVE,
            "vendorProject": "Palo Alto Networks",
            "product": "PAN-OS",
            "vulnerabilityName": "PAN-OS Command Injection",
            "dateAdded": "2024-04-12",
            "shortDescription": "Command injection in GlobalProtect.",
            "knownRansomwareCampaignUse": "Unknown",
        }
    ],
}


@pytest.fixture
def lookup():
    with httpx.Client() as client:
        yield CveOrgKevLookup(client=client)


@respx.mock
def test_published_cve_in_kev(lookup):
    respx.get(CVE_API.format(cve_id=CVE)).respond(200, json=PUBLISHED)
    respx.get(KEV_FEED).respond(200, json=KEV)

    check, passages = lookup.check_cve(" cve-2024-3400 ")

    assert (check.format_valid, check.exists, check.registry_state, check.in_kev) == (True, True, "PUBLISHED", True)
    assert {p.domain for p in passages} == {"cve.org", "cisa.gov"}
    assert all(p.tier is SourceTier.PRIMARY and p.origin is EvidenceOrigin.REGISTRY_LOOKUP for p in passages)
    assert "GlobalProtect" in passages[0].text
    assert passages[0].published_at == "2024-04-12T08:00:00Z"


@respx.mock
def test_unpublished_cve_is_not_found_not_rejected(lookup):
    respx.get(CVE_API.format(cve_id="CVE-2026-99999")).respond(404, json={"error": "CVE_RECORD_DNE"})
    respx.get(KEV_FEED).respond(200, json=KEV)
    check, passages = lookup.check_cve("CVE-2026-99999")
    assert (check.exists, check.registry_state, check.in_kev) == (False, "NOT_FOUND", False)
    assert passages == []


@respx.mock
def test_rejected_cve(lookup):
    record = {
        "cveMetadata": {"cveId": "CVE-2026-40404", "state": "REJECTED"},
        "containers": {"cna": {"rejectedReasons": [{"lang": "en", "value": "Duplicate."}]}},
    }
    respx.get(CVE_API.format(cve_id="CVE-2026-40404")).respond(200, json=record)
    respx.get(KEV_FEED).respond(200, json=KEV)
    check, passages = lookup.check_cve("CVE-2026-40404")
    assert check.registry_state == "REJECTED"
    assert "REJECTED" in passages[0].text


@pytest.mark.parametrize("failure", ["timeout", "server_error"])
@respx.mock
def test_unavailable_registry_means_unknown_not_verified(lookup, failure):
    route = respx.get(CVE_API.format(cve_id=CVE))
    if failure == "timeout":
        route.side_effect = httpx.ConnectTimeout("timed out")
    else:
        route.respond(503)
    respx.get(KEV_FEED).side_effect = httpx.ConnectError("down")

    check, passages = lookup.check_cve(CVE)

    assert check.exists is None and check.in_kev is None
    assert "CVE.org lookup failed" in check.lookup_error
    assert passages == []


@respx.mock
def test_kev_failure_leaves_kev_status_unknown(lookup):
    respx.get(CVE_API.format(cve_id=CVE)).respond(200, json=PUBLISHED)
    respx.get(KEV_FEED).respond(500)
    check, _ = lookup.check_cve(CVE)
    assert check.exists is True and check.in_kev is None
    assert "KEV feed unavailable" in check.lookup_error


@respx.mock
def test_malformed_identifier_is_never_requested(lookup):
    # respx.mock rejects unmocked requests: any request here would fail the test.
    for bad in ["CVE-2026-12", "CVE-26-12345", "CVE-2026-1234/../../admin", "../etc/passwd"]:
        check, passages = lookup.check_cve(bad)
        assert check.format_valid is False and check.exists is None and passages == []
    assert respx.calls.call_count == 0


@respx.mock
def test_long_cve_ids_are_valid_per_the_official_schema(lookup):
    long_id = "CVE-2026-1234567890"
    respx.get(CVE_API.format(cve_id=long_id)).respond(404)
    respx.get(KEV_FEED).respond(200, json=KEV)
    check, _ = lookup.check_cve(long_id)
    assert check.format_valid is True


@respx.mock
def test_each_cve_and_the_kev_feed_are_fetched_once(lookup):
    cve_route = respx.get(CVE_API.format(cve_id=CVE)).respond(200, json=PUBLISHED)
    kev_route = respx.get(KEV_FEED).respond(200, json=KEV)
    lookup.check_cve(CVE)
    lookup.check_cve(CVE)
    respx.get(CVE_API.format(cve_id="CVE-2026-99999")).respond(404)
    lookup.check_cve("CVE-2026-99999")
    assert cve_route.call_count == 1
    assert kev_route.call_count == 1


def test_disabled_lookups_check_format_only():
    check, passages = DisabledLookup().check_cve(CVE)
    assert check.format_valid is True and check.exists is None and "disabled" in check.lookup_error


def test_demo_registry_matches_the_demo_items():
    lookup = demo_lookup()
    assert lookup.check_cve("CVE-2026-31337")[0].in_kev is True
    assert lookup.check_cve("CVE-2026-40404")[0].registry_state == "REJECTED"


@pytest.mark.parametrize(
    "name, format_valid, exists",
    [
        ("ISO/SAE 21434", True, True),
        ("3GPP Release 16", True, True),
        ("3GPP Rel-17", True, True),
        ("3GPP Release 25", True, None),
        ("NIST SP 800-207", True, True),
        ("FIPS 203", True, True),
        ("ISO 99999", True, None),
        ("ISO 26262 compliant-ish", False, None),
    ],
)
def test_standards_format_and_catalogue_are_separate(name, format_valid, exists):
    check = check_standard(name)
    assert (check.format_valid, check.exists) == (format_valid, exists)


@respx.mock
def test_reset_refetches_registry_data(lookup):
    """A long-running scheduler must not reuse yesterday's KEV catalogue."""
    cve_route = respx.get(CVE_API.format(cve_id=CVE)).respond(200, json=PUBLISHED)
    kev_route = respx.get(KEV_FEED).respond(200, json=KEV)
    lookup.check_cve(CVE)
    lookup.reset()
    lookup.check_cve(CVE)
    assert (cve_route.call_count, kev_route.call_count) == (2, 2)


def test_fact_check_run_resets_the_lookup_cache(test_settings):
    from dailyai.agents.fact_check_agent import FactCheckAgent
    from dailyai.evidence.lookups import MockIdentifierLookup
    from dailyai.services.llm.mock import MockLLMClient

    class CountingLookup(MockIdentifierLookup):
        resets = 0

        def reset(self):
            CountingLookup.resets += 1

    agent = FactCheckAgent(settings=test_settings, llm_client=MockLLMClient(), identifier_lookup=CountingLookup())
    agent.execute([])
    agent.execute([])
    assert CountingLookup.resets == 2
