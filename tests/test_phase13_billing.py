"""Phase 13 — Plans, subscriptions, wallets, immutable ledger, rate versions, and usage metering tests."""

import threading
import unittest
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

import test_phase2
from server.billing import record_usage_event, release_reservation, reserve_credits, settle_reservation
from server.database import scope


class Phase13BillingTests(test_phase2.Foundation):
    def make_platform_user(self, role="Platform Super Admin"):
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

    def test_plans_versioning_subscriptions_and_price_preservation(self):
        _, owner_creds = self.account()
        ws_path = self.workspace()
        ws_id = ws_path.rsplit("/", 1)[1]
        _, admin_creds = self.make_platform_user("Finance Admin")
        self.assertEqual(self.platform_login(admin_creds).status_code, 200)

        p1 = self.client.post("/api/platform/v1/finance/plans", json={
            "plan_key": "growth", "name": "Growth", "category": "growth",
            "currency": "INR", "monthly_price_minor": 499900, "annual_price_minor": 4999000,
            "included_credits": "500.0000", "trial_days": 14,
        })
        self.assertEqual(p1.status_code, 201, p1.text)
        self.assertEqual(p1.json()["version"], 1)

        # Assign v1 as TRIAL
        sub = self.client.put(f"/api/platform/v1/finance/subscriptions/{ws_id}", json={
            "plan_id": p1.json()["id"], "status": "TRIAL", "billing_cycle": "monthly", "reason": "Initial trial",
        })
        self.assertEqual(sub.status_code, 200, sub.text)
        self.assertEqual(sub.json()["agreed_price_minor"], 499900)

        # Create v2 with higher price — existing subscription must retain v1 price
        p2 = self.client.post("/api/platform/v1/finance/plans", json={
            "plan_key": "growth", "name": "Growth", "category": "growth",
            "currency": "INR", "monthly_price_minor": 699900, "annual_price_minor": 6999000,
            "included_credits": "500.0000", "trial_days": 7,
        })
        self.assertEqual(p2.status_code, 201, p2.text)
        self.assertEqual(p2.json()["version"], 2)

        # Check workspace sees v1 and agreed price 499900
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/v1/auth/login", json=owner_creds).status_code, 200)
        summary = self.client.get(f"{ws_path}/billing/summary")
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertEqual(summary.json()["payment_gateway"], "unavailable")
        self.assertEqual(summary.json()["subscription"]["plan_version"], 1)
        self.assertEqual(summary.json()["subscription"]["agreed_price_minor"], 499900)
        self.assertEqual(summary.json()["subscription"]["status"], "TRIAL")
        hist = self.client.get(f"{ws_path}/billing/subscription/history")
        self.assertEqual(len(hist.json()["items"]), 1)

    def test_wallet_idempotent_grants_reconciliation_and_no_fake_revenue(self):
        self.account()
        ws_id = self.workspace().rsplit("/", 1)[1]
        _, fin_creds = self.make_platform_user("Finance Admin")
        self.assertEqual(self.platform_login(fin_creds).status_code, 200)

        grant_body = {"entry_type": "promo_credit", "amount": "250.0000",
                      "reason": "Synthetic test credit", "idempotency_key": "grant-idem-001"}
        g1 = self.client.post(f"/api/platform/v1/finance/wallets/{ws_id}/grant", json=grant_body)
        self.assertEqual(g1.status_code, 200, g1.text)
        self.assertFalse(g1.json()["duplicate"])
        g2 = self.client.post(f"/api/platform/v1/finance/wallets/{ws_id}/grant", json=grant_body)
        self.assertEqual(g2.status_code, 200, g2.text)
        self.assertTrue(g2.json()["duplicate"])
        self.assertEqual(g2.json()["transaction_id"], g1.json()["transaction_id"])

        rec = self.client.get("/api/platform/v1/finance/reconciliation")
        self.assertEqual(rec.status_code, 200, rec.text)
        self.assertIsNone(rec.json()["recognized_revenue"])
        self.assertIsNone(rec.json()["settled_payments"])
        self.assertEqual(Decimal(rec.json()["promo_credits_granted"]), Decimal("250.0000"))

    def test_concurrent_reservations_release_settle_and_mock_usage(self):
        self.account()
        ws_id = UUID(self.workspace().rsplit("/", 1)[1])
        _, fin_creds = self.make_platform_user("Finance Admin")
        self.assertEqual(self.platform_login(fin_creds).status_code, 200)
        self.client.post(f"/api/platform/v1/finance/wallets/{ws_id}/grant", json={
            "entry_type": "credit_grant", "amount": "100.0000",
            "reason": "Reservation race fixture", "idempotency_key": "race-grant-1",
        })

        # Two independent DB sessions compete to reserve 80 credits out of 100
        outcomes = []
        lock = threading.Lock()
        barrier = threading.Barrier(2)

        def racer(idx):
            try:
                with Session(self.engine, expire_on_commit=False) as db, db.begin():
                    scope(db, "app.tenant_id", ws_id)
                    barrier.wait()
                    res = reserve_credits(db, ws_id, f"call-{idx}", Decimal("80.0000"), f"race-res-{idx}")
                    with lock:
                        outcomes.append(("ok", res["reservation_id"]))
            except HTTPException as exc:
                with lock:
                    outcomes.append(("denied", exc.status_code))

        t1 = threading.Thread(target=racer, args=(1,))
        t2 = threading.Thread(target=racer, args=(2,))
        t1.start(); t2.start(); t1.join(); t2.join()
        wins = [x for x in outcomes if x[0] == "ok"]
        denials = [x for x in outcomes if x[0] == "denied" and x[1] == 409]
        self.assertEqual(len(wins), 1, outcomes)
        self.assertEqual(len(denials), 1, outcomes)

        # Settle the winning reservation for 30 credits → 50 refunded
        win_id = UUID(wins[0][1])
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            scope(db, "app.tenant_id", ws_id)
            s1 = settle_reservation(db, ws_id, win_id, Decimal("30.0000"), "settle-win-1")
            self.assertEqual(Decimal(s1["settled_amount"]), Decimal("30.0000"))
            self.assertEqual(Decimal(s1["released"]), Decimal("50.0000"))
            # Duplicate settle must not double-charge
            s2 = settle_reservation(db, ws_id, win_id, Decimal("30.0000"), "settle-win-1")
            self.assertTrue(s2["duplicate"])

            # Failed call reservation release
            r2 = reserve_credits(db, ws_id, "call-fail", Decimal("20.0000"), "fail-res-1")
            rel = release_reservation(db, ws_id, UUID(r2["reservation_id"]), "fail-rel-1")
            self.assertEqual(rel["status"], "released")
            self.assertEqual(Decimal(rel["available_credits"]), Decimal("70.0000"))

            # Mock usage event must NEVER be billable or carry fake provider cost
            u_mock = record_usage_event(db, ws_id, "voice_minutes", Decimal("3.5000"),
                                        "minute", "mock", "usage-mock-1",
                                        billable=True, provider_cost_minor=999, provider_cost_currency="INR")
            self.assertFalse(u_mock["billable"])
            cost = db.scalar(text("SELECT provider_cost_minor FROM usage_events WHERE id=:i"),
                             {"i": UUID(u_mock["event_id"])})
            self.assertIsNone(cost)

    def test_billing_rls_and_role_permissions(self):
        self.account()
        ws1 = self.workspace().rsplit("/", 1)[1]
        _, analyst_creds = self.make_platform_user("Read-only Analyst")
        self.assertEqual(self.platform_login(analyst_creds).status_code, 200)
        self.assertEqual(self.client.get("/api/platform/v1/finance/plans").status_code, 200)
        self.assertEqual(self.client.get("/api/platform/v1/finance/reconciliation").status_code, 200)
        self.assertEqual(self.client.post(f"/api/platform/v1/finance/wallets/{ws1}/grant", json={
            "entry_type": "credit_grant", "amount": "10.0000", "reason": "denied", "idempotency_key": "denied-1",
        }).status_code, 403)

        # Verify forced RLS on all 6 Phase 13 tenant tables
        names = ["workspace_subscriptions", "subscription_history", "workspace_wallets",
                 "wallet_ledger", "wallet_reservations", "usage_events"]
        with self.admin.connect() as conn:
            rows = conn.execute(text("""
                SELECT relname, relrowsecurity, relforcerowsecurity
                FROM pg_class WHERE relnamespace='public'::regnamespace AND relname = ANY(:n)
            """), {"n": names}).all()
        self.assertEqual(len(rows), 6, rows)
        self.assertTrue(all(r.relrowsecurity and r.relforcerowsecurity for r in rows), rows)


if __name__ == "__main__":
    unittest.main()
