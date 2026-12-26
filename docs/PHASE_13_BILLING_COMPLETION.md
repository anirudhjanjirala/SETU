# Phase 13 completion report · Commercial SaaS Foundation

## Implemented

- **Database migration (`migrations/versions/0009_billing_metering.py`):** Reversible migration adding:
  - `subscription_plans` (versioned, configurable, zero hardcoded commercial prices)
  - `rate_versions` (effective-dated immutable pricing rules)
  - `workspace_subscriptions` & append-only `subscription_history` (forced RLS, preserves historical `plan_version` and `agreed_price_minor`)
  - `workspace_wallets` (fixed-precision `NUMERIC(18,4)`, never floating point, daily/monthly spend limits, low-balance threshold)
  - `wallet_ledger` (immutable INSERT/SELECT only, idempotent per workspace)
  - `wallet_reservations` (atomic `SELECT ... FOR UPDATE` holds, settlement, release of unused balance)
  - `usage_events` (separates `measured`, `estimated`, `mock`, `provider_confirmed`; `mock` is always forced `billable=False` with `provider_cost_minor=None`)
  - Finance permissions (`platform.finance.read`, `platform.finance.manage`)
- **Backend APIs (`server/billing.py`, `server/billing_models.py`):**
  - Business User Panel: `/api/v1/workspaces/{wid}/billing/{summary,plans,subscription/history,wallet,transactions,usage,invoices}`
  - Platform Super Admin: `/api/platform/v1/finance/{plans,subscriptions,wallets,rates,usage,transactions,reconciliation}`
  - Payment gateway explicitly reports `unavailable`; granted/promo credits are never counted as revenue.
- **UI:**
  - Business Panel: `/app/billing`, `/app/billing/subscription`, `/app/billing/wallet`, `/app/billing/usage`, `/app/billing/transactions`, `/app/billing/invoices` (`web/workspace.js`)
  - Platform Admin: `/admin/plans`, `/admin/subscriptions`, `/admin/wallets`, `/admin/usage`, `/admin/transactions`, `/admin/finance` (`web/admin.js`)

## Verification

- `alembic heads` → `0009 (head)`
- `tests/test_phase13_billing.py` (disposable PostgreSQL 17) → **8/8 passed** (plan versioning + price preservation, idempotent grants, reconciliation with `recognized_revenue=None`, atomic concurrent reservation race, settlement + duplicate prevention, failed call reservation release, non-billable mock usage, `Read-only Analyst` denial, forced RLS on all 6 tenant tables).
- Regressions: `test_phase11_12.py` **9/9** (updated health revision assertion to `0009`), `test_phase5_6.py` **17/17**, `test_phase9_10.py` **17/17**, `test_phase3.py` **14/14**, `scripts/run_offline.py` **9/9**.

## Limitations

- No payment gateway or real payment collection is configured.
- No automated invoice generation or real carrier cost feeds exist yet.
- Existing workspace data and Neha (`te-in-csagent-5`) remain unchanged.
