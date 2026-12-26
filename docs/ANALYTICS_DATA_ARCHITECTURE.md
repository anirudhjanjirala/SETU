# Analytics Data Architecture (Phase 22, Revision 0018)

## Design

Tenant-aware aggregation directly over authoritative PostgreSQL tables (`crm_contacts`, `crm_leads`, `crm_deals`, `crm_stages`, `crm_tasks`, `telephony_call_attempts`, `voice_latency_metrics`, `ops_appointments`, `comm_messages`, `wf_runs`, `int_sync_jobs`, `workspace_wallets`, `ai_employees`, `outbound_campaigns`) — zero separate data warehouse required.

## Core Guarantees

- **Zero-denominator safety (`safe_pct`):** Returns `None` (`N/A` in UI) instead of fabricated `0%` or `100%`.
- **Mock vs real separation:** `calls.mock_attempts` vs `calls.real_attempts`, `messages_simulated` vs `messages_real`, `latency_live_ms` vs `latency_simulated_ms`. `include_mock=false` filters mock call attempts cleanly.
- **Currency isolation:** Pipeline values are grouped per currency (`pipeline_values_by_currency`), never summed across currencies without verified FX rates.
- **Financial precision:** Wallet balances read directly from `NUMERIC(18,4)` columns (`available_credits`, `reserved_credits`, `promo_credits`). Promotional credits never count as revenue.
- **Empty workspace honesty:** `data_status: "empty"` when no records exist.
