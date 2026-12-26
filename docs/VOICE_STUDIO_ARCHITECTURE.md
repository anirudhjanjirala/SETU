# Voice Studio Architecture (Phase 17)

## Overview

The workspace Voice Studio (`/app/voice-studio`) provides per-employee voice, conversational behaviour, pronunciation, scoped memory, latency observability, and offline simulation controls while preserving the existing default AI employee (**Neha**) and verified default voice (**`te-in-csagent-5`**).

## Backend Modules

| File | Responsibility |
| --- | --- |
| `migrations/versions/0012_voice_intelligence.py` | Database schema for `voice_registry`, `voice_favourites`, `employee_voice_profiles`, `pronunciation_entries`, `customer_memory_entries`, `voice_latency_metrics`, `voice_test_scenarios` with forced PostgreSQL RLS and narrow `platform_read` policies. |
| `server/voice_runtime.py` | Deterministic 20-state `ConversationRuntimeState`, `generation_id` fencing, `should_admit_assistant_audio()`, 9-state `ActionConsentRecord`, `is_unfinished_utterance()`, negation-safe `classify_termination()`, `needs_am_pm_clarification()`, `CAPABILITY_MATRIX`, and outlier-preserving `compute_latency_percentiles()`. |
| `server/voice_studio_api.py` | Workspace-scoped REST API mounted at `/api/v1/workspaces/{workspace_id}/voice-studio` with CSRF (`protect_write`), role checks (`agents.manage`, `crm.read`, `crm.write`, `calls.read`), and audit logging. |

## API Endpoints

- `GET /capabilities` — Honest capability classification (`provider_native`, `application_enforced`, `prompt_guided`, `unsupported`, `requires_provider`), engineering targets, and `default_voice: te-in-csagent-5`.
- `GET /voices` — Lists registered voices (seeded solely with verified `gemini_live` / `te-in-csagent-5`) with per-workspace favourite flag and `preview_status: requires_provider`.
- `PUT /voices/{voice_registry_id}/favourite` — Toggles workspace favourite (requires `agents.manage`).
- `GET|PATCH /profiles/{employee_id}` and `POST /profiles/{employee_id}/publish` — Draft and versioned publish for employee voice profiles (does not silently overwrite historical immutable employee versions).
- `GET|POST /pronunciation` and `DELETE /pronunciation/{entry_id}` — Workspace pronunciation dictionary (soft-archives on delete; never corrupts canonical CRM values).
- `GET /memory/{contact_id}`, `POST /memory`, `DELETE /memory/{memory_id}` — Consent/verification-gated scoped memory (`utterance`, `call`, `persistent`) with retention expiry filtering and CRM contact ownership verification.
- `GET|POST /latency` — Persists and aggregates per-turn latency samples with explicit `is_simulation` and `source_kind` (`measured`, `estimated`, `unavailable`).
- `GET|POST /scenarios` and `POST /scenarios/{scenario_id}/run` — Runs deterministic offline simulation traces (`mode: offline_simulation`, `live_provider: false`).

## Capability Honesty Matrix

| Setting | Classification | Notes |
| --- | --- | --- |
| `preferred_voice` | `provider_native` | Only `gemini_live` / `te-in-csagent-5` is currently verified. |
| `barge_in_interruption` | `provider_native` | Backed by generation fencing in `ConversationRuntimeState`. |
| `vad_endpointing` | `provider_native` | Assisted by `is_unfinished_utterance()`. |
| `speaking_pace`, `interruption_policy`, `silence_handling`, `action_confirmation`, `language_preference_lock`, `allowed_tools` | `application_enforced` | Enforced in application runtime/API code. |
| `personality`, `conversation_formality`, `warmth`, `empathy_behaviour`, `response_length`, `pronunciation_dictionary`, `greeting_behaviour`, `closing_behaviour` | `prompt_guided` | Passed as structured prompt guidance; provider prosody is not guaranteed. |
| `ssml_phonemes`, `hardware_pitch_control` | `unsupported` | Not claimed as controllable. |
| `voice_cloning`, `live_audio_preview` | `requires_provider` | Explicitly unavailable without authorised external credentials. |

## Security & Tenant Isolation

- All 6 workspace-owned tables enforce `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` gated on `app.tenant_id`.
- `voice_registry` is global read-only reference data (`GRANT SELECT` to `voice_runtime`).
- `voice_latency_metrics` is append-only (`GRANT SELECT, INSERT` to `voice_runtime`).
- Platform Admin read visibility uses `platform_read` gated on `app.platform_mode = 'true'`.
