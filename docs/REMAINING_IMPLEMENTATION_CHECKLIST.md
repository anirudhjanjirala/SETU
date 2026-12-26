# Remaining Implementation Checklist

This list distinguishes product work from external-provider dependencies. Items are not marked complete solely because a route, model or simulator exists.

## P0 — Critical correctness and data integrity

- [ ] Independently review authentication lifecycle, session revocation, rate limits, staff MFA and account recovery for production use.
- [ ] Define consent capture, withdrawal, lawful recording policy, customer identity verification and purpose-limited support access.
- [ ] Design encrypted recording/transcript object storage, access audit, retention schedule and automated deletion; test deletion and restore behavior without touching customer data.
- [ ] Verify tenant and branch authorization plus forced RLS on every new/changed table, worker path, cache key and file reference.
- [ ] Establish production-safe secret management and redacted structured audit/operational logs.
- [ ] Review all scheduled/background work for durable idempotency, leases, retry ceilings and cancellation/opt-out races.
- [ ] Replace demo/legacy shared hospital data and local booking assumptions with explicit tenant-owned data boundaries before real customer use.

## P1 — Required product functionality

- [ ] Reconcile Phase 22 metric definitions with customer, sales, employee, campaign, voice, appointment, financial, communication, workflow and integration analytics; document gaps and source tables.
- [ ] Implement and prove scheduled report due-time execution, retries, delivery status and cancellation; keep external delivery separate until a provider is configured.
- [ ] Verify saved dashboard layout editing and report drill-down end to end with workspace permissions.
- [ ] Establish a durable completed-call → intelligence analysis pipeline and verify quality, language, grounding, knowledge gaps, recommendation review and A/B outcome lifecycle.
- [ ] Build provider-neutral external integration interfaces and production adapters only after credentials, sandbox, consent, and ownership are approved.
- [ ] Complete authoritative scheduling and product/service integration for a selected business source before claiming live booking.

## P2 — Product quality and usability

- [ ] Run authenticated synthetic browser flows for business Owner, restricted workspace role and platform admin.
- [ ] Verify workspace switching; CRM, employees, voice studio, knowledge, operations, workflows, inbox, integrations, telephony, billing, analytics, reports and intelligence meaningful actions and persistence.
- [ ] Verify at 360×800, 390×844, 768×1024, 1366×768, 1536×864 and 1920×1080; test light, dark and system themes and inspect console errors.
- [ ] Capture review screenshots from the synthetic fixture and attach them to the quality report.
- [ ] Resolve Phase 22 funnel label and intelligence card spacing polish documented in the Part 3 gate.
- [ ] Reconcile stale/duplicated phase tables in `docs/12_DEVELOPMENT_ROADMAP.md` and align status, feature matrix and phase reports.
- [ ] Add end-to-end coverage for analytics domains, report schedules, intelligence worker lifecycle, and admin permission denials.

## P3 — Optional enhancements

- [ ] Evaluate pgvector or another retrieval index only after quality/cost evaluation; current text/keyword retrieval is distinct from semantic embeddings.
- [ ] Add OCR only with an explicit local/provider choice and fixture corpus.
- [ ] Improve custom analytics authoring, export usability and operational dashboards after metric definitions are signed off.
- [ ] Add additional industry templates and configurable business terminology based on verified product demand.

## PROVIDER_BLOCKED — Requires external provider setup and authorization

- [ ] Live Gemini session and voice-quality verification (no paid/live calls in takeover).
- [ ] PSTN/SIP inbound/outbound numbers, media streaming, transfer and provider callbacks; current telephony is mock/interface level.
- [ ] Real SMS, WhatsApp and email delivery; current local simulators do not prove external delivery.
- [ ] OAuth-connected calendar/CRM/Sheets systems; simulators and webhook boundaries are not live integrations.
- [ ] Payment gateway settlement, refunds, invoicing delivery and revenue recognition; ledger tests do not equal payment processing.
- [ ] External hospital scheduling authority and customer appointment confirmation.
- [ ] LLM-generated conversation analysis; current intelligence is rule-based and optional model analysis is not verified.
- [ ] Any cloud object storage, hosted embedding, OCR, or report email service requiring credentials or spend.

## Planned sequence (preserved)

- Phase 24: account security, privacy, MFA, encrypted storage and data lifecycle.
- Phase 25: scalability, background workers, distributed coordination and operational reliability.
- Phase 26: commercial SaaS operations, subscriptions, billing, invoicing and white-label business configuration.
- Phase 27: complete UI/UX refinement and end-to-end business verification.
- Phase 28: production readiness, backup restoration, deployment preparation and final quality gate.

No Phase 24 implementation was started during takeover.
