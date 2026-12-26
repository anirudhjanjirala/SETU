# Platform Admin Manual (`/admin/*`)

Platform administration uses a separate session cookie (`platform_session`) and strict least-privilege roles (`Super Admin`, `Operations Admin`, `Support Admin`, `Finance Admin`, `Read-only Analyst`). Workspace Owners do **not** automatically receive platform admin privileges.

## Routes
- **Overview & Tenants:** `/admin/`, `/admin/businesses`, `/admin/users`, `/admin/employees`
- **Telephony & Features:** `/admin/calls`, `/admin/campaigns`, `/admin/providers`, `/admin/features`
- **Commercial Finance:** `/admin/plans`, `/admin/subscriptions`, `/admin/wallets`, `/admin/usage`, `/admin/transactions`, `/admin/finance`
- **Security & Support Access (Phase 24):** `/admin/security/sessions`, `/admin/security/policies`, `/admin/security/support-access`, `/admin/security/audit`, `/admin/security/privacy`, `/admin/security/storage`
- **Infrastructure Operations (Phase 25):** `/admin/operations`, `/admin/operations/workers`, `/admin/operations/queues`, `/admin/operations/database`, `/admin/operations/capacity`, `/admin/operations/alerts`, `/admin/operations/storage`, `/admin/operations/events`
- **Health & Audit:** `/admin/health`, `/admin/audit`, `/admin/settings`

## Bootstrapping a Local Super Admin
Use `scripts/bootstrap_admin.py` against your target PostgreSQL database with explicit environment credentials — never hardcode passwords.
