# Part 4 implementation checkpoint

Status: **not implemented**. Phases 24–26 have not passed their acceptance gates. Do not treat this document as a completion report.

- [x] Confirmed checkout instructions and current Alembic head `0019`.
- [x] Inspected existing identity session endpoints, workflow worker and scheduled report API entry points.
- [x] Phase 24 core implementation and PostgreSQL/offline/rollback verification (rev `0021`; see `docs/PHASE_24_SECURITY_PRIVACY_COMPLETION.md`). Interactive browser acceptance of new Phase 24 UI routes remains pending.
- [ ] Phase 25 implementation and verification, including scheduled reports and post-call intelligence workers.
- [ ] Phase 26 implementation and verification.
- [ ] Cross-module, browser, performance and regression acceptance.

Existing identity code provides Argon2 password verification and opaque expiring sessions; this does not establish the requested MFA, recovery or device-management features. The workflow worker already has tenant-scoped polling and heartbeat machinery; its presence does not establish the requested unified job guarantees. The scheduled report API stores schedule configuration; execution still needs implementation and verification. Existing data and changes must be preserved. No production database, live providers or financial transactions were touched during this checkpoint.

## Phase 24 partial checkpoint

- Added `POST /api/v1/auth/sessions/revoke-others` to revoke the authenticated user's other business login sessions, retaining the current session and auditing the event. Platform sessions are separate and are not affected. This does not terminate already established WebSockets.
- Disposable PostgreSQL `test_phase2.py`: 5 tests passed, including the new session revocation test. MFA, session listing, recovery, privacy and remaining Phase 24 requirements remain pending. Phases 25 and 26 have not started.

## Password change checkpoint

- Added authenticated `POST /api/v1/auth/password/change`: checks current password, applies existing password length rules, uses Argon2, revokes the user's other business sessions and records an audit event. Current session stays active. Existing WebSockets and platform sessions are not revoked.
- Added reversible revision `0020` granting the runtime role update access to `users.password_hash`; startup schema check and its revision assertion now expect `0020`. This column-level grant applies to the table, so application authorization remains essential and a stricter database-enforced design remains to be evaluated.
- Disposable PostgreSQL tests: `test_phase2.py` 6 passed; `test_phase11_12.py` 11 passed. Earlier runs exposed missing runtime permission and hardcoded startup revision; both corrected before these successful reruns. Migration downgrade has not been tested.
- Files changed in this batch: `server/identity.py`, `server/database.py`, `migrations/versions/0020_password_change.py`, `tests/test_phase2.py`, `tests/test_phase11_12.py`, `docs/PART_4_PROGRESS.md`.
- Remaining: all other Phase 24 account security, privacy, storage, consent, UI and browser work; all Phase 25 and Phase 26 scope; final migration rollback and comprehensive regressions. Last successful command: `.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_phase11_12.py -v`. Current migration head: `0020`. Next action: implement user-scoped session listing and individual revocation with non-secret public session IDs and a reversible migration, then integrate UI and active WebSocket revocation.
