# 05 USER PANEL · proposed navigation

## Phase 13–14 billing & browser verification update

Added `/app/billing`, `/app/billing/subscription`, `/app/billing/wallet`, `/app/billing/usage`, `/app/billing/transactions`, and `/app/billing/invoices` over `/api/v1/workspaces/{id}/billing/*`. Payment gateway displays `unavailable` honestly. Fixed color-input and mobile workspace-switcher CSS defects found during interactive browser verification. See [Phase 13 report](PHASE_13_BILLING_COMPLETION.md) and [Phase 14 report](PHASE_14_BROWSER_VERIFICATION.md).

## User Panel parity update (mock telephony only)

`/app/calls` now displays Phase 8 employee call records, permission-gated transcript viewer (`calls.read`), permission-gated recording playback (`recordings.access`), workspace recording/transcript/retention settings and manual cleanup (`calls.manage`), pending CRM write confirmations (`calls.manage`), and human-handoff requests/status transitions (`connected` omitted because no provider exists). Telephony call attempts visibly label mock rows after reload using `mock_provider`.

`/app/campaigns` supports both `contact_ids` and `tag_ids` segments and displays `instant_lead_secret` once in a dedicated modal with copy support (never stored in browser storage, never logged, never re-fetched). `/app/settings` adds branch creation/listing (`branches.manage`) and workspace member listing/updates (`members.manage` via `GET /members` and `PUT /members/{user_id}`). Browser automation was not re-run for these new controls in this milestone; see [User Panel parity completion](USER_PANEL_PARITY_COMPLETION.md).

## Phase 4 delivered surface

The current plain JavaScript frontend serves an application shell at `/app/*` while `/` remains the Sravani call page. Implemented routes are `/app/overview`, `/app/crm`, `/app/contacts`, `/app/contacts/{id}`, `/app/companies`, `/app/companies/{id}`, `/app/leads`, `/app/leads/{id}`, `/app/deals`, `/app/deals/{id}`, `/app/pipelines`, `/app/tasks`, `/app/tasks/{id}` and `/app/settings`. The shell has responsive navigation, workspace selection, current-user sign-out, notification empty state, breadcrumbs, error and empty states. It uses session cookies and the existing authenticated workspace APIs.

Phases 5–6 add permission-gated `/app/agents`, `/app/agents/{id}`, `/app/agents/new`, `/app/knowledge` and `/app/playground`. The editor handles branch scope, role, department, personality, communication style, supported/preferred languages, the one verified Gemini Live voice, instructions, working-hour and escalation JSON, enabled tools, mandatory confirmation for all CRM writes, knowledge assignment, draft save, publish, pause/resume, archive, history and rollback. Sravani import is explicit and draft-only. Knowledge accepts manual text/FAQ, CSV and JSON files up to 1 MB; PDF is recorded as unsupported. The playground requires acknowledgement of synthetic/authorised test data and runs deterministic previews without model calls or CRM writes.

CRM pages support server-side search and pagination, permission-gated create/edit/archive, typed custom field forms, workspace terminology, contact relationships and timelines, task creation/completion, pipeline selectors and validated stage changes, and contacts CSV mapping, dry-run, row errors, duplicate indication, commit and export. Export pages through the existing endpoint and can narrow to an accessible branch. The existing API does not accept search/status filters on export.

Phase 4.1 adds the lead priority and assignee controls, contact tag filters, lead/deal/task assignee filters, branch-aware aggregate overview, export search/tag/branch filters, and relationship timeline queries. Owner and Viewer browser flows were exercised on a disposable PostgreSQL fixture. The contact CSV preview was dry-run and export downloaded a filtered synthetic result. Viewer UI hides create/import/export; server denial is covered by PostgreSQL tests. Desktop 1280px and mobile 390px widths were checked, including the mobile drawer.

Remaining boundaries: tags belong to contacts only in the schema. Company timelines collect activity from linked visible contacts. Lead timelines include lead events and linked contact history. Deal timelines include deal-specific events. Generic list APIs still lack total counts. Browser testing covered the pipeline board but did not move a deal between multiple stages; task completion and CSV commit were not browser-tested. Notification data has no backend source, so the shell says “No notifications yet.” See the [Phase 4 completion report](PHASE_4_COMPLETION.md) for test commands and exact coverage.

Workspace switcher and branch filter persist across Overview (1–5), AI (6–8), Customers (9–17), Operations (18–25), Communications (26–35) and Management (36–50). Show active business on confirmations.

Role names are permission bundles. Each row requires an explicit read grant and separate action grant on the server. Route visibility follows those decisions. Lists use URL filters, stable cursors, empty states and retry. Detail pages show revision, history and permitted actions. Conflicts show a fresh comparison.

|ID|Route|Typical role|Screen and primary workflow|
|---|---|---|---|
|1|/app/dashboard|Owner|Review branch KPIs and overdue callbacks|
|2|/app/onboarding|Owner|Choose template and preview defaults|
|3|/app/workspaces|Member|Switch authorized membership and reset state|
|4|/app/business|Owner|Edit identity, departments, hours and labels|
|5|/app/branches|Owner|Set branch timezone and service area|
|6|/app/employees/ai|Builder|Draft, compare and release AI employees|
|7|/app/voices|Builder|Preview approved voices and pace|
|8|/app/playground|Builder|Replay fixtures with simulated tools|
|9|/app/crm|Sales|Filter lists and save views|
|10|/app/contacts|Sales|Inspect customer 360 timeline and preferences|
|11|/app/companies|Sales|Link contacts to accounts|
|12|/app/leads|Sales|Qualify and convert once|
|13|/app/deals|Sales|Assign value and stage|
|14|/app/pipelines|Manager|Configure transitions and required fields|
|15|/app/objects|Manager|Preview field and relationship migrations|
|16|/app/tasks|Member|Assign reminders and follow-ups|
|17|/app/history|Support|Filter channel activity with masking|
|18|/app/knowledge|Builder|Ingest, review provenance and publish|
|19|/app/catalog|Manager|Manage products, services and resources|
|20|/app/calendar|Scheduler|Compare resource availability|
|21|/app/appointments|Scheduler|Hold, confirm, reschedule or cancel|
|22|/app/orders|Sales|Track fulfillment and exceptions|
|23|/app/quotes|Sales|Revise and convert accepted quote|
|24|/app/invoices|Finance|Issue immutable invoice|
|25|/app/payments|Finance|Reconcile customer receipts|
|26|/app/calls/incoming|Operator|Configure routing and missed-call queue|
|27|/app/calls/outgoing|Operator|Check eligibility and dial|
|28|/app/calls/live|Supervisor|Monitor status with separate listening grant|
|29|/app/calls/archive|Reviewer|Request permitted recordings or transcripts|
|30|/app/campaigns|Manager|Preview audience, budget and pause|
|31|/app/instant-call|Operator|Trigger once per eligible lead|
|32|/app/channels/whatsapp|Manager|Connect account and templates|
|33|/app/channels/email|Manager|Verify sender and mailbox|
|34|/app/channels/sms|Manager|Manage sender and opt-outs|
|35|/app/inbox|Support|Assign and reply across channels|
|36|/app/workflows|Builder|Validate graph and publish version|
|37|/app/team|Owner|Invite employees and assign branches|
|38|/app/roles|Owner|Review effective permissions|
|39|/app/tickets|Support|Prioritize and resolve customer cases|
|40|/app/analytics|Manager|Inspect funnel and call performance|
|41|/app/reports|Analyst|Build scoped reports and schedules|
|42|/app/copilot|Member|Inspect cited answers and approve suggestions|
|43|/app/subscription|Billing|Compare plan and renewal|
|44|/app/wallet|Billing|Review holds and top-ups|
|45|/app/developers|Developer|Issue scoped API credentials|
|46|/app/webhooks|Developer|Subscribe to events and replay failures|
|47|/app/marketplace|Owner|Review connector scopes and install|
|48|/app/notifications|Member|Set delivery preferences|
|49|/app/data|Data steward|Preview imports and request expiring exports|
|50|/app/settings|Owner|Set privacy, retention and workspace defaults|

## Workflow checks

A rep opens a lead, checks consent, calls, records disposition, converts to deal and schedules a task. Preserve timeline links. A scheduler sees a conflicting booking as unavailable and refreshes slots. Builders require publish permission separate from edit. Billing cannot open recordings. Exports recheck grants at download. A branch switch closes old live streams.


## Phases 17–18 Update (Revision 0013)

- Added **Voice Studio** (`/app/voice-studio/{voices,capabilities,pronunciation,latency,scenarios}`): default verified voice `te-in-csagent-5` preserved, honest capability badges (`provider_native`, `application_enforced`, `prompt_guided`, `unsupported`, `requires_provider`), pronunciation CRUD, zero-state latency view, and offline scenario simulator (`live_provider: false`).
- Added **Visual Workflows** (`/app/workflows`, `/app/workflows/templates`, `/app/workflows/{id}/editor`): 20 reusable templates, live SVG graph preview, JSON graph editor, save/publish/pause/resume/trigger/runs.
- Verified `?v=16` CSS fixes in browser: `/app/resources` 9-tab bar wraps cleanly at `1280×800`, `/app/onboarding` `input[type="color"]` renders at `42px` height, mobile `390×844` `.workspace-select` renders at `36px` with zero page-level horizontal overflow.
- Note: `/app` currently has no dark-mode toggle (light/dark toggle exists on `/admin`).
