"""Exercise the CRM as voice_runtime on the Phase 2 disposable PostgreSQL cluster."""

import json
import os
import subprocess
import sys
import unittest
from uuid import UUID, uuid4

import test_phase2
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from server.crm_models import MODELS
from server.database import scope


class CRMTests(test_phase2.Foundation):
    def setUp(self):
        self.uid, self.owner = self.account()
        self.base = self.workspace() + "/crm"

    def post(self, collection, **body):
        response = self.client.post(self.base + "/" + collection, json=body)
        self.assertEqual(response.status_code, 201, (collection, response.text))
        return response.json()["id"]

    def seed(self):
        c = self.client
        ids = {}
        ids["companies"] = company = self.post("companies", name="Enterprise")
        ids["contacts"] = contact = self.post("contacts", name="Test", company_id=company,
                                             email="User@example.com", phone="+91 (12345) 67890")
        ids["leads"] = self.post("leads", name="Lead", contact_id=contact)
        ids["pipelines"] = pipeline = self.post("pipelines", name="Main")
        ids["stages"] = stage = self.post("stages", name="New", position=0, pipeline_id=pipeline)
        ids["deals"] = deal = self.post("deals", name="Deal", contact_id=contact, pipeline_id=pipeline,
                                       stage_id=stage, value="123.45", currency="INR", assignee_id=self.uid)
        ids["tags"] = self.post("tags", name="Priority")
        ids["contact-tags"] = self.post("contact-tags", contact_id=contact, tag_id=ids["tags"])
        ids["notes"] = self.post("notes", contact_id=contact, body="Synthetic note")
        for kind in ("tasks", "follow-ups"):
            ids[kind] = self.post(kind, contact_id=contact, name="Check", due_at="2030-04-25T10:00:00Z")
        ids["objects"] = obj = self.post("objects", key="vehicle", name="Vehicle", plural="Vehicles")
        ids["fields"] = self.post("fields", entity="vehicle", key="year", label="Year", kind="integer")
        ids["records"] = self.post("records", object_id=obj, name="Van", contact_id=contact, custom={"year":2020})
        ids["sources"] = self.post("sources", kind="call", contact_id=contact, external_id=str(uuid4()))
        timeline = c.get(self.base + "/contacts/" + contact + "/timeline").json()
        self.assertTrue({"stage_change","ownership_change","call","note","task","followup"} <= {t["kind"] for t in timeline})
        self.assertNotIn("Synthetic note", str(timeline))
        ids["activities"] = timeline[0]["id"]
        self.assertEqual(c.patch(self.base+"/terminology", json={"contacts":"Clients"}).status_code, 200)
        return ids

    def test_crm_isolation(self):
        first = self.base
        ids = self.seed()
        self.base = self.workspace() + "/crm"
        second = self.base
        local = self.seed()
        for kind, row in ids.items():
            with self.subTest(collection=kind):
                path = second + "/" + kind + "/" + row
                self.assertEqual(self.client.get(path).status_code, 404)
                self.assertNotIn(row, self.client.get(second+"/"+kind).text)
                if kind != "activities":
                    self.assertEqual(self.client.patch(path, json={"name":"Other"}).status_code, 404)
                if kind not in {"activities", "sources"}:
                    self.assertEqual(self.client.delete(path).status_code, 404)
        for kind, body in [
            ("notes", {"contact_id":ids["contacts"],"body":"test"}),
            ("contact-tags",{"contact_id":local["contacts"],"tag_id":ids["tags"]}),
            ("records",{"name":"test","object_id":ids["objects"]}),
            ("records",{"name":"test","object_id":local["objects"],"deal_id":ids["deals"]}),
        ]:
            self.assertEqual(self.client.post(second+"/"+kind, json=body).status_code,404)
        self.assertEqual(self.client.get(second+"/contacts/"+ids["contacts"]+"/timeline").status_code,404)
        self.assertEqual(self.client.patch(second+"/deals/"+local["deals"],json={"stage_id":ids["stages"]}).status_code,404)
        self.assertEqual(self.client.post(second+"/contacts",json={"name":"A","workspace_id":first.split("/")[-2]}).status_code,422)
        self.assertEqual(self.client.patch(second+"/contacts/"+local["contacts"],json={"name":"New"}).status_code,200)
        self.assertEqual(len(self.client.get(second+"/contacts?q=new&limit=1&sort=name").json()),1)
        self.assertEqual(self.client.delete(second+"/contacts/"+local["contacts"]).status_code,200)
        self.assertEqual(self.client.get(second+"/contacts").json(),[])
        self.assertEqual(len(self.client.get(second+"/contacts?archived=true").json()),1)

    def test_crm_rls_every_table(self):
        self.seed()
        a = UUID(self.base.split("/")[-2])
        self.base = self.workspace() + "/crm"
        self.seed()
        b = UUID(self.base.split("/")[-2])
        for model in MODELS.values():
            table = model.__tablename__
            with self.subTest(table=table):
                with self.engine.begin() as conn:
                    self.assertTrue(conn.scalar(text("SELECT row_security_active(CAST(:t AS regclass))"), {"t":table}))
                    self.assertFalse(conn.scalar(text("SELECT has_table_privilege(current_user,:t,'DELETE')"), {"t":table}))
                    scope(conn,"app.tenant_id",b)
                    row = conn.execute(select(model.__table__)).mappings().first()
                    self.assertIsNotNone(row)
                # Temporarily grant DML in this throwaway cluster to test RLS independently of grants.
                grants = "DELETE, UPDATE" if table == "crm_activities" else "DELETE"
                with self.admin.begin() as conn:
                    conn.execute(text(f"GRANT {grants} ON {table} TO voice_runtime"))
                try:
                    with self.engine.begin() as conn:
                        self.assertIsNone(conn.scalar(select(model.id)))
                        scope(conn,"app.tenant_id",a)
                        self.assertTrue(conn.scalar(select(model.id)))
                        self.assertIsNone(conn.scalar(select(model.id).where(model.workspace_id == b)))
                        for statement in (model.__table__.update().values(archived=True), model.__table__.delete()):
                            self.assertEqual(conn.execute(statement.where(model.workspace_id == b)).rowcount,0)
                    with self.assertRaises(DBAPIError) as denied, self.engine.begin() as conn:
                        scope(conn,"app.tenant_id",a)
                        conn.execute(model.__table__.insert().values({**row,"id":uuid4()}))
                    self.assertEqual(denied.exception.orig.sqlstate,"42501")
                finally:
                    with self.admin.begin() as conn:
                        conn.execute(text(f"REVOKE {grants} ON {table} FROM voice_runtime"))

    def test_fields_and_objects(self):
        c = self.client
        self.assertEqual(c.post(self.base+"/objects",json={"key":"bad key","name":"Test","plural":"Tests"}).status_code,422)
        self.assertEqual(c.post(self.base+"/fields",json={"key":"x","kind":"text","label":"X","entity":"missing"}).status_code,422)
        cases = [
            ("text","Short","excess",{"rules":{"max_length":5}}),
            ("long_text","Text",5,{}), ("integer",1,True,{}),
            ("decimal","2.50",11,{"rules":{"maximum":10}}),
            ("currency",{"amount":"10.40","currency":"INR"},"10",{}),
            ("boolean",True,"true",{}), ("date","2030-03-03","today",{}),
            ("datetime","2030-03-03T10:00:00Z","2030-03-03",{}),
            ("single_select","A","B",{"choices":["A"]}),
            ("multi_select",["A"],["A","B"],{"choices":["A"]}),
            ("phone","+91 1234567890","test",{}), ("email","test@example.com","test",{}),
            ("url","https://example.com","ftp://example.com",{}),
        ]
        good = {}
        for kind, valid, invalid, rules in cases:
            self.post("fields",entity="contacts",key=kind,label=kind,kind=kind,required=True,**rules)
            good[kind] = valid
        self.post("contacts",name="Valid",custom=good)
        for kind, valid, invalid, rules in cases:
            response=c.post(self.base+"/contacts",json={"name":"Invalid","custom":{**good,kind:invalid}})
            self.assertEqual(response.status_code,422,kind)
        self.assertEqual(c.post(self.base+"/contacts",json={"name":"Missing"}).status_code,422)
        elsewhere=self.workspace()+"/crm"
        self.assertEqual(c.post(elsewhere+"/contacts",json={"name":"Wrong","custom":good}).status_code,422)

    def test_defaults_and_required_csv(self):
        c = self.client
        path = self.base + "/pipelines/defaults"
        created = c.post(path).json()
        self.assertTrue(created["created"])
        pipeline = created["pipeline"]["id"]
        self.assertEqual(c.patch(self.base + "/pipelines/" + pipeline, json={"name":"Custom"}).status_code, 200)
        second = c.post(path).json()
        self.assertFalse(second["created"])
        self.assertEqual(second["pipeline"]["name"], "Custom")
        self.assertEqual(len(c.get(self.base + "/stages").json()), 3)
        self.post("fields", entity="contacts", key="score", label="Score", kind="integer", required=True)
        data = {"mapping":{"op":"action","customer":"name","score":"custom.score"},
                "csv_text":"op,customer,score\ncreate,Test,5", "dry_run":False}
        self.assertTrue(c.post(self.base + "/contacts/import", json=data).json()["committed"])
        self.assertEqual(c.get(self.base + "/contacts").json()[0]["custom"], {"score":5})

    def test_pipeline_history(self):
        ids=self.seed()
        c=self.client
        path=self.base+"/deals/"+ids["deals"]
        other=self.post("pipelines",name="Other")
        invalid=self.post("stages",pipeline_id=other,name="New",position=0)
        self.assertEqual(c.patch(path,json={"stage_id":invalid}).status_code,422)
        self.assertEqual(c.patch(path,json={"assignee_id":str(uuid4())}).status_code,422)
        lost=self.post("stages",pipeline_id=ids["pipelines"],name="Lost",position=3,category="lost")
        self.assertEqual(c.patch(path,json={"stage_id":lost}).status_code,422)
        self.assertEqual(c.patch(path,json={"stage_id":lost,"lost_reason":"Cancelled"}).status_code,200)
        self.assertEqual(c.delete(self.base+"/stages/"+lost).status_code,409)
        timeline=c.get(self.base+"/contacts/"+ids["contacts"]+"/timeline").json()
        self.assertEqual(timeline[0]["previous_stage_id"],ids["stages"])
        self.assertEqual(timeline[0]["stage_id"],lost)

    def test_branches_roles_csv(self):
        c=self.client
        wid=self.base[:-4]
        branch=c.post(wid+"/branches",json={"name":"Restricted"}).json()["id"]
        restricted=self.post("contacts",name="Hidden",branch_id=branch,email="private@example.com")
        self.post("contacts",name="Shared",phone="+91 12345 67890")
        self.assertEqual(len(c.post(self.base+"/contacts/duplicates",json={"phone":"911234567890"}).json()["possible_matches"]),1)
        body={"csv_text":"op,customer,address\ncreate,A,a@example.com\ncreate,B,A@example.com",
              "mapping":{"op":"action","customer":"name","address":"email"}}
        path=self.base+"/contacts/import"
        preview=c.post(path,json=body).json()
        self.assertFalse(preview["committed"])
        self.assertTrue(preview["rows"][1]["possible_matches"])
        self.assertEqual(len(c.get(self.base+"/contacts").json()),2)
        bad=c.post(path,json={**body,"dry_run":False,"csv_text":body["csv_text"]+"\ncreate,C,bad"}).json()
        self.assertIn("error",bad["rows"][2])
        self.assertEqual(len(c.get(self.base+"/contacts").json()),2)
        self.assertTrue(c.post(path,json={**body,"dry_run":False}).json()["committed"])
        update={"csv_text":f"op,id,name\nupdate,{restricted},Updated","mapping":{"op":"action","id":"id","name":"name"},"dry_run":False}
        self.assertTrue(c.post(path,json=update).json()["committed"])
        self.assertIn("Updated",c.get(self.base+"/contacts/export").text)
        self.assertEqual(len(c.get(self.base+"/contacts/export?limit=1").text.splitlines()),2)
        uid, account=self.account()
        self.assertEqual(c.get(self.base+"/contacts").status_code,403)
        c.post("/api/v1/auth/login",json=self.owner)
        c.put(wid+"/members/"+uid,json={"role":"Viewer","active":True})
        c.post("/api/v1/auth/login",json=account)
        self.assertEqual(c.get(self.base+"/contacts/"+restricted).status_code,404)
        self.assertEqual(len(c.get(self.base+"/contacts").json()),3)
        self.assertEqual(c.post(self.base+"/contacts/duplicates",json={"email":"private@example.com"}).json()["possible_matches"],[])
        self.assertEqual(c.get(self.base+"/contacts/export").status_code,403)
        self.assertEqual(c.post(self.base+"/contacts",json={"name":"Denied"}).status_code,403)
        self.assertEqual(c.post(path,json=body).status_code,403)
        self.assertEqual(c.patch(self.base+"/terminology",json={"contacts":"Patients"}).status_code,403)

    def test_industries(self):
        examples=json.loads((test_phase2.ROOT/"config/crm_examples.json").read_text())
        self.assertEqual(len(examples),4)
        for industry, example in examples.items():
            self.base=self.workspace()+"/crm"
            path=self.base+"/terminology"
            self.assertEqual(self.client.get(path).json()["contacts"],"Contacts")
            self.assertEqual(self.client.patch(path,json=example["terminology"]).json()["contacts"],example["terminology"]["contacts"])
            obj=self.post("objects",**example["object"])
            self.post("fields",**example["field"])
            self.post("records",object_id=obj,name=industry,custom={"detail":"Sample"})
            pipeline=self.post("pipelines",**example["pipeline"])
            for stage in reversed(example["stages"]):
                self.post("stages",pipeline_id=pipeline,**stage)
            self.assertEqual([s["position"] for s in self.client.get(self.base+"/stages").json()],[0,1,2,3])

    def test_phase41_filters_aggregates_and_relationship_timelines(self):
        ids = self.seed()
        lead_path = self.base + "/leads/" + ids["leads"]
        lead = self.client.get(lead_path).json()
        self.assertEqual(lead["priority"], "normal")
        updated = self.client.patch(lead_path, json={"priority":"high", "assignee_id":self.uid})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["priority"], "high")
        self.assertEqual(len(self.client.get(self.base+"/leads?assignee_id="+self.uid).json()), 1)
        self.assertEqual(len(self.client.get(self.base+"/contacts?tag_id="+ids["tags"]).json()), 1)
        self.assertEqual(self.client.get(self.base+"/contacts?tag_id="+str(uuid4())).status_code, 404)
        stats = self.client.get(self.base+"/overview")
        self.assertEqual(stats.status_code, 200, stats.text)
        self.assertEqual((stats.json()["contacts"], stats.json()["open_leads"], stats.json()["active_deals"], stats.json()["open_tasks"]), (1,1,1,1))
        self.assertEqual(stats.json()["pipeline_summary"][0]["deal_count"], 1)
        for kind, row_id in (("contacts",ids["contacts"]),("companies",ids["companies"]),
                             ("leads",ids["leads"]),("deals",ids["deals"])):
            response=self.client.get(f"{self.base}/{kind}/{row_id}/timeline")
            self.assertEqual(response.status_code,200,(kind,response.text))
            self.assertTrue(response.json(),kind)
        self.assertTrue(any(row["kind"]=="lead_created" for row in self.client.get(
            f"{self.base}/leads/{ids['leads']}/timeline").json()))

        workspace = self.base.rsplit("/crm",1)[0]
        branch = self.client.post(workspace+"/branches",json={"name":"Scoped overview"}).json()["id"]
        self.post("contacts",name="Branch contact",branch_id=branch)
        branch_stats = self.client.get(self.base+"/overview?branch_id="+branch)
        self.assertEqual(branch_stats.status_code,200,branch_stats.text)
        self.assertEqual(branch_stats.json()["contacts"],1)
        self.assertEqual(self.client.get(self.base+"/overview?branch_id="+str(uuid4())).status_code,404)

        viewer_id, viewer = self.account()
        self.client.post("/api/v1/auth/login",json=self.owner)
        self.assertEqual(self.client.put(workspace+"/members/"+viewer_id,json={
            "role":"Viewer","active":True,"branches":[branch]}).status_code,200)
        self.client.post("/api/v1/auth/login",json=viewer)
        self.assertEqual(self.client.patch(lead_path,json={"priority":"urgent"}).status_code,403)
        self.assertEqual(self.client.get(self.base+"/contacts/export").status_code,403)
        self.assertEqual(self.client.get(workspace+"/members/assignable").status_code,403)

        foreign_id, foreign = self.account()
        foreign_base = self.workspace() + "/crm"
        foreign_contact = self.client.post(foreign_base+"/contacts",json={"name":"Synthetic foreign contact","email":"cross-tenant@example.com"}).json()["id"]
        foreign_company = self.client.post(foreign_base+"/companies",json={"name":"Synthetic foreign company"}).json()["id"]
        foreign_lead = self.client.post(foreign_base+"/leads",json={"name":"Synthetic foreign lead","contact_id":foreign_contact}).json()["id"]
        foreign_tag = self.client.post(foreign_base+"/tags",json={"name":"Foreign tag"}).json()["id"]
        self.client.post("/api/v1/auth/login",json=self.owner)
        self.assertEqual(self.client.get(self.base+"/contacts?tag_id="+foreign_tag).status_code,404)
        self.assertEqual(self.client.get(self.base+"/leads?assignee_id="+foreign_id).status_code,404)
        self.assertEqual(self.client.get(self.base+"/contacts/"+foreign_contact+"/timeline").status_code,404)
        self.assertEqual(self.client.get(self.base+"/companies/"+foreign_company+"/timeline").status_code,404)
        self.assertEqual(self.client.get(self.base+"/leads/"+foreign_lead+"/timeline").status_code,404)
        self.assertEqual(self.client.post(self.base+"/contacts/duplicates",json={
            "email":"cross-tenant@example.com"}).json()["possible_matches"],[])

    def test_user_panel_branch_and_assignment_directory(self):
        owner_id, owner = self.account()
        workspace = self.workspace()
        branch_id = self.client.post(workspace + "/branches", json={"name":"Visible branch"}).json()["id"]
        member_id, member = self.account()
        self.client.post("/api/v1/auth/login", json=owner)
        self.assertEqual(self.client.get(workspace + "/branches").json(), [{"id":branch_id,"name":"Visible branch"}])
        self.assertEqual(self.client.put(workspace + "/members/" + member_id,
                          json={"role":"Manager","active":True,"branches":[branch_id]}).status_code, 200)
        assignable = self.client.get(workspace + "/members/assignable")
        self.assertEqual(assignable.status_code, 200, assignable.text)
        self.assertEqual({row["id"] for row in assignable.json()}, {owner_id, member_id})
        self.client.post("/api/v1/auth/login", json=member)
        self.assertEqual(self.client.get(workspace + "/branches").json(), [{"id":branch_id,"name":"Visible branch"}])
        self.assertEqual(self.client.get(workspace + "/members/assignable").status_code, 200)

    def test_reversible_migration(self):
        # Use a separate fresh database on the same disposable cluster.
        import psycopg
        from sqlalchemy.engine import make_url
        admin=os.environ["MIGRATION_DATABASE_URL"]
        with psycopg.connect(admin,autocommit=True) as conn:
            conn.execute("CREATE DATABASE migration_check")
        url=make_url(admin).set(database="migration_check").render_as_string(hide_password=False)
        def migrate(direction, revision):
            subprocess.run([sys.executable,"-m","alembic",direction,revision],cwd=test_phase2.ROOT,
                           env={**os.environ,"MIGRATION_DATABASE_URL":url},check=True)
        migrate("upgrade","0001")
        uid=uuid4()
        with psycopg.connect(url) as conn:
            conn.execute("INSERT INTO workspaces VALUES (%s,'Fixture',true)",(uid,))
        migrate("upgrade","head")
        migrate("downgrade","0001")
        with psycopg.connect(url) as conn:
            self.assertEqual(conn.execute("SELECT id FROM workspaces").fetchone()[0],uid)
            self.assertIsNone(conn.execute("SELECT to_regclass('crm_contacts')").fetchone()[0])
        migrate("upgrade","head")


if __name__ == "__main__":
    unittest.main(verbosity=2)
