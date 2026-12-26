# Phase 8 completion report

## Implemented

Alembic revision `0005_phase8_durable_calls` adds workspace recording/transcript policy and retention settings, the `calls.manage` permission, and forced-RLS tables for employee call records, short-lived tickets, consent events, action approvals and handoffs. The call-record customer FK uses the existing `crm_contacts` table. The migration is reversible; do not downgrade a database containing call data unless that data has been exported and the loss is intended.

`POST /api/v1/workspaces/{workspace_id}/agents/calls/start` persists a call record and ticket in the request transaction. Tickets contain 32 bytes of randomness; only a SHA-256 digest is stored. The ticket binds the authenticated login session, user, workspace, optional branch, employee, pinned immutable version and direction. The browser sends the bearer in the first JSON frame on `/ws`, not in the URL. Consumption checks expiry, login session, membership, workspace/employee state, branch and pinned version, then uses a conditional PostgreSQL update. Competing workers cannot both consume it. The setting `EMPLOYEE_CALLS_ENABLED=false` disables new PostgreSQL employee calls for operational rollback without deleting records; the local-development Sravani path and voice remain unchanged.

Every employee call has a tenant-owned row with safe provider/model/voice and tool outcome metadata. Tickets and call records do not carry customer name, phone or email. Consent events store the staff actor, kind, status and verification method. The browser start form lets a staff user attest a selected CRM contact identity, purpose disclosure, CRM access consent and recording consent. Workspace recording and transcript policy default to off. Recording consent can be granted only when workspace policy enables it. A staff user can verify identity and grant/revoke CRM access during an active call; every CRM invocation reloads that state. CRM reads require verified identity, disclosed purpose and CRM access consent. Writes require those checks plus workspace-operator confirmation of the exact tool and action arguments. Invalid or disabled tool requests do not execute.

Employee-call transcripts are held only when the immutable admission enabled transcript retention. Audio buffers are populated only when recording was consented and workspace policy allowed it. Employee calls bypass the ordinary JSON call repository. Files are stored under `data/employee-calls/<workspace UUID>/`; playback requires `recordings.access`, transcript access requires `calls.read`, and both apply active workspace/branch authorization. Expired content is deleted by the workspace-authorised `POST .../calls/retention/run` endpoint. Handoffs have requested, queued, assigned, connected, declined, timed out and failed database states, but the API rejects `connected` because no handoff provider can confirm it.

## Verification

Tests run with the existing Windows virtual environment and disposable PostgreSQL 17 test setup:

- `.venv\Scripts\python.exe -m unittest discover -s tests -p test_phase5_6.py -v` — **16 passed**. Includes inherited authentication/workspace tests, published version pinning, ticket expiry/replay/rollback, two independent concurrent consumers with exactly one winner, mocked Gemini success/failure, call-record consent policy, cross-workspace transcript denial, Admin recording denial and retention deletion.
- `.venv\Scripts\python.exe -B tests/test_phase3.py` — **14 passed** on disposable PostgreSQL; CRM regression, RLS and migration checks.
- `.venv\Scripts\python.exe -B scripts/run_offline.py` — all nine local suites passed. Live Gemini checks were skipped because no key was configured.
- `node --check web/app.js`, Python compile checks, `alembic heads` (`0005`) and `git diff --check` passed. Git emitted only line-ending normalization notices.

The mocked call test does not contact Gemini. The PostgreSQL tests verify forced RLS metadata and tenant-scoped behavior using the restricted runtime role; they are not a real production multi-worker deployment test. The concurrency test uses two independent DB sessions in one process to exercise the database atomicity relied on across workers.

## Compatibility and limitations

The local Sravani route, `te-in-csagent-5`, legacy recordings, JSON call logs, bookings and hospital data were not migrated or deleted. PostgreSQL employee calls use the published employee version and do not fall back to unrelated legacy tenant configuration. No real Gemini, phone, telephony, recording playback or browser microphone test was run.

Identity and consent are staff attestations, not automatic caller verification or a customer-facing electronic consent flow. Recording consent is pinned at call admission and cannot be withdrawn mid-call in this prototype. Local file storage is not encrypted object storage. Retention is manual rather than scheduled. Workspace call retention settings affect new calls; there is no background worker for deletion. CRM action approvals are durable, but the in-memory call execution cache does not survive a WebSocket/process restart; uncertain external write outcomes must be reconciled by a human. No human handoff provider exists. No production telephony, campaigns, messaging or billing were added.

## Rollback and next phase

Set `EMPLOYEE_CALLS_ENABLED=false` to block new authenticated employee calls while preserving the existing call records and the local Sravani development path. Keep revision `0005` applied during an application rollback; its downgrade drops all Phase 8 call and consent records. Do not downgrade as a routine rollback.

Recommended next work is a privacy-reviewed customer consent/withdrawal workflow, encrypted tenant object storage and scheduled retention worker, followed by metering. Add a real telephony or human handoff provider only after those controls and provider-specific tests are approved.
