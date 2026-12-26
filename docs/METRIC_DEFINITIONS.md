# Metric Definitions Registry (Phase 22)

Source of truth: `METRIC_REGISTRY` in `server/analytics_service.py` (`GET /api/v1/workspaces/{wid}/analytics/metrics`).

| Metric ID | Name | Source Table | Unit | Freshness | Permission |
| --- | --- | --- | --- | --- | --- |
| `crm.leads.total` | Total Leads | `crm_leads` | `count` | `realtime` | `crm.read` |
| `crm.leads.conversion_rate` | Lead Conversion Rate | `crm_leads` (`converted / total`) | `pct` | `realtime` | `crm.read` |
| `crm.deals.pipeline_value` | Open Pipeline Value | `crm_deals` | `currency_grouped` | `realtime` | `crm.read` |
| `calls.total` | Call Attempts | `telephony_call_attempts` | `count` | `realtime` | `calls.read` |
| `calls.ttfa_p50_ms` | TTFA P50 Latency | `voice_latency_metrics` | `ms` | `realtime` | `calls.read` |
| `ops.appointments.total` | Appointments Total | `ops_appointments` | `count` | `realtime` | `workspace.read` |
| `comm.messages.total` | Messages Total | `comm_messages` | `count` | `realtime` | `workspace.read` |
| `wf.runs.total` | Workflow Runs | `wf_runs` | `count` | `realtime` | `workspace.read` |
| `billing.wallet.available` | Available Credits | `workspace_wallets` | `credits_decimal` | `realtime` | `workspace.read` |
