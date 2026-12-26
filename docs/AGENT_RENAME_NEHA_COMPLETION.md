# Completion report · Global AI employee rename (Sravani → Neha)

## Summary

Renamed the active AI receptionist/employee identity from **Sravani** to **Neha** across active configuration, system prompt, backend runtime, greetings, employee import flow, UI, tests, and a reversible database migration (`0007_rename_sravani_to_neha`). Default voice `te-in-csagent-5`, Yashoda Hospitals branding, doctors, departments, customers, historical recordings/transcripts, and immutable audit/version records are preserved intact.

## Files changed

- **Config & Prompt:** `config/business.yaml`, `prompts/system_prompt.txt` (`Neha` = `నేహా`)
- **Backend:** `server/main.py` (FastAPI title, inbound/outbound greetings), `server/prompt_loader.py` (default fallback), `server/configuration.py` (`agent_id = "neha"`), `server/ai_employees.py` (canonical idempotent `POST /import-neha` + unlisted `/import-sravani` compatibility alias + in-place legacy rename), `server/call_state.py`, `server/recorder.py`, `server/tools.py`, `server/tenglish.py` (added `neha`/`nehaa`; retained legacy transliteration entries for historical transcripts), `server/database.py` (schema check updated to `0007`).
- **Database migration:** `migrations/versions/0007_rename_sravani_to_neha.py` (reversible, idempotent update of active `ai_employees` rows in Yashoda Secunderabad workspaces only; preserves `id`, `workspace_id`, `ai_employee_versions`, call records, and audit events).
- **UI:** `web/index.html` (title, favicon letter `N`, avatar `N`, headings), `web/app.js` (transcript speaker label `"Neha"`), `web/workspace.js` (`importNeha` button/action, `/app/calls` notice, empty state text).
- **Tests:** `tests/test_phase1.py`, `tests/test_integration.py`, `tests/test_phase5_6.py` (idempotent `/import-neha`, `/import-sravani` alias, and in-place legacy rename preserving immutable version history), docstrings in `tests/test_adversarial_stress.py`, `tests/test_appointment_desk_audit.py`, `tests/test_multilingual_turn_ownership.py`, `tests/test_red_team.py`.
- **Docs:** `docs/AGENT_RENAME_NEHA_COMPLETION.md`, `docs/PROJECT_STATUS.md`, `docs/08_AI_EMPLOYEE_ENGINE.md`.

## Data migration and historical integrity

- Migration `0007_rename_sravani_to_neha` updates `ai_employees.name` and mutable `draft_config.system_instructions` only for active `'Sravani'` rows inside Yashoda Secunderabad workspaces.
- Employee `id`, `workspace_id`, `branch_id`, and `current_version_id` are preserved.
- `ai_employee_versions` (immutable published releases), `employee_call_records`, `employee_call_consents`, `workspace_audit`, `identity_audit`, and all files under `logs/` and `data/employee-calls/` are untouched.
- `downgrade()` reverts `ai_employees.name` from `'Neha'` back to `'Sravani'` in Yashoda Secunderabad workspaces without dropping data.

## Remaining `Sravani` references (post-audit)

- **Compatibility code (active but hidden from UI/greetings):**
  - `server/ai_employees.py` (3 lines): unlisted `/import-sravani` compatibility alias and lookup of legacy `"Sravani"` rows during in-place rename.
  - `server/tenglish.py` (5 lines): transliteration map entries retained for historical transcripts.
  - `migrations/versions/0007_rename_sravani_to_neha.py` (5 lines): reversible migration logic.
  - `tests/test_phase5_6.py` (6 lines): regression tests covering legacy rename and `/import-sravani` alias.
- **Historical documentation & repo URL (not active runtime):**
  - `README.md` (includes historical GitHub clone URL `sravani-voice-agent.git`) and prior phase completion reports/docs (`docs/00_EXISTING_SYSTEM_AUDIT.md`, `03`, `05`, `08`, `11`, `12`, `13`, `PHASE_1_BASELINE.md`, `PHASE_4/7/8_COMPLETION.md`, `PHASES_5_6/9_10_COMPLETION.md`, `USER_PANEL_PARITY_COMPLETION.md`, `PROJECT_STATUS.md`).
- **Historical call data (untouched by design):** `logs/` and `data/employee-calls/`.
- **Active UI, prompts, config, greetings:** **0 remaining references.**

## Verification commands and results

- `.\.venv\Scripts\python.exe -B -m alembic heads` → `0007 (head)` (exit 0)
- `.\.venv\Scripts\python.exe -B -m compileall -q server tests` → exit 0
- `node --check web/app.js` and `node --check web/workspace.js` → exit 0
- `.\.venv\Scripts\python.exe -B scripts/run_offline.py` → **all 9 offline suites passed** (live Gemini branches skipped)
- `.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_phase5_6.py -v` → **17/17 passed** (disposable Docker PostgreSQL 17)
- `.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_phase9_10.py -v` → **17/17 passed** (disposable Docker PostgreSQL 17)
- `.\.venv\Scripts\python.exe -B tests/test_phase3.py` → **14/14 passed** (disposable Docker PostgreSQL 17)

## Preservation confirmation

- Default voice remains `te-in-csagent-5` (verified by `test_phase1.py`, `test_integration.py`, and `test_phase5_6.py`).
- No live Gemini calls, real phone calls, deployments, or GitHub pushes were performed.
- Existing Yashoda Hospitals branding, doctors, departments, customers, recordings, bookings, and audit logs remain intact.
