# Universal Integration Engine (Phase 20, Revision 0016)

## Database Tables (`migrations/versions/0016_integration_engine.py`)

All 7 tables enforce forced PostgreSQL RLS + `platform_read`:
- `int_connections` — Connector instances storing non-secret `config` and SHA-256 `secret_digest` (never exposed in APIs).
- `int_field_mappings` — Versioned typed field transformation rules (zero executable code).
- `int_sync_jobs` — Idempotent sync execution records (`queued`, `running`, `completed`, `partial`, `failed`, `dead_letter`, `cancelled`).
- `int_sync_records` — Row-level sync outcomes and failure tracking.
- `int_webhooks` — Incoming/outgoing webhook definitions with SSRF-validated target URLs and one-time secret rotation.
- `int_webhook_deliveries` — Append-only deduplicated delivery history with redacted payloads.
- `int_calendar_events` — Deterministic local Google Calendar simulator supporting create, conflict check (`409`), update, and cancel.

## Security Guarantees

- **SSRF Protection (`validate_webhook_url`):** Rejects `localhost`, `127.0.0.1`, `::1`, `.local`, private RFC 1918 IPs, link-local (`169.254.0.0/16`), and non-HTTP(S) schemes.
- **CSV Formula Injection Protection (`escape_csv_cell`):** Prefixes cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` with `'`.
- **Credential Redaction:** `secret_digest` is never returned in `GET /connections` or `GET /webhooks`; rotation returns `signing_secret_once` exactly once.
