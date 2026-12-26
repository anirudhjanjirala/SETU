# Universal Booking Engine Architecture (Phase 16)

- **Domain-agnostic core:** `ops_categories`, `ops_catalog_items` (products/services/packages), `ops_resources` (any bookable entity), `ops_inventory`, `ops_inventory_movements`, `ops_booking_settings`, `ops_appointments`, and `ops_appointment_history`. Zero hospital-specific code.
- **Pricing honesty:** `pricing_mode` supports `fixed`, `starting`, `variable`, `quotation_required`, and `unavailable`. Unavailable/quotation items store `price_minor = NULL`, never `0`.
- **Booking authority modes:**
  - `INTERNAL`: Platform is the authoritative calendar (holds + atomic confirmation).
  - `EXTERNAL`: Returns `503` until an authorized external scheduling adapter is connected.
  - `REQUEST_ONLY` (default): Records `REQUESTED` entries without claiming confirmation.
  - `DISABLED`: Rejects new booking preparation (`409`).
- **Concurrency & Confirmation:**
  1. `POST /appointments/prepare` acquires `FOR UPDATE` row lock on `ops_resources`, checks active bookings + unexpired holds vs `capacity`, creates `HOLD` with `hold_expires_at` and SHA-256 `confirmation_digest`.
  2. `POST /appointments/{id}/confirm` requires `customer_confirmed=true`, unexpired hold, and exact matching `confirmation_digest`, transitioning to `CONFIRMED` and appending CRM `appointment_confirmed` activity.
  3. Reschedule re-locks resource capacity, recomputes digest, and records history. Cancel restores capacity immediately and logs history.
