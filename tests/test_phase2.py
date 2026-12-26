"""Run explicitly with Docker and a cached postgres:17-alpine image."""

import os
import secrets
import subprocess
import sys
import time
import unittest
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.database import check_database, database_mode, make_engine, scope
from server.models import Branch, IdentityAudit, Membership, Staff, User, Workspace, WorkspaceAudit


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


class Foundation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        password = secrets.token_urlsafe(32)
        runtime_password = secrets.token_urlsafe(32)
        os.environ["POSTGRES_PASSWORD"] = password
        container = docker("run", "--pull=never", "--rm", "-d", "-e", "POSTGRES_PASSWORD",
                           "-p", "127.0.0.1::5432", "postgres:17-alpine")
        cls.addClassCleanup(docker, "rm", "-f", container)
        address = docker("port", container, "5432/tcp")
        admin = f"postgresql://postgres:{password}@{address}/postgres"
        for _ in range(60):
            try:
                connection = psycopg.connect(admin, connect_timeout=2)
                break
            except psycopg.OperationalError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Temporary PostgreSQL failed to start.")
        with connection:
            connection.execute(sql.SQL("CREATE ROLE voice_runtime LOGIN PASSWORD {}").format(
                sql.Literal(runtime_password)))
        os.environ.update(APP_ENV="testing", DATABASE_MODE="postgres", MIGRATION_DATABASE_URL=admin,
                          DATABASE_URL=f"postgresql://voice_runtime:{runtime_password}@{address}/postgres",
                          GEMINI_API_KEY="")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True)
        cls.admin = make_engine(admin)
        cls.addClassCleanup(cls.admin.dispose)
        from server.main import app
        cls.client = TestClient(app, headers={"X-Workspace-Request": "1"})
        cls.client.__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)
        cls.engine = app.state.engine

    def account(self):
        c = self.client
        c.cookies.clear()
        data = {"email": secrets.token_hex(8) + "@example.com", "password": secrets.token_urlsafe(24)}
        result = c.post("/api/v1/auth/register", json=data)
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(c.post("/api/v1/auth/login", json=data).status_code, 200)
        return result.json()["id"], data

    def workspace(self):
        result = self.client.post("/api/v1/workspaces", json={"name": "Sample"})
        self.assertEqual(result.status_code, 201, result.text)
        return "/api/v1/workspaces/" + result.json()["id"]

    def test_authentication(self):
        from server.identity import local
        c = self.client
        auth = "/api/v1/auth/"
        uid, data = self.account()
        with Session(self.admin) as db:
            user = db.get(User, UUID(uid))
            self.assertNotEqual(user.password_hash, data["password"])
            self.assertTrue(local.hasher.verify(user.password_hash, data["password"]))
        self.assertEqual(c.get(auth+"me").json(), {"id": uid, "email": data["email"]})
        self.assertEqual(c.post(auth+"logout", headers={"X-Workspace-Request":"0"}).status_code, 403)
        self.assertEqual(c.post(auth+"logout").status_code, 200)
        self.assertEqual(c.get(auth+"me").status_code, 401)
        self.assertEqual(c.get("/api/platform/v1/access").status_code, 401)
        self.assertEqual(c.get("/api/v1/workspaces").status_code, 401)
        self.assertEqual(c.post(auth+"login", json={**data, "password":"incorrect"}).status_code, 401)
        self.assertEqual(c.post(auth+"login", json=data).status_code, 200)
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE login_sessions SET expires=0 WHERE user_id=:u"), {"u": UUID(uid)})
        self.assertEqual(c.get(auth+"me").status_code, 401)
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE users SET active=false WHERE id=:u"), {"u": UUID(uid)})
        self.assertEqual(c.post(auth+"login", json=data).status_code, 401)
        self.assertNotIn(data["password"], c.post(auth+"register", json={**data, "role":"Owner"}).text)
        with Session(self.admin) as db:
            self.assertTrue({"login.failed", "login.success"} <= set(db.scalars(select(IdentityAudit.event))))

    def test_revoke_other_sessions_is_scoped_to_user(self):
        from fastapi.testclient import TestClient
        from server.main import app

        c = self.client
        _, credentials = self.account()
        other = TestClient(app, headers={"X-Workspace-Request": "1"})
        with other:
            self.assertEqual(other.post("/api/v1/auth/login", json=credentials).status_code, 200)
            other_cookie = other.cookies.get("voice_session")
            _, unrelated_credentials = self.account()
            self.assertEqual(c.post("/api/v1/auth/login", json=credentials).status_code, 200)
            self.assertEqual(c.post("/api/v1/auth/sessions/revoke-others").status_code, 200)
            self.assertEqual(c.get("/api/v1/auth/me").status_code, 200)
            other.cookies.set("voice_session", other_cookie, path="/api")
            self.assertEqual(other.get("/api/v1/auth/me").status_code, 401)
            self.assertEqual(other.post("/api/v1/auth/login", json=unrelated_credentials).status_code, 200)

    def test_password_change_requires_current_password_and_revokes_other_sessions(self):
        from fastapi.testclient import TestClient
        from server.main import app
        c = self.client
        _, credentials = self.account()
        new_password = secrets.token_urlsafe(24)
        with TestClient(app, headers={"X-Workspace-Request": "1"}) as other:
            self.assertEqual(other.post("/api/v1/auth/login", json=credentials).status_code, 200)
            endpoint = "/api/v1/auth/password/change"
            self.assertEqual(c.post(endpoint, json={"current_password": "wrong", "new_password": new_password}).status_code, 401)
            self.assertEqual(other.get("/api/v1/auth/me").status_code, 200)
            self.assertEqual(c.post(endpoint, json={"current_password": credentials["password"], "new_password": new_password}).status_code, 200)
            self.assertEqual(other.get("/api/v1/auth/me").status_code, 401)
            self.assertEqual(c.get("/api/v1/auth/me").status_code, 200)
            self.assertEqual(other.post("/api/v1/auth/login", json=credentials).status_code, 401)
            self.assertEqual(other.post("/api/v1/auth/login", json={**credentials, "password": new_password}).status_code, 200)

    def test_workspace_roles_and_branches(self):
        c = self.client
        uid, member = self.account()
        self.workspace()
        _, owner = self.account()
        a, b = self.workspace(), self.workspace()
        branch = c.post(a+"/branches", json={"name":"A"}).json()["id"]
        other = c.post(b+"/branches", json={"name":"B"}).json()["id"]
        self.assertEqual(c.get(a+"/branches/"+other).status_code, 404)
        self.assertEqual(len(c.get(a).json()["permissions"]), 15)
        self.assertEqual(c.get("/api/platform/v1/access").status_code, 403)
        path = a+"/members/"+uid
        viewer = {"role":"Viewer", "active":True}
        self.assertEqual(c.put(path, json={**viewer,"branches":[other]}).status_code, 404)
        self.assertEqual(c.put(path, json=viewer).status_code, 200)
        c.post("/api/v1/auth/login", json=member)
        self.assertEqual(len(c.get("/api/v1/workspaces").json()), 2)
        self.assertEqual(c.get(b).status_code, 403)
        self.assertEqual(c.get(a).status_code, 200)
        self.assertEqual(c.patch(a, json={"name":"Edit"}).status_code, 403)
        self.assertEqual(c.get(a+"/branches/"+branch).status_code, 403)
        for permission in ("recordings.access","billing.manage","calls.read","agents.manage","integrations.manage"):
            self.assertEqual(c.get(a+"/permissions/"+permission).status_code, 403)
        c.post("/api/v1/auth/login", json=owner)
        self.assertEqual(c.put(path, json={**viewer,"branches":[branch]}).status_code, 200)
        c.post("/api/v1/auth/login", json=member)
        self.assertEqual(c.get(a+"/branches/"+branch).status_code, 200)
        c.post("/api/v1/auth/login", json=owner)
        self.assertEqual(c.put(path, json={"role":"Admin","active":True}).status_code, 200)
        c.post("/api/v1/auth/login", json=member)
        self.assertEqual(c.get(a+"/permissions/members.manage").status_code, 200)
        self.assertEqual(c.get("/api/platform/v1/access").status_code, 403)
        with Session(self.admin) as db, db.begin():
            db.add(Staff(user_id=UUID(uid),role="Platform Super Admin"))
        self.assertEqual(c.get("/api/platform/v1/access").status_code, 200)
        self.assertEqual(c.get(b).status_code, 403)
        c.post("/api/v1/auth/login", json=owner)
        c.put(path, json={**viewer,"active":False})
        c.post("/api/v1/auth/login", json=member)
        self.assertEqual(c.get(a).status_code, 403)
        with Session(self.admin) as db:
            events = set(db.scalars(select(WorkspaceAudit.event)))
            self.assertTrue({"membership.created","membership.disabled","role.changed","workspace.selected",
                             "branch.granted","branch.revoked"} <= events)

    def test_rls(self):
        self.account()
        a,b = self.workspace(), self.workspace()
        for workspace in (a,b):
            self.assertEqual(self.client.post(workspace+"/branches", json={"name":"Test"}).status_code,201)
        with self.assertRaises(RuntimeError):
            check_database(self.admin)
        check_database(self.engine)
        with self.engine.connect() as conn:
            with conn.begin():
                scope(conn, "app.tenant_id", a.split("/")[-1])
                for column in (Branch.workspace_id, Workspace.id, Membership.workspace_id):
                    self.assertEqual(conn.scalars(select(column)).all(), [UUID(a.split("/")[-1])])
            with conn.begin():
                self.assertEqual(conn.scalars(select(Branch.id)).all(), [])
            with self.assertRaises(DBAPIError) as denied, conn.begin():
                scope(conn, "app.tenant_id", a.split("/")[-1])
                conn.execute(Branch.__table__.insert().values(workspace_id=UUID(b.split("/")[-1]), name="Denied"))
            self.assertEqual(denied.exception.orig.sqlstate, "42501")
            self.assertEqual(conn.scalars(select(Branch.id)).all(), [])
        with self.engine.connect() as conn:
            self.assertEqual(conn.scalars(select(Branch.id)).all(), [])

    def test_startup(self):
        from unittest.mock import patch
        self.assertEqual(self.client.get("/health").status_code, 200)
        with patch.dict(os.environ, APP_ENV="production", DATABASE_MODE="local"):
            with self.assertRaises(RuntimeError):
                database_mode()
        with self.client.websocket_connect("/ws") as socket:
            socket.send_json({"type": "invalid"})
            denial = socket.receive_json()
            self.assertEqual(denial["type"], "error")
            self.assertIn("Sign in", denial["message"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
