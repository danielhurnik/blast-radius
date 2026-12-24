import json
import unittest
from unittest import mock

import helpers

from larkspur import db
from larkspur.errors import Conflict, Forbidden, Invalid
from larkspur.jobs import registry
from larkspur.services import accounts, batches, fx, notify, payouts, webhooks
from larkspur.store import accounts as account_store
from larkspur.store import payouts as payout_store
from larkspur.store import webhooks as webhook_store

CLERK = "clerk@example.com"


class ConversionTest(unittest.TestCase):
    def setUp(self):
        self.conn = helpers.make_conn()

    def test_converts_between_currencies(self):
        self.assertEqual(fx.convert(3975, 1.0842, "EUR", "USD"), 4310)
        self.assertEqual(fx.convert(19975, 25.215, "EUR", "CZK"), 503670)
        self.assertEqual(fx.convert(9975, 161.35, "EUR", "JPY"), 16095)

    def test_exact_halves_go_up(self):
        self.assertEqual(fx.convert(13000, 1.0825, "EUR", "USD"), 14073)
        self.assertEqual(fx.convert(-13000, 1.0825, "EUR", "USD"), -14073)
        # as floats, 100 * 1.005 is 100.49999999999999
        self.assertEqual(fx.convert(100, 1.005, "EUR", "USD"), 101)

    def test_cross_and_inverse_rates_go_through_eur(self):
        helpers.set_rates(self.conn, USD="1.0842", CZK="25.215")
        self.assertEqual(fx.get_rate(self.conn, "EUR", "USD", "2025-01-02"), 1.0842)
        self.assertAlmostEqual(fx.get_rate(self.conn, "CZK", "EUR", "2025-01-02"), 0.0396589, 6)
        self.assertAlmostEqual(fx.get_rate(self.conn, "USD", "CZK", "2025-01-02"), 23.2568, 4)
        self.assertEqual(fx.get_rate(self.conn, "CZK", "CZK", "2025-01-02"), 1.0)

    def test_uses_the_last_rate_before_the_day(self):
        helpers.set_rates(self.conn, day="2025-01-02", USD="1.0842")
        helpers.set_rates(self.conn, day="2025-01-09", USD="1.0911")
        self.assertEqual(fx.get_rate(self.conn, "EUR", "USD", "2025-01-08"), 1.0842)
        with self.assertRaises(Conflict) as caught:
            fx.get_rate(self.conn, "EUR", "USD", "2025-01-01")
        self.assertEqual(caught.exception.code, "rate_missing")

    def test_import_replaces_the_day(self):
        helpers.set_rates(self.conn, USD="1.0842")
        text = "day;currency;rate\n2025-01-02;usd;1.0850\n2025-01-02;CZK;25.215\n"
        self.assertEqual(fx.import_csv(self.conn, text, "cli"), 2)
        self.assertEqual([r["rate"] for r in fx.latest(self.conn)], ["25.215", "1.0850"])
        for bad in ("2025-01-02;USD", "2 January;USD;1.08", "2025-01-02;USD;-1"):
            with self.subTest(bad), self.assertRaises(Invalid):
                fx.import_csv(self.conn, bad, "cli")

    def test_correcting_one_rate_keeps_the_others(self):
        helpers.set_rates(self.conn, day="2025-01-01", USD="1.0800", CZK="25.100")
        helpers.set_rates(self.conn, day="2025-01-02", USD="10.842", CZK="25.215")
        saved = fx.save_rates(self.conn, "2025-01-02", {"USD": "1.0842"}, CLERK)
        self.assertEqual({r["quote"]: r["rate"] for r in saved}, {"USD": "1.0842", "CZK": "25.215"})
        self.assertEqual(fx.get_rate(self.conn, "EUR", "CZK", "2025-01-02"), 25.215)
        fx.import_csv(self.conn, "2025-01-02;CZK;25.220", "cli")
        self.assertEqual([r["rate"] for r in fx.latest(self.conn)], ["25.220", "1.0842"])
        self.assertEqual(fx.get_rate(self.conn, "EUR", "USD", "2025-01-01"), 1.08)


class PayoutTest(unittest.TestCase):
    def setUp(self):
        self.conn = helpers.make_conn()
        self.config = helpers.make_config(payouts__minimum=1000)
        self.imogen = helpers.make_user(self.conn, "approver", "imogen@example.com")
        self.seller = helpers.make_account(self.conn)
        helpers.fund(self.conn, self.seller["id"], 1_000_000)
        helpers.set_rates(self.conn, USD="1.0842", CZK="25.215")

    def request(self, amount=4000, **extra):
        data = {
            "account_id": self.seller["id"],
            "amount": amount,
            "beneficiary": "Žofie Křemenová",
            "bank_account": "CZ00 0000 0000 0000 0000 1234",
            **extra,
        }
        return payouts.request(self.conn, self.config, data, CLERK)

    def approved(self, **kwargs):
        payout = self.request(**kwargs)
        return payouts.approve(self.conn, self.config, payout["id"], self.imogen)

    def balance(self, account):
        return accounts.balances(self.conn, account)["ledger"]

    def system(self, kind, currency="EUR"):
        return self.balance(account_store.system(self.conn, kind, currency))

    def test_quote(self):
        same = payouts.quote(self.conn, self.config, self.seller, 4000, "EUR")
        self.assertEqual((same["fee"], same["payout_amount"], same["rate"]), (25, 3975, None))
        usd = payouts.quote(self.conn, self.config, self.seller, 4000, "USD")
        self.assertEqual((usd["margin"], usd["payout_amount"], usd["rate"]), (22, 4288, "1.0842"))
        czk = payouts.quote(self.conn, self.config, self.seller, 20000, "CZK")
        self.assertEqual((czk["margin"], czk["payout_amount"]), (2518, 501152))

    def test_half_a_cent_is_not_lost(self):
        helpers.set_rates(self.conn, day="2025-01-03", USD="1.0825", GBP="0.8")
        cases = [(13025, "USD", 70, 14003), (25025, "USD", 135, 26928), (15025, "USD", 81, 16157),
                 (5150, "GBP", 21, 4079)]
        for amount, target, margin, payout_amount in cases:
            with self.subTest(amount=amount):
                figures = payouts.quote(self.conn, self.config, self.seller, amount, target)
                self.assertEqual(figures["margin"], margin)
                self.assertEqual(figures["payout_amount"], payout_amount)

    def test_request_checks(self):
        with self.assertRaises(Invalid) as caught:
            self.request(amount=999)
        self.assertEqual(caught.exception.code, "below_minimum")
        with self.assertRaises(Conflict) as caught:
            self.request(amount=1_000_001)
        self.assertEqual(caught.exception.code, "insufficient_funds")
        buyer = helpers.make_account(self.conn, kind="buyer", name="Tomáš Vlnovský")
        with self.assertRaises(Invalid):
            self.request(account_id=buyer["id"])

    def test_converted_payout_from_request_to_paid(self):
        payout = self.request(target_currency="USD")
        self.assertRegex(payout["reference"], r"^LK\d{8}$")
        self.assertEqual(self.balance(self.seller), 1_000_000)
        payouts.approve(self.conn, self.config, payout["id"], self.imogen)
        self.assertEqual(self.balance(self.seller), 996_000)
        self.assertEqual(self.system("clearing", "USD"), 4288)
        self.assertEqual(self.system("fees", "USD"), 22)
        self.assertEqual(self.system("fx", "EUR"), 3975)

        batch = batches.build(self.conn, "USD", "2025-01-03", CLERK)
        batches.send(self.conn, batch["id"], CLERK)
        payouts.mark_paid(self.conn, payout["id"], CLERK)
        batches.settle_if_done(self.conn, batch["id"], CLERK)
        self.assertEqual(self.system("clearing", "USD"), 0)
        self.assertEqual(self.system("cash", "USD"), -4288)
        self.assertEqual(payout_store.get(self.conn, payout["id"])["status"], "paid")
        self.assertEqual(payout_store.get_batch(self.conn, batch["id"])["status"], "settled")

    def test_large_payout_needs_a_second_person(self):
        payout = self.request(amount=500_000)
        with self.assertRaises(Forbidden) as caught:
            payouts.approve(self.conn, self.config, payout["id"], {"email": CLERK})
        self.assertEqual(caught.exception.code, "self_approval")
        payouts.approve(self.conn, self.config, payout["id"], self.imogen)
        small = self.request()
        payouts.approve(self.conn, self.config, small["id"], {"email": CLERK})

    def test_every_currency_has_its_own_limit(self):
        limits = {"EUR": 500_000, "CZK": 12_500_000, "GBP": 430_000, "USD": 540_000, "JPY": 850_000}
        for currency, limit in limits.items():
            account = helpers.make_account(self.conn, currency=currency)
            helpers.fund(self.conn, account["id"], 2 * limit)
            with self.subTest(currency):
                below = self.request(account_id=account["id"], amount=limit - 1)
                payouts.approve(self.conn, self.config, below["id"], {"email": CLERK})
                large = self.request(account_id=account["id"], amount=limit)
                with self.assertRaises(Forbidden):
                    payouts.approve(self.conn, self.config, large["id"], {"email": CLERK})

    def test_without_a_limit_a_second_person_is_always_needed(self):
        self.config.set("payouts.approval_limit", {"CZK": 12_500_000})
        payout = self.request()
        with self.assertRaises(Forbidden):
            payouts.approve(self.conn, self.config, payout["id"], {"email": CLERK})
        payouts.approve(self.conn, self.config, payout["id"], self.imogen)

    def test_failure_returns_the_money(self):
        payout = self.approved()
        failed = payouts.mark_failed(self.conn, payout["id"], "account closed", CLERK)
        self.assertEqual((failed["status"], failed["failure_reason"]), ("failed", "account closed"))
        self.assertEqual(self.balance(self.seller), 1_000_000)
        with self.assertRaises(Conflict):
            payouts.cancel(self.conn, payout["id"], CLERK)

    def test_notifications_write_amounts_the_way_the_reader_does(self):
        tomas = helpers.make_user(self.conn, "approver", "tomas@example.com", locale="cs")

        def newest(user):
            return notify.unread(self.conn, user["id"])[0]["body"]

        payout = self.approved(amount=500_000)
        self.assertIn("a payout of 5,000.00 €.", newest(self.imogen))
        self.assertIn("žádá o výplatu 5\u00a0000,00 €.", newest(tomas))
        batches.build(self.conn, "EUR", "2025-01-03", CLERK)
        self.assertIn("Payouts: 1, 4,999.75 € in total.", newest(self.imogen))
        self.assertIn("Počet výplat: 1, celkem 4\u00a0999,75 €.", newest(tomas))
        payouts.mark_failed(self.conn, payout["id"], "account closed", CLERK)
        self.assertIn("returned the payout of 4,999.75 €.", newest(self.imogen))
        self.assertIn("vrátila výplatu 4\u00a0999,75 €.", newest(tomas))

    def test_cancelling_is_announced_to_those_who_asked(self):
        def subscribe(*events):
            data = {"url": "https://shop.example.com/hooks", "events": list(events)}
            return webhooks.subscribe(self.conn, data, CLERK)["id"]

        shop, old = subscribe("payout.cancelled"), subscribe("payout.approved", "payout.failed")
        payout = self.request()
        self.assertEqual(payouts.cancel(self.conn, payout["id"], CLERK)["status"], "cancelled")
        self.assertEqual(webhook_store.deliveries(self.conn, old), ([], 0))
        [delivery], _ = webhook_store.deliveries(self.conn, shop)
        message = json.loads(delivery["payload"])
        self.assertEqual(message["event"], "payout.cancelled")
        self.assertEqual(message["data"], {
            "account_id": self.seller["id"], "payout_id": payout["id"],
            "reference": payout["reference"], "status": "cancelled", "amount": 4000, "fee": 25,
            "currency": "EUR", "payout_amount": 3975, "target_currency": "EUR",
        })

    def test_batch_leaves_out_what_failed_before_sending(self):
        self.assertIsNone(batches.build(self.conn, "EUR", "2025-01-03", CLERK))
        kept, dropped = self.approved(), self.approved(amount=8000)
        batch = batches.build(self.conn, "EUR", "2025-01-03", CLERK)
        self.assertEqual((batch["payout_count"], batch["total"]), (2, 3975 + 7975))
        payouts.mark_failed(self.conn, dropped["id"], "wrong account", CLERK)
        text = batches.export_csv(self.conn, batch["id"])
        self.assertEqual(text.splitlines(), [
            "reference;beneficiary;bank_account;amount;currency",
            f"{kept['reference']};Zofie Kremenova;CZ00 0000 0000 0000 0000 1234;39.75;EUR",
        ])
        sent = batches.send(self.conn, batch["id"], CLERK)
        self.assertEqual((sent["status"], sent["total"]), ("sent", 3975))
        with self.assertRaises(Conflict):
            batches.send(self.conn, batch["id"], CLERK)

    def test_bank_file_is_plain_ascii(self):
        for beneficiary in ("Łucja Strauß", "Sørensen Keramik"):
            self.approved(beneficiary=beneficiary)
        batch = batches.build(self.conn, "EUR", "2025-01-03", CLERK)
        text = batches.export_csv(self.conn, batch["id"])
        self.assertIn(";Lucja Strauss;", text)
        self.assertIn(";Sorensen Keramik;", text)
        self.assertTrue(text.isascii())

    def test_payouts_of_a_frozen_account_wait(self):
        other = helpers.make_account(self.conn, name="Pebblewick Prints")
        helpers.fund(self.conn, other["id"], 50_000)
        held, free = self.approved(), self.approved(account_id=other["id"], amount=8000)

        def build():
            batch = batches.build(self.conn, "EUR", "2025-01-03", CLERK)
            rows = payout_store.in_batch(self.conn, batch["id"]) if batch else []
            return [row["id"] for row in rows]

        accounts.change_status(self.conn, self.seller["id"], "frozen", CLERK)
        self.assertEqual(build(), [free["id"]])
        self.assertEqual(build(), [])
        accounts.change_status(self.conn, self.seller["id"], "open", CLERK)
        self.assertEqual(build(), [held["id"]])

    def test_last_payout_of_a_closed_account_goes_out(self):
        self.approved(amount=1_000_000)
        accounts.change_status(self.conn, self.seller["id"], "closed", CLERK)
        batch = batches.build(self.conn, "EUR", "2025-01-03", CLERK)
        self.assertEqual(batch["payout_count"], 1)

    def test_weekend_payouts_wait_for_mondays_batch(self):
        def run_job(day):
            return registry.run("build-payout-batches", self.conn, self.config, day)["note"]

        self.approved()
        saturday, sunday, monday = "2025-03-29", "2025-03-30", "2025-03-31"
        for day in (saturday, sunday):
            self.assertEqual(run_job(day), "no batches on this weekday")
        self.assertEqual(run_job(monday), "EUR 1")

        self.approved()
        self.assertEqual(batches.build(self.conn, "EUR", saturday, CLERK)["payout_count"], 1)
        self.config.set("payouts.batch_weekdays", ["sat"])
        self.assertEqual(run_job(monday), "no batches on this weekday")
        self.assertEqual(run_job(saturday), "nothing to pay out")

    def test_every_entry_balances(self):
        self.approved(target_currency="CZK", amount=20000)
        sql = "SELECT SUM(amount) AS total FROM postings GROUP BY entry_id, currency"
        self.assertEqual({row["total"] for row in db.many(self.conn, sql)}, {0})


class PayoutRoutesTest(unittest.TestCase):
    def test_failing_the_last_payout_settles_the_batch(self):
        admin = helpers.Client()
        clerk = admin.as_role("clerk")
        seller = helpers.make_account(admin.conn)
        helpers.fund(admin.conn, seller["id"], 50_000)
        body = {"account_id": seller["id"], "amount": 4000, "beneficiary": "Kiln & Thistle",
                "bank_account": "GB00 TEST 0000 0000 0056 78"}
        status, payout = clerk.post("/api/payouts", body)
        self.assertEqual((status, payout["target_currency"]), (201, "EUR"))
        path = f"/api/payouts/{payout['id']}"
        self.assertEqual(clerk.post(f"{path}/approve")[0], 403)
        self.assertEqual(admin.post(f"{path}/approve")[1]["status"], "approved")
        _, batch = admin.post("/api/payout-batches", {"currency": "EUR"})
        self.assertEqual(admin.post("/api/payout-batches", {"currency": "EUR"})[0], 409)
        admin.post(f"/api/payout-batches/{batch['id']}/send")
        admin.post(f"{path}/fail", {"reason": "account closed"})
        _, batch = admin.get(f"/api/payout-batches/{batch['id']}")
        self.assertEqual((batch["status"], len(batch["payouts"])), ("settled", 1))

    def test_payouts_carry_the_name_of_the_seller(self):
        client = helpers.Client()
        names = ["Pebblewick Prints", "Kiln & Thistle"]
        for name in names:
            seller = helpers.make_account(client.conn, name=name)
            helpers.fund(client.conn, seller["id"], 50_000)
            body = {"account_id": seller["id"], "amount": 4000, "beneficiary": "Somebody Else",
                    "bank_account": "GB00 TEST 0000 0000 0056 78"}
            _, payout = client.post("/api/payouts", body)
            path = f"/api/payouts/{payout['id']}"
            _, approved = client.post(f"{path}/approve")
            for answer in (payout, approved, client.get(path)[1]):
                self.assertEqual(answer["account_name"], name)

        _, listed = client.get("/api/payouts", status="approved")
        self.assertEqual([p["account_name"] for p in listed["items"]], names[::-1])
        _, listed = client.get("/api/payouts", account_id=seller["id"])
        self.assertEqual([p["account_name"] for p in listed["items"]], names[1:])
        _, batch = client.post("/api/payout-batches", {"currency": "EUR"})
        _, batch = client.get(f"/api/payout-batches/{batch['id']}")
        self.assertEqual([p["account_name"] for p in batch["payouts"]], names)

    def test_payouts_stuck_at_the_bank_are_overdue(self):
        client = helpers.Client()
        seller = helpers.make_account(client.conn)
        helpers.fund(client.conn, seller["id"], 50_000)
        body = {"account_id": seller["id"], "amount": 4000, "beneficiary": "Kiln & Thistle",
                "bank_account": "GB00 TEST 0000 0000 0056 78"}

        def post(path, body=None):
            with mock.patch("larkspur.util.now", return_value="2025-03-03T09:00:00Z"):
                return client.post(path, body)[1]

        def overdue(now):
            with mock.patch("larkspur.util.now", return_value=now):
                shown = client.get("/api/payouts")[1]["items"]
                shown += client.get(f"/api/payout-batches/{batch['id']}")[1]["payouts"]
                shown.append(client.get(path)[1])
            return [(payout["status"], payout["overdue"]) for payout in shown]

        path = f"/api/payouts/{post('/api/payouts', body)['id']}"
        answers = [post(f"{path}/approve")]
        batch = post("/api/payout-batches", {"currency": "EUR"})
        post(f"/api/payout-batches/{batch['id']}/send")
        waiting = post("/api/payouts", body)

        after_three_days, a_second_later = "2025-03-06T09:00:00Z", "2025-03-06T09:00:01Z"
        requested, sent = ("requested", False), ("sent", False)
        self.assertEqual(overdue(after_three_days), [requested, sent, sent, sent])
        self.assertEqual(overdue(a_second_later), [requested] + [("sent", True)] * 3)
        client.config.set("payouts.overdue_days", 4)
        self.assertEqual(overdue(a_second_later), [requested, sent, sent, sent])

        client.config.set("payouts.overdue_days", 3)
        answers += [waiting, post(f"/api/payouts/{waiting['id']}/cancel"),
                    post(f"{path}/fail", {"reason": "lost"})]
        self.assertEqual([payout["overdue"] for payout in answers], [False] * 4)
        failed = ("failed", False)
        self.assertEqual(overdue(a_second_later), [("cancelled", False), failed, failed, failed])

    def test_payouts_are_found_by_a_part_of_the_reference(self):
        client = helpers.Client()
        seller = helpers.make_account(client.conn)
        helpers.fund(client.conn, seller["id"], 50_000)
        body = {"account_id": seller["id"], "amount": 4000, "beneficiary": "Kiln & Thistle",
                "bank_account": "GB00 TEST 0000 0000 0056 78"}
        old, other, new = "LK04827713", "LK10482771", "LK55107713"
        with mock.patch.object(payouts, "make_reference", side_effect=[old, other, new]):
            first, _, _ = [client.post("/api/payouts", body)[1] for _ in range(3)]

        def search(q, **more):
            _, listed = client.get("/api/payouts", q=q, **more)
            return listed["total"], [p["reference"] for p in listed["items"]]

        self.assertEqual(search("LK 0482 7713"), (1, [old]))
        self.assertEqual(search(" lk0482"), (1, [old]))
        self.assertEqual(search("04 82 77"), (2, [other, old]))
        self.assertEqual(search("7713"), (2, [new, old]))
        self.assertEqual(search("7714"), (0, []))
        self.assertEqual(search("7713", limit=1, offset=1), (2, [old]))
        client.post(f"/api/payouts/{first['id']}/cancel")
        self.assertEqual(search("7713", status="requested"), (1, [new]))
        self.assertEqual(search("7713", status="cancelled"), (1, [old]))


if __name__ == "__main__":
    unittest.main()
