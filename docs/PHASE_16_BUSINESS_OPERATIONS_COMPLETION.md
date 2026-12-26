# Phase 16 completion report · Universal Business Operations & Booking Engine

## Implemented

- **Migration `0011_business_operations.py`:** Adds 8 forced-RLS tables with composite `(workspace_id, ...)` foreign keys and narrow `platform_read` aggregate policies:
  - `ops_categories`
  - `ops_catalog_items` (products, services, packages; `fixed`, `starting`, `variable`, `quotation_required`, `unavailable` — unavailable prices remain `NULL`, never coerced to `0`; tracks `price_history`)
  - `ops_resources` (universal — doctors, consultants, staff, rooms, vehicles, equipment, properties; zero hospital-specific logic)
  - `ops_inventory` & append-only `ops_inventory_movements` (transaction-safe, idempotent stock adjustments)
  - `ops_booking_settings` (explicit authority modes: `INTERNAL`, `EXTERNAL`, `REQUEST_ONLY`, `DISABLED`; defaults to `REQUEST_ONLY`)
  - `ops_appointments` & append-only `ops_appointment_history` (11 explicit states, slot holds with expiry, confirmation digest, idempotency key, CRM activity link)
- **Backend APIs (`server/operations_api.py`):** `/api/v1/workspaces/{wid}/ops/{categories,catalog,resources,inventory,inventory/adjust,booking-settings,availability,appointments,appointments/prepare,appointments/{id}/confirm,reschedule,cancel}`.
- **Concurrency protection:** `prepare_booking()` acquires row-level `FOR UPDATE` lock on `ops_resources`, rechecks overlapping active bookings/unexpired holds against `capacity`, and enforces idempotency keys. `confirm_booking()` validates `customer_confirmed`, hold expiry, and exact `confirmation_digest`.
- **Admin integration:** `GET /api/platform/v1/operations/summary` displays aggregate knowledge storage bytes, document processing issues, catalog/resource counts, and appointment/failure counts on `/admin/health` (zero sensitive customer/medical content).
- **UI:** `/app/products`, `/app/services`, `/app/categories`, `/app/resources`, `/app/inventory`, `/app/calendar`, `/app/appointments`, `/app/availability`, `/app/booking-settings`.

## Verification

- `tests/test_phase15_16.py` → **6/6 passed** (unavailable price stays `NULL`, idempotent inventory adjustment, `DISABLED`/`EXTERNAL`/`INTERNAL` authority modes, **concurrent booking race** for capacity=1 yielding exactly 1 winner and 1 `409`, digest mismatch rejection, confirmation, reschedule, cancel, forced RLS on all 8 tables).
- Regressions: `test_phase13_billing.py` **8/8**, `test_phase11_12.py` **9/9**, `test_phase5_6.py` **17/17**, `test_phase9_10.py` **17/17**, `test_phase3.py` **14/14**, `scripts/run_offline.py` **9/9**.
- Browser-verified interactively across `/app/{products,services,resources,inventory,appointments,booking-settings}` (including creating `Dr. Synthetic Test`) and `/admin/health` (`0011`, `1 resources`).

## UI CSS follow-up

- Fixed `.tabs` wrapping (`flex-wrap: wrap`) to prevent horizontal scroll on 9-tab Operations pages at `1280px`.
- Strengthened `.form-item input[type="color"]` specificity (`height: 42px; min-height: 42px; padding: 3px`) and added `?v=16` cache-busting query strings to `web/workspace.html`.
- Added `max-height: 36px` to mobile `.workspace-select`.
