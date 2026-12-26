# SETU — Universal AI Business Automation & Voice Employee SaaS

**SETU** (*bridge* between businesses, customers, and AI employees) is a multi-tenant, industry-independent **AI Voice Employee, Universal CRM, Omnichannel Automation, Billing & Security SaaS Platform** built with **FastAPI**, **PostgreSQL 17 (forced Row-Level Security)**, **SQLAlchemy 2.0**, **Alembic (`0022`)**, **WebSockets**, **Gemini Live Speech-to-Speech**, and a lightweight **zero-build HTML/CSS/JS** frontend.

> **Honest Status Notice:**
> - **Default local healthcare AI employee:** **Neha** (`te-in-csagent-5` voice) — preserved and isolated from unrelated businesses.
> - **Telephony / SMS / WhatsApp / Email / OAuth / Razorpay / Stripe / S3:** Currently **mock/simulator or unconfigured boundaries** (`PROVIDER_BLOCKED` until authorised credentials & sandbox accounts are configured).
> - **Database migrations:** Linear chain `0001` → **`0022 (head)`** with verified rollbacks.
> - **No real customer recordings, `.env` files, or secrets are included in this repository.**

---

## Table of Contents

1. [High-Level Architecture](#1-high-level-architecture)
2. [Request, Security & Multi-Tenancy Flow](#2-request-security--multi-tenancy-flow)
3. [Realtime Voice Pipeline & Mid-Call Consent Withdrawal](#3-realtime-voice-pipeline--mid-call-consent-withdrawal)
4. [Multi-Worker WebSocket Revocation & Job Platform](#4-multi-worker-websocket-revocation--job-platform)
5. [Complete Application Surfaces & Routes](#5-complete-application-surfaces--routes)
6. [Database Architecture (Alembic `0001` → `0022`)](#6-database-architecture-alembic-0001--0022)
7. [Core Modules & Capabilities](#7-core-modules--capabilities)
8. [Commercial SaaS, Invoices & White-Label Branding](#8-commercial-saas-invoices--white-label-branding)
9. [Security, Privacy & Encrypted Storage](#9-security-privacy--encrypted-storage)
10. [Repository Structure](#10-repository-structure)
11. [Deployment Guides](#11-deployment-guides)
    - [A. Local Windows Quickstart (No PostgreSQL)](#a-local-windows-quickstart-no-postgresql)
    - [B. Full Local SaaS (Windows + PostgreSQL 17)](#b-full-local-saas-windows--postgresql-17)
    - [C. Docker Compose Deployment (Staging / VPS)](#c-docker-compose-deployment-staging--vps)
    - [D. Production Deployment Checklist](#d-production-deployment-checklist)
    - [E. Background Worker Deployment](#e-background-worker-deployment)
    - [F. Backup & Restore Procedure](#f-backup--restore-procedure)
12. [Environment Variables Reference](#12-environment-variables-reference)
13. [Testing & Verification](#13-testing--verification)
14. [Documentation Index](#14-documentation-index)

---

## 1. High-Level Architecture

```mermaid
flowchart TB
    subgraph Clients["Browser Clients (Zero-Build HTML/CSS/JS)"]
        C1["/ — Local Voice UI (Neha)"]
        C2["/app/* — Business User Panel"]
        C3["/admin/* — Platform Super Admin Panel"]
    end

    subgraph API["FastAPI Backend (Python AsyncIO / Uvicorn)"]
        AUTH["Identity, Sessions & MFA (server/identity.py)"]
        WS["WebSocket Bridge & Voice Runtime (server/main.py)"]
        CRM["Universal CRM & Ops (crm*.py / operations_api.py)"]
        AI["AI Employees, Voice Studio & Knowledge"]
        WF["Workflow Engine, Omnichannel & Telephony Ops"]
        BI["Analytics, Reports & Intelligence"]
        COMM["Commercial Billing, PDF Invoices & White-Label"]
        SEC["Privacy, Consent, Retention & Encrypted Storage"]
        ADM["Platform Admin, Operations & Finance"]
    end

    subgraph Data["Data & Coordination Layer"]
        PG["PostgreSQL 17 (Forced RLS on app.tenant_id)"]
        NOTIFY["PG LISTEN/NOTIFY Revocation Bus"]
        REDIS["Redis (Optional — UNCONFIGURED fallback)"]
        ENC["Fernet Encrypted Local Store / S3 Boundary"]
    end

    subgraph Workers["Durable Background Workers"]
        WW["Workflow Worker (server/workflow_worker.py)"]
        JP["Unified Job Platform (platform_jobs SKIP LOCKED)"]
    end

    subgraph External["External Providers (Optional / PROVIDER_BLOCKED)"]
        GEM["Gemini Live Speech-to-Speech"]
        TEL["Telephony / SIP / PSTN (Mock Only)"]
        MSG["WhatsApp / SMS / Email (Simulator Only)"]
        PAY["Razorpay / Stripe (Simulator Only)"]
    end

    C1 --> WS
    C2 --> API
    C3 --> API
    API --> PG
    AUTH --> NOTIFY
    NOTIFY --> WS
    API -. optional .-> REDIS
    SEC --> ENC
    WW --> PG
    JP --> PG
    WS -. live key req .-> GEM
    WF -. mock .-> TEL
    WF -. mock .-> MSG
    COMM -. sim .-> PAY
```

---

## 2. Request, Security & Multi-Tenancy Flow

Every workspace request enforces **4 independent security layers**: authentication cookie, CSRF application header (`X-Workspace-Request: 1`), membership + RBAC + branch scope, and **PostgreSQL Forced Row-Level Security** using the unprivileged `voice_runtime` role (`NOBYPASSRLS`).

```mermaid
sequenceDiagram
    participant U as Browser (/app/*)
    participant A as FastAPI Router
    participant I as Identity / Session Guard
    participant W as Workspace Authorize
    participant DB as PostgreSQL (voice_runtime)

    U->>A: Request + voice_session cookie + X-Workspace-Request: 1
    A->>I: Check SHA-256 session digest, revoked_at, expiry, active user
    I-->>A: Authenticated Actor
    A->>W: Verify active Membership & Role Permissions
    W->>DB: SELECT set_config('app.tenant_id', workspace_id, true)
    DB-->>W: Transaction scoped strictly to tenant UUID
    A->>DB: Execute query (RLS USING / WITH CHECK enforced by Postgres)
    DB-->>A: Authorized tenant rows only
    A-->>U: JSON / PDF / CSV / XLSX Response
```

> **Session Separation:** Platform Super Admin routes (`/api/platform/v1/*`) use a completely separate `platform_session` cookie and `platform_staff` table. Workspace Owners **never** automatically gain platform admin access.

---

## 3. Realtime Voice Pipeline & Mid-Call Consent Withdrawal

SETU preserves the realtime low-latency **Neha** (`te-in-csagent-5`) voice experience while adding deterministic conversation state tracking, turn ownership, generation fencing, and **multilingual mid-call recording/transcript withdrawal detection**.

```mermaid
flowchart LR
    MIC["Browser Mic (16 kHz PCM16)"] --> WS["/ws WebSocket Bridge"]
    WS --> RMS["VAD / RMS Voice Detector"]
    WS --> CONS["Multilingual Withdrawal Detector (EN / TE / HI / TA)"]
    CONS -- "Matched (e.g. 'Recording aapandi' / 'Stop recording')" --> HALT["Halt recorder + transcript & persist WITHDRAWN PrivacyConsent"]
    CONS -- "No withdrawal" --> REC["CallRecorder (24 kHz Mixed MP3)"]
    WS --> GEM["Gemini Live Session (te-in-csagent-5)"]
    GEM --> STATE["ConversationRuntimeState (turn/gen fencing)"]
    STATE --> SPK["Browser Speaker (24 kHz PCM16)"]
```

Supported withdrawal phrases include English (`"stop recording"`), Telugu/Tenglish (`"recording aapandi"`, `"రికార్డింగ్ ఆపండి"`), Hindi/Hinglish (`"recording band kijiye"`, `"रिकॉर्डिंग बंद"`), and Tamil/Tanglish (`"recording niruthunga"`, `"பதிவு நிறுத்து"`).

---

## 4. Multi-Worker WebSocket Revocation & Job Platform

```mermaid
sequenceDiagram
    participant W1 as API Worker A
    participant PG as PostgreSQL (NOTIFY)
    participant W2 as API Worker B
    participant WS as Active Browser WS

    W1->>PG: Revoke session / Password change / Logout all
    PG->>PG: SELECT pg_notify('voice_agent_revocations', payload)
    PG-->>W2: LISTEN event received in PostgresRevocationListener
    W2->>WS: Send {"type":"clear"} + error + Close (1008)
```

For durable background processing (`platform_jobs`), multiple workers claim jobs safely without duplication:

```mermaid
stateDiagram-v2
    [*] --> queued: enqueue_job (idempotent key)
    queued --> claimed: FOR UPDATE SKIP LOCKED + lease
    claimed --> completed: Handler succeeds
    claimed --> queued: Failure (attempts < max, exponential backoff)
    claimed --> queued: Expired lease recovered
    claimed --> dead_letter: attempts >= max_attempts
    queued --> cancelled: Manual cancel
```

---

## 5. Complete Application Surfaces & Routes

### Local Voice Interface (`/`)
- `/` — Incoming-call & live browser voice experience (**Neha**, `te-in-csagent-5`)

### Business User Panel (`/app/*`)
| Section | Routes |
|---|---|
| Core & CRM | `/app/overview`, `/app/onboarding`, `/app/contacts`, `/app/companies`, `/app/leads`, `/app/deals`, `/app/pipelines`, `/app/tasks` |
| Operations & Booking | `/app/products`, `/app/services`, `/app/categories`, `/app/resources`, `/app/inventory`, `/app/calendar`, `/app/appointments`, `/app/availability` |
| AI Employees & Voice | `/app/agents`, `/app/voice-studio`, `/app/knowledge`, `/app/playground` |
| Automation & Comms | `/app/workflows`, `/app/inbox`, `/app/communications`, `/app/calls`, `/app/campaigns`, `/app/integrations`, `/app/telephony` |
| BI & Intelligence | `/app/analytics`, `/app/reports`, `/app/intelligence` |
| Billing & White-Label | `/app/billing`, `/app/billing/subscription`, `/app/billing/wallet`, `/app/billing/usage`, `/app/billing/transactions`, `/app/billing/invoices`, `/app/billing/payment-methods`, `/app/settings/branding` |
| Security & Privacy | `/app/settings/security`, `/app/settings/sessions`, `/app/settings/roles`, `/app/settings/permissions`, `/app/privacy/overview`, `/app/privacy/consents`, `/app/privacy/requests`, `/app/privacy/retention`, `/app/privacy/storage` |

### Platform Super Admin Panel (`/admin/*`)
| Section | Routes |
|---|---|
| Overview & Tenants | `/admin/`, `/admin/overview`, `/admin/businesses`, `/admin/users`, `/admin/employees` |
| Telephony & Flags | `/admin/calls`, `/admin/campaigns`, `/admin/providers`, `/admin/features` |
| Commercial Finance | `/admin/plans`, `/admin/subscriptions`, `/admin/wallets`, `/admin/usage`, `/admin/transactions`, `/admin/finance` |
| Security & Support | `/admin/security/sessions`, `/admin/security/policies`, `/admin/security/support-access`, `/admin/security/audit`, `/admin/security/privacy`, `/admin/security/storage` |
| Infrastructure Ops | `/admin/operations`, `/admin/operations/workers`, `/admin/operations/queues`, `/admin/operations/database`, `/admin/operations/capacity`, `/admin/operations/alerts`, `/admin/operations/storage`, `/admin/operations/events` |
| System | `/admin/health`, `/admin/audit`, `/admin/settings` |

---

## 6. Database Architecture (Alembic `0001` → `0022`)

```mermaid
flowchart LR
    M1["0001 Identity & RLS"] --> M2["0002–0003 Universal CRM"]
    M2 --> M3["0004–0005 AI Employees & Durable Calls"]
    M3 --> M4["0006–0007 Telephony & Neha Rename"]
    M4 --> M5["0008 Admin & Onboarding"]
    M5 --> M6["0009 Billing & Metering"]
    M6 --> M7["0010–0011 Knowledge & Ops"]
    M7 --> M8["0012–0014 Voice Studio, Workflows & Heartbeats"]
    M8 --> M9["0015–0017 Omnichannel, Integrations & Media"]
    M9 --> M10["0018–0019 Analytics & Intelligence"]
    M10 --> M11["0020 Password Change"]
    M11 --> M12["0021 Security, MFA, Privacy & Encrypted Storage"]
    M12 --> M13["0022 Job Platform, Capacity, Invoices & White-Label"]
```

Every workspace-owned table enforces:
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`
- `USING (workspace_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)`
- Startup verification in `server/database.py` (`check_database()`) confirms exact Alembic head **`0022`**, unprivileged `voice_runtime` role, and active forced RLS on every listed table.

### Universal CRM Schema (17 Tenant-Isolated Tables)
Full column-level schema, constraints, indexes & REST API table: [docs/CRM_SCHEMA_REFERENCE.md](docs/CRM_SCHEMA_REFERENCE.md).

```mermaid
erDiagram
    workspaces ||--o{ crm_companies : owns
    workspaces ||--o{ crm_contacts : owns
    workspaces ||--o{ crm_pipelines : owns
    workspaces ||--o{ crm_objects : defines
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
```

All CRM tables use composite `(workspace_id, id)` primary keys, `ON DELETE RESTRICT` workspace-scoped foreign keys, optional `branch_id`, soft-archiving (`archived = true`), custom JSONB fields (`crm_fields`), custom business objects (`crm_objects` / `crm_records`), and industry-specific display labels (`crm_labels`).

---

## 7. Core Modules & Capabilities

| Module | Key Files | Status |
|---|---|---|
| Identity, Sessions, MFA, Recovery | `server/identity.py`, `server/security_crypto.py` | Verified (PG 17 + Browser) |
| Active & Cross-Process WS Revocation | `server/ws_registry.py`, `server/coordination.py` | Verified (PG `LISTEN/NOTIFY`) |
| Universal CRM & CSV Import/Export | `server/crm.py`, `server/crm_service.py`, `server/crm_csv.py` | Verified |
| AI Employees, Voice Studio & Knowledge | `server/ai_employees.py`, `server/voice_runtime.py`, `server/knowledge_engine.py` | Verified Offline / PG |
| Products, Resources, Inventory & Bookings | `server/operations_api.py`, `server/booking_engine.py` | Verified Offline / PG |
| Visual Workflow Engine & Worker | `server/workflow_engine.py`, `server/workflow_worker.py`, `web/workflow-canvas.js` | Verified |
| Unified Durable Job Platform | `server/job_platform.py`, `server/phase25_api.py` | Verified (PG 17) |
| Omnichannel, Integrations & Telephony | `server/omnichannel_api.py`, `server/integrations_engine.py`, `server/media_bridge.py` | Mock / Simulator Only |
| Analytics, Scheduled Reports & Intelligence | `server/analytics_service.py`, `server/report_exports.py`, `server/intelligence_engine.py` | Verified (CSV/XLSX/PDF) |
| Commercial Billing, Invoices & White-Label | `server/billing.py`, `server/phase26_commercial.py` | Verified (Simulator + PDF) |
| Privacy, Consent, Retention & Encrypted Store | `server/security_privacy_api.py`, `server/encrypted_storage.py` | Verified (PG 17 + Browser) |

---

## 8. Commercial SaaS, Invoices & White-Label Branding
- **Exact Minor-Unit Accounting:** Integer minor units (`subtotal_minor`, `tax_minor`, `discount_minor`, `total_minor`) and `Decimal` credits — no floating-point balances.
- **Payment Provider Contracts:** `PaymentSimulator` handles duplicate & out-of-order callbacks safely; `RazorpayBoundary` and `StripeBoundary` return `503 PROVIDER_BLOCKED` until credentials are configured.
- **Pure-Python PDF Invoices:** Zero external PDF binaries required (`%PDF-` generated via stdlib writer, clearly watermarked `TEST DOCUMENT`).
- **White-Label Isolation:** Each workspace configures independent display name, logo, colors, theme default, invoice/report/comm branding, and support details (`403` cross-tenant verified across Healthcare, Real Estate, Education, Construction, and Custom Business).

---

## 9. Security, Privacy & Encrypted Storage
See full policy in [SECURITY.md](SECURITY.md) (also shown in GitHub's **Security** tab).

- **Argon2id** password hashing (`argon2-cffi`) with timing-safe dummy verification.
- **Brute-force lockout (Business + Platform):** Locks accounts after 5 failed attempts (`429 Too Many Requests`), including repeated wrong MFA codes.
- **RFC 6238 TOTP MFA (Business + Platform):** Fernet-encrypted secrets (`cryptography`), `last_used_step` replay blocking, 8 single-use SHA-256 recovery codes, and `require_platform_mfa` policy enforcement.
- **Session Hardening:** `HttpOnly`, `SameSite=Strict`, `Secure` (in production), separate `platform_session` cookie, explicit `revoked_at` checks, enforced `idle_timeout_minutes` & `max_active_sessions` caps, and cross-process PG `LISTEN/NOTIFY` revocation on logout/revoke/password change/reset.
- **HTTP Security Headers Middleware:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), geolocation=(), payment=()`, and production `HSTS`.
- **Granular Platform RBAC:** Operations (`platform.health.read`), audit/events (`platform.audit.read`), finance (`platform.finance.read`), and role-restricted support-access requests.
- **Encrypted Private Storage:** Workspace-isolated Fernet object store (`EncryptedLocalStorage`) that **fails closed** when `SECURITY_ENCRYPTION_KEY` is missing, plus SHA-256 integrity checks and append-only `storage_access_audit`.
- **Custom Roles:** Workspace-scoped grouped permissions with branch scoping and effective-permission previews.
- **Legal Hold & Retention:** Dry-run preview and execute modes respect per-object and workspace-wide legal holds while preserving immutable financial ledger and audit tables.
- **Purpose-Limited Support Access:** Time-boxed `REQUESTED → APPROVED → ACTIVE → REVOKED` platform admin access lifecycle.

---

## 10. Repository Structure

```text
voice-agent/
├── server/                     # FastAPI backend (61 Python modules)
│   ├── main.py                 # Entrypoint, router wiring & WebSocket voice bridge
│   ├── database.py             # PostgreSQL engine, RLS startup gate & health check
│   ├── identity.py             # Auth, sessions, MFA, password reset & dev outbox
│   ├── security_crypto.py      # Fernet, RFC 6238 TOTP, recovery codes & withdrawal detector
│   ├── encrypted_storage.py    # Tenant-isolated encrypted local store & S3 boundary
│   ├── coordination.py         # Optional Redis status & PG LISTEN/NOTIFY bus
│   ├── job_platform.py         # Unified durable job queue & report/analysis handlers
│   ├── phase25_api.py          # /api/platform/v1/operations/* & capacity limits
│   ├── phase26_commercial.py   # Payment simulator, PDF invoices, branding & lifecycle
│   └── ...                     # CRM, AI employees, workflows, omnichannel, BI, billing
├── web/                        # Zero-build frontend (HTML/CSS/JS)
│   ├── index.html / app.js     # Local Neha voice interface (/)
│   ├── workspace.html / *.js   # Business User Panel (/app/*)
│   ├── admin.html / admin.js   # Platform Super Admin Panel (/admin/*)
│   ├── part4-security.js       # Security, MFA, roles & privacy UI
│   └── part5-commercial-ops.js # Invoices, branding & ops monitoring UI
├── migrations/versions/        # Alembic linear revisions 0001 → 0022
├── config/                     # Business, industry & workflow templates
├── scripts/                    # Bootstrap, offline runner, backup drill & Windows launcher
├── tests/                      # Offline & disposable PostgreSQL 17 suites
├── docs/                       # Complete architecture, manuals & acceptance reports
├── docker-compose.example.yml  # Local / staging Docker Compose profiles
├── Dockerfile.example          # Non-root production container example
└── requirements.txt            # Python dependencies
```

---

## 11. Deployment Guides

### A. Local Windows Quickstart (No PostgreSQL)
Runs the **Neha** local browser voice interface at `/`:
```powershell
git clone https://github.com/anirudhjanjirala/SETU.git
cd SETU
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\scripts\windows_start.ps1 -Mode local
```
Open `http://127.0.0.1:8000/`. (Add `GEMINI_API_KEY` in `.env` only when you want live Gemini voice audio.)

---

### B. Full Local SaaS (Windows + PostgreSQL 17)
```powershell
# 1. Start PostgreSQL 17 (Docker example)
docker run -d --name setu-pg -e POSTGRES_PASSWORD=postgres -p 127.0.0.1:5432:5432 postgres:17-alpine

# 2. Create least-privilege runtime role (NOBYPASSRLS)
docker exec setu-pg psql -U postgres -c "CREATE ROLE voice_runtime LOGIN PASSWORD 'change_me_rt' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;"

# 3. Apply migrations through 0022 (uses owner role)
$env:MIGRATION_DATABASE_URL = "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/postgres"
.\.venv\Scripts\alembic.exe upgrade head

# 4. Generate a Fernet encryption key (save securely — do NOT commit)
$env:SECURITY_ENCRYPTION_KEY = (.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")

# 5. Start API server with least-privilege runtime role
$env:DATABASE_URL = "postgresql+psycopg://voice_runtime:change_me_rt@127.0.0.1:5432/postgres"
.\scripts\windows_start.ps1 -Mode postgres
```
- **Business Panel:** `http://127.0.0.1:8000/app/overview`
- **Platform Admin Panel:** `http://127.0.0.1:8000/admin/`
- **Bootstrap Super Admin:**
  ```powershell
  .\.venv\Scripts\python.exe scripts\bootstrap_admin.py
  ```

---

### C. Docker Compose Deployment (Staging / VPS)
Copy `docker-compose.example.yml` to `docker-compose.yml`, replace placeholder passwords with strong secrets via `.env` (or secret manager), and launch:
```bash
# Minimal Postgres + Redis
docker compose --profile redis up -d

# Full stack (Postgres + Redis + API + Worker)
docker compose --profile full up -d --build
```
Run migrations from a one-off container before routing public traffic:
```bash
MIGRATION_DATABASE_URL="postgresql+psycopg://postgres:<owner_pw>@postgres:5432/voice_agent" alembic upgrade head
```

---

### D. Production Deployment Checklist
1. **Set `APP_ENV=production` and `DATABASE_MODE=postgres`** — enforces secure cookies, PostgreSQL mode, and disables `/api/v1/auth/dev-outbox` (`404`).
2. **Use two separate DB roles:**
   - Schema owner (`MIGRATION_DATABASE_URL`) — only during deployments.
   - Runtime (`DATABASE_URL`) — `voice_runtime` (`NOBYPASSRLS`, `NOSUPERUSER`).
3. **Terminate TLS** at Nginx / Caddy / Cloudflare / cloud load balancer with WebSocket upgrade headers (`Upgrade`, `Connection: upgrade`).
4. **Secret Management:** Store `SECURITY_ENCRYPTION_KEY`, `DATABASE_URL`, `GEMINI_API_KEY`, and future provider secrets in a dedicated secret manager (AWS Secrets Manager / GCP Secret Manager / Vault). **Never lose `SECURITY_ENCRYPTION_KEY`** or encrypted recordings/MFA secrets become unrecoverable.
5. **External Providers:** Follow [docs/PROVIDER_ACTIVATION_GUIDE.md](docs/PROVIDER_ACTIVATION_GUIDE.md) to enable and sandbox-verify Gemini Live, telephony/SIP, WhatsApp, SMS, email, OAuth, Razorpay/Stripe, and S3 storage.
6. **Health & Readiness:** Monitor `GET /api/config` and `GET /api/platform/v1/operations/overview`.

---

### E. Background Worker Deployment
```powershell
$env:DATABASE_URL = "postgresql+psycopg://voice_runtime:<rt_pw>@127.0.0.1:5432/voice_agent"
$env:WORKFLOW_WORKER_WORKSPACE_ID = "<workspace-uuid>"
.\scripts\windows_start.ps1 -Mode worker
```
Linux / systemd / Docker equivalent:
```bash
python -m server.workflow_worker
```

---

### F. Backup & Restore Procedure
Run the automated disposable verification drill anytime:
```powershell
.\.venv\Scripts\python.exe scripts\backup_restore_check.py
```
Manual production backup & restore:
```bash
# Backup (store encrypted offsite; keep SECURITY_ENCRYPTION_KEY separately!)
pg_dump -Fc -h <host> -U <user> -d voice_agent > setu-$(date +%Y%m%d).dump

# Restore into a clean DB where voice_runtime role already exists
pg_restore --clean --if-exists -h <host> -U <user> -d voice_agent setu-YYYYMMDD.dump
```

---

## 12. Environment Variables Reference

| Variable | Required | Default | Description |
|---|---|---|---|
| `APP_ENV` | Yes | `development` | `development` / `testing` / `production` |
| `DATABASE_MODE` | Yes | `local` | `local` (Neha only) or `postgres` (full SaaS) |
| `DATABASE_URL` | In `postgres` | — | Runtime DSN (`voice_runtime` role, `NOBYPASSRLS`) |
| `MIGRATION_DATABASE_URL` | Migrations | — | Owner DSN used only by Alembic |
| `SECURITY_ENCRYPTION_KEY` | MFA / Storage | — | Valid Fernet key (fails closed if missing) |
| `GEMINI_API_KEY` | Live voice | — | Optional; not needed for offline tests |
| `GEMINI_MODEL` | Live voice | configured | Gemini Live model identifier |
| `TELEPHONY_PROVIDER` | Optional | unset / `mock` | Keep `mock` until carrier sandbox is verified |
| `TELEPHONY_CALLBACK_SECRET` | Optional | — | Signed webhook verification secret |
| `REDIS_URL` | Optional | unset | Optional; PG `LISTEN/NOTIFY` handles cross-worker revocation |
| `ENCRYPTED_STORAGE_DIR` | Optional | `data/encrypted-objects` | Local Fernet object directory |
| `WORKFLOW_WORKER_WORKSPACE_ID` | Worker | — | Target workspace UUID (or comma-separated list) |

---

## 13. Testing & Verification

```powershell
# Syntax checks
.\.venv\Scripts\python.exe -m compileall -q server scripts tests
Get-ChildItem web\*.js | ForEach-Object { node --check $_.FullName }

# All 9 offline suites (strips live provider keys)
.\.venv\Scripts\python.exe scripts\run_offline.py

# Disposable PostgreSQL 17 integration suites
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_phase24_security_privacy.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_phase25_26_28.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_phase11_12.py -v
```

### Verified Checkpoint (`2026-12-26`, Alembic `0022`, Security Hardening `9863ecf`)
- **Offline suites:** 9/9 passed (live Gemini skipped)
- **PostgreSQL 17 suites:** `test_phase24_security_privacy.py` **11/11** (includes security headers, brute-force `429`, platform MFA challenge, replay block `401`, recovery code `200`, granular RBAC `403`), `test_phase11_12.py` **11/11**, `test_phase25_26_28.py` **10/10**, plus full regression across Phases 3–23 (each `Foundation` subclass inherits 6 Phase 2 tests)
- **Migration rollbacks:** `0021 → 0020 → 0019 → 0021` OK, `0022 → 0021 → 0022` OK
- **Backup & restore drill:** `ok: true` (`505,639` bytes, rev `0022` parity)
- **Browser acceptance:** Business & Admin routes verified across 7 viewports (`360×800` → `1920×1080`), Light/Dark/System themes, `0` console errors.
- **Bounded benchmark (`ops/overview` × 30, disposable PG 17):** `p50=22.33ms`, `p95=28.72ms`, `p99=31.4ms`

---

## 14. Documentation Index
- [Security Policy](SECURITY.md)
- [Universal CRM Schema Reference](docs/CRM_SCHEMA_REFERENCE.md)
- [Final Acceptance Report](docs/FINAL_ACCEPTANCE_REPORT.md)
- [Final Master Execution Tracker](docs/FINAL_MASTER_EXECUTION_TRACKER.md)
- [Final Browser Verification](docs/FINAL_BROWSER_VERIFICATION.md)
- [Final Implementation Gaps](docs/FINAL_IMPLEMENTATION_GAPS.md)
- [Provider Activation Guide](docs/PROVIDER_ACTIVATION_GUIDE.md)
- [Windows Local Startup](docs/WINDOWS_LOCAL_STARTUP.md)
- [Production Configuration](docs/PRODUCTION_CONFIGURATION.md)
- [Backup & Restore](docs/BACKUP_AND_RESTORE.md)
- [Performance Benchmarks](docs/PERFORMANCE_BENCHMARKS.md)
- [Business User Manual](docs/BUSINESS_USER_MANUAL.md)
- [Platform Admin Manual](docs/PLATFORM_ADMIN_MANUAL.md)
- [Phase 24 Security & Privacy](docs/PHASE_24_SECURITY_PRIVACY_COMPLETION.md) · [Phase 25 Scalability](docs/PHASE_25_SCALABILITY_COMPLETION.md) · [Phase 26 Commercial](docs/PHASE_26_COMMERCIAL_COMPLETION.md)
