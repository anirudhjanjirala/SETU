# SETU — Universal CRM Information & Database Schema

All **17 CRM tables** defined in [server/crm_models.py](file:///c:/Users/aniru/Desktop/TELECALLER%20AGENT/voice-agent/server/crm_models.py) enforce:
- **Composite primary key:** `(workspace_id, id)` on every table
- **Cross-tenant FK safety:** Every foreign key includes `workspace_id` with `ON DELETE RESTRICT`
- **Soft archive:** `archived BOOLEAN DEFAULT false` (records are never hard-deleted via standard API)
- **PostgreSQL Forced RLS:** Strictly scoped via `app.tenant_id` (`voice_runtime`, `NOBYPASSRLS`)
- **Pagination index:** `<table_name>_page (workspace_id, archived, created_at, id)` on every table
- **Branch scoping:** Optional `branch_id` FK referencing `branches (workspace_id, id)`

---

## Entity-Relationship Diagram (ER Diagram)

```mermaid
erDiagram
    workspaces ||--o{ branches : has
    workspaces ||--o{ crm_companies : owns
    workspaces ||--o{ crm_contacts : owns
    workspaces ||--o{ crm_pipelines : owns
    workspaces ||--o{ crm_objects : defines
    workspaces ||--o{ crm_labels : customizes

    crm_companies ||--o{ crm_contacts : employs
    crm_contacts ||--o{ crm_leads : generates
    crm_contacts ||--o{ crm_deals : associates
    crm_contacts ||--o{ crm_contact_tags : tagged
    crm_tags ||--o{ crm_contact_tags : applied
    crm_contacts ||--o{ crm_notes : has
    crm_contacts ||--o{ crm_tasks : has
    crm_contacts ||--o{ crm_followups : has
    crm_contacts ||--o{ crm_sources : linked_from
    crm_contacts ||--o{ crm_activities : timeline

    crm_pipelines ||--o{ crm_stages : contains
    crm_stages ||--o{ crm_deals : stage

    crm_objects ||--o{ crm_fields : schema
    crm_objects ||--o{ crm_records : instances
    crm_contacts ||--o{ crm_records : relates
    crm_companies ||--o{ crm_records : relates
    crm_deals ||--o{ crm_records : relates

    crm_leads ||--o{ crm_activities : lead_timeline
    crm_deals ||--o{ crm_activities : deal_events
    crm_notes ||--o{ crm_activities : logs
    crm_tasks ||--o{ crm_activities : logs
    crm_followups ||--o{ crm_activities : logs
```

---

## Shared Base Mixins

| Mixin | Columns |
|---|---|
| `Owned` | `workspace_id UUID PK`, `id UUID PK`, `created_at TIMESTAMPTZ`, `updated_at TIMESTAMPTZ`, `archived BOOLEAN` |
| `Scoped(Owned)` | Adds `branch_id UUID NULL` (FK → `branches`) |
| `Record(Scoped)` | Adds `name TEXT`, `custom JSONB` (custom field values) |
| `WorkItem(Scoped)` | Adds `contact_id UUID`, `name TEXT`, `due_at TIMESTAMPTZ`, `status TEXT`, `assignee_id UUID NULL` |

---

## All 17 CRM Tables

| Table | API `kind` | Key Columns (beyond base mixin) | Constraints / Indexes |
|---|---|---|---|
| `crm_companies` | `companies` | `Record` + `website TEXT NULL` | Branch FK |
| `crm_contacts` | `contacts` | `Record` + `company_id`, `phone`, `email`, `preference` | `contact_phone (workspace_id, phone)`, `contact_email (workspace_id, email)` |
| `crm_leads` | `leads` | `Record` + `contact_id`, `source`, `status`, `priority`, `assignee_id` | `lead_owner_status (workspace_id, assignee_id, status)` |
| `crm_pipelines` | `pipelines` | `Scoped` + `name`, `description` | Branch FK |
| `crm_stages` | `stages` | `Scoped` + `name`, `pipeline_id`, `position`, `category`, `status` | `UNIQUE(workspace_id, pipeline_id, position)`, `UNIQUE(workspace_id, pipeline_id, id)` |
| `crm_deals` | `deals` | `Record` + `contact_id`, `pipeline_id`, `stage_id`, `value NUMERIC(18,2)`, `currency`, `expected_close`, `assignee_id`, `lost_reason` | Composite stage FK `(workspace_id, pipeline_id, stage_id)`, `deal_funnel` |
| `crm_tags` | `tags` | `Scoped` + `name` | Branch FK |
| `crm_contact_tags` | `contact-tags` | `Scoped` + `contact_id`, `tag_id` | `UNIQUE(workspace_id, contact_id, tag_id)` |
| `crm_notes` | `notes` | `Scoped` + `contact_id`, `body` | Branch + Contact FK |
| `crm_tasks` | `tasks` | `WorkItem` | Branch + Contact + Assignee FK |
| `crm_followups` | `follow-ups` | `WorkItem` | Branch + Contact + Assignee FK |
| `crm_labels` | `terminology` | `Owned` + `key`, `label` | `UNIQUE(workspace_id, key)` (industry-specific display labels) |
| `crm_objects` | `objects` | `Owned` + `key`, `name`, `plural` | `UNIQUE(workspace_id, key)` (custom business objects) |
| `crm_fields` | `fields` | `Owned` + `entity`, `object_id`, `key`, `label`, `kind`, `required`, `choices JSONB`, `rules JSONB`, `position` | `UNIQUE(workspace_id, entity, key)` |
| `crm_records` | `records` | `Record` + `object_id`, `contact_id`, `company_id`, `deal_id` | `record_type (workspace_id, object_id)` |
| `crm_sources` | `sources` | `Scoped` + `contact_id`, `kind`, `external_id` | `UNIQUE(workspace_id, kind, external_id)` |
| `crm_activities` | `activities` | `Scoped` + `contact_id`, `kind`, `actor_id`, `note_id`, `task_id`, `followup_id`, `source_id`, `deal_id`, `previous_stage_id`, `stage_id`, `assignee_id`, `lead_id` | `contact_timeline`, `lead_timeline` |

---

## CRM REST API Endpoints ([server/crm.py](file:///c:/Users/aniru/Desktop/TELECALLER%20AGENT/voice-agent/server/crm.py))

All routes are mounted under `/api/v1/workspaces/{workspace_id}/crm`:

| Method | Path | Purpose |
|---|---|---|
| `GET` / `PATCH` | `/terminology` | Read / customize workspace CRM labels (e.g. Patient vs Student vs Buyer) |
| `GET` | `/overview` | Branch-scoped CRM dashboard KPIs |
| `POST` | `/contacts/duplicates` | Detect duplicate contacts (phone/email) |
| `POST` | `/contacts/import` | Validated CSV import |
| `GET` | `/contacts/export` | Formula-safe, branch-filtered CSV export |
| `POST` | `/pipelines/defaults` | Provision default pipeline & stages |
| `GET` | `/{kind}/{row_id}/timeline` | Chronological activity timeline for a contact or lead |
| `GET` | `/{kind}` | Paginated, filtered list for any of the 17 CRM kinds |
| `GET` | `/{kind}/{row_id}` | Single record read |
| `POST` | `/{kind}` | Create record (`201`) |
| `PATCH` | `/{kind}/{row_id}` | Update record / move deal stage |
| `DELETE` | `/{kind}/{row_id}` | Soft-archive record (`archived = true`) |
