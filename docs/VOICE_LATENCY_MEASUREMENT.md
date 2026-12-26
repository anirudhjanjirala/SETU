# Voice Latency Measurement (Phase 17)

## Data Model

Table: `voice_latency_metrics` (forced RLS, append-only `SELECT, INSERT` for `voice_runtime`).

Key fields:

- Identifiers: `call_id`, `turn_id`, `generation_id`, `employee_id`, `provider`, `voice_id`, `language`
- Provenance: `is_simulation` (`boolean`), `source_kind` (`measured`, `estimated`, `unavailable`)
- Metrics (ms, nullable): `ttfa_ms`, `provider_ms`, `app_overhead_ms`, `barge_in_stop_ms`, `tool_latency_ms`
- Quality flags: `premature_response`, `interrupted`, `language_leakage`

## Aggregation Rules (`compute_latency_percentiles`)

- Retains **all** finite non-negative outliers (never trims spikes).
- Counts `None`, negative, or non-finite values in `invalid_count`.
- Reports `count`, `invalid_count`, `avg`, `max`, `p50`, `p90`, `p95`, `p99`.
- API supports filtering by `is_simulation=true|false` so offline simulations are never mixed with live provider measurements.

## Engineering Targets (Not Yet Live-Verified)

| Metric | Target | Current Status |
| --- | --- | --- |
| Median audible latency (`ttfa_ms` P50) | ≤ 800 ms | `IMPLEMENTED_OFFLINE_ONLY` (no live Gemini calls permitted in this milestone) |
| P95 audible latency (`ttfa_ms` P95) | ≤ 1500 ms | `IMPLEMENTED_OFFLINE_ONLY` |
| Barge-in cancellation | ≤ 150 ms | `IMPLEMENTED_OFFLINE_ONLY` |
| Premature response rate | < 1% | Offline text benchmark `0.00% (0/23)`; live audio unverified |
| Unauthorised action execution | 0 | Enforced by `ActionConsentRecord` + server tool guards |
| Unrequested committed language changes | 0 | Enforced by `ConversationRuntimeState` |

Do not interpret offline/estimated simulation rows as verified live provider latency.
