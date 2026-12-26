# Phases 9–10 completion report

## Status

The tenant-scoped telephony and campaign foundations are implemented and verified against a disposable PostgreSQL service. Real-provider acceptance is **not complete**: there are no selected-provider credentials or authorised sandbox in this repository. Only the mock adapter is available; it queues synthetic requests and never dials, receives real calls, connects audio, or transfers to a human.

## Phase 9 — telephony and individual call foundation

- Added `TelephonyProvider` contract for inbound/status events, outbound calls, callback authentication, media connection, transfer and termination. `MockTelephonyProvider` is intentionally non-production. Unknown provider settings fail closed.
- Added tenant-owned business numbers. New records remain unverified and disabled. No production verification route or carrier adapter exists, so a user cannot enable a number in this environment.
- Added signed, idempotent inbound/status callbacks. Inbound routing resolves called E.164 number to workspace, branch, employee and current published employee version on the server. Unknown/unverified routes are rejected.
- Added individual outbound authorization for membership/permission, branch, published employee, number mapping, E.164 contact, staff-maintained consent, suppression, calling hours and provider availability. Repeated idempotency keys return the existing attempt.
- Added durable lifecycle rows and status ordering. Mock media connection and transfer remain unavailable. The `bind_media_stream` boundary validates pinned call ownership but is not connected to a carrier or Gemini audio bridge.
- Existing local Sravani browser call path and default voice `te-in-csagent-5` were not intentionally changed. Phase 5–8 regression suite was rerun.

## Phase 10 — campaign and instant-lead foundation

- Added workspace-owned campaign and recipient records, contact ID/tag selection, employee release pinning, schedules, calling windows, daily/concurrency/attempt/call limits, pause/resume/cancel, retry state and persisted recipient counts.
- Added a PostgreSQL worker entry point (`python -m server.campaign_worker`) which polls one campaign under a real active workspace user with `campaigns.execute`; it uses the ordinary RLS runtime role. This is a local polling worker, not a managed queue service.
- Added `FOR UPDATE SKIP LOCKED` recipient claiming, call idempotency keys, per-contact retry eligibility and campaign call timeline references.
- Added an instant-lead endpoint with campaign-specific one-time secret (digest persisted), `Idempotency-Key`, input checks, duplicate contact/lead handling, required explicit calling-consent assertion, suppression checks, and queued status reporting. It acknowledges queueing rather than connection.
- Added persisted attempt/recipient analytics. There is no uploaded contact-list storage, cost ledger, authoritative appointment integration, or real duration/usage source. Metrics unavailable from persisted source remain null/absent. No revenue is invented.
- Added Calls and Campaigns views to the existing workspace panel. The UI labels mock behavior and does not offer number verification. Campaign UI can select contacts; API also supports tag segments.

## Tenant and security evidence

Migration `0006` adds forced RLS to all seven telephony/campaign tables, tenant-composite foreign keys and least-privilege role permissions. Application APIs apply workspace membership, permission and branch checks. Provider callbacks use HMAC of workspace ID plus raw request body; instant-lead secrets are stored as SHA-256 digests. The callback HMAC key is currently a single process setting, not a tenant credential vault. Consent is staff-maintained, not independently verified customer consent. A real-provider launch needs per-tenant encrypted credentials and provider-specific replay/signature review.

## Provider status and prerequisites

**Mock only.** No Exotel/SIP/other carrier SDK, account, number verification, provider sandbox, provider callback specification, media websocket bridge or approved live credentials were found. Gemini Live is not connected to telephony media. Consequently no real inbound/outbound calls, carrier-connected state, human handoff, audio recording from carrier, provider retry behavior or cost can be claimed.

To verify real calling, the next implementation must be based on a selected provider and authorised sandbox: provision and verify a business number, store provider credentials securely, validate callback signatures and replay handling, connect carrier media to the pinned Gemini employee session, confirm transfer/hangup callbacks, and run carrier-backed lifecycle/latency/cleanup tests with consent controls.

## Files changed/added

- Backend: `server/telephony.py`, `server/telephony_models.py`, `server/telephony_api.py`, `server/campaign_worker.py`, `server/main.py`, `server/database.py`, `server/crm_validation.py`, `server/crm_service.py`, `server/workspaces.py`, `server/identity.py`.
- Database: `migrations/versions/0006_telephony_campaigns.py`.
- UI/config: `web/workspace.js`, `.env.example`.
- Tests: `tests/test_phase9_10.py`; Phase 2 role fixture updated for the five new permissions.
- Documentation: this report and the Phase 9–10 sections in project status, integrations, AI employee engine, multi-tenancy, security/privacy, testing strategy and roadmap.

## Verification

Report only commands run in the current implementation session:

- `python -m compileall -q server tests` — passed.
- `node --check web/workspace.js` — passed.
- `python -m alembic heads` — `0006 (head)`.
- `git diff --check` — passed with existing Windows LF/CRLF normalization warnings.
- Phase 2 disposable PostgreSQL suite — 4 tests passed.
- Phase 5–6/8 disposable PostgreSQL suite — 16 tests passed.
- `tests/test_phase9_10.py` disposable PostgreSQL suite — 11 tests passed, including all new tables' forced RLS, successful pinned inbound routing plus unknown/unverified rejection, mock outbound and callback idempotency, media unavailable, consent/number gates, campaign worker step, instant-lead secret/idempotency and persisted analytics endpoint.
- `tests/test_phase3.py` disposable PostgreSQL suite — 14 tests passed, including CRM regressions after the E.164 phone-preservation adjustment.
- `scripts/run_offline.py` — all nine offline suites passed. Gemini-dependent checks skipped because no API key was provided.
- No browser-driven login/UI flow was run in this phase; UI verification here is syntax plus the existing offline Phase 4 shell tests. No real provider or customer data was used.

## Rollback and limitations

For local mock-off, unset `TELEPHONY_PROVIDER`; telephony APIs then return provider-unavailable and no provider operation can be made. The workspace calling/campaign UI remains available for configuration and history. Do not downgrade migration `0006` to disable telephony because its downgrade drops all newly added telephony/campaign rows. Keep the migration and disable new work by leaving the provider unconfigured or pausing/cancelling campaigns. Existing Sravani browser calling is separate and remains available in its original local-development path.

No real provider, worker supervisor, uploaded-list pipeline, consent evidence capture, automated opt-out speech recognition, call spend limits, dialer capacity tests or carrier audio bridge is implemented. These are explicit blockers, not verified features.

## Recommended next scope

Select and contract a provider with an authorised sandbox. Add provider-scoped credential storage and verified number provisioning first; then implement and test its callback and media adapter against the pinned employee runtime. Do not enable production campaign dialing until real consent evidence, withdrawal handling, rate/spend limits and provider reconciliation are also in place.

Retry behavior is conservative: busy/no-answer may retry under the campaign cap; a failed callback needs an explicit retryable flag, and permanent categories such as invalid number, refusal, opt-out and consent revocation are blocked. Provider-specific mapping of these outcomes remains unverified until a real adapter is implemented.
