# Communication Architecture (Phase 19, Revision 0015)

## Overview

Unified, tenant-isolated omnichannel communication backbone serving `/app/inbox` and `/app/communications/*` across WhatsApp, SMS, Email, Voice, Webchat, and internal notes.

## Database Tables (`migrations/versions/0015_omnichannel_communication.py`)

All 8 tables enforce `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, and narrow `platform_read` policies:
- `comm_channel_accounts` — Channel configurations with honest `connection_status` (`UNCONFIGURED`, `CONFIGURED`, `MOCK`, `SANDBOX`, `CONNECTED`, `DEGRADED`, `DISCONNECTED`, `PROVIDER_BLOCKED`).
- `comm_conversations` — Unified threads with 9 explicit ownership states (`UNASSIGNED`, `AI_ASSIGNED`, `AI_RESPONDING`, `HUMAN_REQUESTED`, `HUMAN_ASSIGNED`, `HUMAN_ACTIVE`, `WAITING_FOR_CUSTOMER`, `RESOLVED`, `CLOSED`) and monotonic `ai_generation` fencing counter.
- `comm_messages` — Separate internal `id` and external `provider_message_id`, unique `(workspace_id, idempotency_key)`, partial unique index on `(workspace_id, channel, provider_message_id)`, `is_simulated` flag, and sanitised HTML storage.
- `comm_delivery_events` — Append-only deduplicated callback receipts (`UNIQUE (workspace_id, message_id, event_key)`).
- `comm_templates` — Cross-channel templates with typed `{{variable}}` validation and approval status.
- `comm_scheduled_messages` — Queued outbound messages rechecking consent immediately before dispatch.
- `comm_preferences` — Independent per-channel, per-purpose consent records (`whatsapp`, `sms`, `email`, `voice`, `recording` × `transactional`, `promotional`, `all`).
- `comm_suppression_records` — Append-only opt-out audit log.

## AI / Human Ownership Fencing

When an operator transitions a conversation to `HUMAN_REQUESTED`, `HUMAN_ASSIGNED`, `HUMAN_ACTIVE`, `RESOLVED`, or `CLOSED`:
- `ai_generation` increments atomically.
- Outbound AI messages are rejected with `409 Conflict` both when ownership is human-controlled and when `ai_generation_id != current ai_generation`.

## Consent & Opt-Out Suppression

- Channel consent is independent across channels (voice consent never grants WhatsApp/SMS/email consent).
- Withdrawing consent immediately writes a `comm_suppression_records` row, flips queued `comm_scheduled_messages` on that channel/purpose to `suppressed`, and triggers `customer.opted_out` workflow events.
