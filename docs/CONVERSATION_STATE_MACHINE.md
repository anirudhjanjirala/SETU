# Conversation State Machine (Phase 17)

Source of truth: `server/voice_runtime.py`.

## States (20)

`IDLE`, `CONNECTING`, `GREETING`, `LISTENING`, `CUSTOMER_SPEAKING`, `CUSTOMER_PAUSED`, `CUSTOMER_THINKING`, `TURN_COMPLETION_PENDING`, `LANGUAGE_CONFIRMATION_PENDING`, `PROCESSING`, `TOOL_EXECUTION`, `RESPONSE_READY`, `AGENT_SPEAKING`, `INTERRUPTED`, `WAITING_FOR_CUSTOMER`, `ACTION_CONFIRMATION_PENDING`, `HANDOFF_REQUESTED`, `CALL_ENDING`, `ENDED`, `FAILED`.

Invalid transitions raise `ValueError` inside `ConversationRuntimeState.transition(target)`. `ENDED` is strictly terminal.

## Customer Turn Ownership & Generation Fencing

- `customer_turn_ownership` is `True` in `CUSTOMER_SPEAKING`, `CUSTOMER_PAUSED`, `CUSTOMER_THINKING`, and `WAITING_FOR_CUSTOMER`.
- `assistant_turn_ownership` is `True` in `AGENT_SPEAKING` and `GREETING`.
- `start_generation()` monotonically increments `generation_id`.
- `interrupt()` adds the active `generation_id` to `cancelled_generations`, increments `playback_id`, resets `silence_prompts_sent`, and transitions to `INTERRUPTED`.
- `should_admit_assistant_audio(gen_id)` admits audio only when:
  1. `not customer_turn_ownership`
  2. `not termination_requested`
  3. `gen_id == generation_id and gen_id not in cancelled_generations`.

## Action Consent State Machine (9 states)

`DETAILS_PREPARED`, `CONFIRMATION_PLAYING`, `AWAITING_CUSTOMER_CONFIRMATION`, `CONFIRMATION_RECEIVED`, `ACTION_EXECUTING`, `ACTION_CONFIRMED`, `ACTION_FAILED`, `ACTION_CANCELLED`, `ACTION_EXPIRED`.

`ActionConsentRecord` binds consent to a canonical SHA-256 digest of `(workspace_id, employee_id, call_id, customer_id, action_type, canonical_payload)` plus `generation_id` and `expires_at` (default 3 minutes). `can_execute()` rejects:

- `is_echo=True` (`confirmation_from_assistant_echo_rejected`)
- `is_stale_turn=True` (`confirmation_from_stale_turn_rejected`)
- Mismatched `active_generation` (`confirmation_from_cancelled_generation_rejected`)
- Expired timestamp (`confirmation_expired`, sets `ACTION_EXPIRED`)
- Any state other than `CONFIRMATION_RECEIVED`
- Modified payload digest (`payload_changed_invalidates_confirmation`, sets `ACTION_CANCELLED`).

## Utterance Classifiers

- `is_unfinished_utterance(text)` — Flags trailing ellipses and hesitation cues (`Naaku...`, `Oka nimisham`, `Actually nenu`, `Doctor peru`, `One second`, `Let me think`, `Wait`, `Hmm`, `Aa`, `Umm`, `Ek minute`, `Oru nimisham`).
- `classify_termination(text)` — Checks negation **before** termination so `"Call cut cheyyakandi"` / `"Don't end the call"` return `NEGATED`, while `"Call cut cheyi"`, `"Phone rakhiye"`, `"Call cut pannunga"`, `"Bye"`, etc. return `TERMINATE`.
- `needs_am_pm_clarification(text)` — Flags ambiguous 1–12 hour numeric inputs (e.g. `"10:10"`) so confirmation cannot proceed without AM/PM disambiguation.

## Integration Note

`server/voice_runtime.py` is exercised directly by `server/voice_studio_api.py` (offline scenario runner) and `tests/test_phase17_18.py`. Existing live-session `server/call_state.py` behaviour was intentionally preserved without modifying active Gemini Live socket behaviour (verified by all 276 assertions in `test_multilingual_turn_ownership`).
