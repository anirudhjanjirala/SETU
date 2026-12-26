# Phase 2 · Authentication and workspace foundation

## Deliverables

- server/models.py and server/database.py define 13 tables, the SQLAlchemy transaction boundary, startup checks, engine disposal and /health.
- server/identity.py and server/workspaces.py implement password verification, opaque sessions, permission checks, membership and branch writes and platform access. server/main.py enables these APIs in postgres mode and confines the practice socket to local development.
- requirements.txt, .env.example, alembic.ini, migrations/env.py and migrations/versions/0001_identity.py cover dependencies, configuration and revision 0001. FastAPI needs function-scoped dependencies for commit before response delivery.
- scripts/run_offline.py explicitly selects local mode. tests/test_phase2.py uses a disposable Docker database. PROJECT_STATUS and documents 03, 04, 10, 11 and 13 record this release.

## Setup

From voice-agent use the existing virtual environment. Install requirements.txt. The default DATABASE_MODE=local and APP_ENV=development start the practice app without PostgreSQL. Production requires DATABASE_MODE=postgres. Invalid modes, missing database configuration, migration mismatch and unsafe role settings stop startup. A database failure never switches to the local booking engine.

For workspace APIs provision a fresh PostgreSQL database with the public schema owned by a migration principal. PostgreSQL 17 was tested. Provision a separate LOGIN named voice_runtime with no inherited memberships, superuser, database creation, role creation or bypass privileges. Assign its password via a protected interactive tool. Grant CONNECT to the database. Use distinct credentials for migration and serving. Keep both URLs outside version control. Supply MIGRATION_DATABASE_URL to Alembic in a dedicated shell using the migration principal.

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
~~~

In a separate runtime shell supply DATABASE_URL using the voice_runtime principal. Both settings take PostgreSQL URLs with the postgresql or postgresql+psycopg scheme. Use verified TLS for remote connections. Set DATABASE_MODE to postgres and run the existing command.

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8000
~~~

GET /health checks role, schema revision and active RLS. The API is available under /docs. PostgreSQL mode excludes the legacy /ws practice connection. Local call assets, prompts, knowledge, bookings and logs stay on the Phase 1 path. No production database or persistent development cluster was provisioned during validation.

## HTTP contract

Use same-origin JSON requests, retain the HttpOnly cookie, and send X-Workspace-Request with value 1 on writes. Only send credentials in the body. Browser clients must clear previous workspace state on switch.

|Route|Method and payload|Result|
|---|---|---|
|/api/v1/auth/register|POST email and password of 12–256 characters|New active account UUID|
|/api/v1/auth/login|POST email and password|User ID and eight-hour opaque cookie. A new login replaces the presented session|
|/api/v1/auth/me|GET|Active account ID and email|
|/api/v1/auth/logout|POST|Deletes the current server session and expires the cookie|
|/api/v1/workspaces|POST name or GET|Creates a workspace with owner or lists own active memberships|
|/api/v1/workspaces/{wid}|GET or PATCH name|Selects and audits workspace access or updates settings|
|/api/v1/workspaces/{wid}/branches|POST name|Creates branch and returns ID|
|/api/v1/workspaces/{wid}/branches/{bid}|GET|Checks workspace and branch grants|
|/api/v1/workspaces/{wid}/members/{uid}|PUT role, active and branches array|Replaces membership and explicit branch grants for a registered user. Omitted branches clears grants|
|/api/v1/workspaces/{wid}/permissions/{permission}|GET with optional branch_id|Checks effective permission and branch scope|
|/api/platform/v1/access|GET|Audits platform.access decision|

A URL selects the workspace per request. Membership is checked again on every request. The creator is Owner. Owners have all nine permissions. Admin excludes recordings.access and billing.manage. Manager has workspace.read, calls.read and agents.manage. Member and Viewer receive workspace.read. Owners and Admins cover all branches, others require an explicit grant. Admins cannot appoint or change other Admins or Owners. Ownership transfer and self-edits are excluded. A separate privileged operator provisions platform_staff with the Platform Super Admin role for an existing account. Platform membership alone grants no workspace access. The five permissions for calls, recordings, AI, integrations and billing have a policy check endpoint. Future resource handlers must require them directly.

## Isolation and operational limits

Role policies enforce workspace scope on five tables. Transaction-local actor scope permits the initial lookup of the caller's own memberships. New workspace creation uses a server-generated ID. PostgreSQL tests verified filtered reads, denied writes, role checks and cleared scope. RLS depends on trusted application assignment of PostgreSQL settings. Direct SQL with the runtime credential can set these values. Identity tables are global. Authentication and authorization do not yet cover the legacy media and booking files.

Passwords use Argon2id. The database stores SHA-256 digests of random session identifiers. Reauthenticate after expiry. Production cookies require HTTPS. The local provider issues accounts without email verification. Future identity work includes OIDC issuer and subject mapping, separate staff audience, MFA, recovery, throttling, session cleanup and managed secret rotation. Platform access currently shares the user session with a separate permission lookup. Audit events cover validly formatted login attempts, selection, membership and grant changes, and authenticated platform decisions. Define retention and independent export before deployment.

## Verification

~~~powershell
.\.venv\Scripts\python.exe -B scripts/run_offline.py
.\.venv\Scripts\python.exe -B tests/test_phase2.py
~~~

All eight existing offline suites passed. Four Phase 2 test methods passed on a fresh postgres:17-alpine Docker instance with the actual migration and restricted runtime role. See [test evidence](13_TESTING_STRATEGY.md). The documented Uvicorn command started in an isolated local copy. Both / and /api/config returned 200. The public configuration and inbound/outbound session fingerprints matched Phase 1 with te-in-csagent-5. Both browser scripts passed node --check. Dependency checks passed. Live audio and production operations remain unverified.

## Next gate

Phase 3 should build the first workspace-scoped CRM entities and field metadata with two-business tests. Require branch-aware handlers and RLS checks before exposing records. Review staff identity separation and admission controls before external access.
