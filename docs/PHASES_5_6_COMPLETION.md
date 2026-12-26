# Phases 5–6 completion report

## Outcome

Implemented the AI employee configuration, versioning, workspace knowledge foundation, authenticated panel controls, offline playground and CRM tool adapter. This is a tested configuration and integration foundation. The new employee runtime is **not connected to the existing Gemini Live WebSocket**, so publishing an employee does not switch or configure live calls. The existing Sravani call page, default voice and call path remain independent and unchanged.

## Implemented

- Alembic revision `0004` adds workspace-owned employees, immutable published versions, knowledge sources and employee/source assignments. Branch and workspace references use the existing identity model. PostgreSQL forced RLS policies cover all four tables; published versions reject database updates and deletes.
- The `/app/agents`, `/app/knowledge` and `/app/playground` screens use existing workspace authentication and `agents.manage` permission. Users can create/edit drafts, publish, inspect history, pause/resume/archive and roll back by publishing a new version. Knowledge can be added as text, FAQ, CSV or JSON, enabled/disabled and assigned to employees.
- The only currently accepted provider/voice pair is the verified `gemini_live` / `te-in-csagent-5`. Tool configuration is allowlisted. CRM write tools require consent and a call-bound confirmation; server-side tool execution checks the published version, employee state, branch, customer context and existing CRM authorization.
- CRM tool adapter supports permitted customer search, profile/history reads, lead create/update, notes, follow-up tasks, knowledge search, handoff requests and call-end requests. It does not accept model-supplied tenant ownership. Handoff and call end are requests; no external bridge or telephony action is executed.
- Per-call context pins the employee release and keeps language, verified customer, intent/facts, corrections and pending confirmation within that call. A customer correction clears a pending confirmation. Same-call duplicate action results are cached in memory.
- Explicit Sravani import is limited to the Yashoda Secunderabad workspace. It creates a draft from the existing prompt, voice/language settings and tenant-owned hospital JSON source. It does not publish, activate or alter the legacy call configuration.
- The playground requires acknowledgement that its input is synthetic or authorized test data. It produces deterministic prompt/tool/source previews and possible extraction candidates; it makes no Gemini call, phone call or CRM write.

## Migrations and tenant evidence

Revision `0004_ai_employee_engine` follows CRM revision `0003` and has a reversible downgrade. Employee and source ownership is workspace scoped, branch ownership is validated, and the application continues to use existing membership and permission checks. The Phase 5–6 suite ran against disposable PostgreSQL 17 with RLS checks, including cross-workspace denial and branch/role cases. SQLite results were not used as RLS evidence.

## Browser verification

Using the disposable synthetic PostgreSQL browser fixture, authenticated as the synthetic workspace owner, I verified the AI employee navigation and list/editor, create and publish, edit-after-publish draft separation, publish of a second release, rollback of the first release as a new version, pause/resume, knowledge source enable/disable, and the offline playground. The playground returned the synthetic FAQ answer and source citation with `writes_performed:false`. Existing Phase 4.1 browser verification remains documented separately. This run did not verify every CRM route or Viewer browser denial state.

## Test results

- `.venv\Scripts\python.exe -B tests/test_phase5_6.py` — **10 passed**; disposable PostgreSQL 17.
- `.venv\Scripts\python.exe -B tests/test_phase3.py` — **14 passed**; disposable PostgreSQL 17, including migration reversibility and CRM regression.
- `.venv\Scripts\python.exe -B scripts/run_offline.py` — **all nine offline suites passed**. Existing checks include 7 Phase 1 tests, 2 Phase 4 UI tests and the compatibility/CRM/turn-ownership suites. Live Gemini checks were skipped because `GEMINI_API_KEY` was not configured.
- `node --check web/workspace.js` — passed.
- `git diff --check` — passed; Git printed only existing LF-to-CRLF normalization notices.
- Browser verification — synthetic authenticated owner flows described above; no live AI or telephony calls.

## Limitations and next work

- A separately authenticated, version-pinned Gemini Live admission and dispatch adapter remains necessary before the new employees can handle calls. Keep the legacy Sravani path until parity and rollback are verified.
- Only `gemini_live` and `te-in-csagent-5` are currently supported; no voice preview or provider credential configuration is stored in employee records.
- Knowledge search is bounded text matching over version-pinned text/FAQ/CSV/JSON. PDF ingestion, website crawling and vector retrieval are not implemented. PDF can be recorded as unsupported, and uploaded content is not executed.
- Product/service catalogue and authoritative appointment availability/booking models do not exist in the current repository; those tools are not exposed. Existing local booking records are not presented as authoritative hospital appointments.
- Call action deduplication is in-memory and does not survive process restart or reconnect. A production handoff bridge and durable idempotency store remain future work.
- PostgreSQL RLS and offline runtime checks passed in the disposable fixture; external identity, production database operations, live Gemini behavior, concurrent calls and provider failure behavior were not tested.

## Recommended next phase

Implement Phase 6.1 as a separate authenticated call/session admission adapter. Issue short-lived, single-use call tickets; pin employee and knowledge versions; dispatch Gemini Live tool calls through the existing server-side runtime; add synthetic WebSocket tests for tenant/branch denial, confirmation, interruption behavior, reconnect deduplication and Sravani compatibility. Keep explicit activation and rollback before routing any live calls through the new engine.
