# Workflow Node Reference (Phase 18)

## Allowed Node Types (`ALLOWED_NODE_TYPES`)

Any node type outside this list is rejected by `validate_graph()`.

| Node Type | Execution Status | Notes |
| --- | --- | --- |
| `trigger` | Implemented | Exactly one required per graph. Entry point for `execute_run()`. |
| `condition` | Implemented | Safe typed evaluator (`eq`, `neq`, `not_empty`, `is_empty`, `contains`, `gt`, `gte`, `lt`, `lte`, `in_tags`). No `eval`/`exec`. Branches via edge `"branch": "true" \| "false"`. |
| `wait` | Implemented | Inserts durable `wf_jobs` row (`available_at = now() + seconds`, clamped 1s–30d) and `wf_node_executions('waiting')`. Worker marks wait step completed and resumes run without looping. |
| `approval` | Implemented | Creates `wf_approvals` row with SHA-256 `payload_digest` and 24h expiry. Pauses run at `awaiting_approval`; `POST /approvals/{id}/decide` approves (resumes pinned run) or rejects (cancels run). |
| `stop` | Implemented | Records completion and stops traversal cleanly. |
| `action.create_task` | Implemented | Inserts into `crm_tasks` when `payload.contact_id` is present (`task_name`, `due_hours`). |
| `action.add_note` | Implemented | Inserts into `crm_notes` when `payload.contact_id` is present (`note`). |
| `action.create_lead`, `action.update_lead_status`, `action.add_tag` | Validated in graph only (no-op handler in `execute_run`) | Accepted by validator; full mutation handlers not yet wired in Phase 18. |
| `action.send_sms` | `provider_blocked` | Stops run honestly with `status: provider_blocked` until SMS provider is authorised. |
| `action.send_whatsapp` | `provider_blocked` | Stops run honestly with `status: provider_blocked` until WhatsApp provider is authorised. |
| `action.send_email` | `provider_blocked` | Stops run honestly with `status: provider_blocked` until email provider is authorised. |
| `action.initiate_call` | `provider_blocked` | Stops run honestly with `status: provider_blocked` until telephony provider is authorised. |

## Graph Limits & Validation Rules

- `MAX_NODES = 60`
- `MAX_EDGES = 120`
- `MAX_STEPS = 40` per execution invocation
- Unique non-empty node `id` required
- Exactly one `trigger` node required
- Every edge `from` and `to` must reference an existing node
- Cycles rejected via DFS reachability check from trigger
