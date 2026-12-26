# 13 · Verification record and proposed gates

## Phase 4 UI checks

`tests/test_phase4_ui.py` checks that all `/app/*` route shapes serve the separate shell in local mode, that `/` still serves the voice calling application, and that `/api/config` still reports the existing default voice. `node --check web/workspace.js` checks client syntax. `scripts/run_offline.py` includes this suite and retains the pre-existing local suites. These checks do not simulate an authenticated browser or prove PostgreSQL RLS; the existing disposable PostgreSQL tests continue to cover server-side membership, permission and tenant isolation.

## Phase 4.1 UI and API checks

The connected browser's Playwright interface ran against the disposable fixture from `scripts/run_phase41_browser_fixture.py` with random credentials, synthetic Owner/Viewer users and synthetic records. Covered login, workspace selection/switching, contact/company/lead/deal/task lists and details, pipeline board, settings edit/restore, contact tag/branch/search filters, CSV preview in dry-run mode, filtered export download, Viewer hidden actions/read-only settings, and desktop 1280px and mobile 390px layout. The mobile nav opened, and body width matched viewport width. The browser did not commit the import, complete a task, or transition a deal between stages. The disposable server and PostgreSQL container were stopped.

`tests/test_phase3.py` now has 14 PostgreSQL tests, including Phase 4.1 aggregate counts, tag and assignee filtering, lead priority/assignment, all four relationship timelines, branch-scoped overview, Viewer denials, cross-tenant record/filter rejection, and duplicate-match privacy. Its RLS test iterates every CRM model, including the new lead assignment and activity lead reference columns, under the restricted runtime role. This proves the table policies remained active; the added columns inherit those table policies. `scripts/run_offline.py` contains nine local suites. No live Gemini calls were made.

## Phases 5–6 employee tests

`tests/test_phase5_6.py` uses the disposable Docker PostgreSQL 17 cluster, migration role and restricted `voice_runtime`. It covers employee isolation, branch visibility and role denial, draft/published separation, immutable release trigger, pause/resume, rollback, knowledge validation and tenant isolation, pinned knowledge snapshots, offline playground with no writes, explicit Sravani draft import, version-pinned call context, language correction, consent/confirmation, same-call retry reuse, tool allowlist, and new-table RLS including denied cross-tenant inserts. The inherited Phase 2 authentication, startup and membership tests also run. This is PostgreSQL evidence; it is not a real Gemini or WebSocket integration test.

`tests/test_phase4_ui.py` checks the employee, knowledge and playground route shells in local mode while confirming `/` and `/api/config` still retain the legacy call page and `te-in-csagent-5`. The disposable browser fixture now seeds synthetic AI employee and knowledge data for authenticated Owner/Viewer checks. Verify draft save/publish/history/rollback, knowledge enable/disable, offline playground acknowledgement, role denial and desktop/mobile layout. Stop the fixture with Ctrl+C to remove its API server/container. Do not make live model or phone calls.

Known untested production behaviors: authenticated version-pinned WebSocket admission/dispatch does not exist yet; reconnect-persistent action deduplication, actual Gemini function-call responses, second-agent voice parity, telephony handoff, appointments and product/service catalogue are not verified or implemented.

## Phase 7 authenticated call runtime checks

`tests/test_phase5_6.py` now covers authenticated published employee listing/start, session-bound single-use ticket consumption/replay rejection, non-member and cross-workspace employee denial, draft and paused employee denial, immutable version pinning across a later publish, employee-specific Gemini Live config construction and a mocked `/ws` session. The mocked provider verifies the pinned prompt, fixed voice and exact employee tool declaration without a Gemini request. A mocked connection timeout verifies a safe error and startup-failure metadata. PostgreSQL RLS is still exercised by the same disposable test suite. No real provider session or browser microphone permission was used.

The browser fixture publishes a synthetic employee. Manual browser verification covered authenticated workspace selection and the visible published employee/version selector on `/` before call start. The browser did not grant microphone access or start a live call. Phase 7's process-local admission and JSON call metadata were superseded in Phase 8.

## Phase 8 durable call checks

Run `.venv\Scripts\python.exe -m unittest discover -s tests -p test_phase5_6.py -v` with Docker available and `postgres:17-alpine` cached. Sixteen tests passed on the disposable PostgreSQL service, including the inherited authentication/workspace tests, RLS checks, ticket expiry/replay/pinning/rollback, two concurrent independent ticket consumers with exactly one winner, mocked Gemini websocket startup and startup failure, consent policy, access denial and retention cleanup. The socket test sends the ticket in a JSON frame and verifies the tenant call record instead of a JSON log. There were no live Gemini/telephony calls or browser microphone tests. Node syntax and the local offline runner are reported in `PHASE_8_COMPLETION.md`.

The PostgreSQL suite verifies table RLS is enabled and forced, tenant filters work, and tested cross-tenant inserts are rejected. It is not a production identity verification or customer-consent proof. Automated consent withdrawal during a connected recording, scheduled retention, external encrypted media storage, handoff bridge, and provider calls remain untested/unimplemented.

## Phase 3 implementation

Run .\.venv\Scripts\python.exe -B tests/test_phase3.py with Docker and cached postgres:17-alpine. All 12 tests passed including the inherited four Phase 2 methods. The standalone Phase 2 suite passed too. For each of 17 tables the restricted login saw its own rows and zero foreign rows on read/update/delete. Foreign insert raised 42501. A temporary DELETE grant and activity UPDATE grant isolated policy behavior from normal ACL denial. A separate revision round trip retained the Phase 2 workspace.

All eight local suites passed. Tests covered typed extensions, all industry fixtures, role and branch denials, cross-workspace references, stage history, deduplication and CSV. Both browser scripts and 43 Python files passed syntax checks. Original Uvicorn entry point served /, /api/config and /health with 200 and all three compatibility fingerprints matched.

[Phase 3 completion report](PHASE_3_COMPLETION.md)


## Phase 2 execution

Run .\.venv\Scripts\python.exe -B scripts/run_offline.py for all eight local suites. Run .\.venv\Scripts\python.exe -B tests/test_phase2.py with Docker running and postgres:17-alpine cached. The second command uses --pull=never, a random loopback port and ephemeral credentials. It applies Alembic to a disposable database, runs tests with voice_runtime and removes the container. No external database URL is required.

Four tests passed on real PostgreSQL 17. Authentication covered hashing, bad credentials, writes without the required header, logout, expiry and inactive accounts. Workspace coverage included multiple memberships, non-member denial, Viewer edits, role restrictions, revoked access, branch scope, platform denials and explicit staff authorization. RLS checks rejected a superuser as runtime, verified active policies, filtered unscoped and cross-workspace queries, rejected a cross-workspace INSERT with SQLSTATE 42501 and verified cleanup after commit, rollback and pool reuse. Startup checks covered production/local rejection, health and blocked legacy socket in postgres mode.

The eight baseline suites passed with the same counts as Phase 1. Local Uvicorn returned 200 for / and /api/config and fixed-clock config fingerprints matched. No provider calls, production environment or end-to-end browser audio tests were exercised.

Snapshot 581f4a0. Parsed 23 Python files using ast and checked both JavaScript files with node --check. Used existing Windows virtual environment with -B, source copies in temporary directories, hospital knowledge without records, no .env, no customer logs, empty provider and booking credentials, development mode. No installation. First socket block also blocked Windows asyncio loop creation. Retried the four affected scripts with normal loopback and no keys. Live branches skipped. Temporary artifacts removed by TemporaryDirectory.

|Existing tests under tests/|Offline outcome|
|---|---|
|test_integration.py without --live|Passed config, tools, transliteration and HTTP fixtures|
|test_consent_and_production.py|25 pass, zero failures|
|test_p0_audio_regression.py|22 pass, zero failures including recorder drift checks|
|test_multilingual_turn_ownership.py --local-only|276 pass, zero failures|
|test_multilingual.py|42 pass, zero failures|
|test_appointment_desk_audit.py|35 pass, zero failures|
|test_regression_and_100.py|129 pass, zero failures|

Excluded bench_voices.py, test_adversarial_stress.py, test_red_team.py, check_setup.py and remote paths. Some scripts execute live sessions automatically when credentials exist. Never use a blanket test invocation against working data. Counts describe assertions, not independent calls. Browser microphone, live Gemini, perceptual quality, phone network and production integrations remain unverified.

## Planned layers

1. Unit and property fixtures for relative dates, timezone transitions, name ambiguity, missing data, decimal money, schema revisions, workflow limits, language consent and negated goodbye.
2. Fake Live adapter replays split transcripts, reordered tool results, disconnect, resumption, mid-sentence silence, backchannels and interruption. Assert no stale playback, duplicate goodbye, dropped preference or repeated commit. Test bounded queue overflow and clock drift with synthetic 16/24 kHz PCM.
3. Browser automation exercises Answer, Decline, mic refusal, permission retry, mute, headphones, slow connection, pace, rerender and teardown. Verify track release and old socket isolation. Measure speech end to first audible output with synchronized loopback and interruption to last audible sample. Report p50/p95, sample counts and failures separately by language, channel and version.
4. Native listeners blind-rate clarity, naturalness, proper names, numbers and code switching against the preserved voice. Collect task success, correction frequency and false interruptions. Define acceptable deltas before the pilot. No MOS or latency target claimed met.
5. Real disposable PostgreSQL tests for composite ownership, RLS with pooled sessions, simultaneous booking, webhook replay, outbox crash and ledger balance. Matrix covers A-only, B-only, shared member, restricted branch, suspended user, staff without grant and expired support. Verify list, detail, search, vector, media, jobs and exports.
6. End-to-end healthcare booking and property visit under independent businesses. Test missed call to consented follow-up to deal, settlement and refund. Restore snapshots, rerun import, reconcile and roll back. Reject release on mixed tenant results, unauthorized actions, duplicate financial effects or unverified booking confirmation.

## Phase 15–16 verification

`tests/test_phase15_16.py` (disposable Docker PostgreSQL 17, revision `0011`) passed **6/6**: real DOCX/XLSX/PDF extraction, scanned-PDF `PARTIALLY_PROCESSED` OCR detection, Telugu Unicode preservation, alias expansion, `hybrid_fts_keyword` RAG, cross-workspace isolation, versioning/rollback/archive exclusion, quality warnings, unavailable pricing staying `NULL`, idempotent inventory adjustment, `DISABLED`/`EXTERNAL`/`INTERNAL` authority modes, concurrent capacity=1 booking race, confirmation digest guard, reschedule, cancel, and forced RLS on all 12 new tables. Total across all suites: **71/71 PostgreSQL tests + 9/9 offline suites**. Browser verified across `/app/knowledge/*`, `/app/{products,services,resources,inventory,appointments,booking-settings}`, and `/admin/health`.

## Phase 13–14 verification

`tests/test_phase13_billing.py` (disposable Docker PostgreSQL 17, revision `0009`) passed **8/8**: versioned plans and historical price preservation, idempotent grants, reconciliation excluding granted credits from revenue (`recognized_revenue=None`), atomic concurrent reservation race, settlement/duplicate guard, failed call release, non-billable mock usage, `Read-only Analyst` denial, and forced RLS on all 6 billing tables. `test_phase11_12.py` updated to assert migration `0009` (**9/9 passed**). Interactive browser verification ran against `scripts/run_phase14_browser_fixture.py` across `/`, `/app/*`, `/app/onboarding`, `/app/billing/*`, and `/admin/*` (dark mode + mobile `390×844`, zero JS console errors). See [Phase 14 report](PHASE_14_BROWSER_VERIFICATION.md).

## Phase 11–12 verification

`tests/test_phase11_12.py` (disposable Docker PostgreSQL 17, revision `0008`) passed **9/9**: unauthenticated & Workspace Owner denial from `/api/platform/v1`, login throttling (`429`), real DB dashboard aggregates, system health (`0008`), business suspension enforcing server-side `403` + reactivation, feature entitlements (`future_integrations` blocked `409`), user session revocation (no password hashes leaked), `Read-only Analyst` least privilege, append-only `platform_audit`, all 20 industry templates, 4 independent synthetic businesses (Healthcare/Neha, Construction/Kavya, Education/Priya, Custom/Aria) with idempotent template application and no auto-publish, and forced RLS on `workspace_features` and `workspace_profiles`. Interactive browser screenshots were not run in this turn.

## Phase 9–10 test evidence and gaps

`tests/test_phase9_10.py` runs against disposable PostgreSQL and covers all new tables' forced RLS, unverified-number blocking, signed callback rejection, unknown and unverified inbound number rejection, consent plus number gates, mocked individual outbound idempotency, callback status order/idempotency, mocked media-connection rejection, campaign creation and one persisted worker step.

Milestone regression additions (17/17 passing in `test_phase9_10.py`, alongside 16/16 in `test_phase5_6.py`, 14/14 in `test_phase3.py`, and 9/9 offline suites): `mock_provider` persistence in `GET /telephony/calls`, E.164 `+` and formatted phone lookup in `crm.search_customer` without cross-tenant leakage, duplicate `instant_lead` webhook handling returning `already_queued`, opt-out callback creating a suppressed preference and blocking outbound attempts, campaign `tag_ids` selection without re-exposing `instant_lead_secret`, and `GET /members` permission/cross-tenant denial. Browser automation for the new UI sections was not re-run in this milestone. The synthetic fixture directly marks a test number verified through the admin test connection; there is no production verification route. Existing Phase 1–8 tests remain separate suites. Tests do not prove carrier callback behavior, actual media forwarding, real transfer, dialing, opt-out speech recognition, job scheduling reliability, or live provider cost.


## Phases 17–18 Verification Record (Revision 0013)

- **Static checks:** `alembic heads` = `0013 (head)`, `compileall -q server scripts tests` = 0, `node --check web/{app,workspace,admin}.js` = 0, `cmd /c "git diff --check 2>&1"` = 0.
- **Offline suites (`scripts/run_offline.py`):** 9/9 passed (`multilingual_turn_ownership`: 276/276, `regression_and_100`: 129/129, `multilingual`: 42/42, `appointment_desk_audit`: 35/35, `consent_and_production`: 25/25, `p0_audio_regression`: 22/22, `phase1`: 7/7, `phase4_ui`: 2/2, `integration`: PASS).
- **PostgreSQL 17 suites (disposable Docker containers, `--pull=never`):** 83/83 passed
  - `test_phase17_18.py`: 12/12
  - `test_phase15_16.py`: 6/6
  - `test_phase13_billing.py`: 8/8
  - `test_phase11_12.py`: 9/9
  - `test_phase5_6.py`: 17/17
  - `test_phase9_10.py`: 17/17
  - `test_phase3.py`: 14/14
- **Migration rollback:** `0013 → 0011 → 0013` passed (`ROLLBACK_OK=1`).
- **Interactive browser verification (`http://127.0.0.1:8765`, host-verified origin):** 0 JS console errors, 0 unexpected non-2xx API responses across `/app/voice-studio/*`, `/app/workflows/*`, `/app/resources`, `/app/onboarding`, mobile `390×844`, and `/admin/health` (dark & light themes).


## Part 2 Verification Record (Phases 19–21, Revision 0017)

- **Static checks:** `alembic heads` = `0017 (head)`, `compileall` = 0, `node --check web/{app,workspace,workflow-canvas,part2-panels,admin}.js` = 0, `git diff --check` = 0.
- **Offline suites:** 9/9 passed.
- **PostgreSQL 17 suites:** 101/101 passed (`test_part2_phases19_21`: 8/8, `test_part1_1_quality_gate`: 10/10, `test_phase17_18`: 12/12, `test_phase15_16`: 6/6, `test_phase13_billing`: 8/8, `test_phase11_12`: 9/9, `test_phase5_6`: 17/17, `test_phase9_10`: 17/17, `test_phase3`: 14/14).
- **Migration rollback (`0017 → 0014 → 0017`):** passed (`ROLLBACK_0017_OK=1`).
- **Browser verification (`?v=19`):** 0 JS console errors across `/app/inbox`, `/app/communications/*`, `/app/integrations/*`, `/app/telephony/*`, and `/admin/health` (`final_step_177.png`).


## Part 3 Verification Record (Phases 22–23, Revision 0019)

- **Static checks:** `alembic heads` = `0019 (head)`, `compileall` = 0, `node --check web/{app,workspace,workflow-canvas,part2-panels,part3-panels,admin}.js` = 0, `git diff --check` = 0.
- **Offline suites:** 9/9 passed.
- **PostgreSQL 17 suites:** 108/108 passed (`test_part3_phases22_23`: 7/7, `test_part2_phases19_21`: 8/8, `test_part1_1_quality_gate`: 10/10, `test_phase17_18`: 12/12, `test_phase15_16`: 6/6, `test_phase13_billing`: 8/8, `test_phase11_12`: 9/9, `test_phase5_6`: 17/17, `test_phase9_10`: 17/17, `test_phase3`: 14/14).
- **Migration rollback (`0019 → 0017 → 0019`):** passed (`ROLLBACK_0019_OK=1`).
- **Browser verification (`?v=20`):** 0 JS console errors across `/app/analytics/*`, `/app/reports` (CSV/XLSX/PDF HTTP `200`), `/app/intelligence/*`, and `/admin/health` (`final_step_193.png`).
