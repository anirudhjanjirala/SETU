# Connector Development Guide (Phase 20)

## Adding a New Connector

1. Register honest metadata in `INTEGRATION_CATALOG` inside `server/integrations_engine.py`:
   - Set `status: "MOCK"` if a local simulator exists (`sandbox_available: true`).
   - Set `status: "UNCONFIGURED"` if only a connector scaffold exists (`sandbox_available: false`).
   - Never mark a connector `CONNECTED` without verified external credentials and health check.
2. Add safe typed field transformations using `apply_field_mapping()` — never invoke `eval`, `exec`, or dynamic code execution.
3. Persist workspace connection references in `int_connections` (store only SHA-256 digests of secrets; never log or return raw secrets).
4. Record idempotent sync attempts in `int_sync_jobs` and per-row outcomes in `int_sync_records`.
5. Validate all outgoing destinations through `validate_webhook_url()` to prevent SSRF.
6. Cover create, dedup, failure/conflict, credential redaction, and cross-workspace RLS isolation in `tests/`.
