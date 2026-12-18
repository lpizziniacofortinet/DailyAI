# How DailyAI verifies claims

DailyAI does not decide what is true. It shows **what each key claim rests on**:
which sources support it, which contradict it, and what kind of sources they are.
Approval follows written rules, applied by code, so every decision can be traced
and disputed.

This page describes that process (issue #5) and its limits.

## The steps, per article

| Step | Who does it | What happens |
|---|---|---|
| 1. Deterministic gates | code | Publication date, injection tripwire, CVE identifier syntax, degraded drafts. |
| 2. Triage | LLM | Plausibility, hype and attribution check. Produces the *triage score* (see below). Articles the triage rejects stop here, so no searches are spent on them. |
| 3. Claims | code | The research draft's facts become atomic claims. The first `EVIDENCE_KEY_CLAIMS` (default 3) are **key claims**, which decide approval. |
| 4. Evidence retrieval | code | **Passages** with known provenance: the item's own source text, an independent search for the same story, and registry records (CVE.org, CISA KEV). Passages containing instruction-like text are discarded. |
| 5. Comparison | LLM | One call per article says which passage *supports* or *contradicts* which claim, quoting it. Code discards any judgement whose claim or passage id doesn't exist, or whose quote does not appear verbatim in that passage. The LLM never supplies a URL, a source or a passage. |
| 6. Verdicts | code | The rules below turn the remaining evidence into a verdict for each claim, then into a decision for the article. |

## Source tiers

| Tier | What counts | Defined in |
|---|---|---|
| **Primary** | Registries and standards bodies (cve.org, nist.gov, cisa.gov, 3gpp.org, etsi.org, iso.org, ieee.org, ietf.org, sae.org, arxiv.org …). Also **an organisation speaking for itself**, for claims that name it: a source whose domain name *is* that organisation's name (`psirt.contoso.example` for "Contoso released a patch"). | `dailyai/evidence/sources.py` |
| **Authoritative secondary** | Established outlets with editorial standards (Reuters, AP, The Register, BleepingComputer, Ars Technica …). | same |
| **Unverified** | Everything else. Social and user-generated platforms (Reddit, X, Medium, GitHub …) never count towards independent corroboration. | same |

The "speaking for itself" rule is decided **per claim**. The claim must name the
organisation, and the registrable domain's own name must be that organisation's
name. So lookalikes such as `contoso-security-update.example` or
`contoso.attacker.example` do not qualify. An outlet that names itself in a
headline is the authority on what *it* published, not on the rest of its story:
"Router Panic published a warning" can be corroborated by Router Panic's own page,
but "every router can be hijacked" cannot. Readers see this kind of evidence
labelled **"the organisation's own statement"**: it shows that the organisation
says so, not that a third party confirms it.

The tier lists are judgments. They live in one file so they are visible and easy
to change.

## Claim verdicts

Two sources are **independent** when their registrable domains differ (`a.example.com`
and `b.example.com` are one source).

| Verdict | Rule |
|---|---|
| **Corroborated** | A primary source supports it, **or** two independent sources do. The only verdict that counts as verified. A claim cannot be Corroborated without a supporting evidence record (enforced by the model). |
| **Contradicted** | A primary source contradicts it and no primary source supports it, or sources contradict it and none supports it. |
| **Disputed** | Primary sources disagree, or secondary sources disagree and no primary source settles it. |
| **Single source** | Supported by one non-primary source only. |
| **Stale** | All supporting sources are dated and older than `EVIDENCE_MAX_AGE_DAYS` (default 30). This flags possibly recycled news. Registry records are never stale. |
| **Not confirmed** (`UNSUPPORTED`) | Sources were reachable, but none addresses the claim. |
| **Could not check** (`SOURCE_UNAVAILABLE`) | A search, a registry or the comparison step failed. The status is **unknown**, never treated as verified. |

## Article decision

The evidence can only make an article's status **stricter** than the triage's, never looser.

- A **Contradicted** key claim, or a CVE that the CVE Program has **rejected**, rejects the article.
- In strict mode (`FACT_CHECK_STRICT_MODE=true`, the default), an article with **no Corroborated key claim** is held as `INSUFFICIENT_EVIDENCE`. In non-strict mode it is published with a caveat.
- Any key claim that is not Corroborated becomes a reader-visible caveat ("Not corroborated: … (reported by one source only)").
- `VERIFIED` requires every key claim to be Corroborated. Otherwise the best possible status is `VERIFIED_WITH_CAVEATS`.
- Published articles are ranked evidence-first: share of key claims corroborated, then primary-source backing, then the triage score as a tie-breaker.

## Identifiers: format and existence are separate answers

Each identifier gets an `IdentifierCheck` with `format_valid` and `exists` as separate fields.

| Identifier | Format | Existence |
|---|---|---|
| CVE | Official syntax `CVE-YYYY-NNNN`, with 4 to 19 digits (CVE JSON 5 schema). Malformed IDs are never looked up. | CVE.org record: `PUBLISHED` (exists), `REJECTED` (article rejected), not found (caveat: the record may not be published yet). CISA KEV: whether it is known to be exploited. |
| Standard | Known naming schemes (3GPP, ISO, IEEE, SAE, ETSI, NIST, FIPS, UNECE). | A small built-in catalogue. Unlisted standards are **unknown**, not fake: DailyAI does not query standards publishers. |

When CVE.org or CISA can't be reached, `exists` stays `None` and the reader sees
"Could not confirm that CVE-… exists". Only two fixed hosts are contacted
(`cveawg.mitre.org`, `www.cisa.gov`). The KEV feed is downloaded at most once per
run, and each CVE is looked up once.

## What the "confidence score" means

`VerificationResult.confidence_score` is the **LLM triage score**: the model's own
reading of plausibility, hype and attribution, between 0 and 1.

- **Inputs:** only the draft text and the triage prompt. No retrieved evidence goes into it.
- **Uses:** a minimum threshold (`MIN_CONFIDENCE_SCORE`, default 0.75) and a tie-breaker in ranking.
- **It is not a probability, and not a guarantee.** It is no longer shown to readers. The newsletter shows the evidence instead.

## Settings

| Variable | Default | Purpose |
|---|---|---|
| `EVIDENCE_VERIFICATION` | `true` | Turn claim-level evidence on or off. |
| `EVIDENCE_LOOKUPS` | `live` | `live` (CVE.org + KEV), `mock` (offline demo registry), `off` (format checks only). |
| `EVIDENCE_MAX_CLAIMS` / `EVIDENCE_KEY_CLAIMS` | `4` / `3` | Claims checked per article / how many of them decide approval. |
| `EVIDENCE_SEARCH_RESULTS` | `5` | Independent search results per article (`0` disables the search). |
| `EVIDENCE_MAX_AGE_DAYS` | `30` | Age beyond which supporting sources make a claim Stale. |
| `EVIDENCE_HTTP_TIMEOUT_SECONDS` | `10` | Registry lookup timeout. |

**Cost per article that passes triage:** one extra LLM call (the comparison), one
search, and registry lookups for any CVEs. These are counted by the run's LLM
budget like every other call.

## Limits

- **Snippets, not full pages.** Passages are the item's source text and search snippets. Full-page retrieval comes with the observation layer (#10), with safe URL fetching.
- **Independence is domain-based.** Ten sites republishing one press release count as ten domains. Detecting syndication is part of correlation (#12).
- **The comparison is an LLM judgement.** The quote check proves the quoted words exist in the passage; it does not prove the stance is right. The rules limit the damage: corroboration needs a primary source or two independent ones, and any contradiction is surfaced.
- **Self-reports are primary for claims that name the organisation.** That is the right authority for "Contoso released a patch", but it is still the organisation's own word, and it is labelled as such.
- **Registries can lag.** A brand-new CVE may have no published record yet. That is a caveat, not a rejection.
- **The offline demo uses a word-overlap heuristic** in place of the comparison LLM. It exists to show the rules, not to judge real text.
