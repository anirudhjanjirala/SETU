"""AI employee, release, knowledge and tool boundary tests on disposable PostgreSQL."""

import json
import secrets
import unittest
from unittest.mock import patch
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

import test_phase2
from server.ai_employees import AgentCallContext, AgentToolRuntime
from server.database import scope
from server.employee_models import Employee, EmployeeKnowledge, EmployeeVersion, KnowledgeSource, MODELS
from server.models import Membership, User


class EmployeeTests(test_phase2.Foundation):
    def setUp(self):
        self.uid, self.owner = self.account()
        self.workspace_path = self.make_workspace("Synthetic Business")
        self.base = self.workspace_path + "/agents"

    def make_workspace(self, name):
        result = self.client.post("/api/v1/workspaces", json={"name": name})
        self.assertEqual(result.status_code, 201, result.text)
        return "/api/v1/workspaces/" + result.json()["id"]

    def cfg(self, **overrides):
        return {"business_role":"Support", "department":"Customer care",
                "supported_languages":["te","en"], "preferred_language":"te",
                "voice_provider":"gemini_live", "voice_id":"te-in-csagent-5",
                "system_instructions":"Use approved sources; do not claim unverified actions.",
                "enabled_tools":[], "knowledge_source_ids":[], "working_hours":{},
                "escalation":{}, "confirmation_tools":["crm.upsert_lead","crm.add_note","crm.create_followup"], "greeting":"Identify as AI.",
                "call_ending":"", **overrides}

    def create_agent(self, name="Synthetic agent", config=None, branch_id=None):
        result = self.client.post(self.base, json={"name":name,"branch_id":branch_id,
            "description":"Synthetic employee", "config":config or self.cfg()})
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def test_draft_publish_immutability_pause_resume_rollback(self):
        agent = self.create_agent()
        self.assertEqual(agent["status"], "draft")
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/publish", json={}).status_code, 200)
        versions = self.client.get(f"{self.base}/{agent['id']}/versions").json()
        first = versions[0]
        self.assertEqual(first["version"], 1)
        updated = self.cfg(system_instructions="Changed draft only.")
        response = self.client.patch(f"{self.base}/{agent['id']}", json={
            "name":"Synthetic agent", "description":"Updated draft", "branch_id":None, "config":updated})
        self.assertTrue(response.json()["has_unpublished_changes"])
        self.assertEqual(self.client.get(f"{self.base}/{agent['id']}/versions").json()[0]["config"]["system_instructions"],
                         "Use approved sources; do not claim unverified actions.")
        with self.assertRaises(DBAPIError):
            with self.admin.begin() as conn:
                conn.execute(text("UPDATE ai_employee_versions SET config='{}' WHERE id=:id"), {"id":UUID(first["id"])})
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/pause", json={}).status_code, 200)
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/resume", json={}).status_code, 200)
        rollback = self.client.post(f"{self.base}/{agent['id']}/rollback/{first['id']}", json={})
        self.assertEqual(rollback.status_code, 200, rollback.text)
        self.assertEqual(rollback.json()["version"], 2)
        self.assertFalse(self.client.get(f"{self.base}/{agent['id']}").json()["has_unpublished_changes"])

    def test_knowledge_validation_tenant_scope_and_pinned_release(self):
        path = self.base + "/knowledge/sources"
        bad = self.client.post(path, json={"name":"Bad","source_type":"json","content_type":"application/json","content":"not json"})
        self.assertEqual(bad.status_code, 422)
        mismatch = self.client.post(path, json={"name":"Bad","source_type":"csv","content_type":"text/plain","content":"a,b"})
        self.assertEqual(mismatch.status_code, 422)
        pdf = self.client.post(path, json={"name":"Manual","source_type":"pdf","content_type":"application/pdf","content":""})
        self.assertEqual(pdf.status_code, 201)
        self.assertEqual(pdf.json()["processing_state"], "unsupported")
        source = self.client.post(path, json={"name":"FAQ","source_type":"faq","content_type":"text/plain",
                                               "content":"Clinic hours are nine to five. Emergency: call reception."})
        self.assertEqual(source.status_code, 201)
        agent = self.create_agent(config=self.cfg(knowledge_source_ids=[source.json()["id"]]))
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/publish", json={}).status_code, 200)
        published_id = UUID(self.client.get(f"{self.base}/{agent['id']}/versions").json()[0]["id"])
        with Session(self.admin) as db:
            before = db.get(EmployeeVersion, (UUID(self.workspace_path.split("/")[-1]), published_id)).config["knowledge_snapshots"][0]
        update = self.client.patch(path+"/"+source.json()["id"], json={"name":"FAQ","source_type":"faq",
            "content_type":"text/plain","content":"New hours are eight to four."})
        self.assertEqual(update.status_code, 200)
        self.assertEqual(update.json()["version"], 2)
        with Session(self.admin) as db:
            after = db.get(EmployeeVersion, (UUID(self.workspace_path.split("/")[-1]), published_id)).config["knowledge_snapshots"][0]
        self.assertEqual(before["content"], after["content"])
        other = self.make_workspace("Other Synthetic Business")
        self.assertEqual(self.client.get(other+"/agents/"+agent["id"]).status_code, 404)
        self.assertEqual(self.client.put(other+"/agents/"+agent["id"]+"/knowledge/"+source.json()["id"]).status_code, 404)

    def test_playground_does_not_write_and_filters_sources(self):
        source = self.client.post(self.base+"/knowledge/sources", json={"name":"Synthetic facts",
            "source_type":"text","content_type":"text/plain","content":"Service hours run from nine to five."}).json()
        agent = self.create_agent(config=self.cfg(knowledge_source_ids=[source["id"]]))
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/playground",json={"message":"test","language":"en",
            "test_data_acknowledged":False}).status_code,422)
        result = self.client.post(f"{self.base}/{agent['id']}/playground", json={"message":"What are service hours?","language":"en","test_data_acknowledged":True})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["mode"], "offline_preview")
        self.assertIn("nine to five", result.json()["sample_reply"])
        self.assertFalse(result.json()["extraction_preview"]["writes_performed"])
        self.assertEqual(self.client.get(self.workspace_path+"/crm/contacts").json(), [])

    def test_neha_import_is_workspace_bound_draft_only_and_idempotent(self):
        blocked = self.client.post(self.base+"/import-neha",json={})
        self.assertEqual(blocked.status_code,409)
        workspace = self.make_workspace("Yashoda Hospitals, Secunderabad")
        result = self.client.post(workspace+"/agents/import-neha",json={})
        self.assertEqual(result.status_code,201,result.text)
        self.assertEqual(result.json()["name"],"Neha")
        self.assertEqual(result.json()["status"],"draft")
        self.assertEqual(result.json()["draft_config"]["voice_id"],"te-in-csagent-5")
        self.assertFalse(result.json()["current_version_id"])
        # Re-importing via /import-neha or legacy /import-sravani must return the same employee ID without duplication
        again = self.client.post(workspace+"/agents/import-neha",json={})
        self.assertEqual(again.json()["id"], result.json()["id"])
        alias = self.client.post(workspace+"/agents/import-sravani",json={})
        self.assertEqual(alias.json()["id"], result.json()["id"])
        self.assertEqual(alias.json()["name"], "Neha")
        self.assertEqual(len(self.client.get(workspace+"/agents").json()), 1)
        source = self.client.get(workspace+"/agents/knowledge/sources").json()
        self.assertEqual(source[0]["processing_state"],"ready")
        self.assertEqual(self.client.get("/api/config").json()["default_voice"],"te-in-csagent-5")
        self.assertEqual(self.client.get("/api/config").json()["agent_name"],"Neha")

    def test_legacy_sravani_employee_renamed_in_place_preserving_history(self):
        workspace = self.make_workspace("Yashoda Hospitals, Secunderabad")
        created = self.client.post(workspace+"/agents", json={
            "name": "Sravani", "description": "Legacy receptionist",
            "config": self.cfg(system_instructions="Hello, I am Sravani.")})
        self.assertEqual(created.status_code, 201, created.text)
        emp_id = created.json()["id"]
        pub = self.client.post(f"{workspace}/agents/{emp_id}/publish", json={})
        self.assertEqual(pub.status_code, 200, pub.text)
        version_id = pub.json()["id"]
        # Import Neha must reuse the existing employee ID and rename it to Neha without touching immutable version
        imported = self.client.post(workspace+"/agents/import-neha", json={})
        self.assertEqual(imported.status_code, 201, imported.text)
        self.assertEqual(imported.json()["id"], emp_id)
        self.assertEqual(imported.json()["name"], "Neha")
        self.assertEqual(imported.json()["current_version_id"], version_id)
        self.assertEqual(len(self.client.get(workspace+"/agents").json()), 1)
        versions = self.client.get(f"{workspace}/agents/{emp_id}/versions").json()
        self.assertEqual(versions[0]["id"], version_id)
        self.assertIn("Sravani", versions[0]["config"]["system_instructions"])

    def test_runtime_tool_allowlist_consent_branch_and_call_isolation(self):
        contact = self.client.post(self.workspace_path+"/crm/contacts", json={"name":"Synthetic customer","phone":"1234567890"}).json()
        source = self.client.post(self.base+"/knowledge/sources",json={"name":"Synthetic hours","source_type":"text",
            "content_type":"text/plain","content":"Reception is open nine to five."}).json()
        cfg = self.cfg(enabled_tools=["crm.read_customer","crm.read_history","crm.add_note","knowledge.search"],
                       knowledge_source_ids=[source["id"]],confirmation_tools=["crm.upsert_lead","crm.add_note","crm.create_followup"])
        agent = self.create_agent(config=cfg)
        self.client.post(f"{self.base}/{agent['id']}/publish", json={})
        wid, uid, aid, cid = UUID(self.workspace_path.split("/")[-1]), UUID(self.uid), UUID(agent["id"]), UUID(contact["id"])
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            scope(db, "app.user_id", uid)
            actor = db.get(User, uid)
            from server.workspaces import authorize
            access = authorize(wid, actor, db)
            runtime = AgentToolRuntime()
            first = AgentCallContext.pin(db,access,aid,"call-one",None,cid,"te",customer_access_consent=True,crm_write_consent=True)
            second = AgentCallContext.pin(db,access,aid,"call-two",None,None,"en",customer_access_consent=True)
            self.assertEqual(runtime.execute(db,access,first,"crm.read_customer",{})["id"],cid)
            self.assertIn("nine to five",runtime.execute(db,access,first,"knowledge.search",{"task":"Reception hours?"})[0]["excerpt"])
            with self.assertRaises(Exception):
                runtime.execute(db,access,first,"crm.read_history",{"customer_id":str(UUID(int=4))})
            with self.assertRaises(Exception):
                runtime.execute(db,access,second,"crm.read_customer",{})
            cross_tenant = AgentCallContext(UUID(int=4),None,aid,first.employee_version_id,"other-tenant-call",cid,"en",customer_access_consent=True)
            with self.assertRaises(Exception):
                runtime.execute(db,access,cross_tenant,"crm.read_customer",{})
            with self.assertRaises(Exception):
                runtime.execute(db,access,first,"crm.add_note",{"note":"Synthetic note"})
            note_args = {"note":"Synthetic confirmed note"}
            first.mark_action_confirmed("crm.add_note", note_args)
            created = runtime.execute(db,access,first,"crm.add_note",note_args)
            self.assertEqual(created["body"],note_args["note"])
            self.assertEqual(runtime.execute(db,access,first,"crm.add_note",note_args)["id"],created["id"])
            first.correct("name","Corrected synthetic name")
            self.assertEqual(first.facts["name"]["source"],"customer_correction")
            first.confirm_language("te")
            self.assertEqual(first.active_language,"te")
            self.assertEqual(second.facts,{})

    def test_workspace_role_denial_and_rls(self):
        branch = self.client.post(self.workspace_path+"/branches",json={"name":"Private branch"})
        self.assertEqual(branch.status_code,201)
        branch_id = branch.json()["id"]
        agent = self.create_agent(branch_id=branch_id)
        uid, credentials = self.account()
        self.client.post("/api/v1/auth/login",json=self.owner)
        setup = {"role":"Manager","active":True,"branches":[]}
        self.assertEqual(self.client.put(self.workspace_path+"/members/"+uid,json=setup).status_code,200)
        self.client.post("/api/v1/auth/login",json=credentials)
        self.assertEqual(self.client.get(self.base+"/"+agent["id"]).status_code,404)
        self.client.post("/api/v1/auth/login",json=self.owner)
        self.assertEqual(self.client.put(self.workspace_path+"/members/"+uid,json={"role":"Manager","active":True,"branches":[branch_id]}).status_code,200)
        self.client.post("/api/v1/auth/login",json=credentials)
        self.assertEqual(self.client.get(self.base+"/"+agent["id"]).status_code,200)
        self.client.post("/api/v1/auth/login",json=self.owner)
        source = self.client.post(self.base+"/knowledge/sources",json={"name":"Private FAQ","source_type":"text","content_type":"text/plain","content":"Synthetic content"}).json()
        update = self.client.patch(self.base+"/"+agent["id"],json={"name":"Synthetic agent","description":"","branch_id":branch_id,
            "config":self.cfg(knowledge_source_ids=[source["id"]])})
        self.assertEqual(update.status_code,200,update.text)
        self.client.post(self.base+"/"+agent["id"]+"/publish",json={})
        other_path = self.make_workspace("Other synthetic workspace")
        tenant_a, tenant_b = UUID(self.workspace_path.split("/")[-1]), UUID(other_path.split("/")[-1])
        for model in MODELS:
            with self.admin.begin() as conn:
                row = conn.execute(select(model.__table__).where(model.workspace_id == tenant_a)).mappings().first()
            with self.engine.begin() as conn:
                scope(conn,"app.tenant_id",tenant_b)
                self.assertIsNone(conn.scalar(select(model.workspace_id).where(model.workspace_id==tenant_a)))
            if row is None:
                continue
            with self.assertRaises(DBAPIError):
                with self.engine.begin() as conn:
                    scope(conn,"app.tenant_id",tenant_a)
                    values=dict(row)
                    values["workspace_id"]=tenant_b
                    if "id" in values:
                        values["id"]=UUID(int=secrets.randbits(128))
                    conn.execute(model.__table__.insert().values(**values))
        with self.admin.begin() as conn:
            for model in MODELS:
                table=model.__tablename__
                self.assertTrue(conn.scalar(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid=CAST(:t AS regclass)"),{"t":table}))
            self.assertFalse(conn.scalar(text("SELECT has_table_privilege('voice_runtime','ai_employee_versions','UPDATE')")))

    def test_authenticated_call_admission_pins_release_and_rejects_member_or_paused(self):
        from server.live_calls import consume_call_ticket
        from fastapi import HTTPException
        agent = self.create_agent(config=self.cfg(system_instructions="Release one.", enabled_tools=["knowledge.search"]))
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/publish", json={}).status_code, 200)
        wid, aid, uid = UUID(self.workspace_path.split("/")[-1]), UUID(agent["id"]), UUID(self.uid)
        callable_rows = self.client.get(self.workspace_path+"/agents/callable")
        self.assertEqual(callable_rows.status_code, 200)
        self.assertEqual(callable_rows.json()[0]["version"], 1)
        start = self.client.post(self.workspace_path+"/agents/calls/start", json={"employee_id":agent["id"],"direction":"inbound"})
        self.assertEqual(start.status_code, 201, start.text)
        ticket = start.json()
        self.assertEqual(ticket["voice_id"], "te-in-csagent-5")
        self.assertEqual(ticket["version"], 1)
        self.client.patch(f"{self.base}/{agent['id']}", json={"name":"Synthetic agent","description":"Updated",
            "branch_id":None,"config":self.cfg(system_instructions="Release two.",enabled_tools=["call.end"])})
        self.client.post(f"{self.base}/{agent['id']}/publish", json={})
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            scope(db,"app.user_id",uid)
            actor=db.get(User,uid)
            from server.workspaces import authorize
            authorize(wid,actor,db)
            pinned=consume_call_ticket(db,ticket["ticket"])
            self.assertEqual(pinned.version_id,UUID(ticket["version_id"]))
            self.assertEqual(pinned.config["system_instructions"],"Release one.")
        with self.assertRaises(HTTPException):
            with Session(self.engine) as db, db.begin():
                consume_call_ticket(db,ticket["ticket"])
        start=self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":agent["id"]})
        self.assertEqual(start.status_code,201,start.text)
        self.client.post(f"{self.base}/{agent['id']}/pause",json={})
        with self.assertRaises(HTTPException):
            with Session(self.engine) as db, db.begin():
                consume_call_ticket(db,start.json()["ticket"])
        other_uid, other_credentials=self.account()
        self.client.post("/api/v1/auth/login",json=other_credentials)
        denied=self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":agent["id"]})
        self.assertEqual(denied.status_code,403)
        self.client.post("/api/v1/auth/login",json=self.owner)
        second_workspace=self.make_workspace("Second owned workspace")
        cross=self.client.post(second_workspace+"/agents/calls/start",json={"employee_id":agent["id"]})
        self.assertEqual(cross.status_code,404)
        draft=self.create_agent("Draft only")
        self.assertEqual(self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":draft["id"]}).status_code,409)

    def test_phase8_ticket_is_durable_and_consumed_once_across_connections(self):
        from concurrent.futures import ThreadPoolExecutor
        from fastapi import HTTPException
        from server.live_calls import consume_call_ticket
        agent=self.create_agent(config=self.cfg(enabled_tools=["knowledge.search"]))
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/publish",json={}).status_code,200)
        start=self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":agent["id"]})
        self.assertEqual(start.status_code,201,start.text)
        token=start.json()["ticket"]
        def consume():
            try:
                with Session(self.engine,expire_on_commit=False) as db, db.begin():
                    return consume_call_ticket(db,token).call_id
            except HTTPException:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:consume(),range(2)))
        self.assertEqual(sum(result is not None for result in results),1,results)

    def test_phase8_ticket_rollback_expiry_and_workspace_binding(self):
        from fastapi import HTTPException
        from server.live_calls import consume_call_ticket
        agent=self.create_agent(config=self.cfg(enabled_tools=["knowledge.search"]))
        self.client.post(f"{self.base}/{agent['id']}/publish",json={})
        start=self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":agent["id"]})
        self.assertEqual(start.status_code,201,start.text)
        token=start.json()["ticket"]
        with self.assertRaises(RuntimeError):
            with Session(self.engine,expire_on_commit=False) as db, db.begin():
                consume_call_ticket(db,token)
                raise RuntimeError("simulate worker transaction rollback")
        with Session(self.engine,expire_on_commit=False) as db, db.begin():
            self.assertEqual(consume_call_ticket(db,token).call_id,start.json()["call_id"])
        expiring=self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":agent["id"]}).json()
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE employee_call_tickets SET expires_at=now()-interval '1 second' WHERE workspace_id=:w AND call_id=:c"),
                {"w":UUID(self.workspace_path.split("/")[-1]),"c":UUID(expiring["call_id"])})
        with self.assertRaises(HTTPException):
            with Session(self.engine,expire_on_commit=False) as db, db.begin():
                consume_call_ticket(db,expiring["ticket"])

    def test_phase8_recording_policy_permissions_and_retention(self):
        agent=self.create_agent(config=self.cfg(enabled_tools=["knowledge.search"]))
        self.client.post(f"{self.base}/{agent['id']}/publish",json={})
        settings=self.client.patch(self.workspace_path+"/calls/settings",json={
            "recording_enabled":True,"transcript_enabled":True,"retention_days":2})
        self.assertEqual(settings.status_code,200,settings.text)
        declined=self.client.post(self.workspace_path+"/agents/calls/start",json={
            "employee_id":agent["id"],"purpose_disclosed":True,"recording_consent":"declined"})
        self.assertEqual(declined.status_code,201,declined.text)
        with self.admin.begin() as conn:
            declined_row=conn.execute(text("SELECT recording_enabled,transcript_enabled FROM employee_call_records WHERE workspace_id=:w AND call_id=:c"),
                {"w":UUID(self.workspace_path.split("/")[-1]),"c":UUID(declined.json()["call_id"])}).mappings().one()
        self.assertFalse(declined_row["recording_enabled"])
        self.assertFalse(declined_row["transcript_enabled"])
        start=self.client.post(self.workspace_path+"/agents/calls/start",json={
            "employee_id":agent["id"],"purpose_disclosed":True,"recording_consent":"granted"})
        self.assertEqual(start.status_code,201,start.text)
        call_id=UUID(start.json()["call_id"])
        with self.admin.begin() as conn:
            row=conn.execute(text("SELECT recording_enabled,transcript_enabled,recording_consent FROM employee_call_records WHERE workspace_id=:w AND call_id=:c"),
                {"w":UUID(self.workspace_path.split("/")[-1]),"c":call_id}).mappings().one()
        self.assertEqual(dict(row),{"recording_enabled":True,"transcript_enabled":True,"recording_consent":"granted"})
        self.assertEqual(self.client.get(self.workspace_path+f"/calls/{call_id}/transcript").status_code,200)
        other=self.make_workspace("No access to call workspace")
        self.assertEqual(self.client.get(other+f"/calls/{call_id}/transcript").status_code,404)
        other_uid,other_credentials=self.account()
        self.client.post("/api/v1/auth/login",json=self.owner)
        self.assertEqual(self.client.put(self.workspace_path+"/members/"+other_uid,json={
            "role":"Admin","active":True,"branches":[]}).status_code,200)
        self.client.post("/api/v1/auth/login",json=other_credentials)
        self.assertEqual(self.client.get(self.workspace_path+f"/calls/{call_id}/recording").status_code,403)
        self.client.post("/api/v1/auth/login",json=self.owner)
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE employee_call_records SET retention_expires_at=now()-interval '1 second', transcript='[{\"role\":\"user\",\"tenglish\":\"synthetic\"}]'::jsonb WHERE workspace_id=:w AND call_id=:c"),
                {"w":UUID(self.workspace_path.split("/")[-1]),"c":call_id})
        self.assertEqual(self.client.get(self.workspace_path+f"/calls/{call_id}/transcript").status_code,410)
        cleaned=self.client.post(self.workspace_path+"/calls/retention/run",json={})
        self.assertEqual(cleaned.status_code,200,cleaned.text)
        with self.admin.begin() as conn:
            row=conn.execute(text("SELECT transcript,content_deleted_at FROM employee_call_records WHERE workspace_id=:w AND call_id=:c"),
                {"w":UUID(self.workspace_path.split("/")[-1]),"c":call_id}).mappings().one()
        self.assertIsNone(row["transcript"])
        self.assertIsNotNone(row["content_deleted_at"])

    def test_mocked_live_socket_uses_pinned_config_and_writes_safe_metadata(self):
        from contextlib import asynccontextmanager
        from server.gemini_session import employee_system_instruction
        agent=self.create_agent(config=self.cfg(system_instructions="Only synthetic approved facts.",enabled_tools=["knowledge.search"]))
        self.assertEqual(self.client.post(f"{self.base}/{agent['id']}/publish",json={}).status_code,200)
        start=self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":agent["id"],"direction":"outbound"})
        self.assertEqual(start.status_code,201,start.text)
        captured={}
        class FakeSession:
            async def send_realtime_input(self, **kwargs):
                return None
            async def receive(self):
                import asyncio
                await asyncio.Event().wait()
                if False:
                    yield None
        class FakeProvider:
            def __init__(self, api_key):
                pass
            def connect(self, model, config):
                captured["model"]=model
                captured["config"]=config
                @asynccontextmanager
                async def connected():
                    yield FakeSession()
                return connected()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"mocked-not-used"}), patch("server.main.GeminiLiveProvider",FakeProvider):
            with self.client.websocket_connect("/ws") as socket:
                socket.send_json({"type":"call_ticket","ticket":start.json()["ticket"]})
                messages=[]
                while not any(item.get("type")=="status" and item.get("state")=="listening" for item in messages):
                    messages.append(socket.receive_json())
                socket.send_json({"type":"end"})
                socket.close()
        self.assertEqual(captured["config"].speech_config.voice_config.prebuilt_voice_config.voice_name,"te-in-csagent-5")
        self.assertIn("Only synthetic approved facts.",captured["config"].system_instruction)
        declarations=captured["config"].tools[0].function_declarations
        self.assertEqual([item.name for item in declarations],["knowledge.search"])
        self.assertTrue(any(item.get("state")=="listening" for item in messages if item.get("type")=="status"))
        with self.admin.begin() as conn:
            logged=conn.execute(text("SELECT employee_id,employee_version_id,session_status,recording_ref,transcript FROM employee_call_records WHERE workspace_id=:w AND call_id=:c"),
                {"w":UUID(self.workspace_path.split("/")[-1]),"c":UUID(start.json()["call_id"])}).mappings().one()
        self.assertEqual(str(logged["employee_id"]),agent["id"])
        self.assertEqual(str(logged["employee_version_id"]),start.json()["version_id"])
        self.assertEqual(logged["session_status"],"ended")
        self.assertIsNone(logged["recording_ref"])
        self.assertIsNone(logged["transcript"])

        failed_start=self.client.post(self.workspace_path+"/agents/calls/start",json={"employee_id":agent["id"]})
        class FailingProvider:
            def __init__(self, api_key):
                pass
            def connect(self, model, config):
                @asynccontextmanager
                async def failed():
                    raise TimeoutError("synthetic provider timeout")
                    yield None
                return failed()
        with patch.dict("os.environ",{"GEMINI_API_KEY":"mocked-not-used"}), patch("server.main.GeminiLiveProvider",FailingProvider):
            with self.client.websocket_connect("/ws") as socket:
                socket.send_json({"type":"call_ticket","ticket":failed_start.json()["ticket"]})
                seen_error=False
                for _ in range(4):
                    message=socket.receive_json()
                    if message.get("type")=="error":
                        seen_error=True
                        break
                self.assertTrue(seen_error)
                socket.close()
        with self.admin.begin() as conn:
            failed_log=conn.execute(text("SELECT session_status,error_category FROM employee_call_records WHERE workspace_id=:w AND call_id=:c"),
                {"w":UUID(self.workspace_path.split("/")[-1]),"c":UUID(failed_start.json()["call_id"])}).mappings().one()
        self.assertEqual(failed_log["session_status"],"failed")
        self.assertEqual(failed_log["error_category"],"TimeoutError")

    def test_employee_live_config_rejects_unknown_tools_and_keeps_prompt_scoped(self):
        from server.gemini_session import build_live_config, employee_system_instruction
        config={"business_role":"Support","department":"Help desk","personality":"Brief", "communication_style":"Listen.",
                "supported_languages":["en"],"preferred_language":"en","voice_id":"te-in-csagent-5",
                "system_instructions":"Scoped instruction.","enabled_tools":["knowledge.search"],"knowledge_snapshots":[],
                "greeting":"Identify as AI.","call_ending":""}
        prompt=employee_system_instruction(config,"inbound","en")
        self.assertIn("Scoped instruction.",prompt)
        self.assertNotIn("Yashoda",prompt)
        live=build_live_config(biz={},employee_config=config)
        self.assertEqual(live.speech_config.voice_config.prebuilt_voice_config.voice_name,"te-in-csagent-5")
        self.assertEqual([item.name for item in live.tools[0].function_declarations],["knowledge.search"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
