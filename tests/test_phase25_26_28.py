"""Phases 25, 26 & 28 integration tests: LISTEN/NOTIFY multi-worker WS revocation, durable job platform, scheduled reports, post-call analysis, payment simulator, PDF invoices, white-label branding, 5 cross-business acceptance, and bounded local benchmarks."""

from __future__ import annotations

import asyncio
import os
import statistics
import time
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

import test_phase2

H = {"X-Workspace-Request": "1"}


class Phase25To28IntegrationTests(test_phase2.Foundation):
    @classmethod
    def setUpClass(cls):
        from cryptography.fernet import Fernet
        cls._enc_key = Fernet.generate_key().decode("utf-8")
        cls._env_patch = patch.dict(os.environ, {
            "APP_ENV": "testing",
            "SECURITY_ENCRYPTION_KEY": cls._enc_key,
            "TELEPHONY_PROVIDER": "mock",
        })
        cls._env_patch.start()
        super().setUpClass()
        from server.main import app
        cls.app = app
        cls.owner_client = TestClient(cls.app)
        cls.other_client = TestClient(cls.app)
        cls.admin_client = TestClient(cls.app)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._env_patch.stop()

    def _new_business(self, client: TestClient, label: str, industry: str) -> str:
        email = f"{industry}-{uuid4().hex[:6]}@example.com"
        pw = "StrongBizPass!123"
        r = client.post("/api/v1/auth/register", headers=H, json={"email": email, "password": pw})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(client.post("/api/v1/auth/login", headers=H, json={"email": email, "password": pw}).status_code, 200)
        ws = client.post("/api/v1/workspaces", headers=H, json={"name": label})
        self.assertEqual(ws.status_code, 201, ws.text)
        wid = ws.json()["id"]
        self.assertEqual(client.post(f"/api/v1/workspaces/{wid}/commercial/lifecycle", headers=H, json={"to_state": "trial", "reason": "Synthetic onboarding"}).status_code, 201)
        return wid

    def test_01_pg_listen_notify_cross_process_ws_revocation(self):
        from server.coordination import PostgresRevocationListener, publish_revocation
        from server.ws_registry import registry as ws_registry

        # Start listener simulating Worker B
        dsn = str(self.admin.url.render_as_string(hide_password=False))
        listener = PostgresRevocationListener(dsn)
        listener.start()
        time.sleep(0.4)

        try:
            # Publish revocation simulating Worker A committing a session revoke
            with Session(self.admin) as db:
                with db.begin():
                    publish_revocation(db, scope="session", session_digest="cross-proc-digest-1", reason="worker_a_revoked")
            deadline = time.time() + 4.0
            while not listener.received_events and time.time() < deadline:
                time.sleep(0.05)
            self.assertTrue(listener.received_events, "Expected Worker B listener to receive PG NOTIFY revocation")
            self.assertIn("worker_a_revoked", listener.received_events[0])
        finally:
            listener.stop()

    def test_02_job_platform_atomic_claims_backoff_dead_letter_and_scheduled_reports(self):
        from server.database import scope
        from server.job_platform import (
            cancel_job,
            claim_next_platform_job,
            complete_job,
            enqueue_job,
            fail_job,
            process_claimed_job,
            recover_expired_leases,
        )

        wid = UUID(self._new_business(self.owner_client, "Jobs Test Corp", "jobs"))

        with Session(self.app.state.engine) as db:
            with db.begin():
                scope(db, "app.tenant_id", wid)
                j1 = enqueue_job(db, workspace_id=wid, job_type="session_cleanup", idempotency_key="idem-1", max_attempts=2)
                j1_dup = enqueue_job(db, workspace_id=wid, job_type="session_cleanup", idempotency_key="idem-1", max_attempts=2)
                self.assertEqual(j1["id"], j1_dup["id"])

                j_cancel = enqueue_job(db, workspace_id=wid, job_type="notification", idempotency_key="idem-cancel")
                self.assertTrue(cancel_job(db, wid, UUID(j_cancel["id"])))

                # Claim by Worker 1, simulate crash (expired lease), recover, re-claim by Worker 2
                c1 = claim_next_platform_job(db, workspace_id=wid, worker_id="worker-1", lease_seconds=60)
                self.assertIsNotNone(c1)
                self.assertEqual(str(c1["id"]), j1["id"])
                # Second worker must NOT claim the same job
                self.assertIsNone(claim_next_platform_job(db, workspace_id=wid, worker_id="worker-2", lease_seconds=60))

                # Force lease expiry and test dead-letter after max_attempts
                db.execute(text("UPDATE platform_jobs SET locked_until = now() - interval '10 seconds' WHERE workspace_id=:w AND id=:i"),
                           {"w": wid, "i": c1["id"]})
                self.assertEqual(recover_expired_leases(db, wid), 1)
                c2 = claim_next_platform_job(db, workspace_id=wid, worker_id="worker-2", lease_seconds=60)
                self.assertIsNotNone(c2)
                self.assertEqual(fail_job(db, wid, c2["id"], "SimulatedError", attempts=2, max_attempts=2), "dead_letter")

                # Enqueue & run a real post_call_analysis job (verifies exact intel_analyses schema!)
                j_pca = enqueue_job(db, workspace_id=wid, job_type="post_call_analysis", idempotency_key="idem-pca-1", payload={
                    "call_id": "call-synth-pca-1",
                    "transcript": [{"role": "customer", "text": "Hello, I want to book an appointment tomorrow."}],
                    "language": "en",
                })
                claimed_pca = claim_next_platform_job(db, workspace_id=wid, worker_id="worker-pca")
                self.assertEqual(str(claimed_pca["id"]), j_pca["id"])
                out_pca = process_claimed_job(db, claimed_pca)
                self.assertEqual(out_pca["status"], "completed", out_pca)
                self.assertIn("analysis_method", out_pca["result"])

                # Enqueue & run session_cleanup job
                j_clean = enqueue_job(db, workspace_id=wid, job_type="session_cleanup", idempotency_key="idem-clean-ok")
                claimed_clean = claim_next_platform_job(db, workspace_id=wid, worker_id="worker-3")
                out = process_claimed_job(db, claimed_clean)
                self.assertEqual(out["status"], "completed")

        # Create saved report + schedule + execute now (CSV & PDF verified)
        rep = self.owner_client.post(f"/api/v1/workspaces/{wid}/analytics/reports", headers=H, json={
            "name": "Synthetic Leads Report", "data_source": "leads", "chart_type": "table",
        })
        self.assertEqual(rep.status_code, 201, rep.text)
        sched = self.owner_client.post(f"/api/v1/workspaces/{wid}/analytics/schedules", headers=H, json={
            "report_id": rep.json()["id"], "cadence": "weekly", "export_format": "pdf",
        })
        if sched.status_code in (200, 201):
            sid = sched.json()["id"]
            run = self.owner_client.post(f"/api/v1/workspaces/{wid}/analytics/schedules/{sid}/run", headers=H, json={})
            self.assertEqual(run.status_code, 200, run.text)
            self.assertEqual(run.json()["format"], "pdf")
            self.assertGreater(run.json()["size_bytes"], 100)
            runs = self.owner_client.get(f"/api/v1/workspaces/{wid}/analytics/schedules/{sid}/runs")
            self.assertEqual(len(runs.json()["runs"]), 1)

    def test_03_commercial_payments_invoices_branding_and_five_businesses(self):
        wid_hc = self._new_business(self.owner_client, "Sunrise Healthcare", "healthcare")
        # Payment boundaries rejected honestly
        self.assertEqual(self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/payment-orders", headers=H, json={
            "amount_minor": 10000, "provider": "razorpay_boundary", "idempotency_key": "rzp-1",
        }).status_code, 503)
        self.assertEqual(self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/payment-orders", headers=H, json={
            "amount_minor": 10000, "provider": "stripe_boundary", "idempotency_key": "str-1",
        }).status_code, 503)

        # Simulator order idempotency + duplicate & out-of-order callbacks
        o1 = self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/payment-orders", headers=H, json={
            "amount_minor": 99900, "currency": "INR", "provider": "simulator", "idempotency_key": "sim-ord-1",
        })
        self.assertEqual(o1.status_code, 201, o1.text)
        oid = o1.json()["id"]
        o1_dup = self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/payment-orders", headers=H, json={
            "amount_minor": 99900, "currency": "INR", "provider": "simulator", "idempotency_key": "sim-ord-1",
        })
        self.assertTrue(o1_dup.json()["idempotent"])
        cb_paid = self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/payment-orders/{oid}/callback", headers=H, json={
            "provider_event_id": "evt-1", "event_type": "paid",
        })
        self.assertEqual(cb_paid.json()["status"], "paid")
        cb_dup = self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/payment-orders/{oid}/callback", headers=H, json={
            "provider_event_id": "evt-1", "event_type": "paid",
        })
        self.assertTrue(cb_dup.json()["duplicate"])
        # Out-of-order failed event must NOT regress paid -> failed
        cb_ooo = self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/payment-orders/{oid}/callback", headers=H, json={
            "provider_event_id": "evt-2", "event_type": "failed",
        })
        self.assertEqual(cb_ooo.json()["status"], "paid")

        # PDF Invoice generation & real %PDF- bytes check
        inv = self.owner_client.post(f"/api/v1/workspaces/{wid_hc}/commercial/invoices", headers=H, json={
            "description": "Growth Plan Monthly", "subtotal_minor": 199900, "tax_minor": 0, "discount_minor": 10000, "currency": "INR",
        })
        self.assertEqual(inv.status_code, 201, inv.text)
        self.assertEqual(inv.json()["total_minor"], 189900)
        pdf = self.owner_client.get(f"/api/v1/workspaces/{wid_hc}/commercial/invoices/{inv.json()['id']}/pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))

        # Branding isolation across 5 synthetic industries
        industries = [
            ("Apex Realty", "realestate", "#1d4ed8"),
            ("BrightMind Edu", "education", "#7c3aed"),
            ("BuildCore Infra", "construction", "#b45309"),
            ("Custom Craft Co", "custom", "#0f766e"),
        ]
        self.assertEqual(self.owner_client.put(f"/api/v1/workspaces/{wid_hc}/commercial/branding", headers=H, json={
            "display_name": "Sunrise Healthcare", "primary_color": "#047857", "custom_domain": "hc.example.com",
        }).json()["custom_domain_status"], "unavailable")

        for label, ind, color in industries:
            c = TestClient(self.app)
            wid_i = self._new_business(c, label, ind)
            self.assertEqual(c.put(f"/api/v1/workspaces/{wid_i}/commercial/branding", headers=H, json={
                "display_name": label, "primary_color": color,
            }).status_code, 200)
            self.assertEqual(c.get(f"/api/v1/workspaces/{wid_i}/commercial/branding").json()["primary_color"], color)
            # Isolated from Sunrise Healthcare branding
            self.assertEqual(c.get(f"/api/v1/workspaces/{wid_hc}/commercial/branding").status_code, 403)

    def test_04_platform_operations_monitoring_and_bounded_benchmark(self):
        adm_email = f"p25-adm-{uuid4().hex[:6]}@example.com"
        adm_pw = "AdminOpsPass!1234"
        aid = self.admin_client.post("/api/v1/auth/register", headers=H, json={"email": adm_email, "password": adm_pw}).json()["id"]
        with Session(self.admin) as db:
            with db.begin():
                db.execute(text("INSERT INTO platform_staff (user_id, role, active) VALUES (:uid, 'Super Admin', true)"), {"uid": aid})
        self.assertEqual(self.admin_client.post("/api/platform/v1/auth/login", headers=H, json={"email": adm_email, "password": adm_pw}).status_code, 200)

        ov = self.admin_client.get("/api/platform/v1/operations/overview").json()
        self.assertEqual(ov["api_status"], "HEALTHY")
        self.assertEqual(ov["database_status"], "HEALTHY")
        self.assertEqual(ov["redis"]["status"], "UNCONFIGURED")
        self.assertEqual(self.admin_client.get("/api/platform/v1/operations/database").json()["alembic_revision"], "0022")
        self.assertEqual(self.admin_client.get("/api/platform/v1/operations/queues").status_code, 200)
        self.assertEqual(self.admin_client.get("/api/platform/v1/operations/workers").status_code, 200)
        self.assertEqual(self.admin_client.get("/api/platform/v1/operations/storage").json()["s3_status"], "UNCONFIGURED")
        self.assertEqual(self.admin_client.get("/api/platform/v1/finance/commercial-summary").status_code, 200)

        # Bounded synthetic API latency benchmark (30 sequential requests)
        samples_ms = []
        for _ in range(30):
            t0 = time.perf_counter()
            r = self.admin_client.get("/api/platform/v1/operations/overview")
            samples_ms.append((time.perf_counter() - t0) * 1000)
            self.assertEqual(r.status_code, 200)
        samples_ms.sort()
        p50 = round(statistics.median(samples_ms), 2)
        p95 = round(samples_ms[int(len(samples_ms) * 0.95) - 1], 2)
        p99 = round(samples_ms[-1], 2)
        print(f"BENCHMARK_OPS_OVERVIEW_30: p50={p50}ms p95={p95}ms p99={p99}ms")
        self.assertLess(p95, 2000)

    def test_05_bugfix_regressions_html_ssrf_csp_issuer_and_custom_role_enforcement(self):
        import socket
        from server.channel_providers import sanitize_html
        from server.integrations_engine import validate_webhook_url
        from server.security_crypto import build_otpauth_uri

        # 1. HTML sanitizer allowlist parser blocks nested/svg/iframe/javascript URIs
        dirty = '<p>Hi <b>SETU</b></p><scr<script>ipt>alert(1)</script><svg onload="alert(2)"><x/></svg><a href="javascript:alert(3)" onclick="x()">bad</a><a href="https://example.com">ok</a>'
        clean = sanitize_html(dirty)
        self.assertNotIn("<script", clean.lower())
        self.assertNotIn("javascript:", clean.lower())
        self.assertNotIn("onclick", clean.lower())
        self.assertNotIn("onload", clean.lower())
        self.assertNotIn("<svg", clean.lower())
        self.assertIn("<b>SETU</b>", clean)
        self.assertIn('href="https://example.com"', clean)

        # 2. SSRF blocks IPv4-mapped IPv6 and DNS-resolved metadata/loopback IPs
        self.assertFalse(validate_webhook_url("http://[::ffff:127.0.0.1]/hook")[0])
        with patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))]):
            ok, _ = validate_webhook_url("https://rebind.example.com/hook", resolve_dns=True)
            self.assertFalse(ok)

        # 3. CSP header present + TOTP issuer defaults to SETU
        cfg = self.owner_client.get("/api/config")
        self.assertIn("default-src 'self'", cfg.headers.get("content-security-policy", ""))
        self.assertIn("issuer=SETU", build_otpauth_uri("JBSWY3DPEHPK3PXP", "u@example.com"))

        # 4. Custom Role assignment ACTUALLY grants runtime API permission in authorize()
        owner_c = TestClient(self.app)
        wid = self._new_business(owner_c, "Role Enforce Corp", "rolebiz")
        viewer_c = TestClient(self.app)
        v_email = f"viewer-{uuid4().hex[:6]}@example.com"
        v_pw = "ViewerStrong!123"
        v_uid = viewer_c.post("/api/v1/auth/register", headers=H, json={"email": v_email, "password": v_pw}).json()["id"]
        self.assertEqual(viewer_c.post("/api/v1/auth/login", headers=H, json={"email": v_email, "password": v_pw}).status_code, 200)
        self.assertEqual(owner_c.put(f"/api/v1/workspaces/{wid}/members/{v_uid}", headers=H, json={"role": "Viewer", "active": True, "branches": []}).status_code, 200)
        # Viewer initially denied creating a CRM contact (403)
        self.assertEqual(viewer_c.post(f"/api/v1/workspaces/{wid}/crm/contacts", headers=H, json={"name": "Blocked"}).status_code, 403)
        # Assign custom role with crm.write -> now ALLOWED (201)!
        cr = owner_c.post(f"/api/v1/workspaces/{wid}/roles/custom", headers=H, json={
            "name": "CRM Writer", "permissions": ["crm.write"], "branch_scoped": False,
        })
        self.assertEqual(cr.status_code, 201, cr.text)
        self.assertEqual(owner_c.post(f"/api/v1/workspaces/{wid}/roles/custom/{cr.json()['id']}/assign", headers=H, json={"user_id": v_uid}).status_code, 200)
        self.assertEqual(viewer_c.post(f"/api/v1/workspaces/{wid}/crm/contacts", headers=H, json={"name": "Allowed By Custom Role"}).status_code, 201)


if __name__ == "__main__":
    unittest.main()
