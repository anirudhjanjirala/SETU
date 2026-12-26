# Workflow Engine Architecture (Phase 18)

## Components

| File | Responsibility |
| --- | --- |
| `migrations/versions/0013_workflow_automation.py` | Creates `wf_definitions`, `wf_versions`, `wf_runs`, `wf_node_executions`, `wf_jobs` (partial poll index), `wf_approvals`, `wf_events` with forced RLS and `platform_read`. |
| `config/workflow_templates.json` | 20 reusable workflow templates (never auto-activated). |
| `server/workflow_engine.py` | Safe typed `eval_condition()`, `validate_graph()`, idempotent `execute_run()`, and `SKIP LOCKED` `claim_next_job()`. |
| `server/workflow_api.py` | `/api/v1/workflows/templates` and `/api/v1/workspaces/{workspace_id}/workflows` APIs. |
| `server/workflow_worker.py` | Tenant-scoped polling worker (`WORKFLOW_WORKER_WORKSPACE_ID=<uuid> python -m server.workflow_worker`) running under unprivileged `voice_runtime` role with forced RLS. |
| `web/workspace.js` | User Panel views for `/app/workflows`, `/app/workflows/templates`, and `/app/workflows/{id}/editor` (SVG graph preview + JSON editor + publish/trigger/pause/runs). |
| `server/platform_admin.py` + `web/admin.js` | Surfaces `workflows_total`, `workflow_runs_total`, `workflow_runs_provider_blocked`, and `voice_profiles_configured` on `/admin/health`. |

## Versioning & Pinning

- Draft edits mutate `wf_definitions.draft_graph` and increment `draft_revision`.
- `POST /{workflow_id}/publish` validates the graph and inserts an immutable `wf_versions` snapshot (`GRANT SELECT, INSERT` only to `voice_runtime`).
- Every triggered `wf_runs` record pins `version_id` at trigger time. Subsequent draft edits or new publishes never mutate in-flight or historical runs.

## Worker Startup (Local)

```powershell
$env:DATABASE_URL = "postgresql://voice_runtime:<password>@127.0.0.1:5432/postgres"
$env:WORKFLOW_WORKER_WORKSPACE_ID = "<workspace-uuid>"
# Optional: $env:WORKFLOW_WORKER_ONCE = "true"
.\.venv\Scripts\python.exe -m server.workflow_worker
```

Multiple workspaces can be polled by setting comma-separated `WORKFLOW_WORKER_WORKSPACE_IDS`.
