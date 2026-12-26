# Project status · Phases 0–23 + Part 3 Quality Gate (Alembic revision 0019)

## Codex takeover verification · 2026-12-23

Independent checks confirmed Alembic `0019 (head)`, 112 passing PostgreSQL test methods across the existing phase suites (the historical Phase 3–23 group totals 108), 9/9 offline suites, compilation, all seven root browser JavaScript syntax checks, and a disposable PostgreSQL `0019 → 0017 → 0019` migration round-trip. Synthetic fixture HTTP checks returned 200 for `/`, `/api/config`, `/app/overview`, and `/admin/`; the browser only inspected the Neha incoming-call screen and did not initiate a call. Authenticated business/admin flows, all six requested viewport sizes, themes and persistence interactions were not independently re-run in this takeover. The live Gemini suites were not run. See [Codex Project Takeover](CODEX_PROJECT_TAKEOVER.md) for evidence and limits.

Takeover changes were limited to continuity documentation and root `AGENTS.md`; no application source, migrations, customer data or persistent database was changed. The working tree already contained extensive user modifications and remains preserved.

Current head revision is **`0019`** (Phases 0–23 verified on disposable PostgreSQL 17 and localhost interactive browser; external WhatsApp/SMS/Email, OAuth connectors, PSTN/SIP telephony, payments, LLM analysis, and live Gemini audio remain mock/unconfigured/provider-blocked). Default AI employee: **Neha**. Default verified voice: **`te-in-csagent-5`**.

Latest verified totals (Part 3 checkpoint):
- **Static checks:** `alembic heads` = `0019 (head)`, `compileall` = 0, `node --check web/{app,workspace,workflow-canvas,part2-panels,part3-panels,admin}.js` = 0, `git diff --check` = 0.
- **Offline suites (`scripts/run_offline.py`):** **9/9 passed**.
- **PostgreSQL suites:** **108/108 passed** (`test_part3_phases22_23`: 7/7, `test_part2_phases19_21`: 8/8, `test_part1_1_quality_gate`: 10/10, `test_phase17_18`: 12/12, `test_phase15_16`: 6/6, `test_phase13_billing`: 8/8, `test_phase11_12`: 9/9, `test_phase5_6`: 17/17, `test_phase9_10`: 17/17, `test_phase3`: 14/14).
- **Migration rollback (`0019 → 0017 → 0019`):** passed (`ROLLBACK_0019_OK=1`).
- **Interactive browser verification (`?v=20`):** `/app/analytics/*`, `/app/reports` (CSV/XLSX/PDF HTTP `200`), `/app/intelligence/*`, and `/admin/health` at `0019` verified with 0 console errors.
- See [Part 3 Quality Gate](PART_3_QUALITY_GATE.md), [Phase 22](PHASE_22_ANALYTICS_COMPLETION.md), [Phase 23](PHASE_23_INTELLIGENCE_COMPLETION.md), and [Application Feature Matrix](APPLICATION_FEATURE_MATRIX.md).

## Historical checkpoint · Phases 9–10 mock telephony and campaign boundary

Phase 9/10 backend and initial workspace controls are implemented against the provider interface and synthetic mock. Real telephony acceptance is blocked: there is no selected provider, credential set or authorised sandbox; the mock never dials or connects media. PostgreSQL suite results: Phase 2 4/4, Phase 3 14/14, Phase 5–6/8 16/16, Phase 9–10 11/11. The nine offline suites passed; Gemini live checks were skipped without an API key. Details and limits: [Phase 9–10 report](PHASES_9_10_COMPLETION.md).

## Phase 8 implementation

Revision `0005` adds tenant-scoped employee call records, durable single-use admission tickets, append-only staff consent events, action approvals and handoff state. Call tickets are stored as SHA-256 digests and atomically consumed by PostgreSQL, so separate workers can race safely. The WebSocket receives the ticket as its first JSON frame rather than in its URL. Every call record pins workspace, branch, employee, immutable release, direction, provider/model/voice and tool outcomes.

The call form makes staff attest customer-record identity, purpose disclosure, CRM access consent and (only when workspace policy permits) recording consent. CRM tools require a verified customer plus purpose disclosure and CRM consent; writes additionally require an exact tool-and-argument confirmation by an authorised workspace operator. Ordinary employee-call JSON logs are disabled. Media/transcripts are captured only for calls admitted with recording consent and workspace policy; access is permission checked and an explicit retention cleanup endpoint removes expired content. Human handoff is kept at requested/operator-managed states; no provider means no connected claim.

Real PostgreSQL Phase 5–6 + Phase 8 test suite: 16 tests passed, including durable admission, expiry/rollback, version pinning, mocked Gemini startup/error, recording policy/retention, RLS metadata/policy checks and a concurrent single-use ticket race. No live Gemini or telephony call. See [Phase 8 completion report](PHASE_8_COMPLETION.md).

Prototype limits: consent and identity are staff attestations, not automated caller verification or electronic customer consent capture; recording withdrawal during a connected call is not supported; audio storage is local filesystem storage with authenticated API access, not encrypted object storage; retention cleanup is manual; there is no human bridge or real telephony provider.

## Phase 7 implementation

PostgreSQL mode now admits calls through a workspace-authenticated, 60-second, single-use ticket. The server resolves the selected active published employee and pins its immutable version before the Gemini WebSocket opens. `/ws` consumes the ticket, rechecks the user session, workspace membership, employee status and branch, then uses that release's prompt, fixed verified voice, languages and allowlisted function declarations. Active calls keep the same config during publish/rollback; pause/archive blocks new admission. Local development retains the previous Sravani socket path. PostgreSQL mode has no silent legacy fallback.

At the Phase 7 checkpoint, the `/` call page listed authenticated workspaces and published employee versions before start. Provider status changed to listening only after Gemini session entry. Phase 8 has since replaced the process-local admission and JSON metadata behavior described in the original Phase 7 report.

At the Phase 7 checkpoint, tickets were process-local and CRM consent/recording capture were missing. Phase 8 replaces that admission path with durable PostgreSQL tickets and staff-attested consent, adds restricted call records and action approval, and moves employee-call media out of ordinary JSON logs. Handoff still does not connect a human. No live Gemini call was made.

See [Phase 7 completion report](PHASE_7_COMPLETION.md) for evidence and restrictions.

## Phases 5–6 implementation

Revision `0004` adds workspace-owned AI employees, branch scope, mutable drafts, immutable published versions, rollback releases, workspace knowledge sources and employee/source links. All four tables use forced PostgreSQL RLS. The existing `/app/*` panel now includes AI employees, knowledge management and an offline playground. CRM tools run through a server-side allowlist and authenticated workspace context; customer reads/writes require trusted per-call consent, CRM writes require explicit confirmation, and a call context pins an employee version. Explicit Sravani import is restricted to the Yashoda Secunderabad workspace and creates a draft with the current prompt, configured voice/languages and a tenant-owned copy of `hospital.json`; it does not change the legacy call page or publish/activate the draft.

The deterministic playground does not call Gemini, make phone calls or write CRM records. PostgreSQL mode has a ticket-authenticated, version-pinned Gemini Live adapter; local development retains its isolated legacy Sravani socket. Only `gemini_live` / `te-in-csagent-5` is currently accepted as a verified provider/voice pair. Product/service catalogue and authoritative appointment availability/booking models do not exist, so corresponding tools are not exposed. Text, FAQ, CSV and JSON knowledge are supported; PDF is recorded as unsupported, and no website crawler or vector search is present.

The 10-test disposable PostgreSQL Phase 5–6 suite and existing Phase 1–4 suites are tracked in [the completion report](PHASES_5_6_COMPLETION.md). This is a tested backend and UI foundation, not a live multi-employee calling rollout.

## Phase 4 implementation

The separate authenticated workspace client is served at `/app/*`. It provides the overview, contacts, companies, leads, deals, pipeline board, tasks, terminology and workspace settings views over the existing Phase 2 and Phase 3 APIs. Workspace membership and CRM permissions come from authenticated server responses. The original `/` voice application remains the call experience. See [Phase 4 completion report](PHASE_4_COMPLETION.md) for exact coverage and limits.

The client includes session login/registration, workspace switching, responsive navigation, contact CSV preview/import and paged export, record forms, detail views, related CRM links, activity, task completion, accessible stage selection and permission-aware action buttons. New workspace APIs expose only branches visible to the caller and active workspace members eligible for assignment. UI actions remain subject to server-side membership, permission and RLS checks.

Phase 4.1 closed the previously documented schema-backed gaps: leads now have validated priority and workspace-member assignment; contact tag and supported assignee filters are tenant-scoped; contacts export supports search, tag and branch scope; `/overview` uses database aggregates; and contacts, companies, leads and deals have specific timeline routes. Reversible migration 0003 is required. Disposable browser verification covered Owner and Viewer sessions, workspace switching, lists/details, settings, CSV dry-run preview/export, and 1280px/390px layouts. All 14 PostgreSQL tests and nine offline suites passed. See [Phase 4 completion report](PHASE_4_COMPLETION.md).

## Phase 3 implementation

Completed the PostgreSQL CRM backend with 17 workspace tables, revision 0002, dynamic fields, four industry examples, pipelines, activity timelines and contact CSV. Twelve PostgreSQL tests and eight offline suites passed. Local Uvicorn startup, health and compatibility fingerprints passed. Branch policy remains application-level and external references are metadata only. See the report for migration and rollback evidence.

[Phase 3 completion report](PHASE_3_COMPLETION.md)


**Phase 2 record** — Phase 2 identity and workspace foundation implemented on the Phase 1 working tree. See [completion report](PHASE_2_COMPLETION.md).

The YAML provider validates business, branch, employee, voice and language settings. It references the existing demo hours, hospital JSON, registry and local output directory. The Gemini adapter delegates to the existing SDK. Doctor search and hospital tools share a cached knowledge source. A per-call context tracks local-development, branch, employee, language and enabled tools. Customer identity remains optional. Local adapters save recordings and JSON logs.

## Existing modules

Browser simulation, FastAPI bridge, Gemini Live configuration, multilingual consent and turn logic, hospital lookup, local booking and follow-up storage, recording and JSON telemetry. Existing code presence does not establish live service quality. Default voice te-in-csagent-5.

## Phase 2 evidence

Four PostgreSQL test methods passed on Docker PostgreSQL 17 with separate runtime and migration roles. Tested authentication, expiry, scoped membership, branch grants, platform authorization, filtered reads, denied writes and transaction cleanup. All eight compatibility suites passed. Uvicorn returned 200 on both original HTTP endpoints and all three Phase 1 fingerprints matched. See [test record](13_TESTING_STRATEGY.md).

## Phase 1 evidence

All seven original suites and seven new tests passed through scripts/run_offline.py. Parsed 29 Python files and checked both browser scripts. Uvicorn served / and /api/config with HTTP 200. Public config and both Gemini session fingerprints matched. The offline WebSocket test exercised outbound greeting, PCM input, hangup, WAV fallback and JSON logging. See [Phase 1 baseline](PHASE_1_BASELINE.md).

Live calls, real provider receipts, microphone quality, MP3 encoding, concurrency and recovery remain unverified. Context IDs are local labels. Database-backed workspace access is available in postgres mode. Local media and booking isolation remain pending. The application still uses one shared hospital dataset and process-local booking locks.

## Pending

- [x] Phase 1 configuration, adapters, call context, offline runner and synthetic WebSocket fixture
- [x] Phase 2 local authentication, workspace roles, branch policies and database RLS
- [ ] Production identity, separate staff authentication and legacy resource isolation
- [x] Universal CRM backend and four industry fixtures
- [x] Business User Panel CRM routes and Phase 4.1 API/browser verification
- [x] AI employee draft/editor, immutable published versions, pause/archive/rollback and workspace-scoped knowledge
- [x] Internal CRM/knowledge tool adapter with per-call consent/confirmation and synthetic offline playground
- [x] Authenticated version-pinned Gemini WebSocket admission and dispatch; legacy Sravani remains independent
- [x] Shared durable call-ticket store and atomic multi-worker admission
- [x] Staff-attested customer identity, purpose, CRM consent and exact write confirmation workflow
- [x] Tenant call records, role-gated transcript/recording endpoints and manual retention deletion
- [ ] Automated caller verification/customer consent capture, encrypted object storage and scheduled retention worker
- [ ] Durable reconnect idempotency, human bridge, PDF/website/vector retrieval, product/service catalogue and authoritative scheduling
- [ ] Metering, connectors, workflows, analytics and operations
- [ ] Migration rehearsal, independent validation and launch gates

## Risks and decisions

Local JSON locks are process-bound. Configuration can suggest live booking without a verified remote write. Media is local. Provider secrets and historic customer content stay outside documentation. Decide identity provider, regional storage, retention and recording policy, carrier, scheduling authority, spend limits, recovery objectives and listening thresholds before dependent milestones.

**Next milestone** - Meter usage and provider cost with idempotent accounting, then add a real telephony connector only after privacy review, encrypted media storage, automated retention and consent/withdrawal handling are designed. Keep the local legacy Sravani compatibility path available. Authoritative scheduling and product/service catalogue sources remain absent.

## Document register

- [Phase 1 baseline](PHASE_1_BASELINE.md)

- [Phases 5–6 completion report](PHASES_5_6_COMPLETION.md)

- [Phase 7 completion report](PHASE_7_COMPLETION.md)

- [Phase 8 completion report](PHASE_8_COMPLETION.md)

- [00 EXISTING SYSTEM AUDIT](00_EXISTING_SYSTEM_AUDIT.md)

- [01 PRODUCT REQUIREMENTS](01_PRODUCT_REQUIREMENTS.md)

- [02 MASTER ARCHITECTURE](02_MASTER_ARCHITECTURE.md)

- [03 MULTI TENANCY](03_MULTI_TENANCY.md)

- [04 DATABASE DESIGN](04_DATABASE_DESIGN.md)

- [05 USER PANEL](05_USER_PANEL.md)

- [06 ADMIN PANEL](06_ADMIN_PANEL.md)

- [07 UNIVERSAL CRM](07_UNIVERSAL_CRM.md)

- [08 AI EMPLOYEE ENGINE](08_AI_EMPLOYEE_ENGINE.md)

- [09 INTEGRATIONS](09_INTEGRATIONS.md)

- [10 SECURITY AND PRIVACY](10_SECURITY_AND_PRIVACY.md)

- [11 MIGRATION PLAN](11_MIGRATION_PLAN.md)

- [12 DEVELOPMENT ROADMAP](12_DEVELOPMENT_ROADMAP.md)

- [13 TESTING STRATEGY](13_TESTING_STRATEGY.md)

- [14 COST AND INFRASTRUCTURE](14_COST_AND_INFRASTRUCTURE.md)

## Current status — Phases 15–16 Knowledge/RAG & Universal Business Operations complete

Migrations `0010_knowledge_engine` and `0011_business_operations` (head `0011`) add dependency-free DOCX/XLSX/PDF/CSV/JSON/MD/TXT extraction (with scanned-PDF/OCR detection), structure-aware chunking, multilingual PostgreSQL `'simple'` GIN FTS + keyword + alias RAG (`hybrid_fts_keyword`, `pgvector` not installed), knowledge versioning/rollback/quality/history, universal products/services/categories, universal resources, idempotent inventory, booking authority modes (`INTERNAL`/`EXTERNAL`/`REQUEST_ONLY`/`DISABLED`), and concurrent-safe appointment holds/confirmations/rescheduling/cancellation. Verification: `alembic heads` (`0011`), 9/9 offline suites, Phase 15–16 **6/6**, Phase 13 **8/8**, Phase 11–12 **9/9**, Phase 5–8 **17/17**, Phase 9–10 **17/17**, Phase 3 **14/14** (**71/71 PostgreSQL tests**), plus interactive browser verification of `/app/knowledge/*`, `/app/{products,services,resources,inventory,appointments,booking-settings}`, and `/admin/health`. Default employee `Neha` (`te-in-csagent-5`) and mock telephony preserved. See [Phase 15 report](PHASE_15_KNOWLEDGE_COMPLETION.md) and [Phase 16 report](PHASE_16_BUSINESS_OPERATIONS_COMPLETION.md).

## Previous status — Phases 13–14 Commercial SaaS Foundation & Interactive Verification complete

Migration `0009_billing_metering` adds versioned `subscription_plans`, `rate_versions`, `workspace_subscriptions`, append-only `subscription_history`, fixed-precision `workspace_wallets`, immutable `wallet_ledger`, atomic `wallet_reservations`, and `usage_events` (mock usage strictly non-billable; no fake revenue). Both `/app/billing/*` and `/admin/{plans,subscriptions,wallets,usage,transactions,finance}` are implemented and interactively verified via browser automation on a disposable PostgreSQL 17 fixture alongside `/`, `/app/*`, `/app/onboarding`, and `/admin/*` (dark mode + mobile `390×844`, zero JS console errors). Verification: `alembic heads` (`0009`), 9/9 offline suites, Phase 13 **8/8**, Phase 11–12 **9/9**, Phase 5–8 **17/17**, Phase 9–10 **17/17**, Phase 3 **14/14**. Telephony and payment gateway remain mock/unavailable. See [Phase 13 report](PHASE_13_BILLING_COMPLETION.md), [Phase 14 report](PHASE_14_BROWSER_VERIFICATION.md), and [Feature Matrix](APPLICATION_FEATURE_MATRIX.md).

## Previous status — Phases 11–12 Platform Super Admin & Dynamic Onboarding complete

Migration `0008_admin_and_onboarding` adds extensible platform roles/permissions, dedicated `platform_session` authentication with login throttling, append-only `platform_audit`, workspace lifecycle/suspension enforcement, feature entitlements, and resumable `workspace_profiles`. Platform Super Admin UI is served at `/admin/*`; self-service 7-step onboarding wizard with 20 industry templates is served at `/app/onboarding`. Default voice `te-in-csagent-5` and active AI employee `Neha` remain preserved. Verification: `alembic heads` (`0008`), 9/9 offline suites, Phase 11–12 **9/9**, Phase 5–8 **17/17**, Phase 9–10 **17/17**, Phase 3 **14/14**. Telephony remains mock/unconfigured only. See [Phase 11 report](PHASE_11_ADMIN_PANEL_COMPLETION.md) and [Phase 12 report](PHASE_12_ONBOARDING_COMPLETION.md).

## Previous status — AI employee renamed to Neha (mock telephony only)

The active AI receptionist/employee has been renamed from Sravani to **Neha** across active config (`config/business.yaml`), prompt (`prompts/system_prompt.txt`), backend (`server/main.py`, `server/prompt_loader.py`, `server/configuration.py`, `server/ai_employees.py`, `server/call_state.py`, `server/recorder.py`, `server/tools.py`), UI (`web/index.html`, `web/app.js`, `web/workspace.js`), and reversible Alembic migration `0007_rename_sravani_to_neha`. Default voice `te-in-csagent-5`, Yashoda Hospitals branding, doctors, departments, historical call logs/recordings, and immutable versions/audits remain preserved. Verification: `alembic heads` (`0007`), 9/9 offline suites, Phase 5–8 **17/17**, Phase 9–10 **17/17**, Phase 3 **14/14**. See [Agent rename completion](AGENT_RENAME_NEHA_COMPLETION.md).

## Previous status — Defect stabilization & User Panel parity (mock telephony only)

The four verified Phase 9–10 defects (`mock_provider` persistence in `GET /telephony/calls`, E.164 `+` lookup in `crm.search_customer`, duplicate `instant_lead` recipient handling, and opt-out/refusal preference creation) are fixed and covered by disposable PostgreSQL regression tests. The `/app/*` User Panel now connects to existing employee call records, transcripts, recording playback, retention settings, pending CRM write confirmations, human-handoff status (no `connected` claim), branches, members (`GET /members`), campaign tag segments, and a one-time instant-lead secret modal. Verification: 9/9 offline suites, Phase 9–10 **17/17**, Phase 5–8 **16/16**, Phase 3 **14/14**. No real telephony provider, live Gemini call, or platform admin panel exists yet. See [User Panel parity completion](USER_PANEL_PARITY_COMPLETION.md).

## Previous status — Phases 9–10 mock telephony and campaign boundary

The Phase 9/10 schema, provider interface, mock adapter, tenant-scoped number/call APIs, campaign queue, instant-lead webhook, polling worker entry point and initial workspace controls are implemented. No real provider credentials or sandbox are configured, so live calling, provider number verification, inbound media bridging and confirmed human transfer are unavailable. Mock calls report queued only. See [Phases 9–10 completion](PHASES_9_10_COMPLETION.md) for evidence and limitations.


---

## Final Checkpoint — Phases 24–28 (2026-12-26)
- **Alembic head:** `0022` (reversible; `0021 → 0020 → 0019 → 0021` and `0022 → 0021 → 0022` verified).
- **Preserved:** Default employee **Neha**, default voice **`te-in-csagent-5`**, existing recordings/CRM/ledger/Codex changes.
- **Verification:** `compileall` + `node --check web/*.js` OK; **9/9** offline suites passed; **132** PG 17 test executions across 11 suites on `0022` (0 failures, inherited `Foundation` tests disclosed) + **16/16** `test_phase3.py` on `0021`; real `pg_dump`/`psql` backup & restore drill OK (`505,639` bytes, rev `0022`); interactive browser acceptance passed across Business & Admin routes, 7 viewports on `/app/privacy/overview`, `Light → Dark → System`, `0` console errors (caught & fixed missing `renderPrivacy` export in `web/part4-security.js` `?v=23`).
- **See full report:** [FINAL_ACCEPTANCE_REPORT.md](FINAL_ACCEPTANCE_REPORT.md) and [FINAL_MASTER_EXECUTION_TRACKER.md](FINAL_MASTER_EXECUTION_TRACKER.md).
- **External providers:** Gemini Live audio quality, PSTN/SIP, WhatsApp/SMS/Email, OAuth, Razorpay/Stripe, S3, custom-domain DNS/TLS remain `PROVIDER_BLOCKED`; Redis is `UNCONFIGURED` (PostgreSQL `LISTEN/NOTIFY` active).
