# Provider Setup Requirements & Current Honesty Status

No real external communication, OAuth, payment, or telephony provider credentials are currently configured in this repository. All external integrations remain disabled/mock by default.

| Provider / Service | Current Status | Supported Locally | Required Before Live Activation |
| --- | --- | --- | --- |
| **Gemini Live (`te-in-csagent-5`)** | `IMPLEMENTED_OFFLINE_ONLY` | Offline suites, simulated WS audio integration tests | Authorised `GEMINI_API_KEY`, human listening QA for HI/TA cross-lingual speech |
| **WhatsApp Business Platform** | `MOCK` / `PROVIDER_BLOCKED` | Simulated inbound/outbound, templates, dedup, opt-out | Meta Business Account, approved WABA phone ID, system user token, webhook verify token, approved templates |
| **SMS Gateway** | `MOCK` / `PROVIDER_BLOCKED` | Template rendering, GSM-7/UCS-2 segment estimator, scheduling, consent | Authorised SMS aggregator credentials, sender ID & DLT template registration (India) |
| **Transactional Email / SMTP** | `MOCK` / `PROVIDER_BLOCKED` | Composer, HTML sanitisation, delivery dedup, consent | Verified SMTP/API provider, SPF/DKIM/DMARC domain records |
| **Google Calendar** | `MOCK` | Local calendar simulator (create/conflict/update/cancel) | Google Cloud OAuth app, redirect URI, calendar scopes, encrypted token vault |
| **Google Sheets** | `MOCK` | Dry-run import preview, dedup, formula-safe CSV export | Google Cloud OAuth app, Sheets scope, encrypted token vault |
| **Zoho / Salesforce / HubSpot / ERPNext / Odoo** | `UNCONFIGURED` (scaffold) | Catalog listing, connection metadata | Vendor OAuth app/API token, field-mapping approval, sandbox validation |
| **Exotel / Twilio / Plivo / Generic SIP** | `UNCONFIGURED` (mock simulator active) | Phase 9–10 mock attempts, routing, 12-state transfer, pure-Python media bridge | Carrier account, verified business phone numbers, signed webhook secret, SIP/WebSocket media endpoint, compliance review |
| **Payment Gateway** | `PROVIDER_BLOCKED` | Plans, wallets, immutable ledger, reservations, mock non-billable | Payment processor account, signed webhook handler, tax/invoice compliance |
