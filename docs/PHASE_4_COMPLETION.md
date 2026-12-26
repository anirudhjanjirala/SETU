# Phase 4 completion · Business User Panel and CRM UI

## Phase 4.1 follow-up

The previously reported supported API gaps are closed. Alembic revision `0003` adds nullable lead assignment and a constrained lead priority (`low`, `normal`, `high`, `urgent`), and adds tenant-owned lead references to activity records for lead timelines. Existing tenant composite foreign keys and forced RLS remain in force. Contact tag filters use the existing contact-tag model. Lead, deal and task lists accept active workspace assignee filters. Contact export supports branch, text and tag filters. `/overview` returns exact counts over the caller's authorized workspace/branch scope and currency-separated open pipeline totals. `/contacts/{id}/timeline`, `/companies/{id}/timeline`, `/leads/{id}/timeline` and `/deals/{id}/timeline` return entity-appropriate activity.

The responsive UI now connects those fields and filters. Browser automation through the connected browser's Playwright interface used a disposable PostgreSQL database and synthetic records. Owner login, workspace selection/switching, all requested list/detail areas, CRM settings, CSV preview and export were exercised. Viewer controls were checked for hidden create/import/export actions and read-only settings. A 1280px desktop viewport had no page overflow. A 390px mobile viewport had no page overflow and the navigation drawer opened. The CSV preview was dry-run only. No CSV row was committed.

The browser checks caught two client defects and both were corrected: import/export buttons inside the filter form submitted that form, and task details requested a timeline endpoint that does not apply to tasks. The action buttons now use `type="button"`, and task detail no longer requests a record timeline.

## Implemented

- Added an independent plain HTML/CSS/JavaScript workspace client at `/app/*`. The existing `/` Sravani call screen, audio scripts and voice configuration were not changed.
- Added responsive navigation, workspace switching, user sign-out, breadcrumbs, a notifications empty state and visible loading, empty and API error states.
- Added overview cards and pipeline, upcoming task and recent CRM activity summaries using live workspace API responses. Phase 4.1 replaced page-limited list counts with exact authorized-scope aggregates; open pipeline totals include deals on active open stages.
- Added contacts, companies, leads, deals and tasks lists, details, server-backed search, 50-row pagination, custom-field forms, permission-gated create/edit/archive actions and workspace terminology.
- Added contact relationships, contact activity timeline, related leads/deals/tasks/notes, note creation, follow-up scheduling and task completion.
- Added a pipeline board with explicit stage selectors. Stage updates go through the server-validated deal PATCH endpoint.
- Added contact CSV upload, column mapping, dry-run validation, row errors, duplicate-match indication, explicit commit and paged export with accessible branch scope.
- Added authenticated workspace API routes for visible branch listing and active assignable workspace members. Branch results are limited to all branches for Owner/Admin or the caller’s explicit grants.
- Added lead priority and assignment, CRM filters for contact tags and supported assignees, complete scoped overview aggregates, and timelines for contacts, companies, leads and deals.
- Added a reversible Alembic revision `0003` and updated safe startup validation to require the current schema revision.
- Updated Phase 4 sequencing: CRM User Panel is Phase 4 and the AI Employee Engine is Phase 5.

## API and security behavior

The client authenticates with the existing opaque HttpOnly session cookie. It reads memberships from `/api/v1/workspaces`, reads workspace and CRM permissions from the selected workspace API response, and uses the selected workspace ID only as a request selector. The backend still verifies membership and permission on every protected request. Browser write calls send the existing `X-Workspace-Request: 1` header. No client-only tenant isolation or direct database access was added.

The new branch and assignable-member routes use existing authenticated workspace authorization. Assignable-member reads require `crm.write`. Existing Phase 2 and Phase 3 PostgreSQL RLS policies and database role are unchanged.

## Known limits

- In `local` database mode, authentication/workspace/CRM APIs are unavailable. The `/app` shell still loads and presents the sign-in state. CRM use needs the existing configured PostgreSQL mode and migrations.
- Notifications have no API source and show an honest empty state.
- Tag filters apply to contacts because contact-tag is the only tag relationship in the schema. Assignee filters apply to leads, deals, tasks and follow-ups.
- Company timeline aggregates activity from currently linked visible contacts. Lead timeline includes lead-specific events plus the linked contact's history. Deal timeline includes events attached to that deal. Activities are chronological, tenant-scoped and subject to call-history permission filtering.
- Generic list endpoints still do not return pagination totals. The overview has its own aggregate response and does not use those list counts.
- Browser verification exercised the pipeline board but did not perform a stage transition in the browser fixture, which had only one stage. The PostgreSQL pipeline-history and transition suite passed.
- Browser automation did not exercise task completion or CSV commit. CSV import was verified as a dry-run preview. No live Gemini call was made.
- Healthcare, real-estate, education and construction CRM fixture files remain backend configuration examples. The same terminology/custom-field UI is generic, but the UI did not seed or run those fixtures against a live workspace.

## Files changed

- `server/main.py` — added `/app` static-shell routes.
- `server/workspaces.py` — added branch list and assignable-member APIs.
- `server/crm.py`, `server/crm_csv.py`, `server/crm_models.py`, `server/crm_service.py`, `server/crm_validation.py`, `server/database.py` — added secured query endpoints, relationships, schema validation and latest-revision startup checks.
- `migrations/versions/0003_crm_panel_queries.py` — reversible lead and timeline migration.
- `web/workspace.html`, `web/workspace.css`, `web/workspace.js` — new independent panel.
- `tests/test_phase4_ui.py`, `tests/test_phase3.py`, `tests/fixtures/phase41_contacts.csv`, `scripts/run_offline.py`, `scripts/run_phase41_browser_fixture.py` — offline, PostgreSQL and disposable browser verification.
- `docs/PROJECT_STATUS.md`, `docs/05_USER_PANEL.md`, `docs/07_UNIVERSAL_CRM.md`, `docs/12_DEVELOPMENT_ROADMAP.md`, `docs/13_TESTING_STRATEGY.md` — tracking and scope.

## Verification

- `node --check web/workspace.js` — passed.
- `\.venv\Scripts\python.exe -B scripts/run_offline.py` — all nine offline suites passed, including the two Phase 4 UI route and compatibility tests. Existing live Gemini branches skipped because no API key was configured.
- `\.venv\Scripts\python.exe -B tests/test_phase3.py` — all 13 disposable PostgreSQL tests passed. This includes the existing CRM/tenant RLS suite and the new branch-list/assignable-member route test.
- `\.venv\Scripts\python.exe -B tests/test_phase3.py` after Phase 4.1 — all 14 disposable PostgreSQL tests passed, including aggregate counts, filters, relationship timelines, branch-scoped overview, Viewer denial, cross-tenant IDs and duplicate privacy.
- Browser automation used the connected Playwright browser against `scripts/run_phase41_browser_fixture.py`. Owner and Viewer login, workspace switch, all panel sections and record details, settings, dry-run CSV preview, filtered CSV download and mobile/desktop geometry were verified with synthetic data. The fixture server and disposable PostgreSQL container were stopped afterward.
- PostgreSQL was Docker PostgreSQL 17 in the test harness. No live Gemini calls were made.

These results establish the listed synthetic browser flows and server-side PostgreSQL checks. They do not establish production readiness or live provider behavior.

## Recommended Phase 5

After reviewing and accepting the panel, Phase 5 may implement the versioned AI Employee Engine and scoped CRM tool contracts. Remaining UI/API work includes exact pagination metadata, company relationship changes, deeper branch-specific member assignment tests, and browser-driven stage transitions with multiple configured stages. No Phase 5 work was started here.
