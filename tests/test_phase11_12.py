"""Phase 11 Platform Super Admin & Phase 12 Dynamic Onboarding PostgreSQL tests."""

import secrets
import unittest
from uuid import UUID

from sqlalchemy import text

import test_phase2


class PlatformAdminAndOnboardingTests(test_phase2.Foundation):
    def make_admin(self, role="Platform Super Admin"):
        uid, creds = self.account()
        with self.admin.begin() as conn:
            conn.execute(
                text("INSERT INTO platform_staff(user_id, role, active) VALUES (:u, :r, true) ON CONFLICT (user_id) DO UPDATE SET role=:r, active=true"),
                {"u": UUID(uid), "r": role},
            )
        return uid, creds

    def platform_login(self, creds):
        self.client.cookies.clear()
        return self.client.post("/api/platform/v1/auth/login", json=creds)

    def test_owner_cannot_access_platform_admin_and_unauth_denied(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/platform/v1/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/api/platform/v1/dashboard").status_code, 401)
        _, owner_creds = self.account()
        self.workspace()
        denied = self.client.post("/api/platform/v1/auth/login", json=owner_creds)
        self.assertEqual(denied.status_code, 401, denied.text)
        # Ordinary business session must NOT unlock platform dashboard
        self.assertEqual(self.client.get("/api/platform/v1/dashboard").status_code, 401)

    def test_platform_login_throttling(self):
        email = f"throttle-{secrets.token_hex(4)}@example.com"
        for _ in range(5):
            r = self.client.post("/api/platform/v1/auth/login", json={"email": email, "password": "wrongpassword1234"})
            self.assertEqual(r.status_code, 401)
        locked = self.client.post("/api/platform/v1/auth/login", json={"email": email, "password": "wrongpassword1234"})
        self.assertEqual(locked.status_code, 429, locked.text)

    def test_admin_dashboard_health_suspension_features_users_audit(self):
        # Create a regular business workspace first
        owner_id, owner_creds = self.account()
        ws_path = self.workspace()
        ws_id = ws_path.rsplit("/", 1)[1]
        # Promote a dedicated Super Admin
        admin_id, admin_creds = self.make_admin("Platform Super Admin")
        login = self.platform_login(admin_creds)
        self.assertEqual(login.status_code, 200, login.text)
        dash = self.client.get("/api/platform/v1/dashboard")
        self.assertEqual(dash.status_code, 200, dash.text)
        self.assertIsNone(dash.json()["revenue"])
        self.assertGreaterEqual(dash.json()["businesses"]["total"], 1)

        health = self.client.get("/api/platform/v1/health")
        self.assertEqual(health.status_code, 200, health.text)
        self.assertEqual(health.json()["migration_revision"], "0022")
        self.assertEqual(health.json()["database_connectivity"], "ok")

        # Suspend business and verify server-side enforcement
        susp = self.client.patch(f"/api/platform/v1/businesses/{ws_id}/status",
                                 json={"status": "suspended", "reason": "Compliance review"})
        self.assertEqual(susp.status_code, 200, susp.text)
        self.assertFalse(susp.json()["active"])

        # Switch to business owner and verify suspended workspace returns 403
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/v1/auth/login", json=owner_creds).status_code, 200)
        self.assertEqual(self.client.get(ws_path).status_code, 403)

        # Reactivate via platform admin
        self.assertEqual(self.platform_login(admin_creds).status_code, 200)
        react = self.client.patch(f"/api/platform/v1/businesses/{ws_id}/status",
                                  json={"status": "active", "reason": "Cleared"})
        self.assertEqual(react.status_code, 200, react.text)
        self.assertTrue(react.json()["active"])

        # Features: cannot enable unimplemented future_integrations
        feats = self.client.get("/api/platform/v1/features")
        self.assertEqual(feats.status_code, 200, feats.text)
        denied_feat = self.client.patch("/api/platform/v1/features/defaults/future_integrations",
                                        json={"enabled": True, "reason": "test"})
        self.assertEqual(denied_feat.status_code, 409)
        ovr = self.client.put(f"/api/platform/v1/features/workspaces/{ws_id}/campaigns",
                              json={"enabled": False, "reason": "plan limit"})
        self.assertEqual(ovr.status_code, 200, ovr.text)

        # Users: never exposes password_hash
        users = self.client.get("/api/platform/v1/users")
        self.assertEqual(users.status_code, 200, users.text)
        self.assertNotIn("password_hash", users.text)
        revoked = self.client.post(f"/api/platform/v1/users/{owner_id}/revoke-sessions", json={})
        self.assertEqual(revoked.status_code, 200, revoked.text)

        # Audit logs recorded
        audit = self.client.get("/api/platform/v1/audit")
        self.assertEqual(audit.status_code, 200, audit.text)
        events = [a["event"] for a in audit.json()["items"]]
        self.assertIn("business.suspended", events)
        self.assertIn("business.reactivated", events)
        self.assertIn("feature.override.updated", events)

    def test_readonly_analyst_least_privilege(self):
        self.account()
        ws_id = self.workspace().rsplit("/", 1)[1]
        _, analyst_creds = self.make_admin("Read-only Analyst")
        self.assertEqual(self.platform_login(analyst_creds).status_code, 200)
        self.assertEqual(self.client.get("/api/platform/v1/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/api/platform/v1/businesses").status_code, 200)
        self.assertEqual(self.client.get("/api/platform/v1/health").status_code, 200)
        self.assertEqual(self.client.get("/api/platform/v1/audit").status_code, 200)
        # Denied write actions
        self.assertEqual(self.client.patch(f"/api/platform/v1/businesses/{ws_id}/status",
                                           json={"status": "suspended", "reason": "no"}).status_code, 403)
        self.assertEqual(self.client.patch("/api/platform/v1/features/defaults/crm",
                                           json={"enabled": False, "reason": "no"}).status_code, 403)

    def test_phase12_twenty_templates_and_four_independent_businesses(self):
        tpls = self.client.get("/api/v1/onboarding/templates")
        self.assertEqual(tpls.status_code, 200, tpls.text)
        keys = {t["key"] for t in tpls.json()["templates"]}
        self.assertEqual(len(keys), 20)
        self.assertTrue({"healthcare", "construction", "education", "custom"} <= keys)

        self.account()
        cases = [
            ("Healthcare Demo", "healthcare", "Neha", "Patients", "doctor", "#116b59"),
            ("Construction Demo", "construction", "Kavya", "Clients", "project", "#3b5998"),
            ("Education Demo", "education", "Priya", "Students", "course", "#6f42c1"),
            ("Custom Demo", "custom", "Aria", "Contacts", None, "#222222"),
        ]
        created_ids = {}
        for ws_name, tpl_key, emp_name, expected_contact_label, expected_obj, color in cases:
            ws = self.client.post("/api/v1/workspaces", json={"name": ws_name}).json()["id"]
            base = f"/api/v1/workspaces/{ws}"
            prof = self.client.patch(f"{base}/onboarding/profile", json={
                "description": f"{ws_name} profile", "brand_color": color,
                "currency": "INR", "timezone": "Asia/Kolkata", "default_language": "en",
                "onboarding_step": 3,
            })
            self.assertEqual(prof.status_code, 200, prof.text)
            applied = self.client.post(f"{base}/onboarding/apply-template", json={
                "template_key": tpl_key, "create_draft_employee": True,
                "employee_name": emp_name, "preferred_language": "en", "supported_languages": ["en"],
            })
            self.assertEqual(applied.status_code, 200, applied.text)
            self.assertFalse(applied.json()["auto_published"])
            emp_id = applied.json()["draft_employee_id"]
            self.assertTrue(emp_id)
            # Re-applying template must be idempotent (same employee ID, no duplicate objects/pipelines)
            applied_again = self.client.post(f"{base}/onboarding/apply-template", json={
                "template_key": tpl_key, "create_draft_employee": True,
                "employee_name": emp_name, "preferred_language": "en", "supported_languages": ["en"],
            })
            self.assertEqual(applied_again.status_code, 200)
            self.assertEqual(applied_again.json()["draft_employee_id"], emp_id)
            self.assertFalse(applied_again.json()["pipeline_created"])
            self.assertFalse(applied_again.json()["custom_object_created"])
            # Terminology & profile isolation
            labels = self.client.get(f"{base}/crm/terminology").json()
            self.assertEqual(labels["contacts"], expected_contact_label)
            p_check = self.client.get(f"{base}/onboarding/profile").json()
            self.assertEqual(p_check["brand_color"], color)
            if expected_obj:
                objs = [o["key"] for o in self.client.get(f"{base}/crm/objects").json()]
                self.assertIn(expected_obj, objs)
            done = self.client.post(f"{base}/onboarding/complete", json={})
            self.assertEqual(done.status_code, 200, done.text)
            self.assertTrue(done.json()["onboarding_completed"])
            self.assertFalse(done.json()["auto_published_employees"])
            created_ids[tpl_key] = ws

        # Verify workspace RLS metadata on new Phase 11-12 tenant tables
        with self.admin.connect() as conn:
            rows = conn.execute(text("""
                SELECT relname, relrowsecurity, relforcerowsecurity
                FROM pg_class
                WHERE relnamespace = 'public'::regnamespace
                  AND relname IN ('workspace_features', 'workspace_profiles')
            """)).all()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r.relrowsecurity and r.relforcerowsecurity for r in rows))


if __name__ == "__main__":
    unittest.main()
