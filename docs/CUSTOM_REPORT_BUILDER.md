# Custom Report Builder & Export Engine (Phase 22)

## Typed Query Builder (`server/analytics_api.py`)

- Strictly allowlisted `ALLOWED_SOURCES`: `contacts`, `leads`, `deals`, `calls`, `appointments`, `campaigns`, `messages`, `workflows`, `usage`.
- **Zero raw SQL execution** from client payloads.
- Saved reports (`bi_saved_reports`) enforce forced RLS and recheck workspace permissions on every run/export.
- Scheduled reports (`bi_scheduled_reports`) persist cadence (`daily`/`weekly`/`monthly`) and format (`csv`/`xlsx`/`pdf`) with `delivery_status: local_only` (external email delivery remains `PROVIDER_BLOCKED`).

## Real Stdlib Exporters (`server/report_exports.py`)

| Format | Endpoint | Implementation |
| --- | --- | --- |
| **CSV** | `GET /analytics/reports/{id}/export?fmt=csv` | UTF-8 BOM + formula-injection escaping (`escape_csv_cell`) + metadata header comments. |
| **XLSX** | `GET /analytics/reports/{id}/export?fmt=xlsx` | Pure-Python OOXML ZIP workbook (`[Content_Types].xml`, `xl/workbook.xml`, `xl/worksheets/sheet1.xml`). |
| **PDF** | `GET /analytics/reports/{id}/export?fmt=pdf` | Valid PDF-1.4 document with Helvetica typography, metadata header, and table rows. |
