# 07 · Universal CRM proposal

## Phase 3 implementation

The backend now implements typed core collections, dynamic fields and records, label overrides, pipelines, timeline events, branch-aware duplicate checks and contact CSV. See the linked report for route examples, permission matrix, constraints and known limits. Industry examples are opt-in JSON fixtures. The following design also contains future work, including merge, advanced relationships and workflow automation.

[Phase 3 completion report](PHASE_3_COMPLETION.md)


Use the entity registry in [04](04_DATABASE_DESIGN.md). Contacts, companies, leads, deals, activities and bookings have typed relational fields. Custom records use the same owner, branch, visibility, revision, search and timeline machinery. Labels are localized metadata indexed by immutable API key.

|Template|Contact|Product or service|Resource|Appointment|Extra relationship|
|---|---|---|---|---|---|
|Hospital|Patient|Specialty|Doctor|Consultation|Patient to referral|
|Real estate|Buyer|Property|Advisor|Site Visit|Buyer interested in unit|
|Construction|Client|Project|Engineer|Inspection|Project contains milestones|
|Education|Student|Course|Counsellor|Counselling|Student applies to course|

## Configuration lifecycle

Admin defines a type, singular/plural labels, field order, lookup targets, classification and role visibility. Field definitions support bounded text, decimal with unit, money, dates, enums, boolean and references. Validate JSONB extras against published definitions on API, import, workflow and AI writes. Reject unknown keys. Use typed edges for references, enforce endpoint types and uniqueness for one-to-one links. Disallow cycles for hierarchy links. Never evaluate tenant code.

Preview schema changes against existing records. Rename labels without changing stored keys. For incompatible changes create a new field, map values, report rejects and retain old data until reviewed. Template upgrades compare installed base, local overrides and proposed defaults. Conflicts require owner resolution.

## Customer lifecycle

Normalize contact points with source and verification state. Flag candidate duplicates within the workspace. Shared family phones must not cause automatic merges. Show conflicting fields and relationships, merge transactionally with survivor map and audit. Preserve restrictive consent until reviewed. Never infer consent from import.

Qualify a lead once with conversion key. Link or create contact, company and deal, copy source attribution and preserve history. Validate pipeline transition permissions and required values. Save stage history, activity and follow-up event atomically. A lost deal requires a reason. Reopening retains history.

Customer 360 reads notes, tasks, preferences, consent evidence, calls, messages, tickets, appointments and commerce via cursor timeline. Filter before pagination and counting. Mask sensitive fields in search, exports and copilot. Track reminder timezone and cancellation.

## Validation

Install healthcare and construction/real estate concurrently. Configure Project → Unit, buyer interests and engineer visits solely via metadata. An inspection blocks competing resource use. Rename Site Visit without breaking an API client. Confirm no hospital greeting, fee or doctor tool appears in that tenant.
# Phase 4 user interface mapping

The `/app` client calls the Phase 3 `/api/v1/workspaces/{workspace_id}/crm` routes. It renders contacts, companies, leads, deals, pipelines/stages, tasks, notes, follow-ups, terminology, custom fields, contact timelines and contact CSV import/export. It does not reimplement CRM persistence or ownership. Workspace IDs are selected in the UI, then membership is revalidated on every API request.

Phase 4.1 closes the supported API gaps. `Lead` now has relational `priority` and nullable `assignee_id`, with `low|normal|high|urgent` validation, active workspace membership and branch checks. Migration 0003 adds the columns, composite assignee FK and filter index. Existing CRM RLS on the lead table applies unchanged.

Contact listings accept `tag_id`; contact export accepts `tag_id`, `q`, `branch_id`, `offset` and `limit`. Leads, deals, tasks and follow-ups accept `assignee_id`. Unsupported collection/filter combinations return 422. Foreign or invisible tag IDs return 404, and inactive or non-member assignees do not expose another workspace's membership.

`GET /overview` returns authorized counts for contacts, open leads, active deals, open tasks and due follow-ups, plus currency-separated open pipeline totals and recent activity. Optional `branch_id` is rechecked with the existing branch authorization rules. Generic list APIs still return a page without a total count.

## Phases 5–6 AI employee CRM boundary

Employee tools call the existing `CRM` service inside an already authenticated workspace transaction. Supported tool IDs are customer search/profile/history, create-or-update open lead, add note, create follow-up and source-cited knowledge search. Every tool is checked against the immutable employee release allowlist; CRM writes also require trusted per-call write consent and explicit caller confirmation. Customer IDs in model arguments are accepted only when they match the verified call context. Workspace and branch ownership are rechecked before access; CRM composite foreign keys and RLS remain authoritative.

The employee configuration contains mandatory caller confirmation for all CRM write tools. Per-call action results avoid repeating a CRM write while the same in-memory call context exists; this is not durable across reconnect or process restart. No product/service catalogue or authoritative appointments/resources table exists in the current CRM schema. Consequently there are no catalogue, availability, appointment request or booking tools. Existing hospital demo bookings are not imported into CRM and are never represented as live reservations.

Timeline endpoints now share `/{kind}/{row_id}/timeline` for contacts, companies, leads and deals. Contact history uses direct contact activity. Company history aggregates activities for contacts currently linked to that company. Lead history returns lead-specific events and the linked contact's history. Deal history returns events attached to that deal, including stage and ownership changes. Each query uses the CRM authorized context, branch visibility and call-history filtering. Cross-tenant IDs return 404. See the [Phase 4 completion report](PHASE_4_COMPLETION.md) for verification and limits.

## Telephony phone-value boundary

New CRM phone input preserves an explicitly supplied leading `+` so outbound calling can validate E.164 without guessing a country code. Duplicate matching compares digits after stripping punctuation and a leading plus. Existing phone values normalized to digits by earlier versions remain unchanged and are not safe to dial until a user explicitly corrects them to an international format. Telephony APIs still reject non-E.164 values.


## Phase 16 operations integration

Appointments link directly to `crm_contacts` via composite `(workspace_id, contact_id)` foreign keys and emit `appointment_confirmed`, `appointment_rescheduled`, and `appointment_cancelled` entries into `crm_activities`. Existing CRM tables are reused without duplication. See [Universal Booking Engine](UNIVERSAL_BOOKING_ENGINE.md).
