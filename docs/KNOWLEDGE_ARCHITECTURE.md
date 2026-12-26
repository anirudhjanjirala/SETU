# Knowledge Architecture (Phase 15)

- **Ingestion:** `server/knowledge_engine.py` parses TXT, Markdown, FAQ, CSV, JSON, DOCX (OOXML), XLSX (OOXML), and PDF (FlateDecode stream extraction) using Python stdlib only — zero macro/script execution, XML DOCTYPE/ENTITY rejection, 5 MB upload cap, 20 MB ZIP uncompressed cap.
- **Multilingual normalization:** Unicode NFC normalization preserves Telugu (`te`), Hindi (`hi`), Tamil (`ta`), and English (`en`).
- **Chunking:** Preserves filename, page number (PDF), section heading (DOCX/MD), sheet name & paired header-row context (XLSX/CSV), language hint, and SHA-256 checksum.
- **Storage & Isolation:** PostgreSQL forced-RLS tables (`ai_knowledge_sources`, `ai_knowledge_versions`, `ai_knowledge_chunks`, `ai_knowledge_aliases`, `ai_knowledge_processing_log`) with generated `tsvector` GIN index using `'simple'` configuration (non-stemming, safe for Indic scripts).
- **Retrieval:** `hybrid_fts_keyword` (PostgreSQL `ts_rank` + keyword + workspace alias expansion), strictly filtered by workspace, branch, employee assignment, published status, non-archived flag, and `expires_at`. `pgvector` is checked dynamically and reported honestly as `pgvector_available: false` when absent.
- **Scanned PDFs:** Flagged `PARTIALLY_PROCESSED` with explicit OCR-unavailable notice.
