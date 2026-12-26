"""Phase 17 Voice Intelligence & Phase 18 Visual Workflow Automation tests."""

from __future__ import annotations

import threading
import unittest
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

import test_phase2
from server.database import scope
from server.voice_runtime import (
    CAPABILITY_MATRIX,
    ActionConsentRecord,
    ConversationRuntimeState,
    classify_termination,
    compute_latency_percentiles,
    is_unfinished_utterance,
    needs_am_pm_clarification,
)
from server.workflow_engine import claim_next_job, eval_condition, validate_graph
from server.workflow_worker import process_one_for_workspace


class Phase17RuntimeUnitTests(unittest.TestCase):
    def test_state_machine_transitions_and_generation_fencing(self):
        rt = ConversationRuntimeState(
            call_id="c-1", workspace_id="w-1", employee_id="e-1", employee_version_id="v-1"
        )
        rt.transition("CONNECTING")
        rt.transition("GREETING")
        g1 = rt.start_generation()
        self.assertTrue(rt.should_admit_assistant_audio(g1))

        # Invalid jump from GREETING directly to TOOL_EXECUTION must raise
        with self.assertRaises(ValueError):
            rt.transition("TOOL_EXECUTION")

        # Interrupt fences old generation and blocks stale audio
        rt.interrupt()
        self.assertFalse(rt.should_admit_assistant_audio(g1))
        g2 = rt.start_generation()
        rt.transition("CUSTOMER_SPEAKING")
        self.assertTrue(rt.customer_turn_ownership)
        self.assertFalse(rt.should_admit_assistant_audio(g2))  # customer owns turn!
        rt.transition("TURN_COMPLETION_PENDING")
        rt.transition("PROCESSING")
        rt.transition("RESPONSE_READY")
        self.assertTrue(rt.should_admit_assistant_audio(g2))
        rt.cleanup()
        self.assertEqual(rt.state, "ENDED")
        self.assertFalse(rt.should_admit_assistant_audio(g2))

    def test_action_consent_gates(self):
        payload = {"service": "Cardiology", "time": "10:10 AM", "date": "2025-12-25"}
        rec = ActionConsentRecord(
            workspace_id="w1", employee_id="e1", call_id="c1", utterance_id="u1",
            action_type="confirm_booking", canonical_payload=payload, generation_id=3,
        )
        rec.state = "CONFIRMATION_RECEIVED"
        ok, _ = rec.can_execute(active_generation=3, payload=payload)
        self.assertTrue(ok)
        self.assertFalse(rec.can_execute(active_generation=3, is_echo=True, payload=payload)[0])
        self.assertFalse(rec.can_execute(active_generation=3, is_stale_turn=True, payload=payload)[0])
        self.assertFalse(rec.can_execute(active_generation=4, payload=payload)[0])

        # Material change invalidates consent
        changed = dict(payload, time="11:00 AM")
        ok, reason = rec.can_execute(active_generation=3, payload=changed)
        self.assertFalse(ok)
        self.assertEqual(reason, "payload_changed_invalidates_confirmation")
        self.assertEqual(rec.state, "ACTION_CANCELLED")

        # Expired consent rejected
        expired = ActionConsentRecord(
            workspace_id="w1", employee_id="e1", call_id="c1", utterance_id="u2",
            action_type="confirm_booking", canonical_payload=payload, generation_id=1,
            state="CONFIRMATION_RECEIVED",
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        ok, reason = expired.can_execute(active_generation=1, payload=payload)
        self.assertFalse(ok)
        self.assertEqual(reason, "confirmation_expired")

    def test_unfinished_termination_negation_and_ambiguous_time(self):
        self.assertTrue(is_unfinished_utterance("Naaku..."))
        self.assertTrue(is_unfinished_utterance("Oka nimisham"))
        self.assertTrue(is_unfinished_utterance("Umm"))
        self.assertFalse(is_unfinished_utterance("Book Cardiology tomorrow morning"))

        self.assertEqual(classify_termination("Call cut cheyyakandi"), "NEGATED")
        self.assertEqual(classify_termination("Don't end the call"), "NEGATED")
        self.assertEqual(classify_termination("Call cut cheyi"), "TERMINATE")
        self.assertEqual(classify_termination("Phone rakhiye"), "TERMINATE")
        self.assertEqual(classify_termination("Call cut pannunga"), "TERMINATE")
        self.assertEqual(classify_termination("Cardiology fee entha?"), "CONTINUE")

        self.assertTrue(needs_am_pm_clarification("10:10"))
        self.assertTrue(needs_am_pm_clarification("5"))
        self.assertFalse(needs_am_pm_clarification("14:30"))
        self.assertFalse(needs_am_pm_clarification("10:10 AM"))

    def test_latency_percentiles_keep_outliers(self):
        stats = compute_latency_percentiles([100, 200, 300, 400, 5000, None, -5])
        self.assertEqual(stats["count"], 5)
        self.assertEqual(stats["invalid_count"], 2)
        self.assertEqual(stats["max"], 5000.0)
        self.assertEqual(stats["p50"], 300.0)
        self.assertGreaterEqual(stats["p95"], 400.0)

    def test_historical_call_sequence_replay(self):
        rt = ConversationRuntimeState(
            call_id="replay-1", workspace_id="w1", employee_id="neha", employee_version_id="v1",
            committed_output_language="te",
        )
        rt.transition("CONNECTING")
        rt.transition("LISTENING")

        # Temporary/implicit language shifts must NOT mutate committed language
        self.assertEqual(rt.request_language_switch("hi", explicit=False), "confirmation_pending")
        self.assertEqual(rt.committed_output_language, "te")
        self.assertEqual(rt.resolve_language_confirmation(False), "retained")
        self.assertEqual(rt.committed_output_language, "te")

        # Explicit switch to English succeeds
        self.assertEqual(rt.request_language_switch("en", explicit=True), "switched")
        self.assertEqual(rt.committed_output_language, "en")

        # Ambiguous time requires AM/PM clarification before preparing confirmation
        self.assertTrue(needs_am_pm_clarification("10:10"))
        self.assertEqual(classify_termination("Avunu"), "CONTINUE")
        self.assertEqual(classify_termination("Cardiology"), "CONTINUE")
        self.assertEqual(classify_termination("Call cut cheyi"), "TERMINATE")

    def test_workflow_eval_condition_and_graph_validation(self):
        p = {"phone": "+919876543210", "amount": 1500, "tags": ["vip", "warm"], "name": "Ravi"}
        self.assertTrue(eval_condition({"field": "phone", "op": "not_empty"}, p))
        self.assertTrue(eval_condition({"field": "amount", "op": "gte", "value": 1000}, p))
        self.assertFalse(eval_condition({"field": "name", "op": "gt", "value": 10}, p))
        self.assertTrue(eval_condition({"field": "tags", "op": "in_tags", "value": "vip"}, p))
        self.assertTrue(eval_condition({"field": "name", "op": "contains", "value": "rav"}, p))

        # Cycle rejected
        cyc = {
            "nodes": [{"id": "a", "type": "trigger"}, {"id": "b", "type": "condition"}],
            "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}],
        }
        self.assertTrue(any("cycle" in e.lower() for e in validate_graph(cyc)))
        # Missing trigger rejected
        self.assertTrue(any("trigger" in e.lower() for e in validate_graph({"nodes": [{"id": "b", "type": "stop"}], "edges": []})))
        # Unknown node type rejected
        self.assertTrue(any("unsupported" in e.lower() for e in validate_graph({"nodes": [{"id": "a", "type": "trigger"}, {"id": "b", "type": "eval.python"}], "edges": []})))


class Phase17And18PostgresTests(test_phase2.Foundation):
    def make_contact(self, ws_path: str, name: str = "Synthetic Patient") -> str:
        r = self.client.post(f"{ws_path}/crm/contacts", json={"name": name, "phone": "+919000000001"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def make_employee(self, ws_path: str, name: str = "Neha Test") -> str:
        r = self.client.post(f"{ws_path}/agents", json={
            "name": name,
            "description": "Synthetic receptionist",
            "config": {
                "business_role": "Receptionist",
                "supported_languages": ["te", "en"],
                "preferred_language": "te",
                "voice_provider": "gemini_live",
                "voice_id": "te-in-csagent-5",
            },
        })
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def test_phase17_voice_studio_memory_latency_scenarios_and_rls(self):
        self.account()
        ws1 = self.workspace()
        ws2 = self.workspace()
        emp_id = self.make_employee(ws1)
        contact_id = self.make_contact(ws1)

        # Capabilities honesty & default voice preservation
        caps = self.client.get(f"{ws1}/voice-studio/capabilities")
        self.assertEqual(caps.status_code, 200, caps.text)
        self.assertEqual(caps.json()["default_voice"], "te-in-csagent-5")
        self.assertEqual(caps.json()["capabilities"]["ssml_phonemes"], "unsupported")
        self.assertEqual(caps.json()["capabilities"]["voice_cloning"], "requires_provider")
        self.assertEqual(caps.json()["capabilities"]["preferred_voice"], "provider_native")
        self.assertEqual(caps.json()["preview_mode"], "requires_provider")

        # Voice library returns ONLY verified default voice and supports favourite toggle per workspace
        voices = self.client.get(f"{ws1}/voice-studio/voices")
        self.assertEqual(voices.status_code, 200, voices.text)
        default_voices = [v for v in voices.json()["items"] if v["is_default"]]
        self.assertEqual(len(default_voices), 1)
        self.assertEqual(default_voices[0]["voice_id"], "te-in-csagent-5")
        self.assertEqual(default_voices[0]["availability"], "verified")
        v_id = default_voices[0]["id"]
        fav = self.client.put(f"{ws1}/voice-studio/voices/{v_id}/favourite")
        self.assertEqual(fav.status_code, 200, fav.text)
        self.assertTrue(fav.json()["favourite"])
        # ws2 must NOT inherit ws1 favourite
        voices_ws2 = self.client.get(f"{ws2}/voice-studio/voices").json()["items"]
        self.assertFalse([v for v in voices_ws2 if v["id"] == v_id][0]["favourite"])

        # Voice profile draft + publish
        prof_patch = self.client.patch(f"{ws1}/voice-studio/profiles/{emp_id}", json={
            "settings": {"spoken_name": "Neha", "warmth": "warm", "language_policy": "confirm_before_switch"}
        })
        self.assertEqual(prof_patch.status_code, 200, prof_patch.text)
        prof_pub = self.client.post(f"{ws1}/voice-studio/profiles/{emp_id}/publish")
        self.assertEqual(prof_pub.status_code, 200, prof_pub.text)
        self.assertEqual(prof_pub.json()["version"], 2)

        # Pronunciation CRUD
        pr = self.client.post(f"{ws1}/voice-studio/pronunciation", json={
            "original_term": "Yashoda", "spoken_term": "Ya-sho-daa", "language": "te", "category": "brand"
        })
        self.assertEqual(pr.status_code, 201, pr.text)
        self.assertEqual(len(self.client.get(f"{ws1}/voice-studio/pronunciation").json()["items"]), 1)
        self.assertEqual(len(self.client.get(f"{ws2}/voice-studio/pronunciation").json()["items"]), 0)
        self.assertEqual(self.client.delete(f"{ws1}/voice-studio/pronunciation/{pr.json()['id']}").status_code, 200)

        # Customer memory + cross-workspace isolation
        mem = self.client.post(f"{ws1}/voice-studio/memory", json={
            "contact_id": contact_id, "scope": "persistent", "memory_key": "preferred_language",
            "memory_value": "Telugu", "verified": True, "consent_source": "call_transcript",
        })
        self.assertEqual(mem.status_code, 201, mem.text)
        self.assertEqual(len(self.client.get(f"{ws1}/voice-studio/memory/{contact_id}").json()["items"]), 1)
        self.assertEqual(self.client.get(f"{ws2}/voice-studio/memory/{contact_id}").status_code, 404)

        # Latency ingestion & percentile report
        for val in (450, 620, 780, 1400):
            r = self.client.post(f"{ws1}/voice-studio/latency", json={
                "employee_id": emp_id, "call_id": f"sim-{val}", "ttfa_ms": val,
                "barge_in_stop_ms": 95, "is_simulation": True, "source_kind": "estimated",
            })
            self.assertEqual(r.status_code, 201, r.text)
        lat = self.client.get(f"{ws1}/voice-studio/latency?is_simulation=true")
        self.assertEqual(lat.status_code, 200, lat.text)
        self.assertEqual(lat.json()["total_turns"], 4)
        self.assertEqual(lat.json()["ttfa_ms"]["max"], 1400.0)

        # Offline scenario replay
        sc = self.client.post(f"{ws1}/voice-studio/scenarios", json={
            "employee_id": emp_id, "name": "Historical sequence", "language": "te",
            "turns": ["Naaku...", "Cardiology", "10:10", "Call cut cheyyakandi", "Call cut cheyi"],
        })
        self.assertEqual(sc.status_code, 201, sc.text)
        run = self.client.post(f"{ws1}/voice-studio/scenarios/{sc.json()['id']}/run")
        self.assertEqual(run.status_code, 200, run.text)
        body = run.json()
        self.assertEqual(body["mode"], "offline_simulation")
        self.assertFalse(body["live_provider"])
        self.assertTrue(body["trace"][0]["unfinished"])
        self.assertTrue(body["trace"][2]["needs_am_pm"])
        self.assertEqual(body["trace"][3]["termination"], "NEGATED")
        self.assertEqual(body["trace"][4]["termination"], "TERMINATE")

        # Verify forced RLS on all 6 Phase 17 tenant tables
        tenant_tables = (
            "voice_favourites", "employee_voice_profiles", "pronunciation_entries",
            "customer_memory_entries", "voice_latency_metrics", "voice_test_scenarios",
        )
        with self.admin.begin() as conn:
            for tbl in tenant_tables:
                forced = conn.scalar(text("""
                    SELECT c.relforcerowsecurity FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relname = :t
                """), {"t": tbl})
                self.assertTrue(forced, f"Forced RLS missing on {tbl}")

    def test_phase18_workflows_idempotency_approvals_wait_worker_and_admin(self):
        owner_id, _ = self.account()
        ws1 = self.workspace()
        ws2 = self.workspace()
        ws1_id = UUID(ws1.rsplit("/", 1)[1])
        contact_id = self.make_contact(ws1, "Workflow Patient")

        # 20 templates and every template passes graph validation
        tpls = self.client.get("/api/v1/workflows/templates")
        self.assertEqual(tpls.status_code, 200, tpls.text)
        self.assertEqual(len(tpls.json()["templates"]), 20)
        for tpl in tpls.json()["templates"]:
            self.assertEqual(validate_graph(tpl["graph"]), [], f"Invalid template {tpl['key']}")

        # 1) Condition + task workflow with idempotency
        graph_task = {
            "nodes": [
                {"id": "n1", "type": "trigger", "label": "Lead", "config": {"event": "lead.created"}},
                {"id": "n2", "type": "condition", "label": "Has phone?", "config": {"field": "phone", "op": "not_empty"}},
                {"id": "n3", "type": "action.create_task", "label": "Follow up", "config": {"task_name": "WF Call Back", "due_hours": 2}},
            ],
            "edges": [
                {"from": "n1", "to": "n2"},
                {"from": "n2", "to": "n3", "branch": "true"},
            ],
        }
        wf = self.client.post(f"{ws1}/workflows", json={"name": "Task WF", "trigger_type": "lead.created", "graph": graph_task})
        self.assertEqual(wf.status_code, 201, wf.text)
        wf_id = wf.json()["id"]
        pub = self.client.post(f"{ws1}/workflows/{wf_id}/publish")
        self.assertEqual(pub.status_code, 200, pub.text)

        trig1 = self.client.post(f"{ws1}/workflows/{wf_id}/trigger", json={
            "event_key": "evt-uniq-001", "payload": {"contact_id": contact_id, "phone": "+919000000001"}
        })
        self.assertEqual(trig1.status_code, 202, trig1.text)
        self.assertFalse(trig1.json()["duplicate"])
        self.assertEqual(trig1.json()["status"], "completed")

        # Duplicate event_key must NOT duplicate task or run
        trig2 = self.client.post(f"{ws1}/workflows/{wf_id}/trigger", json={
            "event_key": "evt-uniq-001", "payload": {"contact_id": contact_id, "phone": "+919000000001"}
        })
        self.assertEqual(trig2.status_code, 202, trig2.text)
        self.assertTrue(trig2.json()["duplicate"])
        tasks = self.client.get(f"{ws1}/crm/tasks").json()
        self.assertEqual(sum(1 for t in tasks if t["name"] == "WF Call Back"), 1)

        # Cross-workspace isolation
        self.assertEqual(self.client.get(f"{ws2}/workflows/{wf_id}").status_code, 404)

        # 2) Provider-blocked action reported honestly
        graph_sms = {
            "nodes": [
                {"id": "n1", "type": "trigger", "config": {"event": "manual"}},
                {"id": "n2", "type": "action.send_sms", "config": {"message": "Hi"}},
            ],
            "edges": [{"from": "n1", "to": "n2"}],
        }
        wf_sms = self.client.post(f"{ws1}/workflows", json={"name": "SMS WF", "trigger_type": "manual", "graph": graph_sms}).json()["id"]
        self.assertEqual(self.client.post(f"{ws1}/workflows/{wf_sms}/publish").status_code, 200)
        res_sms = self.client.post(f"{ws1}/workflows/{wf_sms}/trigger", json={"event_key": "evt-sms-001", "payload": {}})
        self.assertEqual(res_sms.json()["status"], "provider_blocked")

        # 3) Approval gate -> pending -> approve resumes pinned run without replaying prior note
        graph_app = {
            "nodes": [
                {"id": "n1", "type": "trigger", "config": {"event": "manual"}},
                {"id": "n2", "type": "action.add_note", "config": {"note": "Before approval"}},
                {"id": "n3", "type": "approval", "config": {"reason": "Manager sign-off"}},
                {"id": "n4", "type": "action.add_note", "config": {"note": "After approval"}},
            ],
            "edges": [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n3"}, {"from": "n3", "to": "n4"}],
        }
        wf_app = self.client.post(f"{ws1}/workflows", json={"name": "Approval WF", "trigger_type": "manual", "graph": graph_app}).json()["id"]
        self.assertEqual(self.client.post(f"{ws1}/workflows/{wf_app}/publish").status_code, 200)
        res_app = self.client.post(f"{ws1}/workflows/{wf_app}/trigger", json={"event_key": "evt-app-001", "payload": {"contact_id": contact_id}})
        self.assertEqual(res_app.json()["status"], "awaiting_approval")
        pending = self.client.get(f"{ws1}/workflows/approvals/pending").json()["items"]
        self.assertEqual(len(pending), 1)
        dec = self.client.post(f"{ws1}/workflows/approvals/{pending[0]['id']}/decide", json={"approved": True, "reason": "OK"})
        self.assertEqual(dec.status_code, 200, dec.text)
        self.assertEqual(dec.json()["status"], "completed")
        notes = [n["body"] for n in self.client.get(f"{ws1}/crm/notes").json()]
        self.assertEqual(notes.count("Before approval"), 1)
        self.assertEqual(notes.count("After approval"), 1)

        # 4) Wait node + durable worker claim (SKIP LOCKED concurrency & no loop)
        graph_wait = {
            "nodes": [
                {"id": "n1", "type": "trigger", "config": {"event": "manual"}},
                {"id": "n2", "type": "wait", "config": {"seconds": 1}},
                {"id": "n3", "type": "action.add_note", "config": {"note": "After wait"}},
            ],
            "edges": [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n3"}],
        }
        wf_wait = self.client.post(f"{ws1}/workflows", json={"name": "Wait WF", "trigger_type": "manual", "graph": graph_wait}).json()["id"]
        self.assertEqual(self.client.post(f"{ws1}/workflows/{wf_wait}/publish").status_code, 200)
        res_wait = self.client.post(f"{ws1}/workflows/{wf_wait}/trigger", json={"event_key": "evt-wait-001", "payload": {"contact_id": contact_id}})
        self.assertEqual(res_wait.json()["status"], "waiting")
        # Make job immediately eligible
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE wf_jobs SET available_at = now() - interval '1 second' WHERE workspace_id=:w"), {"w": ws1_id})
        worker_out = process_one_for_workspace(self.engine, ws1_id, "test-worker-1")
        self.assertIsNotNone(worker_out)
        self.assertEqual(worker_out["result"]["status"], "completed")
        notes_after = [n["body"] for n in self.client.get(f"{ws1}/crm/notes").json()]
        self.assertEqual(notes_after.count("After wait"), 1)

        # Concurrent SKIP LOCKED race test across two independent DB sessions
        res_wait2 = self.client.post(f"{ws1}/workflows/{wf_wait}/trigger", json={"event_key": "evt-wait-002", "payload": {"contact_id": contact_id}})
        self.assertEqual(res_wait2.json()["status"], "waiting")
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE wf_jobs SET available_at = now() - interval '1 second' WHERE workspace_id=:w AND status='queued'"), {"w": ws1_id})
        winners = []
        barrier = threading.Barrier(2)

        def compete(wid_name: str):
            with Session(self.engine, expire_on_commit=False) as db, db.begin():
                scope(db, "app.tenant_id", ws1_id)
                barrier.wait(timeout=5)
                c = claim_next_job(db, wid_name, workspace_id=ws1_id)
                if c:
                    winners.append((wid_name, c["id"]))

        t1 = threading.Thread(target=compete, args=("wA",))
        t2 = threading.Thread(target=compete, args=("wB",))
        t1.start(); t2.start()
        t1.join(timeout=10); t2.join(timeout=10)
        self.assertEqual(len(winners), 1, f"Expected exactly 1 SKIP LOCKED winner, got {winners}")

        # 5) Pause / resume
        self.assertEqual(self.client.post(f"{ws1}/workflows/{wf_id}/pause").status_code, 200)
        self.assertEqual(self.client.post(f"{ws1}/workflows/{wf_id}/trigger", json={"event_key": "evt-paused", "payload": {}}).status_code, 409)
        self.assertEqual(self.client.post(f"{ws1}/workflows/{wf_id}/resume").status_code, 200)

        # 6) Forced RLS on all 7 Phase 18 tables
        wf_tables = ("wf_definitions", "wf_versions", "wf_runs", "wf_node_executions", "wf_jobs", "wf_approvals", "wf_events")
        with self.admin.begin() as conn:
            for tbl in wf_tables:
                forced = conn.scalar(text("""
                    SELECT c.relforcerowsecurity FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relname = :t
                """), {"t": tbl})
                self.assertTrue(forced, f"Forced RLS missing on {tbl}")

        # 7) Platform admin operations summary includes Phase 17 & 18 aggregates
        adm_uid, adm_creds = self.account()
        with self.admin.begin() as conn:
            conn.execute(text("INSERT INTO platform_staff(user_id, role, active) VALUES (:u, 'Platform Super Admin', true)"), {"u": UUID(adm_uid)})
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/platform/v1/auth/login", json=adm_creds).status_code, 200)
        summary = self.client.get("/api/platform/v1/operations/summary")
        self.assertEqual(summary.status_code, 200, summary.text)
        sj = summary.json()
        self.assertGreaterEqual(sj["workflows_total"], 4)
        self.assertGreaterEqual(sj["workflow_runs_provider_blocked"], 1)
        self.assertIn("voice_profiles_configured", sj)
