# Application Feature Matrix (Revision 0019)

| Capability | Status | Notes |
|---|---|---|
| Neha local voice agent (`/`), `te-in-csagent-5` | Implemented and browser verified | Pre-answer call UI verified; live Gemini calls skipped (no API key) |
| Auth, sessions, workspaces, branches, forced RLS | Implemented and browser verified | Phases 2–16 PostgreSQL + browser verified (71/71 PG tests) |
| Universal CRM (contacts, companies, leads, deals, pipelines, tasks, custom fields/objects, CSV) | Implemented and browser verified | Overview, contacts, pipelines, switching verified |
| AI Employee engine (drafts, publish, rollback, playground) | Implemented and browser verified | `Neha`, `Kavya`, `Priya`, `Aria` verified; immutable versions preserved |
| Advanced Knowledge Engine (DOCX, XLSX, PDF, CSV, JSON, MD, TXT, versions, aliases, quality, history) | Implemented and browser verified | Real stdlib extraction; scanned PDFs flagged `PARTIALLY_PROCESSED` (OCR unavailable) |
| Retrieval / RAG (`hybrid_fts_keyword`) | Implemented and browser verified | PostgreSQL `'simple'` GIN FTS + keyword + aliases; `pgvector` not installed |
| Universal Products, Services, Categories, Resources, Inventory | Implemented and browser verified | Domain-agnostic; unavailable prices stay `NULL`; idempotent stock adjustments |
| Universal Appointments, Availability, Holds, Reschedule, Cancel | Implemented and API verified | Concurrent capacity race verified; authority modes (`REQUEST_ONLY` default) |
| External hospital scheduling / authoritative live hospital calendar | Provider blocked | Yashoda stays `REQUEST_ONLY`/local demo until approved integration |
| Durable call admission, consent events, write approvals, retention | Implemented and API verified | PostgreSQL suite 17/17; no live Gemini/carrier media |
| Recording playback & transcript viewer | Implemented and API verified | Permission-gated; browser audio fixture deferred |
| Human handoff bridge | Partially implemented | Request/status states only; `connected` rejected (no provider) |
| Telephony provider & PSTN/SIP calling | Mock only | `TELEPHONY_PROVIDER=mock`; no carrier credentials/sandbox |
| Outbound campaigns & instant-lead webhook | Mock only | Queue, tag segments, one-time secret API verified; no real dialing |
| Platform Super Admin Panel (`/admin/*`) | Implemented and browser verified | All 17 views + `/admin/health` ops aggregates, dark mode, mobile `390×844` |
| Dynamic Business Onboarding (`/app/onboarding`, 20 templates) | Implemented and browser verified | 4 independent businesses verified; CSS cache-bust v16 applied |
| Subscription plans, wallets, immutable ledger, reservations, usage metering | Implemented and browser verified | Fixed-precision `NUMERIC(18,4)`, concurrent race verified, mock non-billable |
| Real payment gateway / invoices / revenue recognition | Provider blocked | Shows honest `unavailable` state; promo credits excluded from revenue |
| Encrypted object storage & scheduled retention worker | Not implemented | Local filesystem storage & manual cleanup endpoint only |
| Platform staff MFA, password reset, email verification | Not implemented | Password + throttling + dedicated session implemented |
| Semantic vector embeddings / OCR | Not implemented | No paid embedding API or OCR binary installed |
| Voice Studio (`/app/voice-studio/*`), Voice Library, Capabilities, Pronunciation, Memory, Scenarios | Implemented and browser verified | Revision `0012`; default `te-in-csagent-5` preserved; offline simulation `live_provider: false`; forced RLS on 6 tables |
| Conversation State Machine (`server/voice_runtime.py`), Generation Fencing & Action Consent | Implemented and browser/WS verified | Live-integrated in `server/main.py` (`handle_ws_session`), `live_calls.py` & `gemini_session.py`; simulated WS audio verified; live Gemini audio `IMPLEMENTED_OFFLINE_ONLY` |
| Realtime Voice Latency Metrics (`voice_latency_metrics`) | Implemented and browser verified | Append-only, outlier-preserving percentiles, `is_simulation` separated; live Gemini targets not yet measured |
| Live Audio Preview / Voice Cloning | Provider blocked | Honestly labelled `requires_provider` |
| SSML Phonemes / Hardware Pitch Control | Not implemented | Honestly labelled `unsupported` |
| Visual Workflow Automation (`/app/workflows/*`), 20 Templates, Approvals, Wait Jobs & Worker | Implemented and browser verified | Revision `0013`; safe typed evaluator, immutable `wf_versions`, `SKIP LOCKED` race verified, tenant-scoped `workflow_worker.py` |
| Workflow External Actions (`send_sms`, `send_whatsapp`, `send_email`, `initiate_call`) | Provider blocked | Explicitly stop run with `status: provider_blocked` |
| Workflow CRM Actions (`create_lead`, `assign_lead`, `update_lead_status`, `add_tag`, `remove_tag`, etc.) | Implemented and API verified | Full internal CRM/ops handlers + transactional SAVEPOINT event triggers + `wf_notifications` verified in `test_part1_1_quality_gate.py` |
| Interactive Workflow Canvas (`web/workflow-canvas.js`), 20 Interactive Templates & Rollback | Implemented and browser verified | Drag-to-add, drag-to-move (persisted), port connections, undo/redo, autosave, rollback, preview modal; side-by-side at `1366×768` |
| Persistent Worker Heartbeats (`worker_heartbeats`) & Crash Lease Recovery | Implemented and API verified | `ONLINE`/`IDLE`/`BUSY`/`DEGRADED`/`STALE`/`OFFLINE` computed on `/admin/health`; expired lease recovery verified |
| Business Panel Dark Mode (`Light` / `Dark` / `System`) | Implemented and browser verified | Persisted in `localStorage`; 0px overflow verified across all 6 viewports (`360×800`–`1920×1080`) |
| Unified Omnichannel Inbox (`/app/inbox`), Channels, Templates, Scheduling, Consent & Fencing (`0015`) | Implemented and browser verified | Local mock WhatsApp/SMS/Email simulators; real external delivery `PROVIDER_BLOCKED` |
| Universal Integration Engine (`/app/integrations/*`), Calendar/Sheets Simulators, Safe CSV, SSRF Webhooks (`0016`) | Implemented and browser verified | 12 honest catalog entries; external OAuth connectors `UNCONFIGURED` |
| Advanced Telephony Ops (`/app/telephony/*`), 12-State Transfers, Capacity Leases & Pure-Python Media Bridge (`0017`) | Implemented and browser verified | G.711 μ-law/A-law & 8/16/24 kHz PCM16 resampling verified; real PSTN/SIP carriers `UNCONFIGURED` |
| Business Intelligence (`/app/analytics/*`), Metric Registry, Custom Report Builder & CSV/XLSX/PDF Exports (`0018`) | Implemented and browser verified | Zero-denominator safe, mock/real separated, stdlib CSV/XLSX/PDF HTTP `200`; scheduled email `PROVIDER_BLOCKED` |
| AI Conversation Intelligence (`/app/intelligence/*`), Mistake Detection, Lead Scoring & A/B Experiments (`0019`) | Implemented and browser verified | Honest `RULE_BASED` engine, advisory scoring, SHA-256 stable bucketing; LLM analysis `PROVIDER_BLOCKED` |
| Platform Admin Ops Summary (`workflows_*`, `voice_profiles_configured`) | Implemented and browser verified | Verified on `/admin/health` at revision `0013` (dark & light themes) |
