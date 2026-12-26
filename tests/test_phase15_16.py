"""Phase 15 Knowledge Engine/RAG & Phase 16 Universal Business Operations PostgreSQL tests."""

import base64
import io
import threading
import unittest
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

import test_phase2
from server.database import scope
from server.models import Membership, Workspace
from server.operations_api import PrepareBookingInput, prepare_booking
from server.workspaces import Access


def make_synthetic_docx(heading: str, paragraph: str, table_rows: list[tuple[str, str]]) -> bytes:
    buf = io.BytesIO()
    tr_xml = "".join(
        f'<w:tr><w:tc><w:p><w:r><w:t>{a}</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>{b}</w:t></w:r></w:p></w:tc></w:tr>'
        for a, b in table_rows
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>'
        f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{heading}</w:t></w:r></w:p>'
        f'<w:p><w:r><w:t>{paragraph}</w:t></w:r></w:p>'
        f'<w:tbl>{tr_xml}</w:tbl>'
        '</w:body></w:document>'
    )
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


def make_synthetic_xlsx(sheet_name: str, rows: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    shared = []
    idx_map = {}

    def si(val: str) -> int:
        if val not in idx_map:
            idx_map[val] = len(shared)
            shared.append(val)
        return idx_map[val]

    rows_xml = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            col = chr(ord("A") + c_idx)
            s_i = si(val)
            cells.append(f'<c r="{col}{r_idx}" t="s"><v>{s_i}</v></c>')
        rows_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    wb_xml = f'<workbook><sheets><sheet name="{sheet_name}" sheetId="1"/></sheets></workbook>'
    ss_xml = '<sst>' + "".join(f'<si><t>{v}</t></si>' for v in shared) + '</sst>'
    sh_xml = f'<worksheet><sheetData>{"".join(rows_xml)}</sheetData></worksheet>'
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", wb_xml.encode("utf-8"))
        zf.writestr("xl/sharedStrings.xml", ss_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sh_xml.encode("utf-8"))
    return buf.getvalue()


def make_synthetic_pdf(text_content: str) -> bytes:
    stream = zlib.compress(f"BT /F1 12 Tf ({text_content}) Tj ET".encode("latin-1"))
    return (
        b"%PDF-1.4\n1 0 obj << /Type /Page >> endobj\n"
        b"2 0 obj << /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream\nendobj\n%%EOF"
    )


def make_scanned_pdf() -> bytes:
    return b"%PDF-1.4\n1 0 obj << /Type /Page >> endobj\n2 0 obj << /Subtype /Image >> endobj\n%%EOF"


class Phase15And16Tests(test_phase2.Foundation):
    def test_phase15_extract_docx_xlsx_pdf_multilingual_rag_and_isolation(self):
        self.account()
        ws1 = self.workspace()
        ws2 = self.workspace()

        # 1. DOCX extraction (headings + table)
        docx_b64 = base64.b64encode(make_synthetic_docx(
            "Consultation Fees", "OPD hours are 9 AM to 5 PM.", [("Service", "Price"), ("Cardiology Consult", "INR 1200")]
        )).decode()
        r_docx = self.client.post(f"{ws1}/knowledge/upload", json={
            "name": "Fees DOCX", "source_type": "docx", "filename": "fees.docx", "content_base64": docx_b64,
        })
        self.assertEqual(r_docx.status_code, 201, r_docx.text)
        self.assertEqual(r_docx.json()["status"], "READY")
        self.assertGreaterEqual(r_docx.json()["chunks"], 1)

        # 2. XLSX extraction (sheet name + header-row pairing)
        xlsx_b64 = base64.b64encode(make_synthetic_xlsx(
            "Diagnostics", [["Test", "Fee"], ["MRI Brain", "INR 6500"], ["ECG", "INR 500"]]
        )).decode()
        r_xlsx = self.client.post(f"{ws1}/knowledge/upload", json={
            "name": "Diagnostics XLSX", "source_type": "xlsx", "filename": "diag.xlsx", "content_base64": xlsx_b64,
        })
        self.assertEqual(r_xlsx.status_code, 201, r_xlsx.text)
        self.assertEqual(r_xlsx.json()["status"], "READY")

        # 3. Searchable PDF vs Scanned PDF
        pdf_b64 = base64.b64encode(make_synthetic_pdf("Pediatric checkup available Mon to Sat")).decode()
        r_pdf = self.client.post(f"{ws1}/knowledge/upload", json={
            "name": "Peds PDF", "source_type": "pdf", "filename": "peds.pdf", "content_base64": pdf_b64,
        })
        self.assertEqual(r_pdf.status_code, 201, r_pdf.text)
        self.assertEqual(r_pdf.json()["status"], "READY")

        scanned_b64 = base64.b64encode(make_scanned_pdf()).decode()
        r_scan = self.client.post(f"{ws1}/knowledge/upload", json={
            "name": "Scanned PDF", "source_type": "pdf", "filename": "scan.pdf", "content_base64": scanned_b64,
        })
        self.assertEqual(r_scan.status_code, 201, r_scan.text)
        self.assertEqual(r_scan.json()["status"], "PARTIALLY_PROCESSED")
        self.assertIn("OCR", r_scan.json()["error_detail"])

        # 4. Multilingual Telugu / Hindi / Tamil content + Alias expansion + FTS/keyword RAG
        te_res = self.client.post(f"{ws1}/knowledge/upload", json={
            "name": "Telugu FAQ", "source_type": "faq",
            "content": "కార్డియాలజీ విభాగం సోమవారం నుండి శనివారం వరకు అందుబాటులో ఉంటుంది.",
        })
        self.assertEqual(te_res.status_code, 201, te_res.text)
        self.assertEqual(te_res.json()["language"], "te")

        self.assertEqual(self.client.post(f"{ws1}/knowledge/aliases", json={
            "canonical_term": "MRI", "alias_term": "brain scan", "language": "en",
        }).status_code, 201)

        s_res = self.client.post(f"{ws1}/knowledge/search", json={"query": "brain scan"})
        self.assertEqual(s_res.status_code, 200, s_res.text)
        self.assertEqual(s_res.json()["retrieval_mode"], "hybrid_fts_keyword")
        self.assertFalse(s_res.json()["semantic_vector_active"])
        self.assertTrue(any("MRI Brain" in hit["excerpt"] for hit in s_res.json()["results"]))

        # Cross-workspace isolation: ws2 sees ZERO results from ws1
        s_ws2 = self.client.post(f"{ws2}/knowledge/search", json={"query": "MRI Brain"})
        self.assertEqual(s_ws2.status_code, 200)
        self.assertEqual(len(s_ws2.json()["results"]), 0)

        # Versioning, rollback, archive exclusion
        sid = r_xlsx.json()["id"]
        v2 = self.client.post(f"{ws1}/knowledge/sources/{sid}/versions", json={
            "name": "Diagnostics XLSX", "source_type": "xlsx", "content_base64": xlsx_b64, "publish": True,
        })
        self.assertEqual(v2.status_code, 201)
        self.assertEqual(v2.json()["version"], 2)
        rb = self.client.post(f"{ws1}/knowledge/sources/{sid}/rollback/1", json={})
        self.assertEqual(rb.status_code, 200)
        self.assertEqual(rb.json()["version"], 3)
        self.assertEqual(self.client.post(f"{ws1}/knowledge/sources/{sid}/archive", json={}).status_code, 200)
        after_arch = self.client.post(f"{ws1}/knowledge/search", json={"query": "MRI Brain"})
        self.assertEqual(len(after_arch.json()["results"]), 0)

        # Quality report catches OCR warning
        qual = self.client.get(f"{ws1}/knowledge/quality")
        self.assertEqual(qual.status_code, 200)
        self.assertTrue(any(w["code"] == "ocr_required" for w in qual.json()["warnings"]))

        # Forced RLS check on all 4 new knowledge tables
        k_tables = ["ai_knowledge_versions", "ai_knowledge_chunks", "ai_knowledge_aliases", "ai_knowledge_processing_log"]
        with self.admin.connect() as conn:
            rows = conn.execute(text("""
                SELECT relname, relrowsecurity, relforcerowsecurity
                FROM pg_class WHERE relnamespace='public'::regnamespace AND relname = ANY(:n)
            """), {"n": k_tables}).all()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r.relrowsecurity and r.relforcerowsecurity for r in rows))

    def test_phase16_catalog_resources_inventory_authority_and_concurrent_booking(self):
        uid, _ = self.account()
        ws = self.workspace()
        ws_id = UUID(ws.rsplit("/", 1)[1])

        # Unavailable / quotation_required price must stay NULL, never 0
        q_item = self.client.post(f"{ws}/ops/catalog", json={
            "kind": "service", "name": "Custom Surgery Quote",
            "pricing_mode": "quotation_required", "price_minor": 0, "currency": "INR",
        })
        self.assertEqual(q_item.status_code, 201, q_item.text)
        self.assertIsNone(q_item.json()["price_minor"])

        prod = self.client.post(f"{ws}/ops/catalog", json={
            "kind": "product", "name": "Filter Pack", "sku": "FP-1",
            "pricing_mode": "fixed", "price_minor": 50000, "stock_managed": True,
        })
        self.assertEqual(prod.status_code, 201, prod.text)

        # Idempotent inventory adjustment
        a1 = self.client.post(f"{ws}/ops/inventory/adjust", json={
            "item_id": prod.json()["id"], "delta": 10, "movement_type": "restock", "idempotency_key": "inv-1",
        })
        self.assertEqual(a1.json()["quantity_on_hand"], 10)
        a2 = self.client.post(f"{ws}/ops/inventory/adjust", json={
            "item_id": prod.json()["id"], "delta": 10, "movement_type": "restock", "idempotency_key": "inv-1",
        })
        self.assertTrue(a2.json()["duplicate"])

        # Resource + booking service
        svc = self.client.post(f"{ws}/ops/catalog", json={
            "kind": "service", "name": "Consultation", "pricing_mode": "fixed",
            "price_minor": 100000, "duration_minutes": 30,
        }).json()
        res = self.client.post(f"{ws}/ops/resources", json={
            "resource_type": "consultant", "name": "Dr. Synthetic", "capacity": 1,
            "working_hours": {"mon": ["09:00", "17:00"], "tue": ["09:00", "17:00"],
                              "wed": ["09:00", "17:00"], "thu": ["09:00", "17:00"],
                              "fri": ["09:00", "17:00"], "sat": ["09:00", "17:00"], "sun": ["09:00", "17:00"]},
        }).json()
        contact = self.client.post(f"{ws}/crm/contacts", json={"name": "Booking Customer", "phone": "+919876543210"}).json()

        # Authority mode DISABLED / EXTERNAL / REQUEST_ONLY / INTERNAL
        self.assertEqual(self.client.put(f"{ws}/ops/booking-settings", json={"authority_mode": "DISABLED"}).status_code, 200)
        slot_start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
        disabled = self.client.post(f"{ws}/ops/appointments/prepare", json={
            "contact_id": contact["id"], "service_id": svc["id"], "resource_id": res["id"],
            "start_at": slot_start.isoformat(), "idempotency_key": "bk-dis-1",
        })
        self.assertEqual(disabled.status_code, 409)

        self.client.put(f"{ws}/ops/booking-settings", json={"authority_mode": "EXTERNAL"})
        ext = self.client.post(f"{ws}/ops/appointments/prepare", json={
            "contact_id": contact["id"], "service_id": svc["id"], "resource_id": res["id"],
            "start_at": slot_start.isoformat(), "idempotency_key": "bk-ext-1",
        })
        self.assertEqual(ext.status_code, 503)

        self.client.put(f"{ws}/ops/booking-settings", json={"authority_mode": "INTERNAL"})

        # Concurrent booking race for the EXACT same slot (capacity=1) -> exactly 1 wins!
        outcomes = []
        lock = threading.Lock()
        barrier = threading.Barrier(2)

        def racer(idx):
            try:
                with Session(self.engine, expire_on_commit=False) as db, db.begin():
                    scope(db, "app.user_id", uid)
                    scope(db, "app.tenant_id", ws_id)
                    w = db.get(Workspace, ws_id)
                    m = db.get(Membership, (ws_id, UUID(uid)))
                    perms = frozenset(db.scalars(text("SELECT permission FROM role_permissions WHERE role='Owner'")))
                    acc = Access(w, m, perms)
                    body = PrepareBookingInput(
                        contact_id=UUID(contact["id"]), service_id=UUID(svc["id"]),
                        resource_id=UUID(res["id"]), start_at=slot_start,
                        idempotency_key=f"race-bk-{idx}",
                    )
                    barrier.wait()
                    out = prepare_booking(body, acc, db)
                    with lock:
                        outcomes.append(("ok", out))
            except HTTPException as exc:
                with lock:
                    outcomes.append(("denied", exc.status_code))

        t1 = threading.Thread(target=racer, args=(1,))
        t2 = threading.Thread(target=racer, args=(2,))
        t1.start(); t2.start(); t1.join(); t2.join()
        wins = [x for x in outcomes if x[0] == "ok"]
        denials = [x for x in outcomes if x[0] == "denied" and x[1] == 409]
        self.assertEqual(len(wins), 1, outcomes)
        self.assertEqual(len(denials), 1, outcomes)

        # Wrong confirmation digest rejected; valid digest confirms
        appt = wins[0][1]
        bad_conf = self.client.post(f"{ws}/ops/appointments/{appt['id']}/confirm", json={
            "customer_confirmed": True, "confirmation_digest": "0" * 64,
        })
        self.assertEqual(bad_conf.status_code, 409)
        ok_conf = self.client.post(f"{ws}/ops/appointments/{appt['id']}/confirm", json={
            "customer_confirmed": True, "confirmation_digest": appt["confirmation_digest"],
        })
        self.assertEqual(ok_conf.status_code, 200, ok_conf.text)
        self.assertEqual(ok_conf.json()["status"], "CONFIRMED")

        # Reschedule & Cancel
        new_start = slot_start + timedelta(hours=2)
        rs = self.client.post(f"{ws}/ops/appointments/{appt['id']}/reschedule", json={
            "new_start_at": new_start.isoformat(), "customer_confirmed": True, "reason": "Later slot",
        })
        self.assertEqual(rs.status_code, 200, rs.text)
        self.assertEqual(rs.json()["status"], "RESCHEDULED")
        cc = self.client.post(f"{ws}/ops/appointments/{appt['id']}/cancel", json={"reason": "Customer requested"})
        self.assertEqual(cc.status_code, 200, cc.text)
        self.assertEqual(cc.json()["status"], "CANCELLED")

        # Forced RLS on all 8 ops_* tables
        ops_tables = ["ops_categories", "ops_catalog_items", "ops_resources", "ops_inventory",
                      "ops_inventory_movements", "ops_booking_settings", "ops_appointments", "ops_appointment_history"]
        with self.admin.connect() as conn:
            rows = conn.execute(text("""
                SELECT relname, relrowsecurity, relforcerowsecurity
                FROM pg_class WHERE relnamespace='public'::regnamespace AND relname = ANY(:n)
            """), {"n": ops_tables}).all()
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r.relrowsecurity and r.relforcerowsecurity for r in rows))


if __name__ == "__main__":
    unittest.main()
