# Phase 7 completion report

## Runtime flow traced

The existing local Sravani path begins at `GET /api/config`, then `web/app.js` starts `/ws?voice=...&direction=...`. `server/main.py` loads the YAML business settings, creates `CallState` and `CallContext`, builds `LiveConnectConfig` through `server/gemini_session.py`, registers the static hospital tool declarations, connects Gemini, sends the direction-specific Sravani greeting, then runs browser-audio and Gemini receive tasks. Tool calls went directly to `hospital_tools.execute`. Completion stores local recording and JSON telemetry. PostgreSQL mode originally closed `/ws` and had no authenticated employee call selection.

The Phase 7 route now follows: authenticated `/app` user selects workspace and published employee/version on `/`; `POST /api/v1/workspaces/{workspace_id}/agents/calls/start` resolves active membership and permitted branch, validates the current published version and knowledge assignment, and issues a 60-second one-use ticket bound to the login-session digest. `/ws?ticket=...` consumes that ticket, rechecks session, membership, workspace, branch, employee status and version ownership, and only then enters the Gemini provider context. The immutable release supplies prompt, voice, language and allowed tool declarations. Gemini tool calls dispatch through `AgentToolRuntime` with a new RLS-scoped transaction and rechecked membership, branch and CRM permission. The call log records the pinned employee/version and startup result.

## Implemented behavior

- PostgreSQL-mode call start is authenticated. Non-members, cross-workspace employee IDs, draft-only, paused and archived employees are denied. The single-use ticket rejects replay and expires after 60 seconds; it is bound to an active login session and rechecks that session at WebSocket admission.
- The server pins one immutable employee version at ticket creation. A later publish leaves the ticket configuration unchanged. Pausing/archiving prevents new admission; active calls retain the already-resolved release. Session reconnects within the same `/ws` process reuse that ticket snapshot.
- The existing Gemini Live config builder now accepts an employee-specific instruction and function declaration list while retaining current audio, VAD, resumption and interruption settings. Sravani's configured voice remains `te-in-csagent-5`; global default is unchanged. The local-development Sravani WebSocket remains intact. PostgreSQL mode does not silently fall back to the global hospital configuration.
- Browser call UI lists authenticated workspaces and visible published employee versions before start. It shows a connecting message with the selected employee/version and only reports listening after Gemini session entry.
- Tool requests use only the published employee allowlist. Runtime scope, permissions, branch, verified-customer reference, consent and write-confirmation checks remain server-side. Outcomes are audited without model arguments or secrets. Knowledge retrieval rechecks workspace assignment, source state and branch.
- Employee call metadata is written to `logs/<workspace UUID>/` with employee/version/provider/model/voice/direction/tool IDs and session startup status. Audio and transcript persistence are disabled for employee calls until recording consent and protected tenant media storage exist. Legacy local Sravani recording behavior is unchanged.
- The current provider/voice pair remains the only supported one: Gemini Live and `te-in-csagent-5`.

## Verification results

Final commands and actual outcomes:

- `.venv\Scripts\python.exe -B tests/test_phase5_6.py` — **13 passed** on disposable PostgreSQL 17. Coverage includes published employee admission, single-use/session-bound tickets, membership and cross-workspace denial, draft/paused denial, version pinning across publish, employee prompt/voice/tool config, mocked WebSocket start and safe startup failure metadata, and Phase 5–6/RLS regressions.
- `.venv\Scripts\python.exe -B tests/test_phase3.py` — **14 passed** on disposable PostgreSQL 17, including CRM RLS and migration rollback.
- `.venv\Scripts\python.exe -B scripts/run_offline.py` — all nine local suites passed. The suite's real Gemini checks were skipped because no API key was configured.
- Python compilation for changed server/test modules, `node --check web/app.js`, `node --check web/workspace.js`, and `git diff --check` passed. Git emitted only line-ending normalization notices.
- Synthetic authenticated browser check verified the published workspace employee/version selector on the call page. No microphone permission was requested and no live WebSocket-to-Gemini session was started. Mocked WebSocket tests cover server session entry without provider calls.

## Remaining limits

- Ticket storage is process-local. Run one API worker; move admission tickets to a shared atomic store before multi-worker deployment. The WebSocket ticket is in the query string, so production proxy logs must redact query strings.
- CRM tools fail closed during live calls because this UI/runtime has no trusted customer identity verification, caller consent capture or live write-confirmation flow. The published allowlist and server CRM runtime are connected, but customer record reads/writes are not ready for live use. No caller identity is inferred from model arguments.
- Human handoff returns a request only; no agent bridge exists. The call-end tool requests termination.
- Knowledge uses the existing manual text/FAQ/CSV/JSON implementation. PDF parsing, website ingestion and vector search are unavailable. No product/service catalogue or authoritative booking system exists.
- Employee call metadata remains local filesystem data rather than a durable database or protected object store. Audio and full transcript are not saved for these calls. Production retention, recording-consent policy, encrypted storage, independent staff access and backup/restore need a separate implementation and review.
- No live Gemini, browser microphone, concurrent multi-worker, provider load/failure recovery or actual telephony behavior was exercised.

## Rollback

PostgreSQL-mode `/ws` only accepts a valid employee ticket; it cannot fall back to an unrelated or global employee. To roll back the runtime integration, restore the Phase 6 route behavior that rejects PostgreSQL-mode `/ws` and hide the call selectors, leaving the local-development Sravani `/ws` path unchanged. Preserve employee releases and existing call files. Alembic revision `0004` is not changed by Phase 7, so no database downgrade is required.

## Recommended next phase

Add a trusted caller identity, CRM-data consent and write-confirmation capture flow before enabling CRM tools for live calls. Replace process-local tickets and filesystem metadata with durable tenant-isolated storage; define recording consent and protected media access. Then test revoked consent, logout, multi-worker ticket replay, tool confirmation and failure recovery with synthetic services before any real provider pilot.

## Phase 8 supersession note

The statements above describe the verified Phase 7 checkpoint. Phase 8 replaced its process-local ticket, query-string handshake and JSON call metadata with durable PostgreSQL ticket/record tables and a first-frame WebSocket ticket handshake. It added staff-attested call identity/purpose/consent, server-side CRM gating and action approval, optional consented employee media storage and manual retention cleanup. See [Phase 8 completion report](PHASE_8_COMPLETION.md) for current behavior and remaining limitations.
