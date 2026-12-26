# Explainable Lead Scoring Engine (Phase 23)

Source of truth: `score_lead()` in `server/intelligence_engine.py` (`POST /api/v1/workspaces/{wid}/intelligence/lead-score`).

## Default Business Signals (Advisory Only)

| Signal | Default Points |
| --- | --- |
| `purchase_interest` | `+30` |
| `appointment_request` | `+25` |
| `pricing_enquiry` | `+15` |
| `followup_request` | `+15` |
| `product_enquiry` | `+10` |
| `has_explicit_timeline` | `+10` |
| `recency_within_7d` | `+10` |

Score is capped at `0–100` (`high` ≥ 60, `medium` ≥ 30, `low` < 30).

## Fairness & Safety Constraints

- Strictly excludes protected/demographic/sensitive characteristics.
- Always returns `advisory_only: true`, explicit `reasons` breakdown, and `method: "RULE_BASED"`.
- Never used to determine eligibility for healthcare, credit, or employment services.
