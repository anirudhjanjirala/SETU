# Performance Benchmarks (Synthetic Single-Machine Dev)

Measured on **Windows 11**, disposable **PostgreSQL 17 Alpine**, Python 3.14 (not production carrier capacity):

| Benchmark | Method | Measured Result | Notes |
|---|---|---|---|
| Doctor search cache lookup | `appointment_desk_audit` (offline) | `0.317 ms` avg | In-memory cached lookup |
| `/api/platform/v1/operations/overview` × 30 | `test_phase25_26_28.py` (PG 17) | `p50=22.33 ms`, `p95=28.72 ms`, `p99=31.4 ms` | Includes DB ping + job/alert counts |
| Backup (`pg_dump`) | `scripts/backup_restore_check.py` | `278.4 ms` (`505,639` bytes) | Fresh schema + synthetic row set |
| Restore (`psql`) | `scripts/backup_restore_check.py` | `2,532.3 ms` | Exact row-count & revision `0022` parity |
| Live Gemini audible latency & barge-in | — | **UNVERIFIED (`PROVIDER_BLOCKED`)** | No live paid Gemini calls run |
