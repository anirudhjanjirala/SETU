# 12 · Dependency-aware roadmap

## Current sequencing

Phase 3 delivered the scoped CRM backend. Phase 4 and 4.1 delivered and verified the Business User Panel. Phases 5–6 provide versioned employee configuration and CRM tool adapters. Phase 7 connects authenticated published releases to PostgreSQL-mode Gemini Live sessions with single-use tickets; local Sravani remains on the original development path.

[Phase 3 completion report](PHASE_3_COMPLETION.md)


Each row is a proposed release gate. Phase 0 delivered the architecture documents. Phase 1 completed the local compatibility foundation. Owners indicate accountable disciplines, not assigned staff.

|Phase|Depends on|Milestones and responsible team|Exit evidence|
|---|---|---|---|
|0 Audit|Existing snapshot|Architecture, inventory, product map and offline baseline|16 documents, repeatable results and limitations|
|1 Compatibility|0 review|Validated YAML, local call context, provider and storage adapters, scoped tool registry and offline runner|Eight suites passed. Public config and both session fingerprints matched. Synthetic outbound WebSocket and Uvicorn startup verified|
|2 Tenant foundation|1|Backend and data implement membership, branch, policy, audit, migrations and isolated staff login|Two workspaces, shared user, branch denial, pool reuse tests and separate admin authorization|
|3 CRM backend|2|Relational CRM, terminology, fields, objects, pipelines, timelines and CSV|Four industry fixtures and 17-table isolation suite passed|
|4 Business User Panel and CRM UI|2–3|Serve authenticated `/app/*`; workspace switcher, overview, contacts, companies, leads, deals, pipelines, tasks, terminology and CSV flows on current APIs|Workspace/member authorization, CRM permissions and existing RLS remain enforced; original call routes and voice fingerprints pass; role and tenant denial paths pass|
|4.1 CRM API closure and browser verification|4|Lead priority/assignment, tag and assignee filters, exact overview aggregates, relationship timelines and authenticated browser verification|14 disposable PostgreSQL tests and nine offline suites pass; synthetic Owner/Viewer browser flows verified; no live provider calls|
|5 AI Employee Engine|2–4|Versioned employees, branch scope, immutable releases, rollback, knowledge sources and offline playground|10 disposable PostgreSQL tests cover RLS, roles, immutability, rollback, branch scope, per-call pinning, corrections and consent; live WebSocket activation remains pending|
|6 CRM integration foundation|3–5|Tenant-aware customer search/profile/history, lead upsert, note/follow-up writes, knowledge search, confirmation, handoff/end requests|PostgreSQL isolation and tool allowlist tests pass; durable reconnect idempotency, catalogue, scheduler and human bridge remain pending|
|7 Authenticated AI employee call runtime|5–6|Issue session-bound single-use tickets; pin employee/knowledge release; use the existing Gemini Live provider and dispatch allowed tools through AgentToolRuntime; preserve the local Sravani path|13 Phase 5–7 PostgreSQL tests; mocked socket proves pinned prompt/voice/tool and safe startup failure; browser shows published employee/version selector; no live Gemini call|
|8 Call records and consent foundation|7|Durable admission, tenant-scoped call records, staff-attested identity/purpose/consents, CRM write approval and guarded media retention|PostgreSQL atomic ticket race, version pinning, consent gates, RLS, permission checks and mocked Gemini startup pass; limitations documented|
|9 Telephony and individual calls|2,5–8|Provider-neutral call contract, tenant number routing, individual outbound authorization, callbacks, lifecycle and media binding|Mock and PostgreSQL acceptance tests pass; real provider sandbox verifies number ownership, inbound/outbound, media, transfer and cleanup|
|10 Campaigns and instant leads|3–9|Tenant campaign configuration, consent-checked durable recipient queue, polling worker, instant-lead webhook and persisted analytics|Concurrency, idempotency, schedule, opt-out and retry checks pass; provider-backed delivery and accurate connected metrics are verified|
|11 Metering and release readiness|2–10|Add plans, wallet/holds, provider cost ledger, operations, reports, backup and incident drills|Repeated events charge once; restore evidence, provider reconciliation, isolation review, measured call capacity and controlled canary|
|11 Release readiness|All prior gates|Operations validates migration, dashboards, analytics, report scopes, copilot, backup and incident drills|Restore evidence, isolation review, measured call capacity, approved costs and controlled canary|

Track each panel row through design, permission review, implementation, automated checks and acceptance. Do not infer completion from a route shell.

Phases 0–16 are implemented (migration `0011 (head)`): Phase 15 adds advanced knowledge ingestion (DOCX/XLSX/PDF/CSV/JSON/MD/TXT), chunking, quality checks, versioning, and PostgreSQL `'simple'` GIN FTS + alias RAG; Phase 16 adds universal catalogue, resources, inventory, authority modes, and concurrent-safe appointment holds/confirmations/rescheduling/cancellation. Verification: 9/9 offline suites and **71/71 PostgreSQL tests** plus interactive browser verification. See [Phase 15 report](PHASE_15_KNOWLEDGE_COMPLETION.md), [Phase 16 report](PHASE_16_BUSINESS_OPERATIONS_COMPLETION.md), and [Feature Matrix](APPLICATION_FEATURE_MATRIX.md). Real telephony, live Gemini media bridging, payment settlement, OCR, and embeddings remain blocked/deferred.

## Phase 1 evidence and Phase 2 boundary

The existing app uses the local adapters directly. Revert the Phase 1 code changes to restore the original wiring. There is no runtime adapter switch. The existing files retain their original formats. The [baseline](PHASE_1_BASELINE.md) records the test commands and results.

Phase 2 should introduce authenticated membership, branch scope and independent staff access on fresh test data. Validate PostgreSQL row policies and application authorization together. Require denial tests for two businesses, a shared member, revoked access, pooled connections and media references. Existing local IDs do not establish membership. Keep the legacy app separate until migration and rollback have been rehearsed. Live voice quality and provider interactions still require separate verification.


## Progress Update — Phases 17–18 Complete (Revision 0013)

- [x] **Phase 17:** Voice Studio (`/app/voice-studio/*`), 20-state conversation engine, generation fencing, 9-state action consent, pronunciation dictionary, consent-gated memory, latency metrics, offline scenarios.
- [x] **Phase 18:** Visual Workflow Automation (`/app/workflows/*`), 20 reusable templates, safe typed evaluator, graph validator, immutable versions, `SKIP LOCKED` job queue, tenant-scoped `server/workflow_worker.py`, approvals, Platform Admin aggregates.
- [ ] **Next (Phase 19+):** Only begin after explicit user request — wire `server/voice_runtime.py` hooks directly into live Gemini session once authorised API key/audio testing is enabled, implement remaining workflow CRM action handlers (`create_lead`, `update_lead_status`, `add_tag`), add worker heartbeat persistence, drag-and-drop canvas positioning, and live provider connectors (telephony, SMS/WhatsApp/email, payments).


## Part 2 Complete — Phases 19–21 (Revision 0017)

- [x] **Phase 19:** Omnichannel inbox, channels, templates, scheduling, per-channel consent & AI generation fencing (`0015`).
- [x] **Phase 20:** Integration marketplace, typed field mapper, Google Calendar & Sheets simulators, formula-safe CSV export, SSRF-guarded webhooks (`0016`).
- [x] **Phase 21:** Advanced telephony ops extending Phase 9–10, 12-state transfer machine, atomic capacity leases, pure-Python G.711/PCM16 media bridge, campaign cloning, dispositions (`0017`).
- [ ] **Next (Phase 22+):** Begin only when requested by the user.


## Part 3 Complete — Phases 22–23 (Revision 0019)

- [x] **Phase 22:** Business intelligence, metric registry, typed custom report builder, real stdlib CSV/XLSX/PDF exports, scheduled reports (`local_only`), Admin aggregates (`0018`).
- [x] **Phase 23:** `RULE_BASED` conversation intelligence, mistake detection, factual grounding, missed opportunities, advisory lead scoring, knowledge gaps, recommendations (`accepted_draft`), SHA-256 A/B experiments (`0019`).
- [ ] **Next (Phase 24+):** Begin only when requested by the user.
