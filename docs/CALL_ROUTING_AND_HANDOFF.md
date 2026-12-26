# Call Routing, Capacity & Human Handoff (Phase 21)

Source of truth: `migrations/versions/0017_advanced_telephony.py` and `server/telephony_ops_api.py`.

## Extends Existing Phase 9–10 Telephony

Reuses `business_phone_numbers`, `contact_calling_preferences`, `telephony_call_attempts`, `outbound_campaigns`, and `server/campaign_worker.py` rather than introducing a duplicate telephony stack.

## 12-State Transfer Machine (`tel_call_transfers`)

Allowed states:
`NOT_REQUESTED` → `REQUESTED` → `VALIDATING` → `QUEUED` → `RINGING` → `ACCEPTED` → `BRIDGING` → `CONNECTED` → `COMPLETED` (with valid transitions to `FAILED`, `CANCELLED`, and `FALLBACK`).

- Jumping directly from `REQUESTED` to `CONNECTED` returns `409 Conflict`.
- Transitioning to `CONNECTED` requires `bridge_verified: true`; unverified claims are rejected with `409 Conflict`.

## Atomic Concurrency Capacity Reservations (`tel_capacity_leases`)

- Serialised per workspace (`SELECT id FROM workspaces WHERE id=:w FOR UPDATE`) to prevent oversubscription across concurrent workers.
- Automatically expires stale active leases (`lease_expires_at <= now()`).
- Returns `429 Too Many Requests` when `used >= max_concurrent`.

## Call Dispositions (`tel_call_dispositions`)

Recording `disposition = "do_not_contact"` atomically updates `contact_calling_preferences` (`voice_consent='declined'`, `suppressed=true`) and appends a `comm_suppression_records` audit entry.
