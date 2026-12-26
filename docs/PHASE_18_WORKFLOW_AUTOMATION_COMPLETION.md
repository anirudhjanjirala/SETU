# Phase 18 Completion Report — Visual Workflow Automation Engine

**Status:** `IMPLEMENTED_AND_VERIFIED` (database schema, forced RLS, safe typed evaluator, graph validator, idempotent run/step engine, `SKIP LOCKED` job queue, tenant-scoped worker, 20 templates, SVG editor UI, Platform Admin aggregates). External messaging/calling actions (`action.send_sms`, `action.send_whatsapp`, `action.send_email`, `action.initiate_call`) are honestly `PROVIDER_BLOCKED`.  
**Alembic Revision:** `0013 (head)`

## Files Created / Changed

- `migrations/versions/0013_workflow_automation.py` — 7 tables (`wf_definitions`, `wf_versions`, `wf_runs`, `wf_node_executions`, `wf_jobs` with partial poll index, `wf_approvals`, `wf_events`), forced RLS on all 7 tables, immutable `wf_versions` (`GRANT SELECT, INSERT` only), narrow `platform_read` policies.
- `config/workflow_templates.json` — 20 reusable workflow templates (never auto-activated; all 20 validated by `validate_graph()`).
- `server/workflow_engine.py` — Safe typed `eval_condition()` (no `eval`/`exec`), `validate_graph()`, idempotent `execute_run()`, and RLS-safe `claim_next_job()` (`FOR UPDATE SKIP LOCKED` + lease expiry + `dead_letter`). Fixed `wait` node execution record insertion (prevents resume infinite loop) and explicit `ended_at` bind parameter on `wf_runs` update.
- `server/workflow_api.py` — `/api/v1/workflows/templates` and `/api/v1/workspaces/{workspace_id}/workflows` (CRUD, publish, pause, resume, trigger, runs, timeline, approvals pending/decide).
- `server/workflow_worker.py` — Tenant-scoped polling worker (`WORKFLOW_WORKER_WORKSPACE_ID` / `WORKFLOW_WORKER_WORKSPACE_IDS`, `process_one_for_workspace()` marks `waiting` node completed before resuming run).
- `server/platform_admin.py` + `web/admin.js` — Extended `GET /api/platform/v1/operations/summary` and `/admin/health` with `workflows_total`, `workflow_runs_total`, `workflow_runs_provider_blocked`, `voice_profiles_configured`.
- `web/workspace.js` — Added `/app/workflows`, `/app/workflows/templates`, `/app/workflows/{id}/editor` (SVG graph preview + JSON editor + create/save/publish/trigger/pause/runs).
- `tests/test_phase17_18.py` — Tests covering templates, validator, evaluator, idempotency, `provider_blocked`, approval resume without replay, `wait` worker resume, 2-thread `SKIP LOCKED` race, pause/resume, cross-workspace isolation, forced RLS, and Platform Admin aggregates.
- Architecture docs: `WORKFLOW_ENGINE_ARCHITECTURE.md`, `WORKFLOW_NODE_REFERENCE.md`, `WORKFLOW_EXECUTION_GUARANTEES.md`.

## Verification Results

- **Migration rollback test (`0013 → 0011 → 0013`):** `ROLLBACK_OK=1` on disposable PostgreSQL 17.
- **Full PostgreSQL matrix:** **83/83 passed**
  - `test_phase17_18.py`: **12/12**
  - `test_phase15_16.py`: **6/6**
  - `test_phase13_billing.py`: **8/8**
  - `test_phase11_12.py`: **9/9** (updated `migration_revision` assertion to `"0013"`)
  - `test_phase5_6.py`: **17/17**
  - `test_phase9_10.py`: **17/17**
  - `test_phase3.py`: **14/14**
- **Browser verification (`http://127.0.0.1:8765`, host-verified origin, 0 console errors, 0 unexpected non-2xx responses):**
  - `/app/workflows/templates`: 20 reusable template cards rendered. (UX note: cards are read-only; selection happens via the `Template (optional)` dropdown on `/app/workflows`.)
  - Created `"Synthetic Lead Follow-up"` from `"New lead follow-up"`, opened `/app/workflows/{id}/editor`.
  - SVG graph preview rendered 4 node rects and 3 edges cleanly.
  - Saved description edit, reloaded, persisted.
  - Published (`v1`), triggered test run (row rendered `completed`), paused (`Status: paused · Published v1`).
  - Mobile `390×844` on `/app/workflows`: `.workspace-select` = `112.29×36px`, zero page-level horizontal overflow.
  - `/admin/health`: verified `Migration revision: 0013`, `Database connectivity: ok`, `Telephony provider: Mock`, `Background worker heartbeat: unavailable`, `Voice profiles configured: 0`, `1 workflows · 1 runs · 0 provider-blocked`. Host-verified screenshot: `final_step_104.png`.

## Known Limitations

- `action.send_sms`, `action.send_whatsapp`, `action.send_email`, `action.initiate_call`: `PROVIDER_BLOCKED`.
- `action.create_lead`, `action.update_lead_status`, `action.add_tag`: accepted by graph validator, execution handlers not yet implemented.
- Background worker runs as a separate tenant-scoped process (`python -m server.workflow_worker`); no heartbeat table exists yet so `/admin/health` honestly displays `unavailable`.
- Editor edits raw graph JSON alongside a live SVG preview (drag-and-drop canvas positioning not yet implemented).
