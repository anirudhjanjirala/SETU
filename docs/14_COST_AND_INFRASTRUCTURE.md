# 14 · Capacity and cost plan

## Windows development

Existing Python virtual environment, Uvicorn, browser, Node syntax checks and FFmpeg fit the current workflow. Keep Gemini mocked by default in future CI. No local model, GPU acceleration or new paid subscription required for planning. On 16 GB with shared Intel graphics, run one web dev server and one API first. Add PostgreSQL natively or in an optional constrained Docker profile. Enable Redis, object emulator and separate worker only for relevant tests. Avoid parallel frontend builds, encodes and bulk indexing. Measure free memory and paging before raising concurrency.

## Production topology

Initially one regional deployment near measured caller/provider paths. Terminate TLS at a WebSocket-capable ingress. Use versioned containers, managed or operated PostgreSQL with point-in-time recovery, private object storage, secrets service, outbox worker and optional Redis. Isolate production credentials from preview. Liveness checks process progress, readiness checks database, schema and admission capacity. Expose provider degradation separately. Drain sockets before rotation. Test restore of DB plus asset manifests in isolation and agree recovery time and loss limits before launch.

## Sizing model

At continuous mono PCM16, input 16,000 × 2 and output 24,000 × 2 yield 80,000 bytes/s combined payload per browser session, about 4.8 MB/min before overhead. Budget provider traffic separately. Ten minutes of both raw streams is about 48 MB before resampling, mixing and Python copies. Actual speech duty cycle and compressed storage differ. Current recorder buffers in memory. Bound call duration, stream chunks and cap concurrent encodes before scaling.

Admit the minimum capacity allowed by tenant plan, wallet, provider quota, carrier channels, network, memory headroom and measured CPU. Observe loop lag, queue age, audio underruns, reconnects, tool latency and durable write time. Split voice workers when batch isolation and bounded queues no longer meet measured objectives. Scale job consumers by oldest pending event.

## Economics

For each call sum input/output usage times effective rates, carrier leg charges including minimum increments, recording encode, stored GB-month, retrieval, egress and allocated compute. Track retries and failed attempts separately. Add messaging, number rental, support, monitoring and payment fees. Gross margin equals recognized revenue less direct costs divided by recognized revenue when positive. Wallet deposits are separate from earned revenue.

Reserve estimated spend before dispatch, reconcile actual usage to final receipts, release unused holds, alert on missing receipts and cap daily exposure. Compare low, typical and peak scenarios using observed minutes, concurrency and retention. No provider price, free tier or deployment budget assumed.

## Phase 13 implemented ledger foundation

Revision `0009` implements `subscription_plans`, `rate_versions`, `workspace_subscriptions`, `subscription_history`, `workspace_wallets` (`NUMERIC(18,4)`), immutable `wallet_ledger`, atomic `wallet_reservations`, and `usage_events`. Mock calls are always forced non-billable with `provider_cost_minor=None`. Granted/promo credits are explicitly excluded from recognized revenue; real payment settlement remains unavailable until a payment provider is integrated.
