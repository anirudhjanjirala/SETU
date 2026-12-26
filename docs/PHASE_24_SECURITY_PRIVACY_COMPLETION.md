# Phase 24 — Enterprise Account Security, Privacy & Encrypted Storage Completion Report

**Date:** 2026-12-26  
**Alembic head:** `0021` (revises Codex checkpoint `0020`)  
**Preserved defaults:** Default AI employee **Neha**, default voice **`te-in-csagent-5`**, existing Codex endpoints (`/api/v1/auth/sessions/revoke-others`, `/api/v1/auth/password/change`, `/api/v1/auth/me` exact contract), all existing data and migrations.

## What was implemented

1. **Migration `0021_phase24_security_privacy.py` (reversible, verified `0021 → 0020 → 0019 → 0021`)**
   - Extended `login_sessions` and `platform_sessions` with `public_id` (UUID handle), `last_active_at`, `device_label`, `user_agent`, `revoked_at`, `revoked_reason`, and `voice_runtime` column `UPDATE` grants including `expires`.
   - Extended `users` with `email_verified`, `email_verified_at`, `password_changed_at`.
   - Added identity/platform security tables: `user_mfa`, `user_mfa_recovery_codes`, `user_auth_tokens`, `auth_policies` (seeded `global` row), `dev_email_outbox`, `support_access_requests`.
   - Added 9 forced-RLS tenant tables (`app.tenant_id`): `custom_roles`, `workspace_role_assignments`, `workspace_security_policies`, `privacy_consents`, `privacy_requests`, `privacy_retention_policies`, `privacy_retention_runs`, `encrypted_objects`, `storage_access_audit`.
   - Updated `server/database.py` `check_database()` to verify all 9 new tenant tables for forced RLS and revision `0021`.

2. **Session Management & Active WebSocket Revocation**
   - `server/identity.py`: `GET /api/v1/auth/sessions`, `POST /api/v1/auth/sessions/{public_id}/revoke`, `POST /api/v1/auth/sessions/revoke-others`, `POST /api/v1/auth/sessions/revoke-all`, `GET /api/v1/auth/security/status`. Preserved `/api/v1/auth/me` exact response shape.
   - `server/ws_registry.py` + `server/main.py`: In-process `WebSocketRegistry` wired into authenticated `employee_ticket` `/ws` sessions so session revocation, logout, password change/reset, and logout-all trigger immediate playback clear, error notification, and WS close (`1008`). Local unauthenticated dev behavior preserved.

3. **MFA (RFC 6238 TOTP) & Single-Use Recovery Codes**
   - `server/security_crypto.py`: Fernet encryption via `cryptography 51.0.1` (fail-closed when key missing), RFC 6238 HMAC-SHA1 TOTP with replay step tracking, 8 single-use SHA-256-hashed recovery codes.
   - Endpoints: `/api/v1/auth/mfa/{status,enroll,verify,recovery-codes/regenerate,disable}` plus MFA challenge integrated into `/api/v1/auth/login`. Never auto-enrols existing users.

4. **Email Verification & Password Recovery**
   - Endpoints: `/api/v1/auth/email/verify/{request,confirm}`, `/api/v1/auth/password/{forgot,reset}`, and dev/test-only `/api/v1/auth/dev-outbox` (returns `404` in production). External email delivery remains `PROVIDER_BLOCKED`.

5. **Custom Roles, Consent, Mid-Call Withdrawal, Encrypted Storage, Privacy & Retention**
   - `server/security_privacy_api.py`: Custom role CRUD/duplicate/archive/assign/effective permissions, workspace security policy, 11-purpose / 6-state consent ledger, privacy request lifecycle with legal hold blocking deletion and preserving immutable ledger/audit, retention policy + `dry_run` / `execute` cleanup, encrypted object metadata + access audit + read-only legacy media scan.
   - `server/encrypted_storage.py`: `EncryptedLocalStorage` (Fernet, workspace-isolated key path, SHA-256 integrity check, fail-closed on missing key), `S3StorageBoundary` (`PROVIDER_BLOCKED`), `dry_run_legacy_media_scan()`.
   - `server/main.py`: Multilingual mid-call recording/transcript withdrawal detector (`detect_recording_withdrawal` for English, Telugu/Tenglish, Hindi/Hinglish, Tamil/Tanglish) halting `recorder` and transcript capture and persisting a `WITHDRAWN` `PrivacyConsent` event.

6. **Platform Admin Security & Support Access**
   - `server/platform_security_api.py`: Separate platform session listing/revocation, Super Admin global auth policy management, time-boxed purpose-limited `support_access_requests` lifecycle (`REQUESTED → APPROVED → ACTIVE → REVOKED`), security audit, and privacy/storage/retention summaries.

7. **Frontend UI (`web/part4-security.js`)**
   - Wired into `web/workspace.html`, `web/workspace.js`, `web/admin.html`, and `web/admin.js` (`?v=21`) for `/app/settings/{security,sessions,roles,permissions}`, `/app/privacy/{overview,consents,requests,retention,storage}`, and `/admin/security/{sessions,policies,support-access,audit,privacy,storage,retention}`.

## Verification performed (actual commands)

- `python -m compileall -q server scripts tests` + `node --check web/*.js`: **PASSED (`SYNTAX_OK`)**.
- `tests/test_phase24_security_privacy.py` (disposable PostgreSQL 17): **10/10 PASSED** (6 inherited Phase 2 tests + 3 unit tests + end-to-end Phase 24 test).
- `scripts/run_offline.py`: **9/9 offline suites PASSED** (live Gemini checks skipped).
- `tests/test_phase11_12.py`: **PASSED** (including `migration_revision == "0021"`).
- `tests/test_phase3.py`: **16/16 PASSED**.
- `tests/test_part3_phases22_23.py`: **9/9 PASSED**.
- Disposable PostgreSQL 17 Alembic rollback: **`0021 → 0020 → 0019 → 0021` PASSED (`ROLLBACK_0021_0020_0019_0021_OK`)**.
- `cmd /c "git diff --check 2>&1"`: exit `0` (only pre-existing CRLF/LF warnings).

## Honest limitations & remaining items

- **Browser acceptance (`IMPLEMENTED_NOT_VERIFIED`):** The new Phase 24 UI routes in `web/part4-security.js` passed `node --check`, but were not interactively clicked across the 6 viewports (`360×800` to `1920×1080`) or light/dark/system themes in this run.
- **External providers (`PROVIDER_BLOCKED`):** Real email delivery for verification/reset tokens and S3-compatible encrypted object storage remain unconfigured.
- **Multi-worker WS revocation:** `WebSocketRegistry` is in-process; Phase 25 should add Redis or PostgreSQL `LISTEN/NOTIFY` fan-out for multi-worker deployments.
- **No real customer data touched:** Legacy media scan is dry-run only; no existing recordings were migrated or deleted.
