"""Phase 24 integration tests: sessions, WS revocation, MFA, recovery, custom roles, consent, encrypted storage, privacy, retention, support access."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

import test_phase2

H = {"X-Workspace-Request": "1"}


class Phase24UnitTests(unittest.TestCase):
    def test_multilingual_recording_withdrawal_and_ws_registry(self):
        from server.security_crypto import detect_recording_withdrawal
        from server.ws_registry import WebSocketRegistry

        self.assertIsNotNone(detect_recording_withdrawal("Please stop recording now"))
        self.assertIsNotNone(detect_recording_withdrawal("Recording aapandi please"))
        self.assertIsNotNone(detect_recording_withdrawal("Recording band kijiye"))
        self.assertIsNotNone(detect_recording_withdrawal("రికార్డింగ్ ఆపండి"))
        self.assertIsNone(detect_recording_withdrawal("Can you book Dr. Rao tomorrow?"))

        closed_reasons = []

        async def _run():
            reg = WebSocketRegistry()
            uid = uuid4()
            wid = uuid4()

            async def cb(reason: str):
                closed_reasons.append(reason)

            reg.register(1, uid, "dig-1", wid, cb)
            reg.register(2, uuid4(), "dig-2", uuid4(), cb)
            self.assertEqual(reg.revoke_session("dig-1", "test_revoke"), 1)
            await asyncio.sleep(0.05)

        asyncio.run(_run())
        self.assertEqual(closed_reasons, ["test_revoke"])

    def test_encrypted_storage_fails_closed_without_key(self):
        from server.encrypted_storage import EncryptedLocalStorage
        from server.security_crypto import EncryptionKeyMissingError

        with patch.dict(os.environ, {"SECURITY_ENCRYPTION_KEY": "", "APP_ENV": "production"}):
            with self.assertRaises(EncryptionKeyMissingError):
                EncryptedLocalStorage().put_bytes("test/no-key.enc", b"secret")

    def test_totp_rfc6238_roundtrip_and_replay_block(self):
        from server.security_crypto import generate_totp_secret, totp_code, verify_totp

        sec = generate_totp_secret()
        now = 1700000000
        code = totp_code(sec, timestamp=now)
        step = verify_totp(sec, code, timestamp=now)
        self.assertIsNotNone(step)
        # Replay with same step must fail
        self.assertIsNone(verify_totp(sec, code, last_used_step=step, timestamp=now))


class Phase24SecurityPrivacyTests(test_phase2.Foundation):
    @classmethod
    def setUpClass(cls):
        from cryptography.fernet import Fernet
        cls._enc_key = Fernet.generate_key().decode("utf-8")
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="p24-enc-")
        cls._env_patch = patch.dict(os.environ, {
            "APP_ENV": "testing",
            "SECURITY_ENCRYPTION_KEY": cls._enc_key,
            "ENCRYPTED_STORAGE_DIR": cls._tmpdir.name,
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
        cls._tmpdir.cleanup()

    def _register_and_login(self, client: TestClient, email: str, pw: str) -> str:
        r = client.post("/api/v1/auth/register", headers=H, json={"email": email, "password": pw})
        self.assertEqual(r.status_code, 201, r.text)
        uid = r.json()["id"]
        lr = client.post("/api/v1/auth/login", headers=H, json={"email": email, "password": pw})
        self.assertEqual(lr.status_code, 200, lr.text)
        return uid

    def test_01_sessions_mfa_recovery_roles_privacy_retention_admin(self):
        # Foundation.setUpClass() already wires self.app.state.engine & postgres mode
        owner_email = f"p24-owner-{uuid4().hex[:6]}@example.com"
        owner_pw = "OwnerStrongPass!123"
        self._register_and_login(self.owner_client, owner_email, owner_pw)
        ws_res = self.owner_client.post("/api/v1/workspaces", headers=H, json={"name": "Alpha Security Corp"})
        self.assertEqual(ws_res.status_code, 201, ws_res.text)
        ws_a = ws_res.json()["id"]

        # 2. Sessions list + individual revoke
        c2 = TestClient(self.app)
        self.assertEqual(c2.post("/api/v1/auth/login", headers=H, json={"email": owner_email, "password": owner_pw}).status_code, 200)
        sessions = self.owner_client.get("/api/v1/auth/sessions").json()["sessions"]
        self.assertGreaterEqual(len(sessions), 2)
        for s in sessions:
            self.assertNotIn("digest", s)
            self.assertNotIn("token", s)
        other_active = [s for s in sessions if s["status"] == "active" and not s["is_current"]]
        self.assertTrue(other_active)
        self.assertEqual(self.owner_client.post(f"/api/v1/auth/sessions/{other_active[0]['id']}/revoke", headers=H, json={}).status_code, 200)

        # 3. MFA enroll -> verify -> challenge -> single-use recovery code -> replay blocked
        from server.security_crypto import totp_code
        mfa_c = TestClient(self.app)
        mfa_email = f"p24-mfa-{uuid4().hex[:6]}@example.com"
        mfa_pw = "MfaStrongPass!1234"
        self._register_and_login(mfa_c, mfa_email, mfa_pw)
        en = mfa_c.post("/api/v1/auth/mfa/enroll", headers=H, json={"current_password": mfa_pw})
        self.assertEqual(en.status_code, 200, en.text)
        vf = mfa_c.post("/api/v1/auth/mfa/verify", headers=H, json={"code": totp_code(en.json()["manual_secret"])})
        self.assertEqual(vf.status_code, 200, vf.text)
        rec_codes = vf.json()["recovery_codes"]
        self.assertEqual(len(rec_codes), 8)
        mfa_c.post("/api/v1/auth/logout", headers=H, json={})
        self.assertTrue(mfa_c.post("/api/v1/auth/login", headers=H, json={"email": mfa_email, "password": mfa_pw}).json().get("mfa_required"))
        self.assertEqual(mfa_c.post("/api/v1/auth/login", headers=H, json={"email": mfa_email, "password": mfa_pw, "mfa_code": rec_codes[0]}).status_code, 200)
        mfa_c.post("/api/v1/auth/logout", headers=H, json={})
        self.assertEqual(mfa_c.post("/api/v1/auth/login", headers=H, json={"email": mfa_email, "password": mfa_pw, "mfa_code": rec_codes[0]}).status_code, 401)

        # 4. Email verification & password recovery
        rc = TestClient(self.app)
        r_email = f"p24-rec-{uuid4().hex[:6]}@example.com"
        r_pw = "InitialStrongPass!1"
        r_new = "RotatedStrongPass!2"
        self._register_and_login(rc, r_email, r_pw)
        self.assertEqual(rc.post("/api/v1/auth/email/verify/request", headers=H, json={}).status_code, 200)
        tok = [m["token_ref"] for m in rc.get(f"/api/v1/auth/dev-outbox?email={r_email}").json()["messages"] if m["purpose"] == "email_verify"][0]
        self.assertEqual(rc.post("/api/v1/auth/email/verify/confirm", headers=H, json={"token": tok}).status_code, 200)
        self.assertTrue(rc.get("/api/v1/auth/security/status").json()["email_verified"])
        self.assertEqual(rc.post("/api/v1/auth/password/forgot", headers=H, json={"email": r_email}).status_code, 200)
        rtok = [m["token_ref"] for m in rc.get(f"/api/v1/auth/dev-outbox?email={r_email}").json()["messages"] if m["purpose"] == "password_reset"][0]
        self.assertEqual(rc.post("/api/v1/auth/password/reset", headers=H, json={"token": rtok, "new_password": r_new}).status_code, 200)
        self.assertEqual(rc.post("/api/v1/auth/login", headers=H, json={"email": r_email, "password": r_pw}).status_code, 401)
        self.assertEqual(rc.post("/api/v1/auth/login", headers=H, json={"email": r_email, "password": r_new}).status_code, 200)

        # 5. Custom roles & cross-tenant isolation
        cr = self.owner_client.post(f"/api/v1/workspaces/{ws_a}/roles/custom", headers=H, json={
            "name": "QA Auditor", "description": "Read-only CRM + calls", "permissions": ["crm.read", "calls.read"], "branch_scoped": True,
        })
        self.assertEqual(cr.status_code, 201, cr.text)
        other_email = f"p24-other-{uuid4().hex[:6]}@example.com"
        self._register_and_login(self.other_client, other_email, "OtherStrongPass!123")
        self.assertEqual(self.other_client.get(f"/api/v1/workspaces/{ws_a}/roles/custom").status_code, 403)

        # 6. Encrypted storage, consent, privacy request legal hold & retention cleanup
        from server.database import scope
        from server.encrypted_storage import EncryptedLocalStorage, read_encrypted_object, store_encrypted_object
        adapter = EncryptedLocalStorage(Path(self._tmpdir.name))
        with Session(self.app.state.engine) as db:
            with db.begin():
                scope(db, "app.tenant_id", ws_a)
                o1 = store_encrypted_object(db, workspace_id=UUID(ws_a), object_kind="recording", object_ref="call-exp-1", data=b"synthetic-mp3-data", retention_days=1, adapter=adapter)
                o1.retention_expires_at = datetime.now(timezone.utc) - timedelta(days=2)
                o2 = store_encrypted_object(db, workspace_id=UUID(ws_a), object_kind="recording", object_ref="call-hold-1", data=b"synthetic-hold-data", retention_days=1, adapter=adapter)
                o2.retention_expires_at = datetime.now(timezone.utc) - timedelta(days=2)
                o2.legal_hold = True
                self.assertEqual(read_encrypted_object(db, o1, adapter=adapter), b"synthetic-mp3-data")

        self.assertEqual(self.owner_client.post(f"/api/v1/workspaces/{ws_a}/privacy/consents", headers=H, json={
            "purpose": "recording", "state": "WITHDRAWN", "call_id": "call-exp-1", "source": "mid_call_voice",
        }).status_code, 201)
        pr = self.owner_client.post(f"/api/v1/workspaces/{ws_a}/privacy/requests", headers=H, json={
            "request_type": "deletion", "subject_label": "Synthetic Caller #1", "legal_hold": True,
        })
        pr_id = pr.json()["id"]
        self.assertEqual(self.owner_client.post(f"/api/v1/workspaces/{ws_a}/privacy/requests/{pr_id}/status", headers=H, json={"status": "APPROVED"}).status_code, 200)
        self.assertEqual(self.owner_client.post(f"/api/v1/workspaces/{ws_a}/privacy/requests/{pr_id}/status", headers=H, json={"status": "COMPLETED"}).status_code, 409)

        dry = self.owner_client.post(f"/api/v1/workspaces/{ws_a}/privacy/retention/run", headers=H, json={"mode": "dry_run"})
        self.assertEqual(dry.json()["preview_counts"]["eligible_for_delete"], 1)
        self.assertEqual(dry.json()["preview_counts"]["blocked_by_legal_hold"], 1)
        exe = self.owner_client.post(f"/api/v1/workspaces/{ws_a}/privacy/retention/run", headers=H, json={"mode": "execute"})
        self.assertEqual(exe.json()["deleted_counts"]["encrypted_objects"], 1)

        # 7. Platform admin security sessions, auth policies, support access lifecycle
        adm_email = f"p24-admin-{uuid4().hex[:6]}@example.com"
        adm_pw = "AdminStrongPass!123"
        adm_id = self.admin_client.post("/api/v1/auth/register", headers=H, json={"email": adm_email, "password": adm_pw}).json()["id"]
        with Session(self.admin) as db:
            with db.begin():
                db.execute(text("INSERT INTO platform_staff (user_id, role, active) VALUES (:uid, 'Super Admin', true)"), {"uid": adm_id})
        self.assertEqual(self.admin_client.post("/api/platform/v1/auth/login", headers=H, json={"email": adm_email, "password": adm_pw}).status_code, 200)
        self.assertEqual(self.admin_client.get("/api/platform/v1/security/sessions").status_code, 200)
        sa = self.admin_client.post("/api/platform/v1/security/support-access", headers=H, json={
            "workspace_id": ws_a, "purpose": "Investigate mock call queue", "duration_minutes": 30,
        })
        self.assertEqual(sa.status_code, 201)
        sa_id = sa.json()["id"]
        for action, expected in (("approve", "APPROVED"), ("activate", "ACTIVE"), ("revoke", "REVOKED")):
            tr = self.admin_client.post(f"/api/platform/v1/security/support-access/{sa_id}/transition", headers=H, json={"action": action})
            self.assertEqual(tr.status_code, 200)
            self.assertEqual(tr.json()["status"], expected)

    def test_02_security_hardening_headers_lockout_platform_mfa_and_rbac(self):
        # 1. HTTP Security Headers
        cfg = self.owner_client.get("/api/config")
        self.assertEqual(cfg.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(cfg.headers.get("x-frame-options"), "DENY")
        self.assertEqual(cfg.headers.get("referrer-policy"), "strict-origin-when-cross-origin")
        self.assertIn("camera=()", cfg.headers.get("permissions-policy", ""))

        # 2. Business login brute-force lockout (5 fails -> 6th returns 429)
        bf_email = f"bf-{uuid4().hex[:6]}@example.com"
        self._register_and_login(TestClient(self.app), bf_email, "CorrectStrong!123")
        bf_client = TestClient(self.app)
        for _ in range(5):
            r = bf_client.post("/api/v1/auth/login", headers=H, json={"email": bf_email, "password": "WrongPassword!999"})
            self.assertEqual(r.status_code, 401)
        locked = bf_client.post("/api/v1/auth/login", headers=H, json={"email": bf_email, "password": "CorrectStrong!123"})
        self.assertEqual(locked.status_code, 429)

        # 3. Platform admin MFA enforcement when staff enables MFA
        from server.security_crypto import totp_code
        p_c = TestClient(self.app)
        p_email = f"pmfa-{uuid4().hex[:6]}@example.com"
        p_pw = "PlatMfaStrong!123"
        p_uid = self._register_and_login(p_c, p_email, p_pw)
        en = p_c.post("/api/v1/auth/mfa/enroll", headers=H, json={"current_password": p_pw})
        secret = en.json()["manual_secret"]
        vf = p_c.post("/api/v1/auth/mfa/verify", headers=H, json={"code": totp_code(secret)})
        self.assertEqual(vf.status_code, 200)
        p_rec_code = vf.json()["recovery_codes"][0]
        with Session(self.admin) as db:
            with db.begin():
                db.execute(text("INSERT INTO platform_staff (user_id, role, active) VALUES (:uid, 'Read-only Analyst', true)"), {"uid": p_uid})
        p_adm = TestClient(self.app)
        res_no_mfa = p_adm.post("/api/platform/v1/auth/login", headers=H, json={"email": p_email, "password": p_pw})
        self.assertEqual(res_no_mfa.status_code, 401)
        self.assertTrue(res_no_mfa.json().get("mfa_required"))
        # Same TOTP step already consumed at enrollment -> replay blocked (401)
        res_replay = p_adm.post("/api/platform/v1/auth/login", headers=H, json={"email": p_email, "password": p_pw, "mfa_code": totp_code(secret)})
        self.assertEqual(res_replay.status_code, 401)
        # Valid single-use recovery code -> 200
        res_ok = p_adm.post("/api/platform/v1/auth/login", headers=H, json={"email": p_email, "password": p_pw, "mfa_code": p_rec_code})
        self.assertEqual(res_ok.status_code, 200)
        # 4. Granular RBAC: Read-only Analyst denied creating support-access request
        denied_sa = p_adm.post("/api/platform/v1/security/support-access", headers=H, json={
            "workspace_id": str(uuid4()), "purpose": "Unauthorized test", "duration_minutes": 30,
        })
        self.assertEqual(denied_sa.status_code, 403)


if __name__ == "__main__":
    unittest.main()
