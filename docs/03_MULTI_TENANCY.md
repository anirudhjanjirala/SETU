# 03 · Tenant isolation design

## Phase 3 implementation

Workspace selection still goes through Phase 2 authorize. All 17 CRM tables require matching app.tenant_id for reads and writes. Composite workspace keys constrain links. CRM.query applies branch grants before lookup, search, duplicate checks, timeline and export. Owner and Admin see all branches. Other roles see shared records and explicitly granted branches. Branch-specific targets require the same child branch. RLS is workspace-level, with branch checks in the API.

[Phase 3 completion report](PHASE_3_COMPLETION.md)


## Implemented in Phase 2

The authenticated session resolves a user. Session and tenant scope are transaction-local PostgreSQL settings. A SELECT-only policy permits initial membership discovery for that user when tenant scope is empty. The URL chooses one workspace. Active membership, active workspace and the database role map govern each protected request. Workspace creation assigns a fresh UUID and initial Owner in one transaction.

Owner and Admin have workspace-wide branch access. Other roles need a branch_grants row matching both workspace and user. Membership changes replace grants and deactivation removes them. The runtime role has no permission to change platform assignments. Five tables use forced RLS. These policies trust the API to set scope correctly. A direct database client with runtime credentials can change session settings. The remaining design below covers later phases.

A business is one tenant. A user is global and may have several active memberships. A branch is subordinate, never a tenant selector. Each employee, contact, document, appointment, message, session, media asset, invoice and connector belongs to exactly one tenant. Templates and plans have global definitions and tenant-specific installations.

## Request lifecycle

1. Authenticate subject and audience. Resolve selected workspace against active membership, business status, assigned branches, action grants, object visibility and plan. Treat URL, header and UI state as selectors only. On switch clear cached pages, subscriptions and pending forms. Issue a new short-lived voice ticket bound to membership, workspace, branch, employee version and direction.
2. Begin transaction, set transaction-local tenant context from the verified result and use tenant-filtered repositories. PostgreSQL policies apply USING and WITH CHECK to every owned table. Compare tenant_id with nullif(current_setting('app.tenant_id',true),'')::uuid. Missing context denies access. Enable and force RLS. Runtime roles must not own tables or bypass policies. Separate migration role. Test reuse of the same pooled connection after success, cancellation and rollback. [PostgreSQL policy semantics](https://www.postgresql.org/docs/current/ddl-rowsecurity.html).
3. RLS limits rows. Application rules additionally govern branch sharing, fields, purpose, action, consent and entitlements. Composite foreign keys prevent linking another workspace. No shared mutable tenant global. For inbound numbers resolve verified provider account and active assignment to a constrained business service principal. Reject unknown mappings.
4. Revalidate membership on socket actions, job dispatch and downloads. Revoke sessions when membership changes. Persist job tenant, initiating actor, policy revision, event ID and target reference. Workers reload permissions. Cache keys include environment, tenant, branch, audience and revision. Cache misses reauthorize.
5. Partition media prefixes and enforce manifest access before issuing expiring read links. Vector chunks inherit document ACL. Search, counts, exports, reports and customer memory use the same scope. Bind integration secrets, webhook subscriptions, usage and wallet entries to tenant and connection. Platform dashboards aggregate approved counters only.

## Support exception

Separate platform identity requests a grant for one case, business, resource set, purpose and expiry. Require independent approval and workspace authorization for content. Default to masked metadata. Separate playback from transcript read. No export or write by default. Record grant, accesses, denials and revocation. End sessions on expiry. Never disable RLS for support.

## Phase 5–6 employee and knowledge isolation

Revision `0004` adds four workspace-keyed tables: `ai_employees`, `ai_employee_versions`, `ai_knowledge_sources` and `ai_employee_knowledge`. All require `app.tenant_id` through forced RLS and are owned by the migration role, not `voice_runtime`. Composite foreign keys tie employee creator, source creator, branch, version and employee/source links back to the same workspace. The runtime role has no UPDATE/DELETE grant on immutable version rows; a database trigger rejects those mutations even for a table owner. The current release pointer has a deferred composite FK that cannot point to another employee's release.

Business API requests require existing `agents.manage`; employee, knowledge and call branch scope is checked through existing membership and `branch_grants`. `AgentCallContext.pin` resolves a published release once. Tool calls use the pinned version and recheck session, workspace, branch, CRM permission and record scope. Pausing/archiving blocks new sessions; active calls retain their release. Disabling or unassigning knowledge revokes its tool retrieval. Tests exercise tenant visibility and rejected cross-tenant inserts using the restricted runtime role.

## Phase 7 call admission

Authenticated `/agents/calls/start` validates current membership, employee visibility, branch and immutable release, then issues a 60-second durable single-use ticket bound to the login-session digest, workspace, branch, employee, version and direction. `/ws` consumes it once and revalidates login session, active membership/workspace, employee state, version ownership and branch before creating Gemini configuration. Each tool call opens a new transaction, sets `app.user_id` and `app.tenant_id`, and rebuilds `Access`; branch grants and CRM permissions are checked again. The browser cannot supply prompt, tool list or knowledge ownership.

Phase 8 employee calls use durable `employee_call_tickets` bound to the login session, user, workspace, branch, employee and immutable version. The random bearer is returned only at issuance; its digest is stored. `/ws` receives it in the first JSON frame, and a conditional PostgreSQL update consumes it once across workers. A narrow RLS bearer policy can see only the exact digest row before tenant identity is resolved; the transaction then sets verified user and workspace context. All call records, consent events, action approvals and handoffs have forced workspace RLS and composite workspace foreign keys. The application role remains unprivileged and cannot bypass RLS.

Employee-call metadata lives in `employee_call_records`, not workspace JSON logs. Audio files use a workspace UUID subdirectory under `data/employee-calls`; recordings and transcripts are available only after per-call recording consent plus workspace policy, with branch and recording permission checks. This local file store is not PostgreSQL RLS or managed encrypted object storage. Retention removal currently runs only when an authorised operator calls the cleanup endpoint. CRM reads require staff-attested customer identity, purpose disclosure and CRM access consent; CRM writes require the same plus a pending action approval bound to the exact arguments. Identity/consent attestation is not caller verification. Recording consent is fixed at admission, and in-call withdrawal is not supported by this prototype. The legacy Sravani local route remains available only in explicit local development; PostgreSQL mode has no legacy fallback.

## Phase 9–10 tenant-owned telephony and campaign records

Migration `0006` adds forced-RLS tables for business phone numbers, contact calling preferences, call attempts, provider callback receipts, campaigns, campaign recipients and instant-lead receipts. Composite workspace foreign keys constrain employee releases, branches, memberships, CRM contacts/leads and calls to their owning workspace. APIs derive workspace access from membership; callback routes require a signed body and resolve numbers inside the signed workspace; instant-lead routes use a campaign-scoped secret digest. The worker sets user and tenant transaction context and checks active membership and `campaigns.execute` using the ordinary `voice_runtime` role. PostgreSQL forced RLS was exercised by the Phase 9–10 disposable database tests. No hosted provider or worker has been enabled.
