# 02 · Master architecture proposal

Keep the existing Python async stack. Split responsibilities currently combined in main.py into modules in one repository and one transactional PostgreSQL application. Introduce process boundaries where audio deadlines differ from batch work.

~~~mermaid
flowchart LR
  B[Business UI] --> A[Workspace API]
  P[Platform UI] --> X[Operator API]
  A --> D[(PostgreSQL)]
  X --> D
  C[Browser or phone adapter] <--> V[Voice session]
  V <--> G[Gemini Live adapter]
  V --> T[Authorized domain commands]
  A --> T
  T --> D
  D --> O[Outbox poller]
  O --> W[Jobs and connectors]
  W --> S[Private objects]
  V --> S
  V --> R[(Redis leases)]
~~~

## Decisions and contracts

1. Two Next.js React TypeScript entry points with independent sessions and layouts. Tailwind and shadcn/ui primitives for original accessible controls, TanStack Table for server-paged CRM views, lazy React Flow for workflows. Keep the worklet as a static browser asset outside React rendering. Leave legacy / and /ws intact during parity. Use /api/v1/workspaces/{id} and /api/platform/v1 with separate authentication dependencies and response models.
2. FastAPI modules own identity, tenant settings, CRM, catalog, calendar, employee releases, knowledge, calls, inbox, workflows, billing and platform operations. Commands take verified context, typed payload, expected revision and idempotency key. Return stable error code, retry eligibility and trace ID. Other modules invoke services instead of editing tables.
3. SQLAlchemy async unit of work plus Alembic. Commit action, audit and outbox together. Return confirmation after commit. Jobs claim outbox rows with leases, deduplicate event IDs, retry with jitter and park failures. Redis later handles rate limits, capacity and ephemeral presence. Database remains authoritative after cache loss.
4. Voice session owns socket, bounded audio queues and cancellation. Keep media off job queues. Tool calls use short independent transactions. Never hold a connection across speech. Isolate FFmpeg, indexing, webhooks and imports in workers. Move voice to independent processes when measured loop lag, memory or deploy drains affect calls. Pin sessions, drain before restart and resume only with valid state.
5. Persist private media via streaming uploads and asset manifests. Retrieval filters by tenant, branch, publication and ACL before ranking. Add pgvector only after lexical baseline demonstrates missed semantic matches. No local inference requirement.
6. Correlate request, call, tool and event IDs without raw content. Provider failures degrade to explicit retry or human task. Keep billing and permission checks authoritative during outages. Version API envelopes and feature flags. No independent microservices until profiling shows a separate scaling or failure boundary.
