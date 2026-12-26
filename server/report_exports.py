"""Phase 22 — Real stdlib downloadable CSV (formula-safe), XLSX (OOXML zip), and PDF-1.4 report exporters.

Zero external packages required; Windows 11 & Python 3.14 compatible.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape as xml_escape

from server.integrations_engine import escape_csv_cell


def export_csv(title: str, headers: list[str], rows: list[list], *, meta: dict | None = None) -> bytes:
    lines = []
    if meta:
        lines.append(f"# Report: {escape_csv_cell(title)}")
        lines.append(f"# Generated: {meta.get('generated_at', datetime.now(timezone.utc).isoformat())}")
        if meta.get("business_name"):
            lines.append(f"# Business: {escape_csv_cell(meta['business_name'])}")
    lines.append(",".join('"' + escape_csv_cell(h).replace('"', '""') + '"' for h in headers))
    for r in rows:
        lines.append(",".join('"' + escape_csv_cell(c).replace('"', '""') + '"' for c in r))
    return "\n".join(lines).encode("utf-8-sig")


def _col_letter(idx: int) -> str:
    res = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def export_xlsx(title: str, headers: list[str], rows: list[list]) -> bytes:
    """Build a valid minimal OOXML .xlsx workbook using only stdlib zipfile + XML."""
    sheet_rows = [headers] + rows
    row_xml_parts = []
    for r_idx, row in enumerate(sheet_rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                txt = xml_escape(escape_csv_cell(val))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{txt}</t></is></c>')
        row_xml_parts.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml_parts)}</sheetData></worksheet>'
    )
    safe_title = xml_escape((title or "Report")[:31].replace("/", "-").replace("\\", "-"))
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{safe_title}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"))
    return buf.getvalue()


def _pdf_escape(text: str) -> str:
    ascii_safe = str(text or "").encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def export_pdf(title: str, headers: list[str], rows: list[list], *, meta: dict | None = None) -> bytes:
    """Build a valid single-page PDF-1.4 document with Helvetica typography using only stdlib."""
    lines = [
        title or "Report",
        f"Generated: {(meta or {}).get('generated_at', datetime.now(timezone.utc).isoformat())}",
    ]
    if meta and meta.get("business_name"):
        lines.append(f"Business: {meta['business_name']}")
    if meta and meta.get("date_range"):
        lines.append(f"Range: {meta['date_range']}")
    lines.append("-" * 72)
    lines.append(" | ".join(str(h) for h in headers))
    lines.append("-" * 72)
    for r in rows[:45]:
        lines.append(" | ".join(str(c) for c in r)[:110])

    text_cmds = ["BT", "/F1 10 Tf", "40 760 Td", "14 TL"]
    for line in lines:
        text_cmds.append(f"({_pdf_escape(line)}) Tj T*")
    text_cmds.append("ET")
    stream_bytes = "\n".join(text_cmds).encode("latin-1")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_bytes)} >> stream\n".encode("latin-1") + stream_bytes + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for o in objs:
        offsets.append(len(out))
        out.extend(o)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)
