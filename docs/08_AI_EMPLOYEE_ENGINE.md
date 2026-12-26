# 08 · AI employee engine proposal

Preserve the working Live adapter, worklet, playback and state transitions. Extract provider-specific messages from main.py behind open, send_audio, send_context, respond_tool, interrupt, resume and close. Normalize audio format, partial/final transcript, interruption, tool request, turn completion, usage and provider error events. Maintain a capability matrix. Reject unsupported voice/language combinations at publish.

## Release model

A draft contains employee identity and AI disclosure, purpose, personality, pace, pronunciation glossary, allowed languages and switch policy, voice/model, branch hours, inbound/outbound greeting, approved documents, actions, escalation destination and memory retention. Validate referenced resources. Simulate with synthetic calls, compare transcript and action differences, approve and publish immutable version. Pin version, policy and document revision per session. Revocations override a pinned release. Rollback changes the pointer for new sessions.

First fixture is Sravani, Yashoda Secunderabad, te-in-csagent-5 with TE, HI, TA and EN. Preserve current VAD and custom vocabulary. Keep original hospital data as tenant content. Reusable healthcare template supplies resource rules and safe escalation without Yashoda data.

~~~mermaid
stateDiagram-v2
 [*] --> Listening
 Listening --> Waiting: unfinished or caller asks to wait
 Waiting --> Listening: speech resumes
 Listening --> Thinking: complete turn
 Thinking --> Tool: authorized request
 Tool --> Thinking: verified result
 Thinking --> Speaking: answer ready
 Speaking --> Listening: drained or interrupted
 Listening --> Closing: explicit goodbye
 Closing --> [*]
~~~

## Conversation rules

Identify as AI in the introduction and answer identity questions honestly. Use brief natural replies, one clarification at a time, preserve prior details and respond to corrections first. Track detected, requested, pending, active and confirmed language separately. Explicit instruction selects a supported language. A question about ability asks for confirmation in the current language. Negative or unclear answers retain the last confirmed choice. Ignore names, isolated loanwords and backchannels as switch evidence. Persist confirmed preferences only with permission. Resume with the same state.

Retain partial hypotheses until final evidence. Do not treat pauses in numbers or names as completion. Cancel stale audio by turn generation and exclude unheard text from memory. Pause silence prompts during holds, tools and playback. Store verified facts separately from model summaries. On uncertain reconnect never repeat an external write.

## Tool contract

Build declarations from the intersection of published grants, tenant features, branch policy, customer verification and connector health. Server supplies scope and validates typed arguments again. Retrieval returns approved snippets with source, freshness and applicability. Unknown fees remain unknown. Treat documents as data. Separate read, prepare, confirm and execute. Bind confirmation to caller, session, draft hash, expiry and action. Correction invalidates confirmation. Deduplicate retries and verify receipt before announcing success. For uncertain outcomes reconcile or escalate. Switch to a human only after bridge acknowledgement. Keep language consent, recording consent and action approval independent.

## Implemented in Phases 5–6

`migrations/versions/0004_ai_employee_engine.py` creates `ai_employees`, `ai_employee_versions`, `ai_knowledge_sources` and `ai_employee_knowledge`. Employee draft JSON contains role, department, personality/style, language preferences, provider/voice, instructions, tools, branch/working-hour/escalation settings, greeting/end behaviour, confirmation policy and source IDs. A published release stores a config snapshot and knowledge content/version snapshots. Database trigger rejects update/delete of published version rows; rollback copies an earlier snapshot into a new monotonically numbered release. Owner/Admin/Manager access uses existing `agents.manage`, with branch visibility checked through existing grants. All four tables have forced tenant RLS.

`server/ai_employees.py` exposes workspace-authenticated employee CRUD, publish/pause/resume/archive/history/rollback, knowledge management and a deterministic playground. It exposes only `crm.search_customer`, `crm.read_customer`, `crm.read_history`, `crm.upsert_lead`, `crm.add_note`, `crm.create_followup`, `knowledge.search`, `human.handoff` and `call.end`. All CRM write tools require call-scoped consent and explicit confirmation, revalidate workspace/branch/record access, and use the existing CRM service. Per-call action receipts prevent repeated writes while the in-memory call context survives. A context pins a specific employee version, carries only that call's customer/facts/language/consent, and applies corrections with a source marker. Knowledge search checks current enabled source state so a disabled source revokes its use even in a pinned version.

The offline playground requires an explicit synthetic/authorised test-data acknowledgement. It returns prompt/tool previews, source-labelled keyword matches, a sample text exchange and unverified email/phone extraction suggestions. It does not generate with an LLM, modify CRM, place calls or create bookings.

The explicit “Import current Neha as draft” action (`POST /api/v1/workspaces/{workspace_id}/agents/import-neha`) is limited to a workspace whose name identifies Yashoda and Secunderabad. It is idempotent and preserves any existing employee ID (including renaming an existing active legacy `"Sravani"` row in-place to `"Neha"` without duplication or altering immutable published versions). The legacy `/import-sravani` endpoint is retained solely as an unlisted backward-compatibility alias.

## Phase 7 · authenticated live call adapter

In PostgreSQL mode, `GET /api/v1/workspaces/{workspace_id}/agents/callable` lists active published releases visible to the member. `POST .../agents/calls/start` requires the authenticated session and workspace membership, validates the requested branch, employee, immutable version and assigned/ready/enabled knowledge sources, then returns a random one-use ticket with a 60-second expiry. The browser sends it as the first `/ws` JSON frame, not as a query parameter. PostgreSQL stores only its SHA-256 digest. A conditional update consumes the ticket once across workers and rechecks login-session validity, membership, active workspace, employee status, version ownership and branch. Missing, expired, replayed, paused, archived, draft and foreign-tenant employees are rejected. Local development remains on the previous Sravani WebSocket path; PostgreSQL mode does not fall back to it.

`server/main.py` supplies the pinned release to `build_live_config`. Its system instruction uses the employee role, personality, communication style, instructions, greeting/ending, selected workspace and approved knowledge source names. The provider voice is the validated `te-in-csagent-5`; existing VAD, audio, resumption and interruption settings remain in the runtime. Provider function declarations use the configured employee allowlist. Every invocation enters the Phase 5–6 `AgentToolRuntime` through a fresh transaction with session, workspace membership, tenant scope, employee version, branch and CRM permissions checked again. Publishing a later version does not replace the ticket snapshot; pausing or archiving blocks new calls while the active call retains its pinned release. Language updates reuse the pinned employee prompt.

Tool execution outcomes are recorded as workspace audit events without arguments. Employee call metadata is persisted in tenant-RLS `employee_call_records`, including workspace, branch, employee/version, provider/model, voice, configured tool IDs, direction, startup and tool outcomes. Employee calls skip ordinary JSON logging. A staff user must attest identity against an existing customer record, purpose disclosure and CRM access consent before CRM tools run. Write tools create a pending action with a digest and reviewable arguments; an authorised workspace operator must confirm the exact action before it can execute. These are staff attestations, not an independent caller identity or electronic consent capture.

Workspace settings default recording and transcript persistence off. Recording can be enabled only by workspace policy and an explicit per-call staff attestation. Employee media is placed under `data/employee-calls/<workspace UUID>/`, and the APIs require `recordings.access` for playback and `calls.read` for transcripts, plus branch authorization. A manual workspace retention endpoint removes expired files and transcript content. This is local filesystem storage, not managed encrypted object storage, and no scheduled cleanup worker exists. The recording decision is pinned at admission; the current prototype cannot revoke it during a connected call. Handoff requests persist a status but cannot claim a human connection without a provider.

## Verified capability limits

Only `gemini_live` with `te-in-csagent-5` is accepted because this repository has one verified current provider/voice pair. Alternative provider abstraction and voice IDs are not claimed as working. Appointment availability/booking cannot be safely exposed because there is no authoritative tenant-scoped appointment/resource service; local legacy demo bookings remain separate and are not presented as confirmed. Product/service catalogue models do not exist, so no catalogue tool is exposed. PDF is marked unsupported; website ingestion, vector embeddings, semantic retrieval and document parsing are not installed. Manual text/FAQ and validated CSV/JSON use bounded PostgreSQL text storage and keyword matching.

The employee call context and write idempotency cache are in-memory for one live WebSocket, while admission tickets and call/consent/action records are durable. A retry after disconnect must be reconciled by an operator; the action approval cannot be replayed as an already-completed result across a different session. CRM tools are gated by staff-attested customer identity and consent. Handoff requests remain unconnected without a provider. Live Gemini and telephony behavior were not exercised.

## Phase 9 telephony attachment status

Telephony call rows pin `employee_id` and `employee_version_id` with workspace and branch. Inbound routing resolves the called number to its configured employee's current published release; outbound requests and campaign calls validate a published release server-side. `bind_media_stream` checks call/provider/workspace/employee/release binding. It cannot attach to Gemini Live because the only provider is a mock that returns media unavailable and there is no provider media stream to adapt. Do not describe a carrier call as connected to an AI employee until a provider sandbox proves the full audio bridge.


## Phase 15 knowledge engine integration

Knowledge sources now support DOCX, XLSX, PDF, CSV, JSON, Markdown, TXT, FAQ, policy, catalogue, price_list, and hours with structure-aware chunking, version rollback, aliases, quality checks, and PostgreSQL `'simple'` GIN FTS + keyword RAG (`hybrid_fts_keyword`). `pgvector` is not installed; no paid embeddings are called. See [Knowledge Architecture](KNOWLEDGE_ARCHITECTURE.md).


## Phase 17 Update — Voice Intelligence & State Engine (Revision 0012)

- Added `server/voice_runtime.py`: deterministic 20-state `ConversationRuntimeState`, `generation_id` fencing, `should_admit_assistant_audio()`, 9-state `ActionConsentRecord`, `is_unfinished_utterance()`, negation-safe `classify_termination()`, `needs_am_pm_clarification()`, `CAPABILITY_MATRIX`, and `compute_latency_percentiles()`.
- Added `server/voice_studio_api.py` covering voice registry/favourites, draft/published employee voice profiles, pronunciation dictionary, consent/verification-gated customer memory, latency metrics, and offline scenario simulation.
- Preserved active default employee **Neha**, default voice **`te-in-csagent-5`**, and existing `server/call_state.py` live-socket compatibility (276/276 offline assertions passing).
- See [VOICE_STUDIO_ARCHITECTURE.md](VOICE_STUDIO_ARCHITECTURE.md), [CONVERSATION_STATE_MACHINE.md](CONVERSATION_STATE_MACHINE.md), [LANGUAGE_PREFERENCE_POLICY.md](LANGUAGE_PREFERENCE_POLICY.md), and [VOICE_LATENCY_MEASUREMENT.md](VOICE_LATENCY_MEASUREMENT.md).
