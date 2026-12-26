"""Mock-provider telephony and campaign boundary tests on disposable PostgreSQL."""

import json
import os
import secrets
import unittest
from uuid import UUID

from sqlalchemy import text

import test_phase2
from server.telephony import signature_for_test
from server.database import scope
from server.models import Membership
from server.telephony_models import BusinessPhoneNumber
from sqlalchemy.orm import Session


class TelephonyCampaignTests(test_phase2.Foundation):
    def setUp(self):
        self.uid, self.credentials = self.account()
        self.base = self.workspace()
        self.workspace_id = UUID(self.base.rsplit("/", 1)[1])
        self.agent_base = self.base + "/agents"
        config = {"business_role":"Reception", "department":"Support",
                  "supported_languages":["te", "en"], "preferred_language":"te",
                  "voice_provider":"gemini_live", "voice_id":"te-in-csagent-5",
                  "system_instructions":"Use only approved workspace facts.", "enabled_tools":[],
                  "knowledge_source_ids":[], "working_hours":{}, "escalation":{},
                  "confirmation_tools":["crm.upsert_lead","crm.add_note","crm.create_followup"], "greeting":"Identify as AI.", "call_ending":""}
        made = self.client.post(self.agent_base, json={"name":"Synthetic receptionist", "description":"test", "config":config})
        self.assertEqual(made.status_code, 201, made.text)
        self.agent = made.json()
        published = self.client.post(f"{self.agent_base}/{self.agent['id']}/publish", json={})
        self.assertEqual(published.status_code, 200, published.text)
        self.agent = self.client.get(f"{self.agent_base}/{self.agent['id']}").json()
        self.prior_provider = os.environ.get("TELEPHONY_PROVIDER")
        self.prior_secret = os.environ.get("TELEPHONY_CALLBACK_SECRET")
        os.environ["TELEPHONY_PROVIDER"] = "mock"
        os.environ["TELEPHONY_CALLBACK_SECRET"] = secrets.token_urlsafe(32)

    def tearDown(self):
        if self.prior_provider is None:
            os.environ.pop("TELEPHONY_PROVIDER", None)
        else:
            os.environ["TELEPHONY_PROVIDER"] = self.prior_provider
        if self.prior_secret is None:
            os.environ.pop("TELEPHONY_CALLBACK_SECRET", None)
        else:
            os.environ["TELEPHONY_CALLBACK_SECRET"] = self.prior_secret

    def create_contact(self, name="Synthetic lead"):
        response = self.client.post(self.base + "/crm/contacts", json={"name":name,"phone":"+14155550123"})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def register_number(self, value="+14155550100"):
        value = "+1" + secrets.randbelow(9_000_000_000).__str__().zfill(10) if value == "+14155550100" else value
        response = self.client.post(self.base + "/telephony/numbers", json={
            "e164":value,"employee_id":self.agent["id"],"timezone":"UTC",
            "calling_hours":{"mon":["00:00","23:59"],"tue":["00:00","23:59"],
                "wed":["00:00","23:59"],"thu":["00:00","23:59"],
                "fri":["00:00","23:59"],"sat":["00:00","23:59"],"sun":["00:00","23:59"]}})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def verify_number_for_test(self, number, *, inbound=False, outbound=True):
        """Synthetic provider verification fixture; there is no runtime verification endpoint."""
        with self.admin.begin() as conn:
            conn.execute(text("""UPDATE business_phone_numbers SET verification_status='verified', enabled=true,
                inbound_enabled=:inbound, outbound_enabled=:outbound, provider='mock'
                WHERE workspace_id=:workspace AND id=:id"""),
                {"inbound":inbound,"outbound":outbound,"workspace":self.workspace_id,"id":UUID(number["id"])})

    def test_number_is_unverified_and_cannot_be_enabled(self):
        number = self.register_number()
        self.assertEqual(number["verification_status"], "unverified")
        result = self.client.patch(self.base + f"/telephony/numbers/{number['id']}", json={
            "enabled":True,"inbound_enabled":True,"outbound_enabled":True})
        self.assertEqual(result.status_code, 409, result.text)
        self.assertEqual(self.client.get(self.base + "/telephony/numbers").json()[0]["enabled"], False)

    def test_inbound_callback_authentication_unknown_number_and_idempotency(self):
        number = self.register_number()
        route = self.base + "/telephony/provider/inbound"
        payload = {"event_id":"evt-1","provider_call_id":"provider-1","called_e164":"+14155550999"}
        raw = json.dumps(payload).encode()
        denied = self.client.post(route, content=raw, headers={"Content-Type":"application/json"})
        self.assertEqual(denied.status_code, 401)
        sig = signature_for_test(self.workspace_id, raw, os.environ["TELEPHONY_CALLBACK_SECRET"])
        unknown = self.client.post(route, content=raw, headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(self.client.get(self.base + "/telephony/calls").status_code, 200)
        # A registered but unverified number must also be rejected for inbound routing.
        payload["called_e164"] = number["e164"]
        raw = json.dumps(payload).encode()
        sig = signature_for_test(self.workspace_id, raw, os.environ["TELEPHONY_CALLBACK_SECRET"])
        rejected = self.client.post(route, content=raw, headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertEqual(rejected.status_code, 404)
        self.verify_number_for_test(number,inbound=True,outbound=False)
        payload={"event_id":"evt-routed","provider_call_id":"provider-routed","called_e164":number["e164"]}
        raw=json.dumps(payload).encode();sig=signature_for_test(self.workspace_id,raw,os.environ["TELEPHONY_CALLBACK_SECRET"])
        routed=self.client.post(route,content=raw,headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertEqual(routed.status_code,200,routed.text)
        self.assertEqual(routed.json()["employee_id"],self.agent["id"])
        self.assertEqual(routed.json()["employee_version_id"],self.agent["current_version_id"])
        duplicate=self.client.post(route,content=raw,headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertTrue(duplicate.json()["duplicate"])

    def test_outbound_requires_number_verification_and_consent(self):
        contact = self.create_contact()
        number = self.register_number()
        result = self.client.post(self.base + "/telephony/calls/outbound", json={
            "phone_number_id":number["id"],"employee_id":self.agent["id"],"contact_id":contact["id"],
            "idempotency_key":"individual-test-1"})
        self.assertEqual(result.status_code, 409)
        pref = self.client.put(self.base + f"/telephony/contacts/{contact['id']}/calling-preference", json={
            "voice_consent":"granted","suppressed":False,"consent_source":"synthetic test fixture"})
        self.assertEqual(pref.status_code, 200, pref.text)
        # Provider verification remains unavailable, so consent alone cannot authorize a call.
        result = self.client.post(self.base + "/telephony/calls/outbound", json={
            "phone_number_id":number["id"],"employee_id":self.agent["id"],"contact_id":contact["id"],
            "idempotency_key":"individual-test-2"})
        self.assertEqual(result.status_code, 409)

    def test_mock_outbound_and_authenticated_callback_lifecycle_are_idempotent(self):
        contact=self.create_contact()
        number=self.register_number()
        self.verify_number_for_test(number)
        self.client.put(self.base+f"/telephony/contacts/{contact['id']}/calling-preference",json={
            "voice_consent":"granted","suppressed":False,"consent_source":"synthetic test fixture"})
        body={"phone_number_id":number["id"],"employee_id":self.agent["id"],"contact_id":contact["id"],"idempotency_key":"mock-call-repeat-123"}
        first=self.client.post(self.base+"/telephony/calls/outbound",json=body)
        self.assertEqual(first.status_code,202,first.text)
        self.assertEqual(first.json()["status"],"queued")
        self.assertTrue(first.json()["mock_provider"])
        again=self.client.post(self.base+"/telephony/calls/outbound",json=body)
        self.assertEqual(again.json()["id"],first.json()["id"])
        provider_call_id="mock-provider-callback-1"
        # Test fixture changes the provider call reference to exercise authenticated callbacks.
        with self.admin.begin() as conn:
            conn.execute(text("UPDATE telephony_call_attempts SET provider_call_id=:provider WHERE id=:id"),
                         {"provider":provider_call_id,"id":UUID(first.json()["id"])})
        callback=self.base+"/telephony/provider/callbacks"
        payload={"event_id":"status-ringing-1","provider_call_id":provider_call_id,"status":"ringing"}
        raw=json.dumps(payload).encode();sig=signature_for_test(self.workspace_id,raw,os.environ["TELEPHONY_CALLBACK_SECRET"])
        result=self.client.post(callback,content=raw,headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertEqual(result.status_code,200,result.text)
        duplicate=self.client.post(callback,content=raw,headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertTrue(duplicate.json()["duplicate"])
        payload={"event_id":"status-answered-1","provider_call_id":provider_call_id,"status":"answered"}
        raw=json.dumps(payload).encode();sig=signature_for_test(self.workspace_id,raw,os.environ["TELEPHONY_CALLBACK_SECRET"])
        answered=self.client.post(callback,content=raw,headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertEqual(answered.json()["status"],"answered")
        payload={"event_id":"status-media-1","provider_call_id":provider_call_id,"status":"media_connected"}
        raw=json.dumps(payload).encode();sig=signature_for_test(self.workspace_id,raw,os.environ["TELEPHONY_CALLBACK_SECRET"])
        media=self.client.post(callback,content=raw,headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertEqual(media.status_code,409)

    def test_campaign_queue_requires_consent_and_worker_uses_mock(self):
        contact=self.create_contact("Synthetic campaign contact")
        number=self.register_number()
        self.verify_number_for_test(number)
        consent=self.client.put(self.base+f"/telephony/contacts/{contact['id']}/calling-preference",json={
            "voice_consent":"granted","suppressed":False,"consent_source":"synthetic test fixture"})
        self.assertEqual(consent.status_code,200,consent.text)
        campaign=self.client.post(self.base+"/campaigns",json={"name":"Synthetic campaign","purpose":"Offline boundary test",
            "phone_number_id":number["id"],"employee_id":self.agent["id"],"employee_version_id":self.agent["current_version_id"],
            "contact_ids":[contact["id"]],"timezone":"UTC","max_attempts":2,"calling_hours":{"mon":["00:00","23:59"],"tue":["00:00","23:59"],
              "wed":["00:00","23:59"],"thu":["00:00","23:59"],"fri":["00:00","23:59"],"sat":["00:00","23:59"],"sun":["00:00","23:59"]}})
        self.assertEqual(campaign.status_code,201,campaign.text)
        cid=campaign.json()["id"]
        state=self.client.patch(self.base+f"/campaigns/{cid}/state",json={"state":"ready"})
        self.assertEqual(state.status_code,200,state.text)
        tick=self.client.post(self.base+f"/campaigns/{cid}/process-next",json={})
        self.assertEqual(tick.status_code,200,tick.text)
        self.assertTrue(tick.json().get("call"))
        self.assertEqual(tick.json()["call"]["status"],"queued")
        self.assertTrue(tick.json()["call"]["mock_provider"])
        with self.admin.connect() as conn:
            provider_call_id=conn.scalar(text("SELECT provider_call_id FROM telephony_call_attempts WHERE id=:id"),
                {"id":UUID(tick.json()["call"]["id"])})
        status_payload={"event_id":"campaign-busy-1","provider_call_id":provider_call_id,"status":"busy"}
        raw=json.dumps(status_payload).encode();sig=signature_for_test(self.workspace_id,raw,os.environ["TELEPHONY_CALLBACK_SECRET"])
        callback=self.client.post(self.base+"/telephony/provider/callbacks",content=raw,
            headers={"Content-Type":"application/json","X-Telephony-Signature":sig})
        self.assertEqual(callback.status_code,200,callback.text)
        metrics=self.client.get(self.base+f"/campaigns/{cid}/analytics")
        self.assertEqual(metrics.status_code,200,metrics.text)
        self.assertEqual(metrics.json()["recipients"].get("queued"),1)
        cancelled=self.client.patch(self.base+f"/campaigns/{cid}/state",json={"state":"cancelled"})
        self.assertEqual(cancelled.status_code,200,cancelled.text)
        restarted=self.client.patch(self.base+f"/campaigns/{cid}/state",json={"state":"running"})
        self.assertEqual(restarted.status_code,409)

    def test_instant_lead_secret_and_idempotent_acknowledgement(self):
        contact=self.create_contact("Existing campaign segment")
        number=self.register_number()
        self.verify_number_for_test(number)
        campaign=self.client.post(self.base+"/campaigns",json={"name":"Instant lead synthetic","purpose":"Webhook test",
            "phone_number_id":number["id"],"employee_id":self.agent["id"],"employee_version_id":self.agent["current_version_id"],
            "contact_ids":[contact["id"]],"timezone":"UTC","instant_lead_enabled":True})
        self.assertEqual(campaign.status_code,201,campaign.text)
        cid=campaign.json()["id"];secret=campaign.json()["instant_lead_secret"]
        self.assertTrue(secret)
        self.assertNotIn(secret,str(campaign.json().get("webhook_secret_digest","")))
        ready=self.client.patch(self.base+f"/campaigns/{cid}/state",json={"state":"running"})
        self.assertEqual(ready.status_code,200,ready.text)
        url=f"/api/v1/instant-leads/{self.workspace_id}/{cid}"
        payload={"name":"Webhook lead","phone":"+14155550177","email":"lead@example.com","calling_consent":True}
        denied=self.client.post(url,json=payload,headers={"Idempotency-Key":"instant-key-123"})
        self.assertEqual(denied.status_code,401)
        headers={"X-Instant-Lead-Secret":secret,"Idempotency-Key":"instant-key-123"}
        accepted=self.client.post(url,json=payload,headers=headers)
        self.assertEqual(accepted.status_code,202,accepted.text)
        self.assertTrue(accepted.json()["accepted"])
        self.assertTrue(accepted.json()["campaign_queued"])
        self.assertFalse(accepted.json()["call_connected"])
        duplicate=self.client.post(url,json=payload,headers=headers)
        self.assertTrue(duplicate.json()["duplicate"])
        self.assertEqual(duplicate.json()["lead_id"],accepted.json()["lead_id"])

    def test_telephony_tables_have_forced_rls(self):
        names = ["business_phone_numbers","contact_calling_preferences","telephony_call_attempts",
                 "telephony_callback_receipts","outbound_campaigns","campaign_recipients","instant_lead_receipts"]
        with self.admin.connect() as conn:
            rows = conn.execute(text("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relnamespace='public'::regnamespace AND relname=ANY(:names)"), {"names":names}).all()
        self.assertEqual(len(rows), len(names), rows)
        self.assertTrue(all(r.relrowsecurity and r.relforcerowsecurity for r in rows), rows)

    def test_mock_provider_flag_persists_in_calls_list(self):
        contact = self.create_contact("Mock Label Contact")
        number = self.register_number()
        self.verify_number_for_test(number)
        self.client.put(self.base + f"/telephony/contacts/{contact['id']}/calling-preference", json={
            "voice_consent": "granted", "suppressed": False, "consent_source": "synthetic fixture"})
        created = self.client.post(self.base + "/telephony/calls/outbound", json={
            "phone_number_id": number["id"], "employee_id": self.agent["id"],
            "contact_id": contact["id"], "idempotency_key": "mock-label-persist-1"})
        self.assertEqual(created.status_code, 202, created.text)
        listed = self.client.get(self.base + "/telephony/calls")
        self.assertEqual(listed.status_code, 200, listed.text)
        match = [row for row in listed.json() if row["id"] == created.json()["id"]]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0]["provider"], "mock")
        self.assertEqual(match[0]["status"], "queued")
        self.assertTrue(match[0]["mock_provider"])

    def test_e164_search_customer_matches_plus_and_formatted_numbers_within_tenant(self):
        from server.ai_employees import AgentCallContext, AgentToolRuntime
        from server.models import Membership, RolePermission, Workspace
        from server.workspaces import Access
        contact = self.create_contact("E164 Contact")
        self.assertEqual(contact["phone"], "+14155550123")
        draft = dict(self.agent["draft_config"])
        draft["enabled_tools"] = ["crm.search_customer"]
        updated = self.client.patch(f"{self.agent_base}/{self.agent['id']}", json={
            "name": self.agent["name"], "description": "e164 test", "config": draft})
        self.assertEqual(updated.status_code, 200, updated.text)
        pub = self.client.post(f"{self.agent_base}/{self.agent['id']}/publish", json={})
        self.assertEqual(pub.status_code, 200, pub.text)
        version_id = UUID(pub.json()["id"])
        # Create second workspace with the same phone number to confirm no cross-tenant leak
        other_base = self.workspace()
        other_contact = self.client.post(other_base + "/crm/contacts", json={"name": "Other Tenant", "phone": "+14155550123"})
        self.assertEqual(other_contact.status_code, 201, other_contact.text)
        with Session(self.engine, expire_on_commit=False) as db:
            with db.begin():
                scope(db, "app.user_id", self.uid)
                scope(db, "app.tenant_id", self.workspace_id)
                ws = db.get(Workspace, self.workspace_id)
                mem = db.get(Membership, (self.workspace_id, UUID(self.uid)))
                perms = frozenset(db.scalars(text("SELECT permission FROM role_permissions WHERE role=:r").bindparams(r=mem.role)))
                access = Access(ws, mem, perms)
                ctx = AgentCallContext(self.workspace_id, None, UUID(self.agent["id"]), version_id,
                                       "e164-call-1", UUID(contact["id"]), "en", True, False)
                runtime = AgentToolRuntime()
                for query_phone in ("+14155550123", "+1 (415) 555-0123", "14155550123"):
                    hits = runtime.execute(db, access, ctx, "crm.search_customer", {"phone": query_phone})
                    self.assertEqual([h["id"] for h in hits], [contact["id"]], query_phone)

    def test_duplicate_instant_lead_for_existing_recipient_returns_already_queued(self):
        contact = self.create_contact("Existing Recipient")
        number = self.register_number()
        self.verify_number_for_test(number)
        campaign = self.client.post(self.base + "/campaigns", json={
            "name": "Duplicate Instant Lead", "purpose": "Regression test",
            "phone_number_id": number["id"], "employee_id": self.agent["id"],
            "employee_version_id": self.agent["current_version_id"],
            "contact_ids": [contact["id"]], "timezone": "UTC", "instant_lead_enabled": True})
        self.assertEqual(campaign.status_code, 201, campaign.text)
        cid = campaign.json()["id"]
        secret = campaign.json()["instant_lead_secret"]
        self.assertEqual(self.client.patch(self.base + f"/campaigns/{cid}/state", json={"state": "running"}).status_code, 200)
        url = f"/api/v1/instant-leads/{self.workspace_id}/{cid}"
        payload = {"name": "Existing Recipient", "phone": "+14155550123", "calling_consent": True}
        first = self.client.post(url, json=payload, headers={"X-Instant-Lead-Secret": secret, "Idempotency-Key": "dup-key-new-001"})
        self.assertEqual(first.status_code, 202, first.text)
        self.assertTrue(first.json()["already_in_campaign"])
        self.assertEqual(first.json()["call_status"], "already_queued")
        self.assertFalse(first.json()["call_connected"])
        # Confirm no duplicate recipient rows exist
        with self.admin.connect() as conn:
            count = conn.scalar(text("SELECT count(*) FROM campaign_recipients WHERE workspace_id=:w AND campaign_id=:c AND contact_id=:k"),
                                {"w": self.workspace_id, "c": UUID(cid), "k": UUID(contact["id"])})
        self.assertEqual(count, 1)

    def test_opt_out_callback_creates_suppressed_preference_and_blocks_outbound(self):
        contact = self.create_contact("Opt Out No Prior Pref")
        number = self.register_number()
        self.verify_number_for_test(number)
        # Create an outbound attempt directly via admin fixture without a prior contact_calling_preferences row
        provider_call_id = "mock-optout-nopref-1"
        with self.admin.begin() as conn:
            conn.execute(text("""INSERT INTO telephony_call_attempts(
                workspace_id,id,phone_number_id,employee_id,employee_version_id,contact_id,
                direction,status,provider,provider_call_id,idempotency_key,requested_by)
                VALUES(:w,gen_random_uuid(),:n,:e,:v,:c,'outbound','answered','mock',:p,:i,:u)"""),
                {"w": self.workspace_id, "n": UUID(number["id"]), "e": UUID(self.agent["id"]),
                 "v": UUID(self.agent["current_version_id"]), "c": UUID(contact["id"]),
                 "p": provider_call_id, "i": "optout-nopref-key-1", "u": UUID(self.uid)})
        payload = {"event_id": "evt-optout-1", "provider_call_id": provider_call_id,
                   "status": "completed", "opt_out": True}
        raw = json.dumps(payload).encode()
        sig = signature_for_test(self.workspace_id, raw, os.environ["TELEPHONY_CALLBACK_SECRET"])
        cb = self.client.post(self.base + "/telephony/provider/callbacks", content=raw,
                              headers={"Content-Type": "application/json", "X-Telephony-Signature": sig})
        self.assertEqual(cb.status_code, 200, cb.text)
        # Subsequent outbound attempt must be blocked (409)
        blocked = self.client.post(self.base + "/telephony/calls/outbound", json={
            "phone_number_id": number["id"], "employee_id": self.agent["id"],
            "contact_id": contact["id"], "idempotency_key": "after-optout-blocked-1"})
        self.assertEqual(blocked.status_code, 409, blocked.text)
        with self.admin.connect() as conn:
            pref = conn.execute(text("SELECT voice_consent, suppressed FROM contact_calling_preferences WHERE workspace_id=:w AND contact_id=:c"),
                                {"w": self.workspace_id, "c": UUID(contact["id"])}).one()
        self.assertEqual((pref.voice_consent, pref.suppressed), ("declined", True))

    def test_campaign_tag_selection_and_secret_not_reexposed(self):
        contact = self.create_contact("Tagged Contact")
        tag = self.client.post(self.base + "/crm/tags", json={"name": "FollowupSegment"})
        self.assertEqual(tag.status_code, 201, tag.text)
        link = self.client.post(self.base + "/crm/contact-tags", json={
            "contact_id": contact["id"], "tag_id": tag.json()["id"]})
        self.assertEqual(link.status_code, 201, link.text)
        number = self.register_number()
        self.verify_number_for_test(number)
        created = self.client.post(self.base + "/campaigns", json={
            "name": "Tag Segment Campaign", "purpose": "Tag selection test",
            "phone_number_id": number["id"], "employee_id": self.agent["id"],
            "employee_version_id": self.agent["current_version_id"],
            "tag_ids": [tag.json()["id"]], "timezone": "UTC", "instant_lead_enabled": True})
        self.assertEqual(created.status_code, 201, created.text)
        self.assertTrue(created.json().get("instant_lead_secret"))
        self.assertEqual(created.json()["recipient_counts"].get("queued"), 1)
        listed = self.client.get(self.base + "/campaigns")
        self.assertEqual(listed.status_code, 200, listed.text)
        match = [row for row in listed.json() if row["id"] == created.json()["id"]]
        self.assertEqual(len(match), 1)
        self.assertNotIn("instant_lead_secret", match[0])
        self.assertNotIn("webhook_secret_digest", match[0])

    def test_members_list_requires_permission_and_blocks_cross_tenant(self):
        owner_list = self.client.get(self.base + "/members")
        self.assertEqual(owner_list.status_code, 200, owner_list.text)
        self.assertTrue(any(m["user_id"] == str(self.uid) for m in owner_list.json()))
        other_base = self.workspace()
        viewer_id, viewer_creds = self.account()
        # Re-login as owner to grant Viewer membership
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/v1/auth/login", json=self.credentials).status_code, 200)
        self.assertEqual(self.client.put(self.base + f"/members/{viewer_id}",
            json={"role": "Viewer", "active": True, "branches": []}).status_code, 200)
        # Switch to Viewer session
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/v1/auth/login", json=viewer_creds).status_code, 200)
        self.assertEqual(self.client.get(self.base + "/members").status_code, 403)
        self.assertEqual(self.client.get(other_base + "/members").status_code, 403)


if __name__ == "__main__":
    unittest.main()
