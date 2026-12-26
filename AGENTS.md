# Repository instructions for Codex

- Read `docs/PROJECT_STATUS.md` and the relevant phase completion report before changing code.
- Preserve existing customer/business data, recordings, logs, bookings, financial history, migrations, configuration and unrelated working-tree edits. Never reset or clean the checkout.
- Preserve Neha as the current default AI employee and `te-in-csagent-5` as the default voice unless the user explicitly directs otherwise.
- Keep workspace and branch ownership enforced in server code and PostgreSQL RLS. Treat browser IDs and model-generated arguments as untrusted.
- Use disposable databases for migration, RLS, concurrency and destructive tests. Never aim test migrations at persistent application data.
- Run relevant existing regressions; do not weaken assertions. Avoid live Gemini, carrier, messaging and payment calls unless explicitly authorized and safely isolated.
- Keep mock, offline, simulator, provider-blocked and live-verified behavior clearly distinguished in code and documentation.
- Update project status and the relevant completion report after each authorized phase. Never report an unverified route, provider, worker or UI interaction as complete.
- Do not deploy, commit or push without explicit authorization.
- Keep credentials and private customer data out of source, logs, documentation and tool output.
