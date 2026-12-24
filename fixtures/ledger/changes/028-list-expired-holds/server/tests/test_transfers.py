import unittest
from unittest import mock

from helpers import Client, fund, make_account, make_config, make_conn
from larkspur.errors import Conflict, Invalid, NotFound
from larkspur.services import accounts, activity, fees, holds, transfers
from larkspur.store import journal as journal_store

ACTOR = "tomas@example.com"


class FeesTest(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()

    def test_seeded_plans(self):
        cases = [("standard", 5000, 155), ("standard", 1234, 61), ("standard", 1220, 61),
                 ("standard", 400, 50), ("reduced", 10000, 180), ("payout", 4000, 25),
                 ("standard", 20, 20)]
        for code, amount, fee in cases:
            with self.subTest(code=code, amount=amount):
                quote = fees.quote(self.conn, code, amount)
                self.assertEqual((quote["fee"], quote["net"]), (fee, amount - fee))

    def test_save_plan(self):
        data = {"label": "Spring fair", "flat": 0, "bps": 300, "min_fee": 10, "max_fee": 400}
        plan = fees.save_plan(self.conn, "spring", data, ACTOR)
        self.assertEqual(fees.compute(plan, 100_000), 400)
        self.assertEqual(fees.get_plan(self.conn, "spring"), plan)
        with self.assertRaises(Invalid) as caught:
            fees.save_plan(self.conn, "spring", {**data, "max_fee": 5}, ACTOR)
        self.assertEqual(caught.exception.field, "max_fee")

    def test_inactive_and_unknown_plan(self):
        data = {"label": "Old", "flat": 0, "bps": 0, "min_fee": 0, "active": False}
        fees.save_plan(self.conn, "reduced", data, ACTOR)
        with self.assertRaises(Conflict):
            fees.get_plan(self.conn, "reduced")
        with self.assertRaises(NotFound):
            fees.get_plan(self.conn, "winter")


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()
        self.config = make_config()
        self.buyer = make_account(self.conn, kind="buyer", name="Pebblewick Prints")
        self.seller = make_account(self.conn)
        fund(self.conn, self.buyer["id"], 10000)

    def available(self, account):
        return accounts.balances(self.conn, account)["available"]


class TransfersTest(LedgerCase):
    def transfer(self, amount, **data):
        data = {"from_account": self.buyer["id"], "to_account": self.seller["id"], **data}
        return transfers.create(self.conn, self.config, {"amount": amount, **data}, ACTOR)

    def test_fee_goes_to_the_marketplace(self):
        transfer = self.transfer(5000, memo="Order 1187")
        self.assertEqual((transfer["fee"], transfer["fee_plan"]), (155, "standard"))
        self.assertEqual(self.available(self.buyer), 5000)
        self.assertEqual(self.available(self.seller), 4845)
        self.assertEqual(journal_store.bal(self.conn, "sys_fees_eur"), 155)
        entry = journal_store.get_entry(self.conn, transfer["entry_id"])
        self.assertEqual((entry["kind"], entry["ref"]), ("transfer", transfer["id"]))

    def test_no_fee(self):
        self.assertEqual(self.transfer(5000, fee_plan="")["fee"], 0)
        refund = self.transfer(100, from_account=self.seller["id"], to_account=self.buyer["id"])
        self.assertEqual((refund["fee"], refund["fee_plan"]), (0, None))

    def test_reverse(self):
        transfer = self.transfer(5000)
        reversed_ = transfers.reverse(self.conn, transfer["id"], ACTOR)
        self.assertEqual(reversed_["status"], "reversed")
        self.assertEqual(self.available(self.buyer), 10000)
        self.assertEqual(self.available(self.seller), 0)
        self.assertEqual(journal_store.bal(self.conn, "sys_fees_eur"), 0)
        with self.assertRaises(Conflict):
            transfers.reverse(self.conn, transfer["id"], ACTOR)

    def test_insufficient_funds(self):
        with self.assertRaises(Conflict) as caught:
            self.transfer(10001)
        self.assertEqual(caught.exception.code, "insufficient_funds")

    def test_accounts_must_fit(self):
        crowns = make_account(self.conn, currency="CZK", name="Dílna U Jeřábu")
        for target in (crowns, self.buyer):
            with self.assertRaises(Invalid) as caught:
                self.transfer(100, to_account=target["id"])
            self.assertEqual(caught.exception.field, "to_account")


class HoldsTest(LedgerCase):
    def place(self, amount=4000, **data):
        data = {"account_id": self.buyer["id"], "amount": amount, "reason": "Dispute", **data}
        return holds.place(self.conn, self.config, data, ACTOR)

    def extend(self, hold, **data):
        return holds.extend(self.conn, self.config, hold["id"], data, ACTOR)

    def test_hold_lowers_the_available_balance(self):
        hold = self.place()
        self.assertEqual(
            accounts.balances(self.conn, self.buyer),
            {"ledger": 10000, "held": 4000, "available": 6000},
        )
        with self.assertRaises(Conflict):
            self.place(6001)
        self.assertEqual(holds.release(self.conn, hold["id"], ACTOR)["status"], "released")
        self.assertEqual(self.available(self.buyer), 10000)
        with self.assertRaises(Conflict):
            holds.release(self.conn, hold["id"], ACTOR)

    def test_capture_books_a_transfer(self):
        hold = self.place()
        captured = holds.capture(self.conn, hold["id"], self.seller["id"], ACTOR)
        self.assertEqual(captured["status"], "captured")
        self.assertIsNotNone(captured["closed_at"])
        self.assertEqual(self.available(self.buyer), 6000)
        self.assertEqual(self.available(self.seller), 4000)
        entries, _ = journal_store.entries(self.conn, kind="transfer")
        self.assertEqual(entries[0]["ref"], hold["id"])

    def test_days(self):
        with mock.patch("larkspur.util.now", return_value="2025-03-31T10:00:00Z"):
            self.assertEqual(self.place(100)["expires_on"], "2025-04-07")
            self.assertEqual(self.place(100, days=1)["expires_on"], "2025-04-01")
        with self.assertRaises(Invalid):
            self.place(100, days=31)

    def test_extend(self):
        with mock.patch("larkspur.util.now", return_value="2025-03-31T10:00:00Z"):
            hold = self.place()
        with mock.patch("larkspur.util.now", return_value="2025-04-04T10:00:00Z"):
            extended = self.extend(hold, days=7)
        self.assertEqual(extended, {**hold, "expires_on": "2025-04-14"})
        self.assertEqual(self.available(self.buyer), 6000)
        rows, _ = activity.recent(self.conn, subject_id=hold["id"])
        self.assertEqual(rows[0]["action"], "hold.extended")
        self.assertEqual(rows[0]["detail"], {"old": "2025-04-07", "new": "2025-04-14"})

    def test_extend_counts_the_limit_from_today(self):
        with mock.patch("larkspur.util.now", return_value="2025-03-31T10:00:00Z"):
            hold = self.place(days=20)
            for data in ({"days": 11}, {"days": 10**12}, {"days": 0}, {}):
                with self.subTest(data), self.assertRaises(Invalid) as caught:
                    self.extend(hold, **data)
                self.assertEqual(caught.exception.field, "days")
            self.assertEqual(self.extend(hold, days=10)["expires_on"], "2025-04-30")

    def test_only_active_holds_are_extended(self):
        hold = self.place()
        holds.release(self.conn, hold["id"], ACTOR)
        with self.assertRaises(Conflict):
            self.extend(hold, days=7)

    def test_expiry(self):
        with mock.patch("larkspur.util.now", return_value="2025-03-31T10:00:00Z"):
            self.place()
        self.assertEqual(holds.expire_due(self.conn, "2025-04-07", ACTOR), [])
        [expired] = holds.expire_due(self.conn, "2025-04-08", ACTOR)
        self.assertEqual((expired["account_name"], expired["amount"], expired["currency"]),
                         ("Pebblewick Prints", 4000, "EUR"))
        self.assertEqual(expired["status"], "expired")
        self.assertEqual(self.available(self.buyer), 10000)


class ActivityTest(LedgerCase):
    def test_rows_are_filtered_and_decoded(self):
        activity.record(self.conn, ACTOR, "hold.placed", "hold", "hold_1", reason="Spor č. 7")
        activity.record(self.conn, "cli", "hold.expired", "hold", "hold_1")
        rows, total = activity.recent(self.conn, subject_type="hold", subject_id="hold_1")
        self.assertEqual((total, rows[0]["action"]), (2, "hold.expired"))
        self.assertEqual(rows[1]["detail"], {"reason": "Spor č. 7"})
        self.assertEqual(activity.recent(self.conn, actor="cli")[1], 1)


class TransferRoutesTest(unittest.TestCase):
    def test_transfer_shows_up_in_the_activity_log(self):
        client = Client("approver")
        buyer, seller = make_account(client.conn, kind="buyer"), make_account(client.conn)
        fund(client.conn, buyer["id"], 5000)
        body = {"from_account": buyer["id"], "to_account": seller["id"], "amount": 1234}
        status, transfer = client.as_role("clerk").post("/api/transfers", body)
        self.assertEqual((status, transfer["fee"]), (201, 61))
        self.assertEqual(client.get("/api/transfers", account_id=seller["id"])[1]["total"], 1)
        _, log = client.get("/api/activity", subject_id=transfer["id"])
        self.assertEqual(log["items"][0]["actor"], "clerk@example.com")
        self.assertEqual(client.as_role("clerk").get("/api/activity")[0], 403)

    def test_extend_hold_route(self):
        clerk = Client("clerk")
        seller = make_account(clerk.conn)
        fund(clerk.conn, seller["id"], 24000)
        body = {"account_id": seller["id"], "amount": 24000, "reason": "Broken in transit"}
        _, hold = clerk.post("/api/holds", body)
        path = f"/api/holds/{hold['id']}/extend"
        status, extended = clerk.post(path, {"days": 7})
        self.assertEqual((status, extended["status"]), (200, "active"))
        self.assertGreater(extended["expires_on"], hold["expires_on"])
        self.assertEqual(clerk.as_role("viewer").post(path, {"days": 7})[0], 403)

    def test_fee_plan_routes(self):
        client = Client()
        _, quote = client.get("/api/fees/reduced/quote", amount=10000)
        self.assertEqual(quote, {"plan": "reduced", "amount": 10000, "fee": 180, "net": 9820})
        plan = {"label": "Bank payout", "flat": 40, "bps": 0, "min_fee": 0, "max_fee": None}
        self.assertEqual(client.put("/api/fees/payout", plan)[1]["flat"], 40)
        _, plans = client.get("/api/fees")
        self.assertEqual([p["code"] for p in plans["items"]], ["payout", "reduced", "standard"])
        self.assertIs(plans["items"][0]["active"], True)


if __name__ == "__main__":
    unittest.main()
