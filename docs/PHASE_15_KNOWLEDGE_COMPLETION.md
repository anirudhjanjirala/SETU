# Phase 15 completion report · Advanced Business Knowledge Engine & RAG

## Pre-flight finding

The previous final verification command exited 1 strictly because Windows PowerShell 5.1 treats `git diff --check` stderr LF/CRLF warnings as a `NativeCommandError`. Running via `cmd /c "git diff --check 2>&1"` exited `0` with zero whitespace or merge errors. All syntax checks (`compileall`, `node --check`) exited `0`.

## Implemented

- **Migration `0010_knowledge_engine.py`:** Extended `ai_knowledge_sources` with `checksum`, `language`, `filename`, `description`, `status` (10 explicit states), `error_detail`, `metadata`, `expires_at`, `archived`, `published_version`, `owner_id`, `file_size_bytes`, and expanded `source_type` check constraint (`text`, `faq`, `markdown`, `csv`, `json`, `pdf`, `docx`, `xlsx`, `website`, `catalogue`, `price_list`, `policy`, `hours`, `procedure`). Added forced-RLS tables `ai_knowledge_versions`, `ai_knowledge_chunks` (generated `tsvector` with `'simple'` GIN index), `ai_knowledge_aliases`, and append-only `ai_knowledge_processing_log`.
- **Dependency-free document engine (`server/knowledge_engine.py`):**
  - Real OOXML **DOCX** extraction (headings + tables preserving header-row association).
  - Real OOXML **XLSX** extraction (sheet names + `sharedStrings` + header-row pairing).
  - Pure-Python **PDF** FlateDecode stream extraction (page numbers) + scanned/image-only PDF detection flagged `PARTIALLY_PROCESSED` with explicit OCR-unavailable notice.
  - **CSV**, **JSON**, **Markdown**, **TXT**, **FAQ**, **policy**, **catalogue**, **price_list**, **hours** with Unicode NFC preservation for Telugu, Hindi, Tamil, and English.
  - ZIP-bomb caps, XML DOCTYPE/ENTITY rejection, zero macro/script execution, SHA-256 deduplication.
  - Structure-aware chunker preserving filename, page number, section heading, sheet name, language, and checksum.
  - Quality analyzer detecting empty content, duplicates, expired docs, OCR-required PDFs, unverified/NULL markers, conflicting prices, and multiple working-hour claims.
- **APIs (`server/knowledge_api.py`):** `/api/v1/workspaces/{wid}/knowledge/{sources,upload,sources/{id},sources/{id}/versions,rollback,status,archive,restore,search,aliases,quality,history}`.
- **Retrieval mode (honest):** `hybrid_fts_keyword` (PostgreSQL `simple` GIN full-text search + keyword + configurable alias expansion). `pgvector` is not installed (`semantic_vector_active: false`, `pgvector_available: false`); zero paid embeddings or large local models used.
- **UI (`/app/knowledge/*`):** Sources, Upload, Search & RAG test, Quality report, and Processing History tabs.

## Verification

- `tests/test_phase15_16.py` (disposable PostgreSQL 17, revision `0011`) → **6/6 passed** (real synthetic DOCX, XLSX, searchable PDF, scanned PDF, Telugu FAQ, alias expansion, cross-workspace isolation, versioning/rollback/archive exclusion, quality report, forced RLS on all 4 tables).
- Browser-verified interactively across `/app/knowledge/{sources,upload,search,quality,history}` with zero JS console errors.
