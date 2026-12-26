# Security Policy — SETU

## Security Architecture Summary

SETU implements defense-in-depth across authentication, authorization, database isolation, media encryption, and realtime WebSocket sessions:

### 1. Authentication & Brute-Force Protection
- **Password hashing:** Argon2id (`argon2-cffi`), dummy hash verification on unknown emails to mitigate timing-based account enumeration.
- **Business login & MFA throttling:** Locks after `max_failed_attempts` (default `5`) for `lockout_seconds` (default `900s`) returning HTTP `429 Too Many Requests` (`server/identity.py`).
- **Platform admin login & throttling:** Dedicated `platform_session` cookie (`path=/api/platform`) with independent brute-force lockout (`server/platform_admin.py`).
- **MFA (RFC 6238 TOTP):** Enforced on both **business login** and **platform admin login** when enabled; Fernet-encrypted TOTP secrets, `last_used_step` replay blocking, and 8 single-use SHA-256-hashed recovery codes.
- **Platform MFA policy:** Setting `auth_policies.require_platform_mfa = true` blocks non-MFA platform staff logins with HTTP `403`.
- **Anti-enumeration recovery:** Password reset requests return a uniform response regardless of whether the email exists; dev/test email outbox (`/api/v1/auth/dev-outbox`) returns `404` in production.

### 2. Session Management & Cross-Process Revocation
- **Cookie hardening:** `HttpOnly`, `SameSite=Strict`, `Secure` in `APP_ENV=production`.
- **Session separation:** Workspace Owners never inherit platform administrator access (`platform_staff` table + separate cookie).
- **Enforced session policies:** `session_ttl_minutes`, `idle_timeout_minutes` (auto-revokes inactive sessions), and `max_active_sessions` (auto-revokes oldest sessions with cross-process notification).
- **Explicit revocation checks:** Both `current_session()` and `current_platform_session()` check `revoked_at IS NOT NULL`.
- **Realtime WebSocket revocation:** In-process `WebSocketRegistry` plus PostgreSQL `LISTEN/NOTIFY` (`voice_agent_revocations` channel) terminates active WebSockets on logout, individual revocation, revoke-others, revoke-all, password change, and password reset.

### 3. Authorization & Multi-Tenancy (PostgreSQL Forced RLS)
- **CSRF write protection:** Non-`GET`/`HEAD` requests require `X-Workspace-Request: 1` (`protect_write`).
- **Granular Platform RBAC:** Least-privilege roles (`Super Admin`, `Operations Admin`, `Support Admin`, `Finance Admin`, `Read-only Analyst`) with explicit permission checks on operations (`platform.health.read`), audit (`platform.audit.read`), finance (`platform.finance.read`), and support-access creation.
- **Forced Row-Level Security:** Workspace-owned tables use `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` scoped by `current_setting('app.tenant_id', true)::uuid`.
- **Least-privilege DB role:** Runtime connects strictly as `voice_runtime` (`NOBYPASSRLS`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`), verified on startup in `server/database.py`.

### 4. HTTP Security Headers
Applied globally via middleware in `server/main.py`:
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), geolocation=(), payment=()` (microphone permitted for browser voice calling)
- `Strict-Transport-Security: max-age=31536000; includeSubDomains` (`APP_ENV=production` only)

### 5. Encryption, Privacy & Data Lifecycle
- **Encrypted private storage:** `EncryptedLocalStorage` uses `cryptography.fernet.Fernet`, workspace-isolated keys, SHA-256 plaintext integrity checks, append-only `storage_access_audit`, and **fails closed** when `SECURITY_ENCRYPTION_KEY` is missing.
- **Multilingual mid-call consent withdrawal:** Detects English, Telugu/Tenglish, Hindi/Hinglish, and Tamil/Tanglish phrases to immediately halt recording/transcript capture and persist a `WITHDRAWN` `PrivacyConsent` event.
- **Legal hold & retention:** Dry-run preview and execute modes honor per-object and workspace-wide legal holds while preserving immutable financial ledger and audit tables.
- **Purpose-limited support access:** Time-boxed `REQUESTED → APPROVED → ACTIVE → REVOKED` workflow requiring `Super Admin` approval.

---

## Secrets & Key Management
- **Never commit** `.env`, `SECURITY_ENCRYPTION_KEY`, `GEMINI_API_KEY`, `DATABASE_URL`, recordings (`data/employee-calls/`), encrypted blobs (`data/encrypted-objects/`), or call logs (`logs/`).
- Store `SECURITY_ENCRYPTION_KEY` in a separate secret manager and backup; losing it renders encrypted recordings and TOTP secrets unrecoverable by design.
- Keep `TELEPHONY_PROVIDER` unset or `mock` and payment gateways disabled until authorised sandboxes are verified.

---

## Known Boundaries & Future Hardening Notes
- **External providers (`PROVIDER_BLOCKED`):** Live Gemini voice latency checks, PSTN/SIP telephony, WhatsApp/SMS/email delivery, OAuth connectors, Razorpay/Stripe, and S3-compatible storage are not connected.
- **Database column grant note:** Revision `0020` grants column-level `UPDATE (password_hash) ON users` to `voice_runtime`; application authorization strictly scopes updates to the authenticated user. For stricter zero-trust DB hardening, migrate password updates to a `SECURITY DEFINER` function.
- **TLS & edge protection:** Terminate HTTPS and enforce rate limiting/WAF at your reverse proxy or cloud edge in production.

---

## Reporting a Vulnerability
Do **not** open public GitHub issues for security vulnerabilities or share real credentials, tokens, or customer records.
1. Report suspected vulnerabilities privately to the repository maintainer (**`anirudhjanjirala`**) via GitHub private security advisory (Security tab → *Report a vulnerability*) or private contact.
2. Include steps to reproduce, affected route/module, and potential impact.
3. Redact all sensitive tokens, cookies, and personal data.
