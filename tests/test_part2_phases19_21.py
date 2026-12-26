"""Part 2 (Phases 19–21) — Unit tests, pure-Python media bridge, and Scenarios 1–8 on PostgreSQL 17."""

from __future__ import annotations

import array
import math
import unittest
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import text

import test_phase2
from server.channel_providers import estimate_sms_segments, render_template, sanitize_html
from server.integrations_engine import apply_field_mapping, escape_csv_cell, validate_webhook_url
from server.media_bridge import (
    MediaFrame,
    MediaFrameQueue,
    alaw_to_linear,
    linear_to_alaw,
    linear_to_ulaw,
    resample_pcm16,
    ulaw_to_linear,
)


def _sine_pcm16(rate: int, duration_ms: int = 100, freq: float = 440.0) -> bytes:
    n = int(rate * (duration_ms / 1000.0))
    arr = array.array("h", [int(12000 * math.sin(2 * math.pi * freq * i / rate)) for i in range(n)])
    return arr.tobytes()


class Part2UnitTests(unittest.TestCase):
    def test_template_sms_and_html_sanitisation(self):
        out, missing = render_template("Hi {{customer.name}} from {{business.name}} ({{missing.key}})", {
            "customer.name": "Anirudh", "business.name": "Yashoda"
        })
        self.assertEqual(missing, ["missing.key"])
        self.assertIn("Anirudh", out)

        gsm = estimate_sms_segments("Hello appointment confirmed")
        self.assertEqual(gsm["encoding"], "GSM-7")
        self.assertEqual(gsm["segments"], 1)
        uni = estimate_sms_segments("నమస్కారం యశోద హాస్పిటల్స్ అపాయింట్‌మెంట్")
        self.assertEqual(uni["encoding"], "UCS-2")

        safe = sanitize_html('<p onclick="alert(1)">Hello</p><script>evil()</script><a href="javascript:alert(2)">x</a>')
        self.assertNotIn("<script", safe.lower())
        self.assertNotIn("onclick", safe.lower())
        self.assertNotIn("javascript:", safe.lower())

    def test_ssrf_csv_escape_and_field_mapping(self):
        self.assertFalse(validate_webhook_url("http://127.0.0.1/hook")[0])
        self.assertFalse(validate_webhook_url("http://localhost:8000/hook")[0])
        self.assertFalse(validate_webhook_url("http://10.0.0.5/hook")[0])
        self.assertFalse(validate_webhook_url("http://169.254.169.254/latest/meta-data")[0])
        self.assertFalse(validate_webhook_url("file:///etc/passwd")[0])
        self.assertTrue(validate_webhook_url("https://example.com/webhook")[0])

        self.assertEqual(escape_csv_cell("=SUM(A1:A2)"), "'=SUM(A1:A2)")
        self.assertEqual(escape_csv_cell("+919000000001"), "'+919000000001")
        self.assertEqual(escape_csv_cell("Normal Name"), "Normal Name")

        mapped, errs = apply_field_mapping(
            {"Full Name": " Ravi ", "Age": "34", "VIP": "yes", "Stage": "Hot"},
            [
                {"source": "Full Name", "destination": "name", "type": "string", "required": True},
                {"source": "Age", "destination": "age", "type": "int"},
                {"source": "VIP", "destination": "vip", "type": "bool"},
                {"source": "Stage", "destination": "priority", "type": "enum", "enum_map": {"hot": "high"}},
            ],
        )
        self.assertEqual(errs, [])
        self.assertEqual(mapped, {"name": "Ravi", "age": 34, "vip": True, "priority": "high"})

    def test_media_bridge_codecs_resampling_and_queue(self):
        pcm8 = _sine_pcm16(8000, duration_ms=100)
        # G.711 mu-law and A-law round-trip length preservation
        ulaw = linear_to_ulaw(pcm8)
        self.assertEqual(len(ulaw), len(pcm8) // 2)
        self.assertEqual(len(ulaw_to_linear(ulaw)), len(pcm8))
        alaw = linear_to_alaw(pcm8)
        self.assertEqual(len(alaw), len(pcm8) // 2)
        self.assertEqual(len(alaw_to_linear(alaw)), len(pcm8))

        # Resampling 8k -> 16k -> 24k preserves exact sample count ratios (duration)
        pcm16 = resample_pcm16(pcm8, 8000, 16000)
        self.assertEqual(len(pcm16) // 2, 1600)
        pcm24 = resample_pcm16(pcm16, 16000, 24000)
        self.assertEqual(len(pcm24) // 2, 2400)

        # Bounded MediaFrameQueue: rejects out-of-order, caps size, flushes on barge-in
        q = MediaFrameQueue(max_frames=3)
        self.assertTrue(q.push(MediaFrame(1, b"a", 16000)))
        self.assertFalse(q.push(MediaFrame(1, b"dup", 16000)))  # duplicate seq dropped
        self.assertTrue(q.push(MediaFrame(2, b"b", 16000)))
        self.assertTrue(q.push(MediaFrame(3, b"c", 16000)))
        self.assertTrue(q.push(MediaFrame(4, b"d", 16000)))  # drops oldest (seq 1)
        self.assertEqual(len(q), 3)
        self.assertEqual(q.dropped_frames, 2)
        self.assertEqual(q.flush(), 3)
        self.assertEqual(len(q), 0)


class Part2PostgresTests(test_phase2.Foundation):
    def test_scenarios_1_to_8_end_to_end_and_rls(self):
        adm_uid, adm_creds = self.account()
        ws1 = self.workspace()
        ws2 = self.workspace()
        ws1_id = UUID(ws1.rsplit("/", 1)[1])

        # Promote Platform Super Admin for aggregate check
        with self.admin.begin() as conn:
            conn.execute(text("INSERT INTO platform_staff(user_id, role, active) VALUES (:u, 'Platform Super Admin', true)"), {"u": UUID(adm_uid)})

        # === SCENARIO 1 & 7: Healthcare Omnichannel Inbox + Provider-Blocked Honesty ===
        c1 = self.client.post(f"{ws1}/crm/contacts", json={"name": "Patient One", "phone": "+919000111222"}).json()
        # No channel configured -> outbound returns provider_blocked (Scenario 7)
        conv_unconf = self.client.post(f"{ws1}/comm/conversations", json={"channel": "sms", "contact_id": c1["id"], "subject": "Unconf SMS"}).json()
        blocked = self.client.post(f"{ws1}/comm/conversations/{conv_unconf['id']}/messages", json={
            "body": "Test unconfigured", "idempotency_key": "unconf-1"
        }).json()
        self.assertEqual(blocked["delivery_status"], "provider_blocked")
        self.assertFalse(blocked["is_simulated"])

        # Add MOCK WhatsApp channel -> inbound simulated + dedup + outbound mock + delivery dedup
        ch = self.client.post(f"{ws1}/comm/channels", json={
            "channel": "whatsapp", "display_name": "WA Mock", "provider": "mock", "connection_status": "MOCK"
        })
        self.assertEqual(ch.status_code, 201, ch.text)
        inb = self.client.post(f"{ws1}/comm/simulate/inbound", json={
            "channel": "whatsapp", "contact_id": c1["id"], "external_thread_id": "th-1",
            "provider_message_id": "pm-1", "body": "Cardiology availability?"
        }).json()
        self.assertFalse(inb["duplicate"])
        self.assertTrue(self.client.post(f"{ws1}/comm/simulate/inbound", json={
            "channel": "whatsapp", "contact_id": c1["id"], "external_thread_id": "th-1",
            "provider_message_id": "pm-1", "body": "Cardiology availability?"
        }).json()["duplicate"])
        conv_id = inb["conversation_id"]
        out = self.client.post(f"{ws1}/comm/conversations/{conv_id}/messages", json={
            "body": "Checking slots for tomorrow.", "idempotency_key": "out-wa-1"
        }).json()
        self.assertEqual(out["delivery_status"], "sent")
        self.assertTrue(out["is_simulated"])
        cb1 = self.client.post(f"{ws1}/comm/messages/{out['id']}/delivery", json={"event_key": "ev-del-1", "status": "delivered"}).json()
        self.assertFalse(cb1["duplicate"])
        self.assertTrue(self.client.post(f"{ws1}/comm/messages/{out['id']}/delivery", json={"event_key": "ev-del-1", "status": "delivered"}).json()["duplicate"])

        # === SCENARIO 3: Human Takeover & AI Generation Fencing ===
        upd = self.client.patch(f"{ws1}/comm/conversations/{conv_id}/ownership", json={
            "ownership_state": "HUMAN_ACTIVE", "escalation_reason": "Complex enquiry"
        }).json()
        self.assertEqual(upd["ai_generation"], 2)
        ai_blocked = self.client.post(f"{ws1}/comm/conversations/{conv_id}/messages", json={
            "sender_type": "ai", "body": "Stale AI reply", "idempotency_key": "ai-stale-1", "ai_generation_id": 1
        })
        self.assertEqual(ai_blocked.status_code, 409)

        # === SCENARIO 4: Customer Opt-Out Suppresses Scheduled & Future Messages ===
        sched = self.client.post(f"{ws1}/comm/scheduled", json={
            "conversation_id": conv_id, "category": "promotional", "body": "Promo!",
            "scheduled_for": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            "idempotency_key": "sched-promo-1",
        }).json()
        self.assertEqual(self.client.put(f"{ws1}/comm/preferences/{c1['id']}", json={
            "channel": "whatsapp", "purpose": "promotional", "status": "withdrawn", "source": "customer_request"
        }).status_code, 200)
        sched_res = self.client.post(f"{ws1}/comm/scheduled/{sched['id']}/dispatch").json()
        self.assertEqual(sched_res["status"], "suppressed")
        prefs = self.client.get(f"{ws1}/comm/preferences/{c1['id']}").json()
        self.assertGreaterEqual(len(prefs["suppressions"]), 1)

        # Template rendering check
        tpl = self.client.post(f"{ws1}/comm/templates", json={
            "name": "Appt Reminder", "channel": "sms", "body": "Hi {{customer.name}} ref {{booking.ref}}"
        }).json()
        rendered = self.client.post(f"{ws1}/comm/templates/{tpl['id']}/render", json={
            "context": {"customer.name": "Patient One"}
        }).json()
        self.assertFalse(rendered["ready_to_send"])
        self.assertEqual(rendered["missing_variables"], ["booking.ref"])

        # === SCENARIO 2: Real Estate Sheets Import + Dedup + Safe CSV + Calendar Sim ===
        self.assertEqual(len(self.client.get("/api/v1/integrations/catalog").json()["items"]), 12)
        conn_gcal = self.client.post(f"{ws1}/integrations/connections", json={
            "connector_key": "google_calendar", "display_name": "GCal Mock"
        }).json()
        self.assertEqual(conn_gcal["connection_status"], "MOCK")
        self.assertNotIn("secret_digest", conn_gcal)

        # Webhook SSRF block & secret rotation
        self.assertEqual(self.client.post(f"{ws1}/integrations/webhooks", json={
            "name": "Bad SSRF", "direction": "outgoing", "target_url": "http://127.0.0.1/secret"
        }).status_code, 422)
        wh = self.client.post(f"{ws1}/integrations/webhooks", json={
            "name": "Good Hook", "direction": "outgoing", "target_url": "https://example.com/hook"
        }).json()
        self.assertIn("signing_secret_once", wh)
        self.assertNotIn("secret_digest", self.client.get(f"{ws1}/integrations/webhooks").text)

        # Sheets import (1 new, 1 duplicate of Patient One, 1 bad row)
        imp = self.client.post(f"{ws1}/integrations/sheets/import", json={
            "dry_run": False, "create_leads": True,
            "rows": [
                {"name": "Sheet Buyer", "phone": "+919777666555"},
                {"name": "Patient One Dup", "phone": "+919000111222"},
                {"phone": "+910000"},
            ],
        }).json()
        self.assertEqual(imp["created_contacts"], 1)
        self.assertEqual(imp["created_leads"], 1)
        self.assertEqual(imp["duplicates"], 1)
        self.assertEqual(imp["failed"], 1)
        self.assertEqual(self.client.get(f"{ws1}/integrations/sheets/export-safe").status_code, 200)

        # Calendar simulator create + conflict + cancel
        t0 = datetime.now(timezone.utc) + timedelta(days=2)
        self.assertEqual(self.client.post(f"{ws1}/integrations/calendar/sync-appointment", json={
            "external_event_id": "gcal-1", "title": "Site Visit",
            "start_at": t0.isoformat(), "end_at": (t0 + timedelta(hours=1)).isoformat(),
        }).status_code, 200)
        self.assertEqual(self.client.post(f"{ws1}/integrations/calendar/sync-appointment", json={
            "external_event_id": "gcal-2", "title": "Conflict Visit",
            "start_at": (t0 + timedelta(minutes=15)).isoformat(), "end_at": (t0 + timedelta(hours=1)).isoformat(),
        }).status_code, 409)
        self.assertEqual(self.client.post(f"{ws1}/integrations/calendar/sync-appointment", json={
            "external_event_id": "gcal-1", "title": "Site Visit",
            "start_at": t0.isoformat(), "end_at": (t0 + timedelta(hours=1)).isoformat(), "status": "cancelled",
        }).status_code, 200)

        # === SCENARIO 5: 12-State Transfer Machine & Atomic Capacity Reservations ===
        tr = self.client.post(f"{ws1}/telephony-ops/transfers", json={"mode": "warm", "target_team": "counselling"}).json()
        self.assertEqual(self.client.post(f"{ws1}/telephony-ops/transfers/{tr['id']}/transition", json={"target_state": "CONNECTED", "bridge_verified": True}).status_code, 409)
        for st in ("VALIDATING", "QUEUED", "RINGING", "ACCEPTED", "BRIDGING"):
            self.assertEqual(self.client.post(f"{ws1}/telephony-ops/transfers/{tr['id']}/transition", json={"target_state": st}).status_code, 200)
        # CONNECTED blocked without bridge_verified!
        self.assertEqual(self.client.post(f"{ws1}/telephony-ops/transfers/{tr['id']}/transition", json={"target_state": "CONNECTED", "bridge_verified": False}).status_code, 409)
        self.assertEqual(self.client.post(f"{ws1}/telephony-ops/transfers/{tr['id']}/transition", json={"target_state": "CONNECTED", "bridge_verified": True}).status_code, 200)
        self.assertEqual(self.client.post(f"{ws1}/telephony-ops/transfers/{tr['id']}/transition", json={"target_state": "COMPLETED"}).status_code, 200)

        l1 = self.client.post(f"{ws1}/telephony-ops/capacity/reserve", json={"scope_key": "ws", "call_ref": "c-1", "max_concurrent": 2})
        l2 = self.client.post(f"{ws1}/telephony-ops/capacity/reserve", json={"scope_key": "ws", "call_ref": "c-2", "max_concurrent": 2})
        l3 = self.client.post(f"{ws1}/telephony-ops/capacity/reserve", json={"scope_key": "ws", "call_ref": "c-3", "max_concurrent": 2})
        self.assertEqual(l1.status_code, 201)
        self.assertEqual(l2.status_code, 201)
        self.assertEqual(l3.status_code, 429)
        self.assertEqual(self.client.post(f"{ws1}/telephony-ops/capacity/{l1.json()['id']}/release").status_code, 200)

        # === SCENARIO 8: Multi-Tenant Isolation + Forced RLS on all 19 new tables ===
        self.assertEqual(self.client.get(f"{ws2}/comm/conversations/{conv_id}").status_code, 404)
        self.assertEqual(len(self.client.get(f"{ws2}/integrations/connections").json()["items"]), 0)
        self.assertEqual(len(self.client.get(f"{ws2}/telephony-ops/live").json()["active_transfers"]), 0)

        all_new_tables = (
            "comm_channel_accounts", "comm_conversations", "comm_messages",
            "comm_delivery_events", "comm_templates", "comm_scheduled_messages",
            "comm_preferences", "comm_suppression_records",
            "int_connections", "int_field_mappings", "int_sync_jobs",
            "int_sync_records", "int_webhooks", "int_webhook_deliveries",
            "int_calendar_events",
            "tel_routing_rules", "tel_call_transfers",
            "tel_capacity_leases", "tel_call_dispositions",
        )
        with self.admin.begin() as conn:
            for tbl in all_new_tables:
                forced = conn.scalar(text("""
                    SELECT c.relforcerowsecurity FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relname = :t
                """), {"t": tbl})
                self.assertTrue(forced, f"Forced RLS missing on {tbl}")

        # Verify Platform Admin aggregates
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/platform/v1/auth/login", json=adm_creds).status_code, 200)
        ops = self.client.get("/api/platform/v1/operations/summary").json()
        self.assertGreaterEqual(ops["comm_conversations"], 2)
        self.assertGreaterEqual(ops["integration_connections"], 1)
        self.assertGreaterEqual(ops["telephony_active_leases"], 1)
