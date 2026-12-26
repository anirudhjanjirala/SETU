# Workflow Execution Guarantees (Phase 18)

## Idempotency

1. **Run deduplication:** `UNIQUE (workspace_id, workflow_id, trigger_key)` on `wf_runs`. Re-triggering with the same `event_key` returns `{"duplicate": true, "run_id": ..., "status": ...}` without creating a second run or repeating CRM side effects.
2. **Step deduplication:** `UNIQUE (workspace_id, run_id, idempotency_key)` on `wf_node_executions` (key format `step:{node_id}:1`). When a run resumes after `approval` or `wait`, already-`completed` steps are skipped so prior side effects (`crm_tasks`, `crm_notes`) are never re-executed.

## Durable Job Queue & Concurrency

- Partial polling index: `CREATE INDEX ix_wf_jobs_poll ON wf_jobs(status, available_at) WHERE status IN ('queued','claimed')`.
- `claim_next_job()` uses `SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1` with lease expiry (`lease_expires_at = now() + interval`) and `attempts` tracking.
- When `attempts >= max_attempts` (default 3), jobs transition to `dead_letter` instead of looping indefinitely.
- Verified in `tests/test_phase17_18.py`: two concurrent threads competing for one eligible `wf_jobs` row across independent sessions yield **exactly 1 winner**.

## Tenant Isolation & Permissions

- All 7 workflow tables have `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` gated on `app.tenant_id`.
- `wf_versions` grants `SELECT, INSERT` only (immutable after publish).
- Platform Admin read-only aggregates use `platform_read` gated on `app.platform_mode = 'true'`.
- `server/workflow_worker.py` requires explicit `WORKFLOW_WORKER_WORKSPACE_ID` (or `WORKFLOW_WORKER_WORKSPACE_IDS`) and sets `app.tenant_id` per workspace, matching the existing `server/campaign_worker.py` RLS-safe pattern.
- Workspace reads require `workspace.read`; create/edit/publish/pause/resume/trigger/approval decisions require `agents.manage`.

## External Action Honesty

External messaging and calling actions (`action.send_sms`, `action.send_whatsapp`, `action.send_email`, `action.initiate_call`) never simulate delivery or claim success. They explicitly transition both the node execution and run status to `provider_blocked` with a clear error message.
