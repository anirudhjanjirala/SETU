# Business User Manual (`/app/*`)

## Quick Navigation
- **Overview & CRM:** `/app/overview`, `/app/contacts`, `/app/companies`, `/app/leads`, `/app/deals`, `/app/pipelines`, `/app/tasks`
- **Operations:** `/app/products`, `/app/services`, `/app/resources`, `/app/inventory`, `/app/appointments`, `/app/calendar`
- **AI Employees & Voice:** `/app/agents`, `/app/voice-studio`, `/app/knowledge`, `/app/playground`
- **Automation & Messaging:** `/app/workflows`, `/app/inbox`, `/app/communications`, `/app/campaigns`, `/app/integrations`, `/app/telephony`
- **Analytics & Intelligence:** `/app/analytics`, `/app/reports`, `/app/intelligence`
- **Billing & White-Label:** `/app/billing`, `/app/billing/invoices`, `/app/billing/payment-methods`, `/app/settings/branding`
- **Security & Privacy (Phase 24):** `/app/settings/security`, `/app/settings/sessions`, `/app/settings/roles`, `/app/settings/permissions`, `/app/privacy/overview`, `/app/privacy/consents`, `/app/privacy/requests`, `/app/privacy/retention`, `/app/privacy/storage`

## Important Boundaries
- Telephony calls are **mock/queued only** until a carrier sandbox is configured.
- PDF invoices are labelled **TEST DOCUMENT**; live Razorpay/Stripe checkout is disabled until configured.
- Default healthcare employee **Neha** (`te-in-csagent-5`) stays preserved and isolated from unrelated businesses.
- Recovery codes and instant-lead secrets are shown **once only**; store them securely outside the browser.
