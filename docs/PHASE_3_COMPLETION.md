# Phase 3 · Universal CRM backend

## Running the backend

Use the [Phase 2 setup](PHASE_2_COMPLETION.md) with PostgreSQL and separate migration and voice_runtime logins. Apply revision 0002 using the migration principal before starting the API. Only disposable test databases were upgraded in this phase.

~~~powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8000
~~~

Set DATABASE_MODE=postgres and DATABASE_URL in the application process. Authenticate with the existing session cookie. Send X-Workspace-Request with value 1 for writes. CRM endpoints share the prefix /api/v1/workspaces/{workspace_id}/crm. The workspace GET returns crm_permissions alongside the original permissions.

## API guide

For each writable collection POST a JSON object, GET the list or /{id}, PATCH /{id} with changed fields, and DELETE /{id} to archive. Responses contain the saved row or an array of rows. IDs are UUIDs. The server derives workspace, ID, timestamps and archive status. Missing or inaccessible records return 404, denied permissions 403, validation failures 422 and conflicting positions or keys 409. Branch ownership is optional at creation and fixed thereafter. Omit branch_id for shared records. A branch-specific parent requires the same branch on the child.

|Collection|Create fields and semantics|
|---|---|
|companies|name, optional website and custom|
|contacts|name, optional company_id, phone, email, preference and custom|
|leads|name, contact_id, optional source, status and custom. Status starts new and accepts qualified, converted or lost|
|deals|name, contact_id, pipeline_id, stage_id, nonnegative value and three uppercase currency letters. Optional expected_close, assignee_id, lost_reason and custom|
|pipelines|name and optional description|
|stages|name, pipeline_id, nonnegative position, category open/won/lost, status active/inactive|
|notes|contact_id and body|
|tasks and follow-ups|contact_id, name, timezone-aware due_at, optional assignee_id and status open/done/cancelled|
|tags and contact-tags|Create a tag by name. Link contact_id and tag_id. Archive a link to remove it|
|objects|key, name and plural|
|fields|entity, key, label, kind, optional choices, required, rules and position|
|records|object_id, name, custom and optional contact_id, company_id or deal_id relationships|
|sources|Append-only contact_id, external_id UUID and kind call/message/appointment. Requires configuration permission and calls.read for call references|
|activities|Read-only event stream populated by server actions|

GET lists accept limit 1–200, offset 0–10000000, archived, q, sort and descending. Supported sort keys depend on the collection and include created_at, updated_at, name, position, due_at and value. Filter by branch_id, contact_id, stage_id, pipeline_id, object_id, status or entity where present. Stable ID breaks ties. Archived rows remain directly readable with authorization. Hard deletes are outside the API.

POST /pipelines/defaults creates one shared Sales pipeline with Open, Won and Lost stages only when no shared pipeline exists. Repeating the request returns the existing shared pipeline. Move deals by PATCH with stage_id. Stages must be active, in the same pipeline and visible in the selected branch. Supply lost_reason on loss. Reopen a closed deal before changing its outcome. Active dependencies block archiving a used stage, pipeline or object. Positions are unique within a pipeline, including archived rows. Use an unused position to reorder.

GET /contacts/{id}/timeline returns newest first with limit and offset. Events link notes, tasks, follow-ups, source references, assignment changes, stage transitions and preference updates. Call events require calls.read. Source identifiers are opaque references registered by an authorized operator. The API validates the CRM contact and branch and never dereferences a legacy file or external provider. External source existence and authorization must be resolved by a future connector before returning content.

## Definitions and examples

GET /terminology returns defaults overlaid with saved labels. PATCH a partial mapping such as {"contacts":"Patients","appointments":"Consultations"}. Keys and permission checks remain stable. The four entries in [crm_examples.json](../config/crm_examples.json) are opt-in examples. For each, PATCH terminology, POST object to /objects, field to /fields and pipeline to /pipelines. POST each stage to /stages with the returned pipeline_id. Create a /records row with the resulting object_id and a custom.detail value. The integration test performs this sequence for healthcare, real estate, education and construction.

A field entity is contacts, companies, leads, deals or an existing custom object key. Keys start with a lowercase ASCII letter, allow digits and underscores, and have a 48-character limit. Up to 100 active objects per workspace and 100 active fields per entity. Use a new key for incompatible definitions. PATCH supports field label and position. Archive retires a key while retaining existing values. Required fields apply on the next validated write. No retroactive backfill occurs.

~~~json
{"entity":"contacts","key":"priority","kind":"single_select","label":"Priority","choices":["Standard","Urgent"],"required":true,"position":1}
~~~

POST a contact with {"name":"Sample","custom":{"priority":"Standard"}}. Custom updates merge by key. Set an optional value to null to clear it. Supported kinds are text, long_text, integer, decimal, currency, boolean, date, datetime, single_select, multi_select, phone, email and url. Text rules use min_length and max_length. Numeric rules use minimum and maximum. Decimal values use exact strings in storage. Currency takes {"amount":"12.50","currency":"INR"}. Datetimes require a timezone. Arbitrary JSON fields are excluded. Only validated extensions and definition metadata use JSONB.

## Duplicate checks and transfer

POST /contacts/duplicates with email or phone for up to 20 visible matching IDs. Emails use case folding. Phones compare digit sequences without country inference. Matches are advisory. No automatic merge occurs.

POST /contacts/import with a JSON payload such as

~~~json
{"csv_text":"action,customer,priority\ncreate,Sample,Standard","mapping":{"action":"action","customer":"name","priority":"custom.priority"},"dry_run":true}
~~~

Supply every header exactly once. Map action to create or update on every row. Updates require id. Optional columns are branch_id, name, phone, email, company_id, preference and custom.<key>. Blank cells are omitted. Integer, boolean, currency and multi-select cells use JSON syntax. Up to 500 rows and one million characters per request. Each row uses normal authorization and validation inside a savepoint. Dry runs roll back the batch including audit entries. Preview IDs are temporary. A commit requires dry_run=false and zero row errors. Review possible_matches before committing. Explicit creates may create duplicates. GET /contacts/export returns CSV with id, name, email and phone, formula-prefix protection and optional branch filter. Page with limit and offset.

## Permissions and data safety

|Role|Read|Write|Archive|Fields, objects and labels|Pipelines|Export|
|---|---|---|---|---|---|---|
|Owner and Admin|Yes|Yes|Yes|Yes|Yes|Yes|
|Manager|Yes|Yes|Yes|No|Yes|No|
|Member|Yes|Yes|No|No|No|No|
|Viewer|Yes|No|No|No|No|No|

Revision 0002 creates 17 tables, composite workspace references, indexes, six permission entries and forced RLS policies. Each table has created_at, updated_at, archived and a workspace/id key. Role defaults are in the migration. Branch access uses Phase 2 grants at the service layer. Audit events record actor, record ID and change type. Stage changes include previous and next stage IDs. The migration leaves legacy files outside the database. Downgrade to 0001 drops CRM data and its grants. Use only on disposable databases or with an approved recovery plan.

## Verification and scope

- All 12 methods in tests/test_phase3.py passed on disposable PostgreSQL 17, including the four Phase 2 tests. The original Phase 2 command also passed independently. All 17 tables had active RLS for voice_runtime. Cross-workspace SELECT, UPDATE and DELETE matched zero rows. INSERT returned SQLSTATE 42501. Tests temporarily granted DELETE and activity UPDATE in the disposable cluster to evaluate policies beyond the normal grants, then revoked them.
- A second database preserved a Phase 2 workspace through upgrade, downgrade and re-upgrade. Tests exercised four fixtures, all 13 custom types, invalid keys and values, branch filtering, permissions, relationship rejection, timeline, stage transitions, duplicate detection, import rollback and export.
- All eight offline suites passed. 43 Python files parsed and both JS syntax checks passed. The local Uvicorn command returned 200 for /, /api/config and /health. Public config and both Gemini session fingerprints matched Phase 1. The default remains te-in-csagent-5.
- New implementation files are server/crm.py, crm_models.py, crm_service.py, crm_validation.py, crm_csv.py, migrations/versions/0002_crm.py, config/crm_examples.json and tests/test_phase3.py. Existing wiring changed in server/main.py, server/database.py, server/workspaces.py and migrations/env.py.

## Limits and Phase 4

RLS trusts server-set session context. Branch filtering is application-enforced. The tests establish the covered database and HTTP behavior on disposable fixtures. Concurrent load, production deployment, legacy record migration, live audio and external connector access remain unverified. Custom relationships currently target contacts, companies and deals. Archived keys and positions remain reserved. The CRM backend has no user interface.

Phase 4 should bind versioned AI employee configurations and approved CRM actions to authenticated workspace and branch grants. Start with read-only synthetic browser replay, then add confirmation, deduplication and audit for permitted writes.
