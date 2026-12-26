"""Part 1.1 Quality Gate — Simulated Gemini WebSocket runtime integration, Scenarios A–F,
all CRM/ops workflow action handlers, automatic event triggers, worker heartbeats & recovery."""

from __future__ import annotations

import asyncio
import contextlib
import json
import unittest
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

import test_phase2
from server.database import scope
from server.workflow_worker import process_one_for_workspace, record_heartbeat


class _FakeWebSocket:
    """In-memory FastAPI WebSocket double for exercising handle_ws_session directly."""

    def __init__(self, inbound: list[dict]):
        self._inbound = list(inbound)
        self.sent_json: list[dict] = []
        self.sent_bytes: list[bytes] = []
        self.closed = False
        self.query_params: dict = {}

    async def accept(self):
        pass

    async def receive_json(self):
        msg = self._inbound.pop(0)
        return json.loads(msg["text"]) if "text" in msg else msg

    async def receive(self):
        if not self._inbound:
            await asyncio.sleep(0.05)
            return {"type": "websocket.disconnect"}
        item = self._inbound.pop(0)
        if item.get("delay"):
            await asyncio.sleep(item["delay"])
        return item

    async def send_json(self, data):
        self.sent_json.append(data)

    async def send_bytes(self, data: bytes):
        self.sent_bytes.append(data)

    async def close(self, code=1000):
        self.closed = True


class _FakeGeminiSession:
    def __init__(self, responses: list):
        self._responses = responses
        self.sent_prompts: list[str] = []
        self.context_updates: list[str] = []

    async def send_realtime_input(self, **kwargs):
        if "text" in kwargs:
            self.sent_prompts.append(kwargs["text"])

    async def send_context_update(self, **kwargs):
        self.context_updates.append(str(kwargs.get("system_instruction", "")))

    async def send_tool_response(self, **kwargs):
        pass

    async def receive(self):
        for r in self._responses:
            if getattr(r, "_delay", 0):
                await asyncio.sleep(r._delay)
            yield r
        await asyncio.sleep(0.2)


class _FakeGeminiProvider:
    def __init__(self, responses: list):
        self._responses = responses
        self.captured_configs: list = []

    @contextlib.asynccontextmanager
    async def connect(self, model, config):
        self.captured_configs.append(config)
        yield _FakeGeminiSession(self._responses)


def _resp(*, input_text=None, finished=False, output_text=None, audio=None,
          interrupted=False, turn_complete=False, delay=0.0):
    sc = SimpleNamespace(
        interrupted=interrupted,
        turn_complete=turn_complete,
        input_transcription=SimpleNamespace(text=input_text, finished=finished) if input_text else None,
        output_transcription=SimpleNamespace(text=output_text) if output_text else None,
        model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=audio))]) if audio else None,
    )
    return SimpleNamespace(session_resumption_update=None, go_away=None, tool_call=None, server_content=sc, _delay=delay)


class Part11QualityGateTests(test_phase2.Foundation):
    def _setup_employee(self, ws_path: str, name: str = "Neha QG"):
        r = self.client.post(f"{ws_path}/agents", json={
            "name": name,
            "config": {
                "business_role": "Healthcare Receptionist",
                "supported_languages": ["te", "hi", "ta", "en"],
                "preferred_language": "te",
                "voice_provider": "gemini_live",
                "voice_id": "te-in-csagent-5",
            },
        })
        self.assertEqual(r.status_code, 201, r.text)
        emp_id = r.json()["id"]
        pub = self.client.post(f"{ws_path}/agents/{emp_id}/publish")
        self.assertEqual(pub.status_code, 200, pub.text)
        return emp_id

    def _issue_ticket(self, ws_path: str, emp_id: str) -> str:
        r = self.client.post(f"{ws_path}/agents/calls/start", json={
            "employee_id": emp_id, "direction": "inbound", "purpose_disclosed": False,
        })
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["ticket"]

    def test_scenario_e_realtime_ws_pinning_audio_gating_and_negation(self):
        from server.main import handle_ws_session
        self.account()
        ws = self.workspace()
        ws_id = UUID(ws.rsplit("/", 1)[1])
        emp_id = self._setup_employee(ws)

        # Publish voice profile v1 + pronunciation entry
        self.assertEqual(self.client.patch(f"{ws}/voice-studio/profiles/{emp_id}", json={
            "settings": {"spoken_name": "NehaV1", "warmth": "warm", "interruption_policy": "customer_first"}
        }).status_code, 200)
        self.assertEqual(self.client.post(f"{ws}/voice-studio/profiles/{emp_id}/publish").status_code, 200)
        self.assertEqual(self.client.post(f"{ws}/voice-studio/pronunciation", json={
            "original_term": "Yashoda", "spoken_term": "Ya-sho-daa", "language": "te"
        }).status_code, 201)

        # Update DRAFT without publishing — MUST NOT affect active call or new call!
        self.assertEqual(self.client.patch(f"{ws}/voice-studio/profiles/{emp_id}", json={
            "settings": {"spoken_name": "DraftNeverLeak", "warmth": "cold"}
        }).status_code, 200)

        t1 = self._issue_ticket(ws, emp_id)
        pcm_chunk = b"\x01\x02" * 160  # non-zero synthetic PCM
        provider1 = _FakeGeminiProvider([
            # Premature audio while customer speaking -> MUST be dropped!
            _resp(audio=pcm_chunk, delay=0.05),
            # Negated termination -> MUST NOT end call!
            _resp(input_text="Call cut cheyyakandi", finished=True, delay=0.02),
            # Genuine interruption + cancelled generation late audio -> gated!
            _resp(interrupted=True, delay=0.02),
            # Real termination -> ends call!
            _resp(input_text="Call cut cheyi", finished=True, delay=0.02),
            _resp(turn_complete=True, delay=0.02),
        ])
        fake_ws1 = _FakeWebSocket([
            {"text": json.dumps({"type": "call_ticket", "ticket": t1})},
            {"text": json.dumps({"type": "vad", "speaking": True})},  # customer speaking immediately!
            {"delay": 0.12, "text": json.dumps({"type": "vad", "speaking": False})},
            {"delay": 0.15, "text": json.dumps({"type": "end"})},
        ])
        asyncio.run(handle_ws_session(fake_ws1, provider_override=provider1))

        # Verify published profile v1 + pronunciation injected; draft NEVER leaked
        instr1 = provider1.captured_configs[0].system_instruction
        self.assertIn("NehaV1", instr1)
        self.assertIn("Ya-sho-daa", instr1)
        self.assertNotIn("DraftNeverLeak", instr1)

        # Verify premature audio was blocked while customer held floor
        self.assertEqual(len(fake_ws1.sent_bytes), 0, "Premature audio leaked during customer speech!")
        # Verify interrupted event carries generation_id
        intr_events = [m for m in fake_ws1.sent_json if m.get("type") == "interrupted"]
        self.assertTrue(any("generation_id" in m for m in intr_events))
        # Verify termination fired on "Call cut cheyi"
        self.assertTrue(any(m.get("type") == "call_ended" for m in fake_ws1.sent_json))

        # Now publish NehaV2 and confirm Call 2 receives NehaV2!
        self.assertEqual(self.client.patch(f"{ws}/voice-studio/profiles/{emp_id}", json={
            "settings": {"spoken_name": "NehaV2", "warmth": "balanced"}
        }).status_code, 200)
        self.assertEqual(self.client.post(f"{ws}/voice-studio/profiles/{emp_id}/publish").status_code, 200)
        t2 = self._issue_ticket(ws, emp_id)
        provider2 = _FakeGeminiProvider([_resp(audio=pcm_chunk, delay=0.02), _resp(turn_complete=True, delay=0.02)])
        fake_ws2 = _FakeWebSocket([
            {"text": json.dumps({"type": "call_ticket", "ticket": t2})},
            {"delay": 0.12, "text": json.dumps({"type": "end"})},
        ])
        asyncio.run(handle_ws_session(fake_ws2, provider_override=provider2))
        self.assertIn("NehaV2", provider2.captured_configs[0].system_instruction)
        # Valid audio when customer is NOT speaking must be admitted!
        self.assertEqual(len(fake_ws2.sent_bytes), 1)

        # Verify simulation latency metric persisted honestly as is_simulation=True
        with self.admin.begin() as conn:
            cnt = conn.scalar(text("SELECT count(*) FROM voice_latency_metrics WHERE workspace_id=:w AND is_simulation=true"), {"w": ws_id})
            self.assertGreaterEqual(int(cnt or 0), 1)

    def test_scenario_a_auto_crm_event_triggers_assign_tag_task(self):
        self.account()
        ws = self.workspace()
        ws_id = UUID(ws.rsplit("/", 1)[1])

        graph = {
            "nodes": [
                {"id": "n1", "type": "trigger", "x": 40, "y": 80, "config": {"event": "lead.created"}},
                {"id": "n2", "type": "action.assign_lead", "x": 240, "y": 80, "config": {}},
                {"id": "n3", "type": "action.add_tag", "x": 440, "y": 80, "config": {"tag_name": "healthcare-vip"}},
                {"id": "n4", "type": "action.create_task", "x": 640, "y": 80, "config": {"task_name": "Auto Callback", "due_hours": 1}},
            ],
            "edges": [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n3"}, {"from": "n3", "to": "n4"}],
        }
        wf_id = self.client.post(f"{ws}/workflows", json={"name": "Auto Lead", "trigger_type": "lead.created", "graph": graph}).json()["id"]
        self.assertEqual(self.client.post(f"{ws}/workflows/{wf_id}/publish").status_code, 200)

        # Real CRM mutations — NO manual workflow trigger!
        contact = self.client.post(f"{ws}/crm/contacts", json={"name": "Auto Patient", "phone": "+919111222333"}).json()
        lead = self.client.post(f"{ws}/crm/leads", json={"name": "OPD Enquiry", "contact_id": contact["id"], "status": "new"}).json()

        # Verify ALL downstream mutations happened automatically in PostgreSQL
        lead_after = self.client.get(f"{ws}/crm/leads/{lead['id']}").json()
        self.assertIsNotNone(lead_after["assignee_id"], "Workflow did not assign lead!")
        tasks = self.client.get(f"{ws}/crm/tasks").json()
        self.assertEqual(sum(1 for t in tasks if t["name"] == "Auto Callback"), 1)
        tags = self.client.get(f"{ws}/crm/contact-tags?contact_id={contact['id']}").json()
        self.assertEqual(len(tags), 1)
        timeline = self.client.get(f"{ws}/crm/leads/{lead['id']}/timeline").json()
        self.assertTrue(any(ev["kind"] == "ownership_change" for ev in timeline))

    def test_scenario_b_canvas_coords_and_version_rollback(self):
        self.account()
        ws = self.workspace()
        g1 = {
            "nodes": [
                {"id": "t1", "type": "trigger", "label": "Start", "x": 123, "y": 234, "config": {"event": "manual"}},
                {"id": "a1", "type": "action.add_note", "label": "V1 Note", "x": 456, "y": 234, "config": {"note": "v1"}},
            ],
            "edges": [{"from": "t1", "to": "a1"}],
        }
        wf_id = self.client.post(f"{ws}/workflows", json={"name": "Canvas WF", "trigger_type": "manual", "graph": g1}).json()["id"]
        pub1 = self.client.post(f"{ws}/workflows/{wf_id}/publish").json()
        g2 = json.loads(json.dumps(g1))
        g2["nodes"][1]["label"] = "V2 Note"
        self.assertEqual(self.client.patch(f"{ws}/workflows/{wf_id}", json={"name": "Canvas WF", "trigger_type": "manual", "graph": g2}).status_code, 200)
        self.assertEqual(self.client.post(f"{ws}/workflows/{wf_id}/publish").status_code, 200)

        # Rollback to v1 and confirm exact x,y coordinates preserved
        rb = self.client.post(f"{ws}/workflows/{wf_id}/versions/{pub1['version_id']}/rollback")
        self.assertEqual(rb.status_code, 200, rb.text)
        wf_now = self.client.get(f"{ws}/workflows/{wf_id}").json()
        self.assertEqual(wf_now["published_version"], 1)
        self.assertEqual(wf_now["draft_graph"]["nodes"][0]["x"], 123)
        self.assertEqual(wf_now["draft_graph"]["nodes"][1]["label"], "V1 Note")

    def test_scenario_c_approval_reject_and_approve(self):
        self.account()
        ws = self.workspace()
        contact = self.client.post(f"{ws}/crm/contacts", json={"name": "Approval Contact"}).json()
        g = {
            "nodes": [
                {"id": "n1", "type": "trigger", "config": {"event": "manual"}},
                {"id": "n2", "type": "approval", "config": {"reason": "Sign-off"}},
                {"id": "n3", "type": "action.add_note", "config": {"note": "Protected Note"}},
            ],
            "edges": [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n3"}],
        }
        wf_id = self.client.post(f"{ws}/workflows", json={"name": "Approval Gate", "trigger_type": "manual", "graph": g}).json()["id"]
        self.assertEqual(self.client.post(f"{ws}/workflows/{wf_id}/publish").status_code, 200)

        # Request 1 -> REJECT -> 0 protected notes
        self.client.post(f"{ws}/workflows/{wf_id}/trigger", json={"event_key": "rej-1", "payload": {"contact_id": contact["id"]}})
        pend1 = self.client.get(f"{ws}/workflows/approvals/pending").json()["items"]
        self.assertEqual(len(pend1), 1)
        self.assertEqual(self.client.post(f"{ws}/workflows/approvals/{pend1[0]['id']}/decide", json={"approved": False, "reason": "Denied"}).status_code, 200)
        self.assertEqual([n["body"] for n in self.client.get(f"{ws}/crm/notes").json()].count("Protected Note"), 0)

        # Request 2 -> APPROVE -> exactly 1 protected note
        self.client.post(f"{ws}/workflows/{wf_id}/trigger", json={"event_key": "app-2", "payload": {"contact_id": contact["id"]}})
        pend2 = self.client.get(f"{ws}/workflows/approvals/pending").json()["items"]
        self.assertEqual(self.client.post(f"{ws}/workflows/approvals/{pend2[0]['id']}/decide", json={"approved": True, "reason": "Approved"}).status_code, 200)
        self.assertEqual([n["body"] for n in self.client.get(f"{ws}/crm/notes").json()].count("Protected Note"), 1)

    def test_scenario_d_worker_heartbeat_stale_recovery_and_scenario_f_blocked_zero_charge(self):
        adm_uid, adm_creds = self.account()
        ws = self.workspace()
        ws_id = UUID(ws.rsplit("/", 1)[1])
        contact = self.client.post(f"{ws}/crm/contacts", json={"name": "Worker Contact"}).json()

        # Promote platform super admin
        with self.admin.begin() as conn:
            conn.execute(text("INSERT INTO platform_staff(user_id, role, active) VALUES (:u, 'Platform Super Admin', true)"), {"u": UUID(adm_uid)})

        # Delayed workflow -> crashed claimed job with expired lease -> recovery completes ONCE
        g_wait = {
            "nodes": [
                {"id": "n1", "type": "trigger", "config": {"event": "manual"}},
                {"id": "n2", "type": "wait", "config": {"seconds": 1}},
                {"id": "n3", "type": "action.add_note", "config": {"note": "Recovered Note"}},
            ],
            "edges": [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n3"}],
        }
        wf_wait = self.client.post(f"{ws}/workflows", json={"name": "Delay WF", "trigger_type": "manual", "graph": g_wait}).json()["id"]
        self.assertEqual(self.client.post(f"{ws}/workflows/{wf_wait}/publish").status_code, 200)
        self.client.post(f"{ws}/workflows/{wf_wait}/trigger", json={"event_key": "delay-1", "payload": {"contact_id": contact["id"]}})
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE wf_jobs SET status='claimed', lease_owner='dead-w1', lease_expires_at=now()-interval '10 seconds' WHERE workspace_id=:w"), {"w": ws_id})

        # Worker heartbeat ONLINE -> admin health shows ONLINE
        record_heartbeat(self.engine, ws_id, "worker-qg-1", "ONLINE")
        self.assertEqual(self.client.post("/api/platform/v1/auth/login", json=adm_creds).status_code, 200)
        self.assertEqual(self.client.get("/api/platform/v1/health").json()["worker_heartbeat"], "ONLINE")

        # Restart worker recovers expired lease job exactly once
        out = process_one_for_workspace(self.engine, ws_id, "worker-qg-2")
        self.assertIsNotNone(out)
        self.assertEqual(out["result"]["status"], "completed")
        self.assertIsNone(process_one_for_workspace(self.engine, ws_id, "worker-qg-2"))
        self.assertEqual([n["body"] for n in self.client.get(f"{ws}/crm/notes").json()].count("Recovered Note"), 1)

        # Simulate stale heartbeat > 150s -> admin health reports OFFLINE (never stuck ONLINE)
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE worker_heartbeats SET last_heartbeat=now()-interval '180 seconds' WHERE workspace_id=:w"), {"w": ws_id})
        self.assertEqual(self.client.get("/api/platform/v1/health").json()["worker_heartbeat"], "OFFLINE")

        # Scenario F: provider_blocked action creates ZERO ledger entries
        g_sms = {
            "nodes": [{"id": "n1", "type": "trigger", "config": {"event": "manual"}},
                      {"id": "n2", "type": "action.send_sms", "config": {"message": "No charge"}}],
            "edges": [{"from": "n1", "to": "n2"}],
        }
        wf_sms = self.client.post(f"{ws}/workflows", json={"name": "Blocked SMS", "trigger_type": "manual", "graph": g_sms}).json()["id"]
        self.assertEqual(self.client.post(f"{ws}/workflows/{wf_sms}/publish").status_code, 200)
        res = self.client.post(f"{ws}/workflows/{wf_sms}/trigger", json={"event_key": "sms-f", "payload": {}}).json()
        self.assertEqual(res["status"], "provider_blocked")
        with self.admin.begin() as conn:
            ledger_cnt = conn.scalar(text("SELECT count(*) FROM wallet_ledger WHERE workspace_id=:w"), {"w": ws_id})
            self.assertEqual(int(ledger_cnt or 0), 0)

    def test_all_new_crm_ops_handlers_and_notifications_and_rls(self):
        self.account()
        ws = self.workspace()
        ws_id = UUID(ws.rsplit("/", 1)[1])

        g = {
            "nodes": [
                {"id": "n1", "type": "trigger", "config": {"event": "manual"}},
                {"id": "n2", "type": "action.create_contact", "config": {"name": "Handler Contact", "phone": "+919888777666"}},
                {"id": "n3", "type": "action.update_contact", "config": {"preference": "telugu"}},
                {"id": "n4", "type": "action.create_lead", "config": {"name": "Handler Lead"}},
                {"id": "n5", "type": "action.update_lead_status", "config": {"status": "qualified"}},
                {"id": "n6", "type": "action.add_tag", "config": {"tag_name": "qg-tag"}},
                {"id": "n7", "type": "action.update_custom_field", "config": {"entity": "contact", "field_key": "tier", "value": "gold"}},
                {"id": "n8", "type": "action.schedule_followup", "config": {"name": "QG Followup", "due_hours": 3}},
                {"id": "n9", "type": "action.internal_notification", "config": {"title": "QG Alert", "message": "Done"}},
                {"id": "n10", "type": "action.request_handoff", "config": {"title": "Handoff Needed"}},
                {"id": "n11", "type": "action.check_availability", "config": {}},
                {"id": "n12", "type": "action.remove_tag", "config": {"tag_name": "qg-tag"}},
            ],
            "edges": [{"from": f"n{i}", "to": f"n{i+1}"} for i in range(1, 12)],
        }
        wf_id = self.client.post(f"{ws}/workflows", json={"name": "All Handlers", "trigger_type": "manual", "graph": g}).json()["id"]
        self.assertEqual(self.client.post(f"{ws}/workflows/{wf_id}/publish").status_code, 200)
        res = self.client.post(f"{ws}/workflows/{wf_id}/trigger", json={"event_key": "all-handlers-1", "payload": {}}).json()
        self.assertEqual(res["status"], "completed", res)
        self.assertEqual(res["steps"], 12)

        notifs = self.client.get(f"{ws}/workflows/notifications/recent").json()["items"]
        self.assertEqual(len(notifs), 2)

        # Verify forced RLS on new 0014 tables
        with self.admin.begin() as conn:
            for tbl in ("worker_heartbeats", "wf_notifications"):
                forced = conn.scalar(text("""
                    SELECT c.relforcerowsecurity FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relname = :t
                """), {"t": tbl})
                self.assertTrue(forced, f"Forced RLS missing on {tbl}")
