# 06 ADMIN PANEL · Phase 11 implemented surface

Implemented at `/admin/*` (`web/admin.html`, `web/admin.css`, `web/admin.js`) with backend APIs in `server/platform_admin.py` under `/api/platform/v1` and Phase 13 finance APIs in `server/billing.py` under `/api/platform/v1/finance` (`/admin/plans`, `/admin/subscriptions`, `/admin/wallets`, `/admin/usage`, `/admin/transactions`, `/admin/finance`). Interactively browser-verified (desktop, dark mode, mobile `390×844`, zero JS console errors). See [Phase 11 report](PHASE_11_ADMIN_PANEL_COMPLETION.md), [Phase 13 report](PHASE_13_BILLING_COMPLETION.md), and [Phase 14 report](PHASE_14_BROWSER_VERIFICATION.md).

## Proposed extended navigation

Independent staff sign-in, audience and policy service. Group by Businesses (1–5), Finance (6–13), Providers and reliability (14–25), Governance (26–36) and Insights (37–40). No automatic role inheritance from any tenant.

Role names are permission bundles. Each row requires an explicit read grant and separate action grant on the server. Route visibility follows those decisions. Lists use URL filters, stable cursors, empty states and retry. Detail pages show revision, history and permitted actions. Conflicts show a fresh comparison.

|ID|Route|Typical role|Screen and primary workflow|
|---|---|---|---|
|1|/admin/dashboard|Operations|Review aggregate incidents and capacity|
|2|/admin/businesses|Operations|Inspect business metadata|
|3|/admin/verification|Verifier|Review evidence and record decision|
|4|/admin/lifecycle|Trust|Activate, suspend or restore with reason|
|5|/admin/users|Identity|Review account status and revoke sessions|
|6|/admin/plans|Billing|Version subscription plans|
|7|/admin/entitlements|Billing|Preview feature overrides and expiry|
|8|/admin/credits|Finance|Request balanced credit adjustments|
|9|/admin/revenue|Finance|Reconcile receipts and recognized revenue|
|10|/admin/costs|Finance|Compare provider usage to invoices|
|11|/admin/margins|Finance|Analyze margin by channel and plan|
|12|/admin/transactions|Finance|Investigate settlement exceptions|
|13|/admin/refunds|Approver|Approve linked reversal once|
|14|/admin/models|AI operations|Canary allowed model versions|
|15|/admin/voices|AI operations|Maintain provider capability matrix|
|16|/admin/telephony|Network|Review routes and carrier health|
|17|/admin/numbers|Network|Allocate and quarantine inventory|
|18|/admin/capacity|Operations|Limit simultaneous sessions|
|19|/admin/live|Operations|Inspect session counters and drain workers|
|20|/admin/api-usage|Operations|Review scoped usage trends|
|21|/admin/limits|Trust|Version rate policies|
|22|/admin/storage|Operations|Track storage growth and quotas|
|23|/admin/health|Operations|Inspect readiness and saturation|
|24|/admin/jobs|Operations|Retry eligible dead letters|
|25|/admin/errors|Operations|Group redacted failures by build|
|26|/admin/support|Support|Request purpose-limited access|
|27|/admin/announcements|Publisher|Preview audience and schedule|
|28|/admin/flags|Release|Stage rollout and rollback|
|29|/admin/templates|Publisher|Version blank business defaults|
|30|/admin/industries|Publisher|Validate template upgrades|
|31|/admin/integrations|Network|Manage connector catalog and outages|
|32|/admin/roles|Identity|Review staff grants and expiry|
|33|/admin/audit|Auditor|Inspect immutable administrative events|
|34|/admin/retention|Privacy|Review deletion runs and exceptions|
|35|/admin/recovery|Operations|Verify backup age and restore drills|
|36|/admin/settings|Release|Stage system configuration|
|37|/admin/analytics|Analyst|Explore aggregated adoption|
|38|/admin/metering|Billing|Version rates and rounding|
|39|/admin/abuse|Trust|Review anomalies and apply restrictions|
|40|/admin/availability|Operations|Track uptime and incident history|

## Workflow checks

Require staff MFA and server-side platform scopes. Suspension previews affected calls, stops new dispatch and records restoration conditions. Refunds and sensitive role changes require a different approver. Support opens a ticket, requests named resources, obtains approval, receives a masked session and loses access on expiry. Playback requires a separate grant. Never include media URLs in operational lists. All decisions log actor, reason and scope.


## Phases 17–18 Update (Revision 0013)

- Extended `GET /api/platform/v1/operations/summary` and `/admin/health` with `voice_profiles_configured`, `workflows_total`, `workflow_runs_total`, and `workflow_runs_provider_blocked`.
- Verified live on disposable PostgreSQL 17 fixture (`Migration revision: 0013`, `Database connectivity: ok`, `Telephony provider: Mock`, `Background worker heartbeat: unavailable`) in both Dark and Light themes (`final_step_104.png`).
