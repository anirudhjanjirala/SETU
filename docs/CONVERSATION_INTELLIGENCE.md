# AI Conversation Intelligence (Phase 23, Revision 0019)

Source of truth: `server/intelligence_engine.py`, `server/intelligence_api.py`, `migrations/versions/0019_conversation_intelligence.py`.

## Honest Analysis Method Classification

Every analysis persists its `analysis_method`:
- `RULE_BASED` — Default deterministic offline engine (zero paid AI calls, zero heavyweight local models).
- `INSUFFICIENT_EVIDENCE` — Returned for empty transcripts (`quality_score: null`).
- `MODEL_GENERATED`, `HUMAN_REVIEWED`, `PROVIDER_BLOCKED` — Supported states for future authorised LLM review and human overrides.

## Capabilities

- **Summaries:** Customer enquiry excerpt, detected topics, turn count, committed booking flag, unresolved count.
- **Multi-label Intents:** 13 initial intent regex patterns with exact evidence match (`appointment_request`, `pricing_enquiry`, `complaint`, `followup_request`, `human_assistance`, `language_change`, `opt_out`, `call_termination`, etc.).
- **Cautious Sentiment:** `positive`, `neutral`, `negative`, `mixed`, `unknown` (never infers psychological or medical conditions).
- **Knowledge Gaps:** Deduplicated by lowercase topic with frequency increment (`intel_knowledge_gaps`).
- **Improvement Recommendations:** Human review transitions to `accepted_draft` — **never auto-publishes** AI employees.
