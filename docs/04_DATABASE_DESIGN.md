# 04 · Proposed PostgreSQL model

## Phase 3 implementation

Revision 0002 adds crm_contacts, crm_companies, crm_leads, crm_deals, crm_pipelines, crm_stages, crm_notes, crm_tasks, crm_followups, crm_tags, crm_contact_tags, crm_sources, crm_activities, crm_labels, crm_objects, crm_fields and crm_records. All have a composite workspace/id primary key, created and updated timestamps and archive flag. Composite foreign keys restrict hard deletion. Deal stages reference the pipeline and stage together. Activities carry previous and next stage IDs. The registry uses per-entity tables with JSONB extensions and relational definitions. Downgrade removes CRM tables and CRM grants only.

[Phase 3 completion report](PHASE_3_COMPLETION.md)


## Implemented schema at revision 0001

SQLAlchemy models and the Alembic revision cover users, login_sessions, workspaces, memberships, branches, branch_grants, roles, permissions, role_permissions, platform_roles, platform_staff, identity_audit and workspace_audit. Workspace IDs are UUIDs. Memberships use a workspace/user key and one current role. Branches use a workspace/branch key. Both keys constrain grants. Workspace audit rows have their own UUID and required workspace reference. Global and workspace audit records use timezone-aware timestamps. Session expiry uses epoch seconds.

The runtime login receives explicit privileges, including insert-only audit access. Platform roles and permission definitions are read-only to the runtime. Workspaces, memberships, branches, branch_grants and workspace_audit have forced row policies. Other entities and revision metadata below remain prospective.

Logical design only. Each named collection below maps to its own table unless described as a view. Global users, businesses, platform principals, provider catalog, plans and template definitions use UUID primary keys. Every owned table carries non-null tenant_id referencing businesses, UUID id, created_at and updated_at timestamptz, revision bigint and unique (tenant_id,id). All owned references include tenant_id on both sides. Scope every unique constraint below to tenant unless global. Use UTC instants and IANA timezone for local rules, integer minor units plus currency for money, decimal for metered quantities.

|Area|Relations and principal columns|Invariant or access path|
|---|---|---|
|Identity|users(issuer,subject), businesses(slug,status,timezone), memberships(user_id,status), roles, role_permissions, membership_roles, branch_grants|Global unique issuer plus subject and slug. One membership per user and business. Index user_id,status|
|Organization|branches(name,timezone), departments(branch_id,name), employees(membership_id?,department_id), hours(resource_id,weekday,start,end), exceptions|Unique department per branch and name. Staff may have no login|
|CRM|entities(type_id,owner_id,branch_id,extras JSONB), contacts(entity_id,name), contact_points(contact_id,kind,normalized,verified_at), companies, leads(source,status,contact_id), deals(company_id,stage_id,value,currency)|Subtype shares entity key. Index normalized lookup and owner/status. Shared phones allowed|
|Configuration|object_types(key,label,version), field_defs(type_id,key,kind,rules,classification), relation_defs(from_type,to_type,cardinality), edges(def_id,source,target), template_installs(version,overrides)|Unique stable keys and edge triples. Validate endpoints and cardinality transactionally|
|Sales|pipelines, stages(pipeline_id,position), stage_history(deal_id,from_id,to_id,actor), activities(entity_id,kind,at), notes, tasks(assignee,due_at,status), preferences, consents(contact_id,channel,purpose,state,evidence,at)|Unique pipeline position. Composite stage FK. Timeline index entity_id,at,id. Partial open task index|
|Catalog|products(sku,kind,price), services(duration), resources(branch_id,capacity), resource_units, availability, booking_drafts(payload_hash,expires_at), bookings(unit_id,contact_id,period,status,source,external_ref), confirmations, followups|Unique SKU, positive capacity, half-open tstzrange with finite increasing bounds. GiST exclusion on tenant/unit equality and active range overlap using btree_gist. Lock capacity allocation|
|Commerce|quotes, orders, invoices(contact_id,status,total,currency), line_items(document_id,quantity,price_snapshot), payments(invoice_id,provider_ref), refunds(payment_id,amount)|Shared document parent for line references. Immutable issued totals. Unique provider account plus external ID|
|AI|agents, agent_versions(agent_id,number,config,checksum), releases(agent_id,version_id), tool_grants, knowledge_docs(acl,revision), chunks(doc_id,ordinal,text,embedding,model)|Unique version number and chunk ordinal per revision. GIN full text, optional per-model vector index|
|Communications|campaigns, recipients(campaign_id,contact_id,attempt), calls(agent_version_id,direction,state,provider_ref), turns(call_id,seq,language,asset_id), assets(object_key,digest,retention_until), threads, messages, tickets|Unique call sequence and provider event. Index branch/time and retention deadline|
|Automation|workflow_versions(graph), runs(trigger_id,version_id), steps(run_id,node_id,attempt), connections(secret_ref), webhook_endpoints, receipts, outbox(available_at,lease_until), jobs, notifications|Unique trigger/version and delivery key. Partial pending index on available_at|
|Platform economics|subscriptions(plan_version,status), entitlements, wallets(currency), ledger_entries(transaction_id,account,delta), holds, usage(call_id,metric,quantity,rate_version), provider_costs|Balance each transaction per currency. Unique source event. No floating balances. Reversals append entries|
|Control|platform_roles, staff_assignments, number_inventory, assignments, support_grants, audit_events, flags, report_defs, daily_rollups|Global number has one active assignment. Tenant grant includes scope, approver and expiry. Append-only audit indexed by actor and time|

~~~mermaid
erDiagram
 USER ||--o{ MEMBERSHIP : joins
 BUSINESS ||--o{ MEMBERSHIP : authorizes
 BUSINESS ||--o{ BRANCH : contains
 BRANCH ||--o{ RESOURCE : owns
 CONTACT ||--o{ BOOKING : requests
 RESOURCE ||--o{ BOOKING : schedules
 AGENT_VERSION ||--o{ CALL : handles
 CALL ||--o{ TURN : includes
~~~

Use tenant-leading B-tree indexes for filtered reads. Add expression indexes only for measured custom filters. Review query plans with uneven tenants. Import through staging and legacy_map(source,kind,legacy_id,new_id,digest) with unique source identity. Expand with nullable columns, backfill in batches, validate ownership, then enforce constraints. Never drop originals during cutover. See [migration](11_MIGRATION_PLAN.md).


## Revisions 0012–0013 (Phases 17–18)

- **`0012_voice_intelligence.py`:** `voice_registry` (global read-only reference seeded with `gemini_live`/`te-in-csagent-5`), `voice_favourites`, `employee_voice_profiles`, `pronunciation_entries`, `customer_memory_entries`, `voice_latency_metrics` (append-only `SELECT, INSERT`), `voice_test_scenarios`. Forced RLS + `platform_read` on all 6 tenant tables.
- **`0013_workflow_automation.py`:** `wf_definitions`, `wf_versions` (immutable `SELECT, INSERT` only), `wf_runs`, `wf_node_executions`, `wf_jobs` (partial index `ix_wf_jobs_poll`), `wf_approvals`, `wf_events`. Forced RLS + `platform_read` on all 7 tables.
- `server/database.py` updated to require revision `0013` and verify forced RLS on all 13 new tenant tables.
- Verified reversible downgrade/upgrade path: `0013 → 0011 → 0013`.
