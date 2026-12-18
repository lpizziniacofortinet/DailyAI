# DailyAI — Action Plan

**Status date:** 2026-11-30  
**Repository:** [lpizziniacofortinet/DailyAI](https://github.com/lpizziniacofortinet/DailyAI)  
**Architecture direction:** **Hybrid Intelligence — One Intelligence Core. Multiple Perspectives. Configurable Products.**

This document records the agreed direction and recommended implementation sequence for DailyAI. It is a working plan, not a claim that the target architecture is already implemented.

---

## 0. Purpose and scope

**Purpose.** DailyAI produces one short, trustworthy daily briefing on the technical fields I follow (currently AI, cybersecurity and V2X / connected vehicles), so I don't have to skim dozens of feeds myself. Items must be recent, not duplicated, and checked rather than taken at face value.

**Audience.** Me. DailyAI is a personal project, and it is also shared publicly as a multi-agent engineering showcase. There are no other operators or subscribers to design for yet.

**What this means for scope:**

- Build what improves *my* briefing and what makes the architecture worth showing: trustworthiness, evidence, memory across runs, configurable profiles.
- One operator (me) acts as the reviewer. Review queues and approval gates can be a simple CLI or file, not a UI.
- One or two profiles are enough to prove the profile model. A catalogue of audiences is not a goal.
- **Out of scope for now:** production operations (backups, deployment packaging, alerting/on-call), multi-tenant access, redistribution and licensing of third-party content, SLAs. Revisit if the project gains other users.

---

## 1. Where we are

DailyAI currently operates as a three-agent research, verification, and newsletter pipeline. The existing workflow is useful and must remain operational while the architecture evolves.

The following reliability work has been implemented and its issues closed:

- [#3 — Fail closed when research publication dates are missing or malformed](https://github.com/lpizziniacofortinet/DailyAI/issues/3)
- [#4 — Await webhook delivery and report per-channel outcomes accurately](https://github.com/lpizziniacofortinet/DailyAI/issues/4)
- [#7 — Isolate unexpected agent failures and always persist a pipeline run report](https://github.com/lpizziniacofortinet/DailyAI/issues/7)

The work was recorded in commit [244d9d0](https://github.com/lpizziniacofortinet/DailyAI/commit/244d9d08b99bacb72403016faad70c24019e9a0b).

The main architectural limitation remains: discovery, classification, and newsletter structure are coupled to three hardcoded domains (AI, Cybersecurity, and V2X). An item is currently represented through one domain and one general relevance score. This is too restrictive for cross-domain intelligence.

The architectural direction is captured in:

- [#9 — Evolve DailyAI into a persistent technical intelligence platform](https://github.com/lpizziniacofortinet/DailyAI/issues/9) — overall platform roadmap.
- [#16 — Introduce Hybrid Intelligence](https://github.com/lpizziniacofortinet/DailyAI/issues/16) — agreed architectural direction.

## 2. Target operating model

DailyAI should evolve from a scheduled newsletter pipeline into a persistent technical intelligence platform.

The intended lifecycle is:

**Observe → Acquire Evidence → Correlate → Assess Impact → Produce Intelligence → Distribute**

Guiding principles:

1. **One shared Intelligence Core.** Collect and preserve information independently of any newsletter or profile.
2. **Multiple configurable perspectives.** Profiles define audience, interests, priorities, and relevance—not separate copies of the knowledge base.
3. **Evidence before assertion.** Important claims must be traceable to source evidence. LLM output alone is not proof.
4. **Multidimensional classification.** An item can involve multiple domains, topics, intelligence types, entities, and events.
5. **Explainable assessment.** Keep severity, exploitability, exposure, confidence, novelty, impact, and profile relevance distinct.
6. **Products consume intelligence.** Newsletters, reports, alerts, and APIs must not perform their own discovery or verification.
7. **Bounded discovery.** Global, profile-driven, and emerging-topic research must have explicit budgets, provenance, and reasons for follow-up.
8. **Incremental migration.** Preserve the current workflow; avoid a rewrite and avoid new infrastructure without a demonstrated need.

## 3. Recommended implementation sequence

The sequence below manages dependencies. Some engineering work can proceed in parallel, but the domain model should be agreed before multiple components invent their own data structures.

### Phase 0 — Engineering guardrails

**Issues:** [#8 — CI quality gates](https://github.com/lpizziniacofortinet/DailyAI/issues/8), [#6 — Unified injected settings](https://github.com/lpizziniacofortinet/DailyAI/issues/6)

- Establish automated tests, linting, type checks, coverage reporting, and package validation in CI.
- Consolidate configuration and remove hidden module-level delivery configuration.
- Make the test suite deterministic and independent of live search, LLM credentials, and real delivery endpoints.
- Lock in the current newsletter as a regression target: golden-output snapshot tests of the rendered HTML/text from fixed fixtures, added **before** #11 changes the models.
- Baseline as of 2026-11-30: tests, a 78% coverage floor (current 80%), ruff (E/W/F/I/B/UP, with style-only typing rewrites deferred) and mypy all block CI.

**Exit criteria:** pull requests have repeatable automated quality checks; configuration is injected consistently across pipeline components.

### Phase 1 — Define the persistent intelligence model

**Primary issue:** [#11 — Persistent intelligence domain model and knowledge store](https://github.com/lpizziniacofortinet/DailyAI/issues/11)  
**Architecture references:** #9 and #16

Define canonical domain objects and their identity, lifecycle, relationships, and provenance:

- Source
- Observation
- Claim
- Evidence
- Entity
- Event
- Relationship
- Assessment
- Intelligence Item

Deliverables:

- Domain model and entity-relationship diagram.
- Stable internal IDs and external identifiers where available.
- Explicit observed, published, updated, created, and valid-time semantics.
- Versioning and provenance for derived information and assessments.
- Repository/service interfaces and schema migration strategy.
- Mapping from current article and pipeline records to the new model.

Start with the existing relational/SQLite approach unless implementation evidence demonstrates that it is insufficient. Do not introduce a graph or vector database by default.

**Also in this phase: taxonomy and a minimal profile schema** (tracked in #16, which has no dedicated implementation issue)

Phase 3 (#13) computes relevance *per profile*, so profiles cannot wait until Phase 4. Define here:

- An extensible, multidimensional taxonomy: domains, topics, intelligence types, and entity kinds. An item can carry several of each. `DomainType` stays as a compatibility field only.
- A declarative profile format (e.g. YAML): objectives, domains/topics/entities of interest, inclusion/exclusion rules, thresholds. Start with two profiles that reproduce today's behaviour plus one cross-domain profile (e.g. AI security) to prove the model.
- Versioned schema migrations, replacing the current `CREATE TABLE IF NOT EXISTS` approach.

**Exit criteria:** intelligence records can be persisted and queried independently of newsletter generation and delivery; a profile can be loaded from configuration and validated.

### Phase 2 — Observe and acquire evidence

**Issues:** [#10 — Observation layer and source registry](https://github.com/lpizziniacofortinet/DailyAI/issues/10), [#5 — Claim-level evidence verification](https://github.com/lpizziniacofortinet/DailyAI/issues/5)

Observation layer:

- Register sources and their type, trust level, coverage, configuration, and health.
- Normalize RSS, search, APIs, advisories, repositories, and future connectors behind ingestion contracts.
- Persist observations with canonical source identity, timestamps, fingerprints, and raw payload or durable reference.
- Make ingestion idempotent and preserve unknown or malformed metadata explicitly.

Evidence acquisition and verification:

- Decompose relevant content into atomic, checkable claims.
- Attach evidence records to claims, including source, retrieval time, and supporting text/span.
- Distinguish primary, authoritative secondary, and unverified sources.
- Separate identifier-format checks from authoritative existence checks.
- Treat unavailable verification services as unknown, not as confirmation.

Untrusted content (the platform ingests attacker-written material, e.g. advisories, PoC READMEs, threat-actor blogs):

- Treat all fetched text as data, never as instructions. Wrap it in explicit delimiters in prompts, and tell the model that instructions inside it must be ignored.
- Validate every LLM output against the expected schema and allowed values. An extracted claim or verdict that fails validation is rejected, not repaired by guessing.
- A source can never raise its own trust tier or mark its own claims as verified.
- New connectors that fetch arbitrary URLs must not reach private or internal addresses. Enforce timeouts and size limits.
- Add adversarial fixtures (pages containing injected instructions) to the test suite.

**Exit criteria:** observations survive independently of publication; important claims have traceable evidence and explicit verification outcomes; injected instructions in source content do not change verification outcomes in the adversarial tests.

### Phase 3 — Correlate and assess

**Issues:** [#12 — Correlation](https://github.com/lpizziniacofortinet/DailyAI/issues/12), [#13 — Explainable impact and relevance](https://github.com/lpizziniacofortinet/DailyAI/issues/13)

Correlation:

- Resolve entities using canonical identifiers and controlled aliases.
- Link observations to existing events and intelligence threads.
- Distinguish duplicate, related, corroborating, contradicting, updating, and superseding information.
- Preserve the reason, method, and provenance for every relationship.
- Avoid treating syndicated copies as independent corroboration.

Assessment:

- Keep technical severity, exploitability, exposure, evidence confidence, novelty, and potential impact separate.
- Calculate relevance per active profile rather than assigning one universal relevance score.
- Preserve rationale, evidence references, unknown states, and assessment history.
- Use deterministic rules where possible; use LLMs for semantic assistance, not invented facts.

Evaluation of LLM-dependent steps:

- Unit tests with mock providers prove the plumbing, not the quality. Build a small labelled set from real past runs: claims, entity matches, duplicate/related/contradicting pairs, expected relevance per profile.
- Track precision/recall for claim extraction, entity resolution and correlation (false merges are the costliest error). Re-run whenever the prompt, model or provider changes.

**Exit criteria:** new observations can update an existing intelligence thread, and the system can explain why an item matters to a particular profile.

### Phase 4 — Produce intelligence and distribute products

**Issues:** [#14 — Separate intelligence production from rendering](https://github.com/lpizziniacofortinet/DailyAI/issues/14), [#15 — Independent distribution](https://github.com/lpizziniacofortinet/DailyAI/issues/15)

- Produce structured, versioned intelligence items from correlated and assessed knowledge.
- Define declarative profiles for objectives, audiences, domains, topics, entities, intelligence types, thresholds, and editorial preferences.
- Let profiles select and prioritize shared intelligence; do not let them own separate discovery pipelines or duplicate evidence.
- Implement renderers for the existing newsletter and, later, reports, executive briefs, alerts, and API/dashboard outputs.
- Keep rendering separate from research and verification.
- Keep distribution independent, with per-destination status, retries, and idempotency. Keep the existing dry-run mode.
- **Deferred while this is a single-user project:** policy-based routing across many audiences, approval gates for high-impact content, and a broad catalogue of product types (executive briefs, dashboards). The first products are the daily newsletter plus one more format worth showing, e.g. a per-profile weekly digest or an "intelligence thread" view of how one story evolved.

**Exit criteria:** the same underlying intelligence can feed multiple profiles and output products without repeating collection or verification.

## 4. Cross-cutting design decisions

- **Profiles are configuration, not code branches.** Adding a profile should not require modifying core agents.
- **The global core is not profile-limited.** Profiles may trigger focused research, but cannot suppress baseline discovery outside their interests.
- **Discovery has three bounded modes:** baseline/global, focused/profile-driven, and emerging-topic follow-up.
- **Taxonomy is extensible and multidimensional.** Keep the existing DomainType temporarily for compatibility, but stop using it as the sole classification and routing mechanism.
- **One event, one shared intelligence thread.** Different profiles can have different relevance assessments without duplicating the underlying evidence.
- **Deterministic operations stay deterministic.** Identity, deduplication, timestamps, provenance, validation, and delivery state must not depend on unconstrained LLM decisions.
- **No premature infrastructure.** Prefer clear domain boundaries and relational persistence before adding specialized databases or agent frameworks.
- **Preserve the current newsletter.** It remains the first product and a regression target (golden snapshots, Phase 0) during migration.
- **Untrusted input by default.** Content from sources is data, never instructions. LLM outputs are validated before they affect state (see Phase 2).
- **Cost is a first-class output.** Record LLM calls, tokens and estimated cost, and search/API calls, per run, stage and profile, in the run report. Enforce hard budgets. Bounded discovery is not real without this.
- **Measure LLM quality.** Every LLM-dependent stage has an evaluation set and metrics (see Phase 3), not only mock-based unit tests.

## 5. Immediate next actions

1. ~~**#8:** CI with blocking tests, coverage floor, ruff and mypy.~~ Done.
2. ~~**#6:** remove the global delivery settings singleton.~~ Done.
3. ~~Golden snapshot tests for the current newsletter (Phase 0).~~ Done.
4. ~~Per-run LLM usage, budget and cost tracking in the run report.~~ Done.
5. ~~First layer of untrusted-content handling (delimiters, policy, tripwire, adversarial tests).~~ Done. URL-fetch safety follows with #10.
6. **#11:** map current article, fact-check, pipeline and SQLite models to the domain objects. Write down the model, the minimal taxonomy and profile schema, and the migration approach before implementing persistence.
7. Implement the smallest useful persistent model and repository interfaces; do not attempt all target entities in one oversized change.
8. Adapt the existing pipeline incrementally so current research results can be represented in the new model.
9. ~~**#5** first version: claim-level evidence with deterministic verdicts, CVE.org/CISA KEV lookups, evidence links in the newsletter (see [VERIFICATION.md](VERIFICATION.md)).~~ Done ahead of #11, inside the current pipeline. Evidence records are stored with each article in the run archive; moving them into the knowledge store is part of #11, and full-page evidence is part of #10.
10. Move to **#10**, including the remaining untrusted-content rules (safe URL fetching).

Do not create more issues for work already represented by #5–#16. Work that has no dedicated issue (taxonomy, profile schema, discovery modes, untrusted-content handling, cost tracking, LLM evaluation, newsletter snapshots) is tracked as a checklist on #16. Update issues as implementation progresses, and close them only when their acceptance criteria are implemented and verified.

## 6. Definition of done for the overall evolution

DailyAI will have reached the intended Hybrid Intelligence architecture when:

- Discovery is no longer fundamentally restricted to the original three newsletter domains.
- Observations, claims, evidence, entities, events, relationships, assessments, and intelligence items persist across runs with provenance and history.
- A single event can be evaluated differently by multiple declarative profiles without duplicating its underlying evidence.
- Baseline, focused, and emerging-topic discovery are bounded and observable.
- Newsletter and other products consume prepared intelligence rather than owning research or verification.
- Distribution is independently invocable and reports outcomes per destination.
- The existing newsletter workflow remains functional throughout the migration.
- Automated tests cover the new domain contracts, cross-domain cases, profile selection, evidence traceability, failure paths, and injected-instruction content.
- Each run reports its LLM/search usage and cost, and LLM-dependent stages have tracked evaluation metrics.

---

**Working rule:** build the intelligence foundation first, then make it adaptive. Do not add agents or infrastructure just to make the architecture look more sophisticated.
