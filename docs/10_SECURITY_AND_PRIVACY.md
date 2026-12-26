# 10 · Proposed privacy and access controls

## Phase 3 implementation

The existing cookie, request header and transaction dependencies guard CRM routes. CRM grants cover read, write, archive, configure, pipelines and export. Only Owner and Admin may export or change metadata. Denied branches are filtered before paging. Calls require calls.read. Source UUIDs remain opaque. No recording or message content is copied. CSV export uses four allowlisted fields. Batch preview and invalid imports roll back. Direct database credentials remain privileged relative to application-level branch rules.

[Phase 3 completion report](PHASE_3_COMPLETION.md)


## Phase 2 controls and limits

Argon2id hashes protect credentials. A random opaque cookie scoped to /api uses HttpOnly, SameSite Strict and Secure in production. Session digests expire after eight hours. Login rotates the presented session, logout revokes it, and each request checks account activation. State changes require X-Workspace-Request set to 1. Keep the API same-origin. Validation and SQL errors return generic messages. Runtime credentials stay in environment configuration.

The local verifier implements IdentityProvider. For production validate OIDC through an established client, map issuer and subject to User, and retain server-side membership checks. Separate staff authentication, MFA, throttling, email verification, recovery and session cleanup remain open. Account activation and staff assignment require a privileged operator. Platform access has its own database permission and audit trail. No platform content access is implemented. See [Phase 2](PHASE_2_COMPLETION.md).

Current prototype uses local media, dotenv and server-side provider access. A browser mic grant does not establish recording or outreach permission. Keep the legacy listener local. Do not put its unrestricted routes behind the new public hostname.

## Control points

- Authenticate business users via managed identity or established OIDC implementation. Use short sessions, secure HTTP-only cookies, CSRF protection for writes, verified websocket origins and single-use connection tickets. Require stronger verification for exports, billing changes and grants. Separate staff audience, MFA, roles and session expiry. Apply [tenant rules](03_MULTI_TENANCY.md) on every resource.
- Classify identity and contact data as restricted. Treat voice, transcripts, health context and customer memory as sensitive. Store provider credentials via secret references with per-connection scopes and rotation. Use encrypted transport, managed storage encryption and separate backup access. Redact logs before export. Never log raw prompts, provider credentials or media links in operational telemetry.
- Record purpose, channel, notice revision, evidence, timestamp, withdrawal and expiry. Evaluate before campaign enqueue and dispatch. Explain AI identity and processing before sensitive collection. Keep recording off until permitted. Offer an approved alternative if declined. Restrict third-party processing to approved purposes and providers.
- Version retention by data class and tenant. Require approved windows before launch. On expiry remove primary object, transcripts, derived chunks, summaries, caches and search references. Track failures to completion. Holds require named approver, scope and review date. Reapply deletion markers after restore. Keep only necessary billing and audit evidence under approved retention.
- Audit membership changes, publishing, sensitive reads, exports, tool decisions, refunds, grant creation and revocation. Include actor, effective tenant, purpose, resource, outcome and trace ID. Append to restricted storage outside ordinary edit permissions.
- Support starts with aggregate diagnostics. Require case-linked grant and independent approval for named content. Record playback separately and expire access immediately on case close. Maintain denial logs. Business owners cannot assign staff privileges.
- Before live rollout review vendor processing, regional storage, consent wording, outbound restrictions and retention with responsible business and privacy owners. This design does not establish regulatory compliance.

## Operational acceptance

Demonstrate withdrawn permission stops queued work, expired grants block repeat playback, erased content stays absent after restore and traces contain no customer content. On suspected disclosure suspend affected access, preserve limited audit evidence, identify scope, notify responsible operators and verify remediation before reopening.

## Phases 5–6 enforced controls and limits

New employee and knowledge endpoints reuse authenticated `Actor`, `Authorized`, workspace `agents.manage`, branch authorization and the request transaction. No AI employee record contains provider credentials. Tool IDs are validated against a fixed server allowlist and a published immutable version; model-provided workspace, branch and permission values are never used as authorization. Customer references must match a verified per-call context. CRM write tools require trusted consent booleans and confirmation bound to call ID, tool and argument digest. Customer corrections clear outstanding confirmations. Repeated same-call write invocations return the prior action result.

Published knowledge is snapshotted with source ID/version. Runtime knowledge search checks the source remains enabled and branch-visible before returning a cited excerpt. Upload payloads are capped at 1 MB, parsed as data, and validated as text/FAQ, CSV or JSON. PDF has an explicit unsupported state; no file is executed. The test playground requires explicit synthetic/authorised-data acknowledgement and performs no CRM writes or model/phone calls.

The in-memory call context is isolated per WebSocket, while the employee call record, admission, consent ledger and pending action approvals are durable tenant-scoped PostgreSQL rows. Human handoff is a request only, not a connected bridge. These are explicit boundaries rather than production privacy/compliance claims.

## Phase 7 live call safeguards and limits

PostgreSQL-mode calls require a 60-second one-use admission ticket issued by an authenticated workspace endpoint. The ticket binds the login session, member, workspace, branch, employee release and direction. WebSocket consumption checks session expiry/revocation, membership, active workspace and employee status. A conditional database update makes consumption atomic across workers. The socket URL does not contain the ticket. Provider credentials are never included in ticket payloads or call records.

Customer identity, purpose disclosure and CRM/recording consent are authenticated staff attestations. They do not independently prove who is on the call or capture the customer’s consent electronically. CRM access is checked against persisted call state on every tool invocation. CRM writes require staff confirmation of the exact pending action arguments. Recording consent is fixed at admission because the prototype cannot reliably stop capture mid-session; recording and transcript are off by default and require both workspace policy and per-call recording consent. Access requires `recordings.access` for media and `calls.read` for transcript, with tenant/branch filtering and no-store responses. Files are local filesystem content, not encrypted object storage. The manual retention endpoint deletes expired media/transcripts; there is no scheduled worker. Handoff stays unconnected without a provider.

## Phase 9–10 calling controls

The application stores provider IDs, call lifecycle metadata and a SHA-256 digest for each instant-lead webhook secret. Provider callbacks are authenticated with HMAC over workspace ID and raw payload using `TELEPHONY_CALLBACK_SECRET`, and callback event IDs are unique for idempotency. The mock adapter has no carrier credentials. Consent is currently an authorised staff-maintained workspace record; this does not independently prove customer consent and must be backed by the business's approved consent process. Opt-out callback events set suppression when a contact-linked call exists. Calling hours default to weekdays 09:00–18:00 in the configured IANA timezone. Call, number and campaign APIs enforce permissions, branch scope and tenant RLS.

The provider callback secret is currently one process-wide setting, not a per-tenant provider credential vault. A real provider integration must replace this with tenant/provider-scoped encrypted credentials, verify callback signing semantics, handle replay windows, and complete privacy/legal review before any live calling. Campaign “connected” is counted only for confirmed `media_connected`; mock calls never reach that state. Duration and usage estimates are reported only where persisted and otherwise remain unavailable.

Milestone security updates: `GET /api/v1/workspaces/{id}/members` enforces `members.manage` and denies Viewer and cross-tenant callers. `crm.search_customer` validates phone format and restricts E.164/digits matching to the authorized workspace and branch scope. Opt-out/refusal callbacks now persist suppression even without a prior preference row. The UI shows `instant_lead_secret` only once in memory inside a modal and clears it on close without writing it to browser storage or logs.
