"""Phase 15 — Dependency-free document extraction, structure-aware chunking, quality checks & RAG helpers.

Supports: TXT, Markdown, FAQ, CSV, JSON, approved website text, DOCX (OOXML),
XLSX (OOXML), and PDF (stream extraction + scanned-PDF/OCR detection).
Preserves Telugu, Hindi, Tamil and English Unicode via NFC normalisation.
Never executes macros, embedded scripts, or external XML entities.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB default
MAX_ZIP_ENTRIES = 200
MAX_ZIP_UNCOMPRESSED = 20 * 1024 * 1024  # 20 MB ZIP-bomb cap
MAX_CHUNK_CHARS = 1200

SUPPORTED_TYPES = {
    "text", "faq", "markdown", "csv", "json", "pdf", "docx", "xlsx",
    "website", "catalogue", "price_list", "policy", "hours", "procedure",
}

ALLOWED_EXTENSIONS = {
    ".txt": ("text", "text/plain"),
    ".md": ("markdown", "text/markdown"),
    ".csv": ("csv", "text/csv"),
    ".json": ("json", "application/json"),
    ".pdf": ("pdf", "application/pdf"),
    ".docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}

PRICE_RE = re.compile(r"(?:₹|rs\.?|inr|usd|\$)\s*(\d[\d,]*(?:\.\d{1,2})?)", re.IGNORECASE)
HOURS_RE = re.compile(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm)\s*(?:to|-|–)\s*\d{1,2}(?::\d{2})?\s*(?:am|pm))\b", re.IGNORECASE)


def normalize_text(value: str) -> str:
    return unicodedata.normalize("NFC", value.replace("\x00", "")).strip()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def detect_language(text: str) -> str:
    """Lightweight Unicode-script language hint for TE/HI/TA/EN."""
    if not text:
        return "en"
    counts = {
        "te": sum(1 for c in text if "\u0C00" <= c <= "\u0C7F"),
        "hi": sum(1 for c in text if "\u0900" <= c <= "\u097F"),
        "ta": sum(1 for c in text if "\u0B80" <= c <= "\u0BFF"),
    }
    best_lang, best_count = max(counts.items(), key=lambda x: x[1])
    return best_lang if best_count >= 3 else "en"


@dataclass
class ExtractedSection:
    text: str
    page_number: int | None = None
    section_heading: str = ""
    sheet_name: str = ""


@dataclass
class ExtractionResult:
    status: str  # READY | PARTIALLY_PROCESSED | FAILED
    sections: list[ExtractedSection] = field(default_factory=list)
    full_text: str = ""
    metadata: dict = field(default_factory=dict)
    error_detail: str = ""


def _safe_open_zip(data: bytes) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except (zipfile.BadZipFile, OSError):
        raise ValueError("Uploaded file is not a valid ZIP/OOXML document.") from None
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        zf.close()
        raise ValueError("Document contains too many internal entries.")
    total_size = sum(info.file_size for info in infos)
    if total_size > MAX_ZIP_UNCOMPRESSED:
        zf.close()
        raise ValueError("Uncompressed document exceeds safety limit.")
    for info in infos:
        lower = info.filename.lower()
        if lower.endswith("vbaproject.bin") or "macro" in lower:
            # Never execute macros; flag only in metadata
            continue
    return zf


def _safe_xml(raw: bytes) -> ET.Element:
    # Block DOCTYPE / entity expansion attempts before parsing
    if b"<!DOCTYPE" in raw[:4096].upper() or b"<!ENTITY" in raw[:4096].upper():
        raise ValueError("XML DOCTYPE/ENTITY declarations are rejected for security.")
    return ET.fromstring(raw)


def _safe_read_zip_entry(zf: zipfile.ZipFile, name: str, max_bytes: int = MAX_ZIP_UNCOMPRESSED) -> bytes:
    """Read a ZIP member with a hard decompressed-byte cap to block spoofed-header ZIP bombs."""
    chunks: list[bytes] = []
    total = 0
    with zf.open(name, "r") as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("Uncompressed document entry exceeds safety limit.")
            chunks.append(chunk)
    return b"".join(chunks)


def extract_docx(data: bytes) -> ExtractionResult:
    try:
        with _safe_open_zip(data) as zf:
            if "word/document.xml" not in zf.namelist():
                return ExtractionResult(status="FAILED", error_detail="DOCX missing word/document.xml.")
            macros_present = any("vbaproject" in n.lower() for n in zf.namelist())
            root = _safe_xml(_safe_read_zip_entry(zf, "word/document.xml"))
    except (ValueError, ET.ParseError) as exc:
        return ExtractionResult(status="FAILED", error_detail=f"DOCX extraction failed: {exc}")

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    sections: list[ExtractedSection] = []
    current_heading = ""
    current_lines: list[str] = []

    def flush():
        if current_lines:
            sections.append(ExtractedSection(
                text=normalize_text("\n".join(current_lines)),
                section_heading=current_heading[:300],
            ))
            current_lines.clear()

    body = root.find("w:body", ns)
    if body is None:
        return ExtractionResult(status="FAILED", error_detail="DOCX contains no document body.")

    headings_found: list[str] = []
    for child in body:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            pstyle = child.find("./w:pPr/w:pStyle", ns)
            style_val = pstyle.attrib.get(f"{{{ns['w']}}}val", "") if pstyle is not None else ""
            txt = "".join(t.text or "" for t in child.findall(".//w:t", ns)).strip()
            if not txt:
                continue
            if re.match(r"Heading\d", style_val, re.IGNORECASE) or style_val.lower() == "title":
                flush()
                current_heading = txt
                headings_found.append(txt)
            else:
                current_lines.append(txt)
        elif tag == "tbl":
            rows = []
            for tr in child.findall("./w:tr", ns):
                cells = [
                    " ".join(t.text or "" for t in tc.findall(".//w:t", ns)).strip()
                    for tc in tr.findall("./w:tc", ns)
                ]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                header = rows[0]
                current_lines.append(f"Table header: {header}")
                for r in rows[1:]:
                    current_lines.append(f"{header} => {r}")
    flush()

    full = "\n\n".join(
        (f"## {s.section_heading}\n{s.text}" if s.section_heading else s.text) for s in sections
    ).strip()
    if not full:
        return ExtractionResult(status="FAILED", error_detail="DOCX contains no extractable text.")
    return ExtractionResult(
        status="READY",
        sections=sections,
        full_text=full,
        metadata={"headings": headings_found, "macros_ignored": macros_present, "format": "docx"},
    )


def _col_index(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def extract_xlsx(data: bytes) -> ExtractionResult:
    try:
        with _safe_open_zip(data) as zf:
            names = set(zf.namelist())
            if "xl/workbook.xml" not in names:
                return ExtractionResult(status="FAILED", error_detail="XLSX missing xl/workbook.xml.")
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                sroot = _safe_xml(_safe_read_zip_entry(zf, "xl/sharedStrings.xml"))
                for si in sroot:
                    if si.tag.endswith("}si") or si.tag == "si":
                        shared.append("".join(el.text or "" for el in si.iter() if el.tag.endswith("}t") or el.tag == "t"))
            wb_root = _safe_xml(_safe_read_zip_entry(zf, "xl/workbook.xml"))
            sheet_names: list[str] = []
            for el in wb_root.iter():
                if el.tag.endswith("}sheet") or el.tag == "sheet":
                    sheet_names.append(el.attrib.get("name", f"Sheet{len(sheet_names)+1}"))
            sheet_files = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
            sections: list[ExtractedSection] = []
            sheets_meta: list[dict] = []
            for idx, sfile in enumerate(sheet_files):
                sname = sheet_names[idx] if idx < len(sheet_names) else Path(sfile).stem
                root = _safe_xml(_safe_read_zip_entry(zf, sfile))
                rows: list[list[str]] = []
                for row_el in root.iter():
                    if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                        continue
                    row_map: dict[int, str] = {}
                    for c_el in row_el:
                        if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                            continue
                        ref = c_el.attrib.get("r", "A1")
                        ctype = c_el.attrib.get("t", "")
                        val = ""
                        if ctype == "inlineStr":
                            val = "".join(el.text or "" for el in c_el.iter() if el.tag.endswith("}t") or el.tag == "t")
                        else:
                            v_el = next((x for x in c_el if x.tag.endswith("}v") or x.tag == "v"), None)
                            if v_el is not None and v_el.text is not None:
                                if ctype == "s":
                                    sidx = int(v_el.text)
                                    val = shared[sidx] if 0 <= sidx < len(shared) else ""
                                elif ctype == "b":
                                    val = "true" if v_el.text == "1" else "false"
                                else:
                                    val = v_el.text
                        row_map[_col_index(ref)] = val.strip()
                    if row_map:
                        width = max(row_map) + 1
                        rows.append([row_map.get(i, "") for i in range(width)])
                if not rows:
                    continue
                headers = rows[0]
                sheets_meta.append({"sheet": sname, "headers": headers, "rows": len(rows) - 1})
                # Keep header paired with every row so prices/SKUs never lose context
                lines = []
                for r in rows[1:]:
                    if any(r):
                        pairs = [f"{headers[i] if i < len(headers) and headers[i] else f'Col{i+1}'}: {val}"
                                 for i, val in enumerate(r) if val]
                        if pairs:
                            lines.append(" | ".join(pairs))
                if not lines:
                    lines.append(" | ".join(h for h in headers if h))
                sections.append(ExtractedSection(
                    text=normalize_text("\n".join(lines)),
                    section_heading=" | ".join(h for h in headers if h)[:300],
                    sheet_name=sname[:150],
                ))
    except (ValueError, ET.ParseError, KeyError) as exc:
        return ExtractionResult(status="FAILED", error_detail=f"XLSX extraction failed: {exc}")

    if not sections:
        return ExtractionResult(status="FAILED", error_detail="XLSX contains no extractable sheet data.")
    full = "\n\n".join(f"### Sheet: {s.sheet_name}\n{s.text}" for s in sections)
    return ExtractionResult(
        status="READY",
        sections=sections,
        full_text=full,
        metadata={"format": "xlsx", "sheets": sheets_meta},
    )


def _decode_pdf_literal(raw: bytes) -> str:
    raw = raw.replace(b"\\n", b"\n").replace(b"\\r", b"\r").replace(b"\\t", b"\t")
    raw = raw.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
    try:
        if raw.startswith(b"\xfe\xff"):
            return raw[2:].decode("utf-16-be", errors="ignore")
        return raw.decode("utf-8", errors="ignore")
    except Exception:
        return raw.decode("latin-1", errors="ignore")


def extract_pdf(data: bytes) -> ExtractionResult:
    """Pure-Python PDF page text extractor with scanned-PDF/OCR detection."""
    if not data.startswith(b"%PDF-"):
        return ExtractionResult(status="FAILED", error_detail="File does not have a valid PDF header.")
    has_images = b"/Subtype /Image" in data or b"/Subtype/Image" in data
    page_count = max(1, len(re.findall(rb"/Type\s*/Page\b", data)))

    extracted_pages: list[str] = []
    # Extract FlateDecode & plain streams
    stream_re = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
    for m in stream_re.finditer(data):
        raw_stream = m.group(1)
        payload = None
        try:
            payload = zlib.decompress(raw_stream)
        except zlib.error:
            if b"BT" in raw_stream and b"ET" in raw_stream:
                payload = raw_stream
        if not payload or (b"Tj" not in payload and b"TJ" not in payload):
            continue
        texts: list[str] = []
        for lit in re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", payload):
            t = _decode_pdf_literal(lit).strip()
            if t:
                texts.append(t)
        for arr in re.findall(rb"\[(.*?)\]\s*TJ", payload, re.DOTALL):
            parts = [_decode_pdf_literal(x) for x in re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", arr)]
            joined = "".join(parts).strip()
            if joined:
                texts.append(joined)
        if texts:
            extracted_pages.append(normalize_text(" ".join(texts)))

    if not extracted_pages:
        if has_images:
            return ExtractionResult(
                status="PARTIALLY_PROCESSED",
                full_text="",
                metadata={"format": "pdf", "pages": page_count, "ocr_required": True, "ocr_available": False},
                error_detail="PDF appears to be scanned/image-only. OCR is not available in this environment.",
            )
        return ExtractionResult(
            status="FAILED",
            metadata={"format": "pdf", "pages": page_count},
            error_detail="PDF contains no extractable text streams (unsupported encoding or empty PDF).",
        )

    sections = [
        ExtractedSection(text=pt, page_number=i + 1, section_heading=f"Page {i + 1}")
        for i, pt in enumerate(extracted_pages)
    ]
    full = "\n\n".join(f"[Page {s.page_number}]\n{s.text}" for s in sections)
    return ExtractionResult(
        status="READY",
        sections=sections,
        full_text=full,
        metadata={"format": "pdf", "pages": max(page_count, len(sections)), "ocr_required": False, "ocr_available": False},
    )


def extract_csv_text(text: str) -> ExtractionResult:
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error as exc:
        return ExtractionResult(status="FAILED", error_detail=f"CSV parse failed: {exc}")
    if not rows:
        return ExtractionResult(status="FAILED", error_detail="CSV is empty.")
    if len(rows) > 20001 or any(len(r) > 150 for r in rows):
        return ExtractionResult(status="FAILED", error_detail="CSV exceeds row or column safety limits.")
    headers = [c.strip() for c in rows[0]]
    lines = []
    for row in rows[1:]:
        if any(c.strip() for c in row):
            pairs = [
                f"{headers[i] if i < len(headers) and headers[i] else f'Col{i+1}'}: {cell.strip()}"
                for i, cell in enumerate(row) if cell.strip()
            ]
            if pairs:
                lines.append(" | ".join(pairs))
    if not lines:
        lines.append(" | ".join(h for h in headers if h))
    sec = ExtractedSection(text=normalize_text("\n".join(lines)), section_heading=" | ".join(h for h in headers if h)[:300])
    return ExtractionResult(
        status="READY", sections=[sec], full_text=sec.text,
        metadata={"format": "csv", "headers": headers, "rows": max(0, len(rows) - 1)},
    )


def _flatten_json(obj, prefix: str = "") -> list[str]:
    lines: list[str] = []
    if isinstance(obj, dict):
        parts = []
        nested = []
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                nested.append((f"{prefix}.{k}" if prefix else str(k), v))
            else:
                parts.append(f"{k}: {v}")
        if parts:
            lines.append((f"{prefix} => " if prefix else "") + " | ".join(parts))
        for nk, nv in nested:
            lines.extend(_flatten_json(nv, nk))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            lines.extend(_flatten_json(item, f"{prefix}[{i}]" if prefix else f"item[{i}]"))
    else:
        lines.append(f"{prefix}: {obj}" if prefix else str(obj))
    return lines


def extract_json_text(text: str) -> ExtractionResult:
    try:
        data = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        return ExtractionResult(status="FAILED", error_detail=f"Invalid JSON: {exc}")
    if not isinstance(data, (dict, list)):
        return ExtractionResult(status="FAILED", error_detail="JSON must be an object or array.")
    lines = _flatten_json(data)
    full = normalize_text("\n".join(lines))
    if not full:
        return ExtractionResult(status="FAILED", error_detail="JSON contains no readable content.")
    return ExtractionResult(
        status="READY",
        sections=[ExtractedSection(text=full)],
        full_text=full,
        metadata={"format": "json", "entries": len(lines)},
    )


def extract_plain_or_markdown(text: str, source_type: str) -> ExtractionResult:
    norm = normalize_text(text)
    if not norm:
        return ExtractionResult(status="FAILED", error_detail="Document content is empty.")
    sections: list[ExtractedSection] = []
    current_heading = ""
    buf: list[str] = []

    def flush():
        if buf:
            sections.append(ExtractedSection(
                text=normalize_text("\n".join(buf)),
                section_heading=current_heading[:300],
            ))
            buf.clear()

    for line in norm.splitlines():
        m = re.match(r"^#{1,6}\s+(.+)$", line.strip())
        if m:
            flush()
            current_heading = m.group(1).strip()
        else:
            buf.append(line)
    flush()
    if not sections:
        sections.append(ExtractedSection(text=norm))
    return ExtractionResult(
        status="READY",
        sections=sections,
        full_text=norm,
        metadata={"format": source_type, "sections": len(sections)},
    )


def extract_document(source_type: str, *, text: str = "", raw_bytes: bytes | None = None) -> ExtractionResult:
    if raw_bytes is not None and len(raw_bytes) > MAX_UPLOAD_BYTES:
        return ExtractionResult(status="FAILED", error_detail=f"File exceeds {MAX_UPLOAD_BYTES // (1024*1024)} MB limit.")
    if source_type == "docx":
        if not raw_bytes:
            return ExtractionResult(status="FAILED", error_detail="DOCX upload bytes required.")
        return extract_docx(raw_bytes)
    if source_type == "xlsx":
        if not raw_bytes:
            return ExtractionResult(status="FAILED", error_detail="XLSX upload bytes required.")
        return extract_xlsx(raw_bytes)
    if source_type == "pdf":
        if not raw_bytes:
            return ExtractionResult(status="PARTIALLY_PROCESSED", metadata={"format": "pdf", "ocr_available": False},
                                    error_detail="PDF upload bytes required; scanned PDFs need OCR which is unavailable.")
        return extract_pdf(raw_bytes)
    if source_type == "csv":
        return extract_csv_text(text or (raw_bytes.decode("utf-8", errors="replace") if raw_bytes else ""))
    if source_type == "json":
        return extract_json_text(text or (raw_bytes.decode("utf-8", errors="replace") if raw_bytes else ""))
    return extract_plain_or_markdown(text or (raw_bytes.decode("utf-8", errors="replace") if raw_bytes else ""), source_type)


def chunk_sections(sections: list[ExtractedSection], *, filename: str = "", max_chars: int = MAX_CHUNK_CHARS) -> list[dict]:
    """Structure-aware chunker preserving headers, sheet names, page numbers, and complete lines."""
    chunks: list[dict] = []
    idx = 0
    for sec in sections:
        lines = [ln for ln in sec.text.splitlines() if ln.strip()]
        if not lines:
            continue
        buf: list[str] = []
        buf_len = 0
        for line in lines:
            if buf and buf_len + len(line) + 1 > max_chars:
                joined = "\n".join(buf)
                chunks.append({
                    "chunk_index": idx, "filename": filename[:255],
                    "page_number": sec.page_number, "section_heading": sec.section_heading[:300],
                    "sheet_name": sec.sheet_name[:150], "language": detect_language(joined),
                    "text": joined, "checksum": sha256_bytes(joined.encode("utf-8")),
                })
                idx += 1
                buf, buf_len = [], 0
            buf.append(line)
            buf_len += len(line) + 1
        if buf:
            joined = "\n".join(buf)
            chunks.append({
                "chunk_index": idx, "filename": filename[:255],
                "page_number": sec.page_number, "section_heading": sec.section_heading[:300],
                "sheet_name": sec.sheet_name[:150], "language": detect_language(joined),
                "text": joined, "checksum": sha256_bytes(joined.encode("utf-8")),
            })
            idx += 1
    return chunks


def analyze_quality(sources: list[dict]) -> dict:
    """Detect missing content, duplicates, expired docs, conflicting prices & working hours."""
    warnings: list[dict] = []
    seen_checksums: dict[str, str] = {}
    price_claims: dict[str, set[str]] = {}
    hours_claims: set[str] = set()

    for s in sources:
        sid, name, content = s["id"], s["name"], s.get("content", "")
        if not content.strip():
            warnings.append({"severity": "error", "code": "empty_content", "source_id": sid, "source_name": name,
                             "recommendation": "Add extracted or manual text so this source is searchable."})
        cs = s.get("checksum")
        if cs and cs in seen_checksums:
            warnings.append({"severity": "warning", "code": "duplicate_source", "source_id": sid, "source_name": name,
                             "recommendation": f"Duplicate content matches '{seen_checksums[cs]}'. Consider archiving one copy."})
        elif cs:
            seen_checksums[cs] = name
        if s.get("expired"):
            warnings.append({"severity": "error", "code": "expired_source", "source_id": sid, "source_name": name,
                             "recommendation": "Document passed its expiration date. Update or archive it."})
        if s.get("status") == "PARTIALLY_PROCESSED":
            warnings.append({"severity": "warning", "code": "ocr_required", "source_id": sid, "source_name": name,
                             "recommendation": "Upload a text-searchable version or enable OCR."})
        if "unverified" in content.lower() or "null" in content.lower():
            warnings.append({"severity": "info", "code": "unverified_marker", "source_id": sid, "source_name": name,
                             "recommendation": "Contains UNVERIFIED/NULL markers. Verify missing fees or schedules before publishing."})
        for line in content.splitlines():
            pmatches = PRICE_RE.findall(line)
            if pmatches:
                key = re.sub(r"[^a-z0-9]+", " ", line.lower().split(":")[0][:40]).strip()
                if key:
                    price_claims.setdefault(key, set()).update(pmatches)
            for h in HOURS_RE.findall(line):
                hours_claims.add(re.sub(r"\s+", " ", h.lower()))

    for key, vals in price_claims.items():
        if len(vals) > 1:
            warnings.append({"severity": "warning", "code": "conflicting_prices", "source_id": None, "source_name": key,
                             "recommendation": f"Conflicting prices detected for '{key}': {sorted(vals)}."})
    if len(hours_claims) > 2:
        warnings.append({"severity": "info", "code": "multiple_hours", "source_id": None, "source_name": "working_hours",
                         "recommendation": f"Multiple working-hour statements found: {sorted(hours_claims)[:5]}."})
    return {
        "total_sources": len(sources),
        "warnings_count": len(warnings),
        "warnings": warnings,
    }
