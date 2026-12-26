# Phase 17 & 18 Mandatory Quality Gate Report (Part 1.1)

**Alembic Head Revision:** `0014 (head)`  
**Default AI Employee / Voice Preserved:** `Neha` / `te-in-csagent-5`  
**Phase 19 Started:** No (stopped cleanly after Part 1.1 verification)

## 1. Before / After Capability & Gap Matrix

| Requirement | Before (Rev `0013`) | After (Rev `0014`) | Status |
| --- | --- | --- | --- |
| Live WebSocket integration of `ConversationRuntimeState` | Disconnected (`voice_studio_api` only) | Actively wired into `server/main.py` (`handle_ws_session`), `server/live_calls.py` (pins **published** profile & pronunciation only), `server/gemini_session.py` (injects guidance) | `IMPLEMENTED_AND_VERIFIED` (simulated provider WS); live Gemini audio = `IMPLEMENTED_OFFLINE_ONLY` |
| Generation fencing & customer-speech audio gate on `/ws` | Tracked counters only | Drops premature audio during `customer_voice_active` and cancelled-generation audio via `rt.should_admit_assistant_audio()`, emits `generation_id`, persists `voice_latency_metrics` | `IMPLEMENTED_AND_VERIFIED` (simulated) |
| Simulated realtime audio WebSocket integration tests | Missing | Added `_FakeWebSocket` / `_FakeGeminiProvider` exercising real `handle_ws_session()` (Scenario E) | `IMPLEMENTED_AND_VERIFIED` |
| Voice Studio Scenario per-turn trace UI | API returned trace; UI showed only final state | Full 10-column per-turn trace table (`Turn`, `Gen`, `Utterance`, `Det/Req/Com`, `State`, `Completion`, `Consent`, `Playback`, `Term`, `Latency`) + explicit `offline_simulation · live_provider: false` notice | `IMPLEMENTED_AND_VERIFIED` |
| Drag-and-drop interactive workflow canvas | Static SVG preview + raw JSON textarea | New `web/workflow-canvas.js`: searchable node palette, drag-to-add, pointer drag-to-move with persisted `x,y`, visual port-to-port & `T`/`F` branch connectors, edge click-to-delete, zoom/pan/fit, undo/redo, multi-select, duplicate/delete, config drawer, failed-node highlight, autosave, version rollback | `IMPLEMENTED_AND_VERIFIED` |
| Interactive workflow templates (all 20) | Read-only cards | Interactive `Preview` SVG modal, required permissions & `provider required` badges, one-click `Use template` creating editable draft | `IMPLEMENTED_AND_VERIFIED` |
| CRM & operations workflow action handlers | Only `create_task`, `add_note` | Real PostgreSQL handlers for `create_contact`, `update_contact`, `create_lead`, `assign_lead`, `update_lead_status`, `create_deal`, `move_deal_stage`, `create_task`, `schedule_followup`, `add_note`, `add_tag`, `remove_tag` (soft-archive), `update_custom_field`, `create_appointment_request`, `check_availability`, `reserve_inventory`, `internal_notification`, `request_handoff` (`human_connected: false`), `call_subworkflow` | `IMPLEMENTED_AND_VERIFIED` |
| Automatic business event triggers | Manual trigger only | Transactional SAVEPOINT-isolated `dispatch_business_event()` wired into `crm_service.py` (`contact.created`, `lead.created`, `lead.assigned`, `lead.status_changed`, `deal.stage_changed`), `operations_api.py` (`appointment.requested`, `confirmed`, `rescheduled`, `cancelled`, `inventory.low`), `main.py` (`call.completed`, `call.failed`) with `wf_events` dedup & depth cap | `IMPLEMENTED_AND_VERIFIED` |
| Worker heartbeat & crash recovery | No heartbeat table (`unavailable` always) | Migration `0014` `worker_heartbeats` + `wf_notifications`, `record_heartbeat()` (`ONLINE`/`IDLE`/`BUSY`/`DEGRADED`/`STALE`/`OFFLINE`), stale expiry detection on `/admin/health`, expired lease recovery verified | `IMPLEMENTED_AND_VERIFIED` |
| Business Panel Dark Mode | Missing on `/app` | `Light` / `Dark` / `System` selector persisted in `localStorage`, complete `[data-theme="dark"]` palette across all views & workflow canvas | `IMPLEMENTED_AND_VERIFIED` |
| External messaging/calling (`send_sms`, `send_whatsapp`, `send_email`, `initiate_call`) | `provider_blocked` | Still honestly stops run with `provider_blocked` and **zero wallet charge** (Scenario F) | `PROVIDER_BLOCKED` |
| Live audio preview / voice cloning / Gemini live latency | `requires_provider` / offline | No live API calls permitted in this milestone | `PROVIDER_BLOCKED` / `IMPLEMENTED_OFFLINE_ONLY` |
| SSML phonemes / hardware pitch control | `unsupported` | Kept explicitly labelled `unsupported` | `NOT_IMPLEMENTED` |

## 2. Database Changes (`0014_worker_heartbeats_and_notifications.py`)

- Added `worker_heartbeats` (`workspace_id`, `worker_id`, `worker_type`, `started_at`, `last_heartbeat`, `last_completed_job_at`, `active_jobs`, `failed_jobs`, `queue_depth`, `worker_version`, `health_status`, `metadata`) with forced RLS + `platform_read`.
- Added `wf_notifications` (`workspace_id`, `id`, `run_id`, `workflow_id`, `title`, `message`, `severity`, `read_at`, `created_at`) with forced RLS + `platform_read`.
- Updated `server/database.py` expected revision to `0014` and forced-RLS check list.
- Verified rollback: `0014 → 0013 → 0014` (`ROLLBACK_0014_OK=1`).

## 3. Defects Discovered & Fixed During Quality Gate

1. **`crm_tags` schema mismatch (`action.add_tag`):** Removed nonexistent `color` column from `INSERT`.
2. **Least-privilege `crm_contact_tags` (`action.remove_tag`):** Changed `DELETE` (denied to `voice_runtime`) to soft-archive `UPDATE ... SET archived=true`.
3. **`ops_inventory.low_stock_threshold` JOIN (`operations_api.py`):** Joined `ops_catalog_items` to read `low_stock_threshold` instead of querying it on `ops_inventory`.
4. **Responsive layout at `<= 768px` & `1366px` (`workspace.css?v=18`):** Raised mobile drawer breakpoint from `720px` to `900px`, hid breadcrumb on mobile, tightened `#theme-select` & `.workspace-select` heights (`34px` mobile / `38px` desktop, `text-overflow: ellipsis`), and set `.wf-studio` breakpoint to `960px` so all 3 workflow editor panes sit side-by-side at `1366×768`.

## 4. End-to-End Acceptance Scenarios (A–F)

All 6 executed on disposable PostgreSQL 17 in `tests/test_part1_1_quality_gate.py`:
- **Scenario A (Healthcare auto CRM event):** `POST /crm/contacts` + `POST /crm/leads` automatically triggered published workflow → assigned lead, linked `healthcare-vip` tag, created `Auto Callback` task, logged `ownership_change` timeline event. **PASS**
- **Scenario B (Canvas coords & rollback):** Persisted custom `(x, y)` coordinates across reload, published `v2`, rolled back to `v1`, verified coordinates & label restored. **PASS**
- **Scenario C (Approval reject vs approve):** Rejected request left `0` protected notes; approved request created `exactly 1` protected note. **PASS**
- **Scenario D (Delayed workflow, heartbeat & crash recovery):** `ONLINE` reported on `/api/platform/v1/health`; expired claimed lease recovered exactly once; stale heartbeat (>150s) honestly flipped to `OFFLINE`. **PASS**
- **Scenario E (Mocked WebSocket voice pinning & audio gating):** Published `NehaV1` + `Yashoda -> Ya-sho-daa` injected into `system_instruction`; un-published draft `DraftNeverLeak` blocked; premature audio dropped during customer speech; `interrupted` carried `generation_id`; `"Call cut cheyi"` emitted `call_ended`; publishing `NehaV2` applied to Call 2; simulation metrics persisted (`is_simulation=true`). **PASS**
- **Scenario F (Provider-blocked & zero charge):** `action.send_sms` returned `provider_blocked` with `0` rows written to `wallet_ledger`. **PASS**

## 5. Exact Test Totals

- **Static checks:** `alembic heads` = `0014 (head)`, `compileall` = 0, `node --check web/{app,workspace,workflow-canvas,admin}.js` = 0, `cmd /c "git diff --check 2>&1"` = 0.
- **Offline suites (`scripts/run_offline.py`):** **9/9 passed** (`multilingual_turn_ownership`: 276/276, `regression_and_100`: 129/129, `multilingual`: 42/42, `appointment_desk_audit`: 35/35, `consent_and_production`: 25/25, `p0_audio_regression`: 22/22, `phase1`: 7/7, `phase4_ui`: 2/2, `integration`: PASS).
- **PostgreSQL 17 suites:** **93/93 passed**
  - `test_part1_1_quality_gate.py`: **10/10**
  - `test_phase17_18.py`: **12/12**
  - `test_phase15_16.py`: **6/6**
  - `test_phase13_billing.py`: **8/8**
  - `test_phase11_12.py`: **9/9**
  - `test_phase5_6.py`: **17/17**
  - `test_phase9_10.py`: **17/17**
  - `test_phase3.py`: **14/14**
- **Migration rollback (`0014 → 0013 → 0014`):** `ROLLBACK_0014_OK=1`.

## 6. Interactive Browser Verification (`http://127.0.0.1:8765`, `?v=18`)

- **Dark Mode:** `#theme-select` (`Light`/`Dark`/`System`) switches cleanly and persists across reload.
- **Per-Turn Trace UI:** All 10 columns rendered (`10:10` → `clarify_am_pm`, `Call cut cheyyakandi` → `NEGATED`, `Call cut cheyi` → `TERMINATE`).
- **Workflow Templates:** 20 interactive cards with `Preview` modal, `Use template`, permissions & `provider required` badges.
- **Interactive Workflow Canvas:** Added `Add tag` node (`4 → 5`), pointer-dragged `"Has phone?"` from `(300,120)` to `(400,160)`, tested Undo/Redo, saved & reloaded (persisted from PostgreSQL), connected ports (`7 → 9` SVG `<path>`s), published `v1`, triggered test run (`completed`), verified version rollback selector.
- **6-Viewport Sweep (`horizontalScrollDelta = 0` on ALL 6):**
  - `360×800`: 0px overflow, `.workspace-select` `140×34px`
  - `390×844`: 0px overflow, `.workspace-select` `140×34px`
  - `768×1024`: 0px overflow, `.workspace-select` `140×34px`
  - `1366×768`: 0px overflow, `.workspace-select` `260×38px`, **3-pane editor side-by-side** (`172px | 597.2px | 232px` at `y=420.8`)
  - `1536×864`: 0px overflow, `.workspace-select` `260×38px`
  - `1920×1080`: 0px overflow, `.workspace-select` `260×38px`
- **Platform Admin `/admin/health`:** Verified `Migration revision: 0014`, `Database connectivity: ok`, `Telephony provider: Mock`, `Background worker heartbeat: unavailable` (no standalone worker running).
- **Console / Network:** 0 JS console errors, 0 unexpected non-2xx responses.
- **Host-verified screenshot:** `final_step_147.png` (Mobile `390×844` Dark Mode `/app`).
