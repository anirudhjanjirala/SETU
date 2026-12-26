# 09 · Integration boundaries

Proposed adapters use a tenant connection ID, scoped authorization, environment, capability set, credential reference, health and version. Each defines timeout, retry class, normalized error and reconciliation query. Start with fakes. Existing Gemini Live is the sole active remote speech dependency identified.

|Adapter|Inbound|Outbound and failure policy|
|---|---|---|
|SIP or telephony carrier|Resolve active number and provider session, negotiate codec and caller direction|Check permission, budget and capacity. Transcode to internal PCM. Track ringing, answer, transfer, hangup and final duration by leg. Reconcile unknown dial before retry|
|WhatsApp, SMS, email|Map verified sender account and external message ID to thread|Enforce channel preferences, template eligibility, quiet hours and opt-outs. Track delivery, bounce and reply|
|Calendar and scheduling|Sync changes using per-connection cursor and external revision|Select one authority. Hold slot, confirm, store remote ID and revision. On conflict refresh. Calendar mirror failure never creates a second appointment|
|Hospital system|Read approved roster, fees and availability|Require real create/read-back, reschedule and cancellation receipts. No local fallback in live mode|
|CRM and sheets|Map fields, identities, origin and cursor|Declare authority per field. Prevent loops by origin and revision. Quarantine conflicts and invalid rows|
|Payments|Verify event and match amount, currency, account and order|Hosted checkout, settlement, refund and reconciliation. No card details in prompts. Browser success alone cannot credit wallet|
|Knowledge and media|Stage private uploads, validate type, provenance and access|Extract text asynchronously, publish reviewed revisions and remove stale chunks. Issue temporary media access|
|Developer API|Versioned JSON, scoped client, cursor and request ID|Idempotency key plus payload digest for writes. Reject conflicting replay. Publish schema and deprecation window|

## Event contract

Example event appointment.confirmed.v1 carries event_id, tenant_id, aggregate_id, revision, occurred_at, correlation_id and minimal payload. Resolve inbound ownership from verified connection, never from payload alone. Persist unique receipt before acknowledgement. Outbox fanout signs deliveries per subscription, verifies destinations, records attempts and parks permanent failures. Replays retain original event ID. Ignore obsolete revisions and fetch current state on gaps.

Workflow graph supports trigger, condition, delay, approval and action nodes. Validate references, cap steps and reject unbounded cycles. Persist run cursor and next deadline. Recheck consent and spend after every wait. Instant lead call and bulk campaign share one eligibility and deduplication service. Stop pending attempts after conversion, withdrawal, suspension or cap exhaustion.

## Phase 9–10 telephony boundary

`server/telephony.py` defines a provider-neutral inbound event, outbound request, status, callback authentication, media connect, transfer and termination contract. `MockTelephonyProvider` is the only adapter. It returns synthetic queued call IDs, accepts no real audio, reports media and transfer unavailable, and is not production telephony. Any other `TELEPHONY_PROVIDER` value raises a safe provider-unavailable error.

Business numbers are workspace-owned in `business_phone_numbers` and start unverified and disabled. There is deliberately no application verification endpoint: a future adapter must verify number ownership and bind provider credentials before enabling directions. Signed provider callbacks include workspace scope and are idempotently stored. Outbound requests validate membership/permission, branch, published employee release, number mapping, E.164 contact data, staff-recorded voice consent, suppression and local calling hours. Explicit `+` is preserved for new CRM phone input; historical digits-only phone values remain ambiguous and are blocked from calls until corrected.

Phase 10 persists campaign definitions and recipients in PostgreSQL and uses row locks plus `SKIP LOCKED` for queue claims. `server.campaign_worker` is a polling entry point running under an active workspace member identity and normal RLS role; it is not a managed queue service. Instant-lead webhooks use a one-time campaign bearer secret whose digest is stored. The campaign API supports explicit contact IDs and tag segments; uploaded list storage is not implemented. The local mock can exercise queue states only.

Campaign callback retry behavior is conservative: busy and no-answer outcomes can retry within the configured attempt cap; provider failures require an explicit signed retryable marker and are blocked for invalid number, refusal, opt-out or consent-revoked categories. Unknown provider failure classifications are not automatically retried.

Opt-out and refusal callbacks now create a suppressed `ContactCallingPreference` record when none existed previously (blocking future outbound attempts). Repeated `instant_lead` webhooks for an existing campaign/contact with a new `Idempotency-Key` return `202` with `already_in_campaign: true` and `call_status: "already_queued"` instead of inserting a duplicate row; opted-out recipients return `409`. `GET /telephony/calls` derives `mock_provider` from the stored `provider` field (`row.provider == "mock"`).


## Phases 17–18 External Integration Status

- **Gemini Live Voice Preview / Voice Cloning:** `requires_provider` (no external preview API call fabricated).
- **SSML Phonemes / Hardware Pitch Control:** `unsupported`.
- **Workflow External Actions (`action.send_sms`, `action.send_whatsapp`, `action.send_email`, `action.initiate_call`):** `PROVIDER_BLOCKED` — executions stop honestly with `status: provider_blocked` until authorised credentials/sandboxes exist.
- **Telephony:** Remains `mock` only (`TELEPHONY_PROVIDER=mock`).
