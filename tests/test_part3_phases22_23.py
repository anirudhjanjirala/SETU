"""Part 3 (Phases 22–23) — Unit tests, real CSV/XLSX/PDF validation, and Scenarios 1–8 on PostgreSQL 17."""

from __future__ import annotations

import io
import time
import unittest
import zipfile
from uuid import UUID

from sqlalchemy import text

import test_phase2
from server.analytics_service import safe_pct
from server.intelligence_engine import analyze_transcript, assign_experiment_variant, score_lead
from server.report_exports import export_csv, export_pdf, export_xlsx


class Part3UnitTests(unittest.TestCase):
    def test_safe_pct_and_exports(self):
        self.assertIsNone(safe_pct(5, 0))
        self.assertEqual(safe_pct(1, 4), 25.0)

        csv_bytes = export_csv("Test", ["Name", "Formula"], [["Ravi", "=SUM(A1:A2)"]], meta={"business_name": "Yashoda"})
        self.assertIn(b"'=SUM(A1:A2)", csv_bytes)
        self.assertIn(b"Yashoda", csv_bytes)

        xlsx_bytes = export_xlsx("Weekly Report", ["Name", "Score"], [["Ravi", 92]])
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            self.assertIn(b"Ravi", zf.read("xl/worksheets/sheet1.xml"))

        pdf_bytes = export_pdf("Weekly Report", ["Name", "Score"], [["Ravi", 92]], meta={"business_name": "Yashoda"})
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
        self.assertIn(b"%%EOF", pdf_bytes)

    def test_intelligence_engine_mistakes_grounding_scoring_and_ab(self):
        # Empty transcript -> INSUFFICIENT_EVIDENCE (never fake 100!)
        empty = analyze_transcript([])
        self.assertEqual(empty["analysis_method"], "INSUFFICIENT_EVIDENCE")
        self.assertIsNone(empty["quality_score"])

        # Historical failure sequence
        res = analyze_transcript([
            {"role": "user", "text": "I want to book Cardiology at 10:10 and call me back", "language": "en"},
            {"role": "assistant", "text": "Haa andi, we have 100+ doctors!", "language": "te"},
            {"role": "assistant", "text": "Sure, appointment confirmed YSH-9999 at 10:10 AM", "language": "en"},
            {"role": "user", "text": "Call cut cheyi", "language": "te"},
            {"role": "assistant", "text": "Anything else?", "language": "en"},
        ], has_committed_booking=False, has_task=False, has_followup=False, requested_language="te")

        self.assertEqual(res["analysis_method"], "RULE_BASED")
        codes = {m["code"] for m in res["mistakes"]}
        self.assertIn("premature_or_false_booking_claim", codes)
        self.assertIn("unsupported_doctor_count", codes)
        self.assertIn("ambiguous_am_pm_assumption", codes)
        self.assertIn("ignored_termination", codes)
        self.assertTrue(any(g["status"] == "CONTRADICTED" for g in res["grounding"]))
        self.assertTrue(any(mo["code"] == "missing_callback_task" for mo in res["missed_opportunities"]))
        self.assertLess(res["quality_score"], 50.0)

        sc = score_lead({"purchase_interest": True, "appointment_request": True})
        self.assertEqual(sc["score"], 55)
        self.assertTrue(sc["advisory_only"])
        self.assertEqual(sc["method"], "RULE_BASED")

        # Deterministic A/B bucketing stability
        v1 = assign_experiment_variant("exp-1", "caller-42", 50)
        v2 = assign_experiment_variant("exp-1", "caller-42", 50)
        self.assertEqual(v1, v2)


class Part3PostgresTests(test_phase2.Foundation):
    def test_scenarios_1_to_8_analytics_reports_intelligence_and_rls(self):
        adm_uid, adm_creds = self.account()
        ws1 = self.workspace()
        ws2 = self.workspace()
        with self.admin.begin() as conn:
            conn.execute(text("INSERT INTO platform_staff(user_id, role, active) VALUES (:u, 'Platform Super Admin', true)"), {"u": UUID(adm_uid)})

        # === SCENARIO 5: Empty workspace -> zero denominators None, no fake metrics ===
        empty_an = self.client.get(f"{ws1}/analytics/overview?preset=30d").json()
        self.assertEqual(empty_an["data_status"], "empty")
        self.assertIsNone(empty_an["sales"]["lead_conversion_rate_pct"])
        self.assertIsNone(empty_an["sales"]["task_completion_rate_pct"])
        self.assertIsNone(empty_an["finance"]["provider_cost"])

        # Seed deterministic CRM, comm & employee records
        c1 = self.client.post(f"{ws1}/crm/contacts", json={"name": "BI Patient", "phone": "+919000999888"}).json()
        self.client.post(f"{ws1}/crm/leads", json={"name": "OPD Lead", "contact_id": c1["id"], "status": "new"})
        self.client.post(f"{ws1}/crm/leads", json={"name": "Won Lead", "contact_id": c1["id"], "status": "qualified"})

        t_start = time.perf_counter()
        an = self.client.get(f"{ws1}/analytics/overview?preset=30d&include_mock=true").json()
        elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
        self.assertEqual(an["data_status"], "available")
        self.assertEqual(an["sales"]["contacts_total"], 1)
        self.assertEqual(an["sales"]["leads_total"], 2)
        self.assertLess(elapsed_ms, 2000.0)

        # Metric registry
        self.assertGreaterEqual(len(self.client.get(f"{ws1}/analytics/metrics").json()["items"]), 8)

        # Custom report builder + real CSV/XLSX/PDF exports + scheduled report
        rep = self.client.post(f"{ws1}/analytics/reports", json={
            "name": "Leads Export", "data_source": "leads", "chart_type": "bar"
        }).json()
        run = self.client.get(f"{ws1}/analytics/reports/{rep['id']}/run").json()
        self.assertEqual(run["row_count"], 2)

        csv_r = self.client.get(f"{ws1}/analytics/reports/{rep['id']}/export?fmt=csv")
        self.assertEqual(csv_r.status_code, 200)
        self.assertIn(b"OPD Lead", csv_r.content)

        xlsx_r = self.client.get(f"{ws1}/analytics/reports/{rep['id']}/export?fmt=xlsx")
        self.assertEqual(xlsx_r.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(xlsx_r.content), "r") as zf:
            self.assertIn("xl/worksheets/sheet1.xml", zf.namelist())

        pdf_r = self.client.get(f"{ws1}/analytics/reports/{rep['id']}/export?fmt=pdf")
        self.assertEqual(pdf_r.status_code, 200)
        self.assertTrue(pdf_r.content.startswith(b"%PDF-1.4"))

        sched = self.client.post(f"{ws1}/analytics/scheduled", json={
            "report_id": rep["id"], "cadence": "weekly", "export_format": "pdf"
        }).json()
        self.assertEqual(sched["delivery_status"], "local_only")

        # Cross-workspace isolation on saved report
        self.assertEqual(self.client.get(f"{ws2}/analytics/reports/{rep['id']}/run").status_code, 404)

        # === SCENARIO 3 & 4: Phase 23 Conversation Intelligence ===
        a1 = self.client.post(f"{ws1}/intelligence/analyze", json={
            "source_kind": "synthetic", "source_ref": "conv-fail-1",
            "turns": [
                {"role": "user", "text": "Need cardiology fee and call me back", "language": "en"},
                {"role": "assistant", "text": "Appointment confirmed YSH-1234", "language": "en"},
            ],
            "has_committed_booking": False,
        }).json()
        self.assertFalse(a1["duplicate"])
        self.assertEqual(a1["analysis_method"], "RULE_BASED")
        self.assertTrue(any(m["code"] == "premature_or_false_booking_claim" for m in a1["mistakes"]))
        # Idempotent re-analysis
        self.assertTrue(self.client.post(f"{ws1}/intelligence/analyze", json={
            "source_kind": "synthetic", "source_ref": "conv-fail-1",
            "turns": [{"role": "user", "text": "x"}],
        }).json()["duplicate"])

        self.assertEqual(self.client.patch(f"{ws1}/intelligence/analyses/{a1['id']}/review", json={
            "human_review_status": "flagged", "reviewer_notes": "Checked"
        }).status_code, 200)

        # Knowledge gap frequency increment
        self.client.post(f"{ws1}/intelligence/knowledge-gaps", json={"topic": "MRI Fee", "sample_question": "What is MRI cost?"})
        g2 = self.client.post(f"{ws1}/intelligence/knowledge-gaps", json={"topic": "MRI Fee", "sample_question": "MRI price?"}).json()
        self.assertTrue(g2["incremented"])

        # Recommendation -> accepted_draft NEVER auto-publishes
        rec = self.client.post(f"{ws1}/intelligence/recommendations", json={
            "title": "Add MRI pricing", "proposed_change": "Update knowledge source"
        }).json()
        dec = self.client.patch(f"{ws1}/intelligence/recommendations/{rec['id']}", json={"status": "accepted_draft"}).json()
        self.assertFalse(dec["auto_published"])

        # === SCENARIO 8: Employee A/B Experiment ===
        emp = self.client.post(f"{ws1}/agents", json={
            "name": "Neha Exp", "config": {
                "business_role": "Receptionist", "supported_languages": ["te", "en"],
                "preferred_language": "te", "voice_provider": "gemini_live", "voice_id": "te-in-csagent-5",
            }
        }).json()["id"]
        p1 = self.client.post(f"{ws1}/agents/{emp}/publish").json()
        p2 = self.client.post(f"{ws1}/agents/{emp}/publish").json()
        v1 = p1["id"]
        v2 = p2["id"]
        exp = self.client.post(f"{ws1}/intelligence/experiments", json={
            "name": "Greeting Test", "employee_id": emp,
            "baseline_version_id": v1, "candidate_version_id": v2, "traffic_pct": 50, "min_sample_size": 20,
        }).json()
        asgn1 = self.client.post(f"{ws1}/intelligence/experiments/{exp['id']}/assign", json={"subject_key": "call-1"}).json()
        asgn2 = self.client.post(f"{ws1}/intelligence/experiments/{exp['id']}/assign", json={"subject_key": "call-1"}).json()
        self.assertEqual(asgn1["variant"], asgn2["variant"])
        self.assertTrue(asgn2["existing"])
        exps = self.client.get(f"{ws1}/intelligence/experiments").json()["items"]
        self.assertFalse(exps[0]["sufficient_sample"])
        self.assertIsNone(exps[0]["winner"])

        # Forced RLS check on all 9 new tables
        new_tables = (
            "bi_saved_reports", "bi_scheduled_reports", "bi_dashboard_layouts",
            "intel_analyses", "intel_lead_scoring_rules", "intel_knowledge_gaps",
            "intel_recommendations", "intel_experiments", "intel_experiment_assignments",
        )
        with self.admin.begin() as conn:
            for tbl in new_tables:
                forced = conn.scalar(text("""
                    SELECT c.relforcerowsecurity FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relname = :t
                """), {"t": tbl})
                self.assertTrue(forced, f"Forced RLS missing on {tbl}")

        # Platform Admin Part 3 aggregates
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/platform/v1/auth/login", json=adm_creds).status_code, 200)
        ops = self.client.get("/api/platform/v1/operations/summary").json()
        self.assertGreaterEqual(ops["bi_saved_reports"], 1)
        self.assertGreaterEqual(ops["intel_analyses"], 1)
        self.assertGreaterEqual(ops["intel_knowledge_gaps"], 1)
        self.assertGreaterEqual(ops["intel_experiments"], 1)
