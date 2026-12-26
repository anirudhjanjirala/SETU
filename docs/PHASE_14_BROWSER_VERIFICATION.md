# Phase 14 completion report · Interactive Browser Verification

## Environment

- Disposable `postgres:17-alpine` container, migrations applied through `0009`, `TELEPHONY_PROVIDER=mock`, no `GEMINI_API_KEY`.
- Fixture script: `scripts/run_phase14_browser_fixture.py` serving `http://127.0.0.1:8765` with 4 synthetic businesses (`Yashoda Healthcare Demo` / `Neha`, `Apex Construction Demo` / `Kavya`, `Bright Education Demo` / `Priya`, `Custom Business Demo` / `Aria`), `Growth Plan` (`TRIAL`), and `250.0000` promo credits per workspace.
- Verified interactively via the built-in browser automation subagent (`Model: flash`).

## Verified Screens & Flows

1. **Voice Call Screen (`/`):**
   - Title `Neha · Tenglish Voice Agent`, `<h1>` shows `Neha` (no `Sravani`).
   - `GET /api/config` returns `agent_name: "Neha"`, `default_voice: "te-in-csagent-5"`, `telephony_provider: "mock"`.
   - Zero JS console errors.
2. **Business User Panel (`/app/*`):**
   - Signed in as `owner@example.com`.
   - Verified `/app/overview`, `/app/contacts` (`Patients` label), `/app/pipelines`, `/app/agents` (`Neha` draft), `/app/calls` (mock notice), `/app/onboarding` (7 steps), `/app/billing` (all 6 sub-routes: overview, subscription, wallet, usage, transactions, invoices showing `unavailable` gateway, `Growth Plan TRIAL`, `250.0000` credits), and `/app/settings` (Branches & Members).
   - Verified workspace switch to `Apex Construction Demo` updates labels to `Clients`, AI employee to `Kavya`, with no stale Healthcare data.
   - Zero JS console errors or unexpected HTTP failures.
3. **Platform Super Admin (`/admin/*`):**
   - Confirmed Business Owner session does **not** grant `/admin` access.
   - Signed in as `admin@example.com`.
   - Verified all views: `/admin/overview` (4 businesses, 2 users, 4 AI employees, revenue unavailable, DB ok, telephony Mock), `/admin/businesses` + detail view, `/admin/users` (no `password_hash`), `/admin/employees`, `/admin/calls` (Mock), `/admin/campaigns`, `/admin/providers`, `/admin/features`, `/admin/plans`, `/admin/subscriptions`, `/admin/wallets`, `/admin/finance` (revenue unavailable, `1000.0000` promo credits granted), `/admin/health` (`0009`), `/admin/audit`, `/admin/settings`.
   - Verified **Dark mode** toggle (`html[data-theme="dark"]`) and **Mobile `390×844`** layout with no page-level horizontal overflow.
   - Zero JS console errors.

## Bugs Discovered & Fixed

1. **Fixture email TLD validation:** `owner@synthetic.local` and `admin@synthetic.local` returned HTTP 422 from `EmailStr` / `email-validator`. Updated fixture to valid RFC example domain (`owner@example.com`, `admin@example.com`).
2. **`/app/onboarding` color picker styling:** `<input type="color">` rendered squished due to global `input` padding. Fixed in `web/workspace.css` (`input[type="color"] { padding: 3px; height: 40px; cursor: pointer; }`).
3. **Mobile `/app` workspace switcher clipping:** `.workspace-select` wrapped/clipped at `390px`. Fixed in `web/workspace.css` (`width: 130px; height: 36px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;`).

## Evidence

- Latest host-verified screenshot: `C:/Users/aniru/.gemini/antigravity/brain/c8e0128e-5f73-4ff4-8930-db46edec53b5/browser_evidence/19975ffd-b122-4a32-87ba-0069fcc98b77/final_step_45.png` (desktop dark mode `/admin/settings`).
- Additional viewport sizes (`360×800`, `768×1024`, `1366×768`, `1536×864`, `1920×1080`) and full CSV commit/recording playback flows remain recommended for a future automated Playwright CI suite.
