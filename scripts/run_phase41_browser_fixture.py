"""Start a disposable PostgreSQL/API fixture for manual browser verification.

Run from the project root with the cached postgres:17-alpine image. Stop with
Ctrl+C; the API process and disposable container are removed on exit.
"""

import os
import secrets
import socket
import subprocess
import sys
import time
import json
import urllib.error
import urllib.request
import http.cookiejar
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
OWNER_EMAIL = "phase41.owner@example.com"
VIEWER_EMAIL = "phase41.viewer@example.com"
PASSWORD = secrets.token_urlsafe(24) + "aA0!"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ApiClient:
    def __init__(self, base):
        self.base = base
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, method, path, body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base+path, data=data, method=method,
                                     headers={"X-Workspace-Request":"1", **({"Content-Type":"application/json"} if data else {}), **(headers or {})})
        try:
            with self.opener.open(req, timeout=5) as response:
                payload = response.read().decode()
                return response.status, payload
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, json=None, headers=None):
        return self.request("POST", path, json, headers)

    def put(self, path, json=None, headers=None):
        return self.request("PUT", path, json, headers)


def expect(response, statuses=(200, 201)):
    status, text = response
    if status not in statuses:
        raise RuntimeError(f"Fixture request failed ({status}): {text}")
    return json.loads(text)


def register(client, email):
    expect(client.post("/api/v1/auth/register", {"email": email, "password": PASSWORD}), (201,))
    expect(client.post("/api/v1/auth/login", {"email": email, "password": PASSWORD}))


def main():
    postgres_password = secrets.token_urlsafe(30)
    runtime_password = secrets.token_urlsafe(30)
    container = docker("run", "--pull=never", "--rm", "-d", "-e", "POSTGRES_PASSWORD=" + postgres_password,
                       "-p", "127.0.0.1::5432", "postgres:17-alpine")
    server = None
    try:
        address = docker("port", container, "5432/tcp").splitlines()[0].strip()
        admin_url = f"postgresql://postgres:{postgres_password}@{address}/postgres"
        for attempt in range(60):
            try:
                with psycopg.connect(admin_url, autocommit=True, connect_timeout=2) as conn:
                    conn.execute(sql.SQL("CREATE ROLE voice_runtime LOGIN PASSWORD {}").format(
                        sql.Literal(runtime_password)))
                break
            except psycopg.OperationalError:
                if attempt == 59:
                    raise
                time.sleep(0.5)
        port = free_port()
        env = os.environ.copy()
        env.update(APP_ENV="testing", DATABASE_MODE="postgres", MIGRATION_DATABASE_URL=admin_url,
                   DATABASE_URL=f"postgresql://voice_runtime:{runtime_password}@{address}/postgres",
                   GEMINI_API_KEY="")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True)
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.main:app", "--host", "127.0.0.1",
                                   "--port", str(port)], cwd=ROOT, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
        for _ in range(60):
            try:
                with urllib.request.urlopen(base + "/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except (urllib.error.URLError, TimeoutError):
                pass
            time.sleep(0.25)
        else:
            raise RuntimeError("Disposable API did not become healthy.")

        headers = {"X-Workspace-Request": "1"}
        owner = ApiClient(base)
        viewer = ApiClient(base)
        register(owner, OWNER_EMAIL)
        owner_id = expect(owner.get("/api/v1/auth/me"))["id"]
        primary = expect(owner.post("/api/v1/workspaces", json={"name": "Phase 4.1 Primary"}, headers=headers))["id"]
        primary_api = f"/api/v1/workspaces/{primary}"
        branch = expect(owner.post(primary_api + "/branches", json={"name":"Synthetic Branch"}, headers=headers))["id"]
        crm = primary_api + "/crm"
        company = expect(owner.post(crm+"/companies", json={"name":"Synthetic Northwind","branch_id":branch}, headers=headers))["id"]
        contact = expect(owner.post(crm+"/contacts", json={"name":"Synthetic Casey","email":"casey@example.com","company_id":company,"branch_id":branch}, headers=headers))["id"]
        tag = expect(owner.post(crm+"/tags", json={"name":"Browser Test","branch_id":branch}, headers=headers))["id"]
        expect(owner.post(crm+"/contact-tags", json={"contact_id":contact,"tag_id":tag,"branch_id":branch}, headers=headers), (201,))
        expect(owner.post(crm+"/notes", json={"contact_id":contact,"body":"Synthetic browser fixture note","branch_id":branch}, headers=headers), (201,))
        lead = expect(owner.post(crm+"/leads", json={"name":"Synthetic lead","contact_id":contact,"priority":"high","assignee_id":owner_id,"branch_id":branch}, headers=headers))["id"]
        pipeline = expect(owner.post(crm+"/pipelines", json={"name":"Synthetic sales","branch_id":branch}, headers=headers))["id"]
        stage = expect(owner.post(crm+"/stages", json={"name":"Qualified","pipeline_id":pipeline,"position":0,"category":"open","branch_id":branch}, headers=headers))["id"]
        deal = expect(owner.post(crm+"/deals", json={"name":"Synthetic opportunity","contact_id":contact,"pipeline_id":pipeline,"stage_id":stage,"value":"1250.00","currency":"USD","assignee_id":owner_id,"branch_id":branch}, headers=headers))["id"]
        expect(owner.post(crm+"/tasks", json={"name":"Synthetic callback","contact_id":contact,"due_at":"2030-01-01T09:00:00Z","assignee_id":owner_id,"branch_id":branch}, headers=headers), (201,))
        agents = primary_api + "/agents"
        source = expect(owner.post(agents+"/knowledge/sources", json={"name":"Synthetic clinic FAQ","source_type":"faq",
            "content_type":"text/plain","content":"Synthetic reception hours are nine to five."}, headers=headers))["id"]
        agent = expect(owner.post(agents, json={"name":"Synthetic reception","description":"Browser-only employee",
            "branch_id":branch,"config":{"business_role":"Reception","department":"Front desk",
            "personality":"Patient and clear.","communication_style":"Ask one question at a time.",
            "supported_languages":["te","en"],"preferred_language":"te","voice_provider":"gemini_live",
            "voice_id":"te-in-csagent-5","system_instructions":"Use only approved data.",
            "enabled_tools":["knowledge.search","human.handoff"],"knowledge_source_ids":[source],
            "working_hours":{"timezone":"Asia/Kolkata"},"escalation":{"enabled":True},
            "confirmation_tools":["crm.upsert_lead","crm.add_note","crm.create_followup"],
            "greeting":"I am an AI assistant.","call_ending":"Thank you."}}, headers=headers))["id"]
        published = expect(owner.post(agents+f"/{agent}/publish", json={}, headers=headers))
        second = expect(owner.post("/api/v1/workspaces", json={"name":"Phase 4.1 Secondary"}, headers=headers))["id"]
        expect(owner.post(f"/api/v1/workspaces/{second}/crm/contacts", json={"name":"Secondary synthetic contact"}, headers=headers), (201,))
        register(viewer, VIEWER_EMAIL)
        viewer_id = expect(viewer.get("/api/v1/auth/me"))["id"]
        expect(owner.put(primary_api+"/members/"+viewer_id,
                         json={"role":"Viewer","active":True,"branches":[branch]}, headers=headers))
        print("Disposable browser fixture is ready.", flush=True)
        print(f"URL: {base}/app/overview", flush=True)
        print(f"Owner: {OWNER_EMAIL} / {PASSWORD}", flush=True)
        print(f"Viewer: {VIEWER_EMAIL} / {PASSWORD}", flush=True)
        print(f"Synthetic records: contact={contact}, company={company}, lead={lead}, deal={deal}, pipeline={pipeline}, task seeded, AI employee={agent}, published_version={published['version']}", flush=True)
        print("Press Ctrl+C to stop and remove the disposable database.", flush=True)
        while server.poll() is None:
            time.sleep(1)
        raise RuntimeError("Disposable API exited unexpectedly.")
    finally:
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
        subprocess.run(["docker", "rm", "-f", container], check=False, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
