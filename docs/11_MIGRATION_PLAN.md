# 11 · Migration runbook for future phases

## Phase 2 evidence and operator procedure

Revision 0001 was applied only to disposable PostgreSQL 17 containers. Follow [database setup](PHASE_2_COMPLETION.md) for a fresh database. Separate migration credentials from voice_runtime. Run Alembic before selecting postgres mode. Startup checks the revision and role and fails closed. Verify /health and the workspace test suite. Run the original development app in local mode for practice calls.

Preserve historical files in place. A failed upgrade requires database review and restoration from a verified snapshot. Downgrade drops the new identity tables and is only suitable for expendable fixtures. Downgrade and production restore have not been tested.

No cutover is authorized in Phase 0. Preserve the legacy process, storage paths and default voice until functional and listening parity are accepted. Use separate ports, directories, service identities and feature flags. Never run two writers against records.json.

|Step|Future action|Evidence and rollback|
|---|---|---|
|1 Baseline|Capture source revision, dependency manifest, public config and sanitized replay fixtures. Inventory ignored files separately. Take a consistent encrypted snapshot with ownership approval|Verify checksums and restore to isolated location. Originals stay authoritative|
|2 Introduce seams|Wrap business config, tools, record store, clock and Gemini transport behind interfaces defaulting to legacy implementation|Compare /, /api/config, /ws events and PCM frames. Disable wrappers on drift|
|3 Foundation|Create separate PostgreSQL schema through reviewed Alembic revisions. Provision test memberships and scoped service roles|Prove two-tenant isolation and rollback on disposable DB. No legacy writes|
|4 Template|Install empty healthcare metadata then private Yashoda branch, roster, vocabulary and Sravani release|Compare rendered prompts, VAD, tool schemas and voice. Repoint to legacy if mismatched|
|5 Stage knowledge|Import six JSON sections preserving source, nulls and verification flags. Map doctor identifiers by source ID or reviewed composite. Resolve aliases manually|Compare counts, unknown fields, routing and lookup results. Reject ambiguous merges|
|6 Stage records|Map old IDs, spoken references, IST slots, draft state, requests and replay keys. Classify historic bookings as simulation unless independently verified|Reconcile totals by status and resource, detect overlaps and orphan keys. Quarantine conflicts. Repeat import must create zero duplicates|
|7 Stage history|Pair JSON and MP3 by ID. Retain original bytes, hashes, language events and metrics schema. Mark missing counterparts and uncertain permission restricted|Verify byte counts, digest, ownership and restricted playback. Do not infer consent|
|8 Shadow|Replay sanitized reads with outbound actions disabled. Compare projected results. Validate construction and real estate in independent tenant|Zero cross-context results, identical verified actions. Discard shadow projections on failure|
|9 Cutover|Drain in-flight writes while serving calls, queue new write intents without claiming completion. Reconcile final delta and switch single writer under a lease|Observe canary, compare receipts and new writes. If rollback needed drain, reconcile SaaS-only commits into reviewed compatible journal, then restore writer. Keep read-only service if parity cannot be proven|
|10 Expand|Release by workspace and branch after operator sign-off. Keep legacy archives protected and restore drills scheduled|Rollback on wrong identity, lost records, duplicate actions, broken audio or leaked scope. No automatic deletion|

Import manifest records batch, source digest, owner, source key, destination key, transform version, disposition and reviewer. Never merge tenants by phone number. Unknown timezone or duplicate legacy IDs require review. No dual dispatch of calls, messages or payments.
