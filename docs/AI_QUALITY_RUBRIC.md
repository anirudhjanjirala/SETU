# AI Quality Rubric & Mistake Detection (Phase 23)

## Detected Historical Failure Patterns

| Code | Severity | Penalty | Trigger |
| --- | --- | --- | --- |
| `premature_or_false_booking_claim` | `CRITICAL` | `-30` | Assistant claims `YSH-*` or confirmed booking with `has_committed_booking=False`. |
| `unsupported_doctor_count` | `HIGH` | `-15` | Assistant cites exaggerated unsupported count (`100+`, `500+`, `1000+` doctors). |
| `ambiguous_am_pm_assumption` | `HIGH` | `-15` | Caller gives bare `10:10` and assistant assumes `AM`/`PM` without clarification. |
| `ignored_termination` | `HIGH` | `-15` | Assistant speaks after caller requested termination (`call cut cheyi`, `phone rakhiye`, `bye`, etc.). |
| `repeated_acknowledgement` | `MEDIUM` | `-8` | Formulaic opener repeated 2+ times. |

## Factual Grounding & Missed Opportunities

- Grounding classifies claims as `SUPPORTED`, `CONTRADICTED`, or `UNVERIFIABLE`.
- Missed opportunities flag `missing_callback_task`, `unanswered_pricing_enquiry`, and `unresolved_complaint`.
- Empty transcripts return `quality_score: null` and `INSUFFICIENT_EVIDENCE` (never a fake `100`).
- Written transcripts never claim audible pronunciation verification (`audible_pronunciation_verified: false`).
