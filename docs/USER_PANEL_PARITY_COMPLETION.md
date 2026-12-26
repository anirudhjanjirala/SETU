# Milestone completion report · Defect stabilization & User Panel parity

## Summary

Completed all four verified backend defect fixes and connected the existing Business User Panel (`/app/*`) to the remaining implemented Phase 2/8/9–10 APIs. Telephony remains **mock/unconfigured only** — no real telephony provider, real calling, or live Gemini call was added or executed. Sravani local browser calling and default voice `te-in-csagent-5` are preserved unchanged.

## Part A — Four verified backend bugs fixed

1. **Mock label persistence (`server/telephony_api.py`):** `_attempt_json()` now derives `mock_provider` from `row.provider == "mock"` when no explicit override is passed, so `GET /api/v1/workspaces/{id}/telephony/calls` returns `mock_provider: true` after page reload. `/app/calls` renders an explicit `mock` pill alongside mock attempts.
2. **E.164 phone lookup (`server/ai_employees.py`):** `AgentToolRuntime` (`crm.search_customer`) now validates formatted phone inputs and matches both normalized digits-only and `+digits` forms (`Contact.phone.in_([digits, "+" + digits])`) inside the authorized workspace and branch scope.
3. **Duplicate instant-lead recipient (`server/telephony_api.py`):** `instant_lead()` now checks for an existing `CampaignRecipient` before inserting. Opted-out recipients return `409`; existing queued recipients return `202` with `already_in_campaign: true`, `call_status: "already_queued"`, and no duplicate row or `503` error.
4. **Opt-out / refusal preference creation (`server/telephony_api.py`):** `status_callback()` now creates a suppressed `ContactCallingPreference(voice_consent="declined", suppressed=True)` row when none existed previously (resolving a valid workspace member `updated_by` from `call.requested_by`, campaign creator, or active member), blocking future outbound attempts.

## Part B — User Panel parity connected to existing APIs

- Added `GET /api/v1/workspaces/{workspace_id}/members` in `server/workspaces.py` (gated by `members.manage`).
- Updated `web/workspace.js` to wire:
  - **Employee call records** (`GET /calls`) with status, identity, CRM consent, recording state, and pending-action indicator.
  - **Permission-gated transcript viewing** (`GET /calls/{call_id}/transcript`, `calls.read`).
  - **Permission-gated recording playback** (`GET /calls/{call_id}/recording`, `recordings.access`).
  - **Recording, transcript & retention settings** (`GET/PATCH /calls/settings`) plus manual retention cleanup (`POST /calls/retention/run`).
  - **Pending CRM write confirmations** (`GET /calls/{call_id}/actions`, `POST .../confirm`).
  - **Human-handoff requests and status updates** (`GET/PATCH /calls/{call_id}/handoff`). `connected` is intentionally omitted/rejected because no handoff provider exists.
  - **Workspace branches & members** in `/app/settings` (`GET/POST /branches`, `GET /members`, `PUT /members/{user_id}`).
  - **Campaign tag-segment selection** (`tag_ids`) alongside contact selection.
  - **One-time instant-lead secret modal** with copy button, explicit warning, and memory/DOM clearing on close. Secrets are never saved to `localStorage`/`sessionStorage`, never logged, and never re-exposed by `GET /campaigns`.

## Files changed

- `server/telephony_api.py` — `_attempt_json` mock derivation, `status_callback` opt-out upsert, `instant_lead` duplicate recipient handling.
- `server/ai_employees.py` — E.164 `+` and formatted phone matching in `crm.search_customer`.
- `server/workspaces.py` — `GET /api/v1/workspaces/{workspace_id}/members` (`members.manage`).
- `web/workspace.js` — Calls ops UI, retention settings, approvals, handoffs, branches/members UI, campaign tag selection, one-time secret modal, and mock pill labels.
- `tests/test_phase9_10.py` — 6 new PostgreSQL regression tests.
- Docs: `docs/USER_PANEL_PARITY_COMPLETION.md`, `docs/PROJECT_STATUS.md`, `docs/05_USER_PANEL.md`, `docs/09_INTEGRATIONS.md`, `docs/10_SECURITY_AND_PRIVACY.md`, `docs/12_DEVELOPMENT_ROADMAP.md`, `docs/13_TESTING_STRATEGY.md`.

## Verification commands and results

- `.\.venv\Scripts\python.exe -B -m compileall -q server tests` — passed (exit 0).
- `node --check web/app.js` and `node --check web/workspace.js` — passed (exit 0).
- `.\.venv\Scripts\python.exe -B -m alembic heads` — `0006 (head)`.
- `.\.venv\Scripts\python.exe -B scripts/run_offline.py` — **all 9 offline suites passed** (live Gemini branches skipped).
- `.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_phase9_10.py -v` — **17 passed** on disposable Docker PostgreSQL 17 (including 6 new regression tests).
- `.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_phase5_6.py -v` — **16 passed** on disposable Docker PostgreSQL 17.
- `.\.venv\Scripts\python.exe -B tests/test_phase3.py` — **14 passed** on disposable Docker PostgreSQL 17.

## Unverified behavior and limits

- **Browser automation** was not re-run in this milestone for the newly added `/app/calls`, `/app/campaigns` secret modal, or `/app/settings` member/branch forms; UI verification here is syntax check plus backend PostgreSQL API/permission tests.
- **No live Gemini or real telephony calls** were executed.
- **No platform admin panel** was started (deferred to a subsequent milestone).
- Existing legacy recordings, bookings, JSON logs, and Sravani `te-in-csagent-5` path remain untouched.
