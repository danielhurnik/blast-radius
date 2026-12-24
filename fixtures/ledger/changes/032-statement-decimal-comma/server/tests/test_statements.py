import unittest
from unittest import mock

import helpers

from larkspur import util
from larkspur.errors import Conflict, Invalid
from larkspur.services import batches, notify, payouts, recon, statements, transfers

ACTOR = "tomas@example.com"
HEADER = "date;amount;currency;reference;counterparty\n"


class MarchTest(unittest.TestCase):
    def setUp(self):
        self.clock = mock.patch("larkspur.util.now", return_value="2025-03-14T10:00:00Z").start()
        self.addCleanup(mock.patch.stopall)
        self.conn = helpers.make_conn()
        self.config = helpers.make_config()
        self.clerk = helpers.make_user(self.conn, "clerk")
        self.approver = helpers.make_user(self.conn, "approver")

    def sell(self, seller, *amounts, memo=""):
        buyer = helpers.make_account(self.conn, kind="buyer", currency=seller["currency"])
        helpers.fund(self.conn, buyer["id"], sum(amounts))
        for amount in amounts:
            data = {"from_account": buyer["id"], "to_account": seller["id"],
                    "amount": amount, "memo": memo}
            transfers.create(self.conn, self.config, data, ACTOR)


class StatementTest(MarchTest):
    def build(self, account, period="2025-03"):
        return statements.build(self.conn, self.config, account["id"], period)

    def test_totals_fees_and_average(self):
        seller = helpers.make_account(self.conn)
        self.sell(seller, 5000, 1234, 400)
        stmt = self.build(seller)
        self.assertEqual((stmt["opening"], stmt["credits"]), (0, 4845 + 1173 + 350))
        self.assertEqual((stmt["debits"], stmt["closing"]), (0, 6368))
        self.assertEqual(stmt["fees"], 155 + 61 + 50)
        self.assertEqual((stmt["sales_count"], stmt["average_sale"]), (3, 2211))
        self.assertEqual([ln["balance"] for ln in stmt["lines"]], [4845, 6018, 6368])
        self.assertIsNone(stmt["equivalent"])

        april = self.build(seller, "2025-04")
        self.assertEqual((april["opening"], april["closing"]), (6368, 6368))
        self.assertEqual((april["sales_count"], april["average_sale"]), (0, 0))

    def test_average_rounds_half_a_cent_up(self):
        seller = helpers.make_account(self.conn)
        self.sell(seller, 5000, 1233)
        self.assertEqual(self.build(seller)["average_sale"], 3117)

    def test_equivalent_in_the_base_currency(self):
        seller = helpers.make_account(self.conn, currency="CZK", name="Dílna U Jeřábu")
        helpers.fund(self.conn, seller["id"], 503670)
        self.assertIsNone(self.build(seller)["equivalent"])
        helpers.set_rates(self.conn, day="2025-03-28", CZK="25.215")
        self.assertEqual(
            self.build(seller)["equivalent"], {"currency": "EUR", "amount": 19975, "rate": "25.215"}
        )

    def test_csv_keeps_czech_memos(self):
        seller = helpers.make_account(self.conn, name="Dílna U Jeřábu")
        self.sell(seller, 5000, memo="Hrnek; modrý, žíhaný")
        rows = statements.to_csv(self.build(seller), ";", ",").split("\n")
        self.assertEqual(rows[0], "date;kind;memo;ref;amount;balance")
        self.assertEqual(rows[1], "2025-03-01;opening;;;;0,00")
        self.assertIn('"Hrnek; modrý, žíhaný"', rows[2])
        self.assertTrue(rows[2].endswith(";48,45;48,45"))
        self.assertEqual(rows[3:], ["2025-03-31;closing;;;;48,45", ""])

    def test_plain_amounts(self):
        self.assertEqual(statements.format_amount(123450, "EUR", "."), "1234.50")
        self.assertEqual(statements.format_amount(123450, "EUR", ","), "1234,50")
        self.assertEqual(statements.format_amount(-5, "EUR", ","), "-0,05")
        self.assertEqual(statements.format_amount(1234, "JPY", ","), "1234")

    def test_closing_a_month_twice_stores_it_once(self):
        seller = helpers.make_account(self.conn)
        helpers.make_account(self.conn, name="Pebblewick Prints")
        self.sell(seller, 5000)
        self.assertFalse(self.build(seller)["closed"])
        self.assertEqual(statements.close_month(self.conn, self.config, "2025-03", ACTOR), 2)
        self.assertEqual(statements.close_month(self.conn, self.config, "2025-03", ACTOR), 0)
        self.assertTrue(self.build(seller)["closed"])
        rows = statements.closed(self.conn, seller["id"])
        self.assertEqual([(r["period"], r["closing"]) for r in rows], [("2025-03", 4845)])


class StatementRoutesTest(unittest.TestCase):
    def test_file_follows_the_settings(self):
        client = helpers.Client("viewer")
        seller = helpers.make_account(client.conn)
        helpers.fund(client.conn, seller["id"], 123450)
        path = f"/api/statements/{seller['id']}/{util.today()[:7]}/csv"

        def closing():
            return client.raw("GET", path).body.decode("utf-8").splitlines()[-1]

        self.assertTrue(closing().endswith(";closing;;;;1234,50"))
        client.config.set("statements.csv_delimiter", "|")
        client.config.set("statements.csv_decimal_mark", ".")
        self.assertTrue(closing().endswith("|closing||||1234.50"))


class ReconTest(MarchTest):
    def setUp(self):
        super().setUp()
        self.seller = helpers.make_account(self.conn)
        helpers.fund(self.conn, self.seller["id"], 100_000)

    def sent(self, amount=4000):
        data = {"account_id": self.seller["id"], "amount": amount, "beneficiary": "Kiln & Thistle",
                "bank_account": "GB00 TEST 0000 0000 0056 78"}
        payout = payouts.request(self.conn, self.config, data, ACTOR)
        payouts.approve(self.conn, self.config, payout["id"], self.approver)
        batch = batches.build(self.conn, "EUR", util.today(), ACTOR)
        batches.send(self.conn, batch["id"], ACTOR)
        return payout

    def load(self, *lines):
        text = HEADER + "\n".join(lines)
        return recon.import_file(self.conn, self.config, "bank-2025-03.csv", text, ACTOR)

    def test_matched_and_mismatched_references(self):
        first, second = self.sent(), self.sent(8000)
        ref = first["reference"]
        loaded = self.load(
            f"17.03.2025;-39,75;EUR;{ref[:2].lower()} {ref[2:6]} {ref[6:]};KILN THISTLE",
            f"2025-03-17;-70.00;EUR;{second['reference']};KILN THISTLE",
            "2025-03-17;1 200,00;EUR;card sales;",
        )
        self.assertEqual([ln["status"] for ln in loaded["lines"]],
                         ["matched", "mismatch", "unmatched"])
        self.assertEqual((loaded["line_count"], loaded["matched_count"]), (3, 1))
        self.assertEqual(loaded["lines"][0]["booked_on"], "2025-03-17")
        bodies = [n["body"] for n in notify.unread(self.conn, self.clerk["id"])]
        self.assertIn("Lines that need a decision: 2.", bodies)

    def test_the_same_file_is_imported_once(self):
        line = f"2025-03-17;-39.75;EUR;{self.sent()['reference']};KILN THISTLE"
        loaded = self.load(line)
        self.assertEqual(loaded["matched_count"], 1)
        self.assertNotIn("content_hash", loaded)
        with self.assertRaises(Conflict) as caught:
            self.load(line)
        self.assertEqual(caught.exception.code, "duplicate_file")
        self.assertIn(f"{ACTOR} already uploaded this file on 2025-03-14", caught.exception.message)
        self.assertEqual(recon.get_file(self.conn, loaded["id"]), loaded)
        self.assertEqual(notify.unread(self.conn, self.clerk["id"]), [])

        self.load(line, "2025-03-17;-5.00;EUR;bank charges;")
        self.assertEqual([f["line_count"] for f in recon.files(self.conn)], [2, 1])

    def test_suggestion_is_confirmed_by_hand(self):
        payout = self.sent()
        loaded = self.load("2025-03-17;-39.75;EUR;;KILN THISTLE", "2025-03-25;-39.75;EUR;;")
        near, late = loaded["lines"]
        self.assertEqual((near["status"], near["payout_id"]), ("suggested", payout["id"]))
        self.assertEqual(near["payout_reference"], payout["reference"])
        self.assertEqual((late["status"], late["payout_reference"]), ("unmatched", None))
        line = recon.resolve(self.conn, near["id"], near["payout_reference"], ACTOR)
        self.assertEqual(line["status"], "matched")
        self.assertEqual(recon.get_file(self.conn, loaded["id"])["matched_count"], 1)
        with self.assertRaises(Conflict):
            recon.ignore(self.conn, near["id"], ACTOR)
        self.assertEqual(recon.ignore(self.conn, late["id"], ACTOR)["status"], "ignored")

    def test_bad_files_name_the_line(self):
        for text, where in (
            ("when;amount\n", "line 1"),
            (HEADER + "2025-03-17;-1.00;EUR;a;b\n31.02.2025;-1.00;EUR;a;b\n", "line 3"),
            (HEADER + "2025-03-17;-1.005;EUR;a;b\n", "line 2"),
        ):
            with self.subTest(where), self.assertRaises(Invalid) as caught:
                recon.parse(text)
            self.assertIn(where, caught.exception.message)


class ReconRoutesTest(unittest.TestCase):
    def test_match_takes_the_reference_of_the_payout(self):
        client = helpers.Client("approver")
        seller = helpers.make_account(client.conn)
        helpers.fund(client.conn, seller["id"], 50_000)
        body = {"account_id": seller["id"], "amount": 4000, "beneficiary": "Kiln & Thistle",
                "bank_account": "GB00 TEST 0000 0000 0056 78"}
        _, payout = client.post("/api/payouts", body)
        client.post(f"/api/payouts/{payout['id']}/approve")
        _, batch = client.post("/api/payout-batches", {"currency": "EUR"})
        client.post(f"/api/payout-batches/{batch['id']}/send")
        content = HEADER + "2025-03-17;-39.75;EUR;;KILN THISTLE"
        _, loaded = client.post("/api/recon/files", {"filename": "vypis.csv", "content": content})
        [line] = loaded["lines"]
        self.assertEqual(line["status"], "unmatched")

        path = f"/api/recon/lines/{line['id']}/match"
        for bad in ({"reference": "LK 0000 0000 1"}, {"payout_id": payout["id"]}):
            status, answer = client.post(path, bad)
            self.assertEqual((status, answer["error"]["field"]), (422, "reference"))
        ref = payout["reference"]
        status, line = client.post(path, {"reference": f" lk {ref[2:6]} {ref[6:]}"})
        self.assertEqual((status, line["status"]), (200, "matched"))
        self.assertEqual((line["payout_id"], line["payout_reference"]), (payout["id"], ref))
        self.assertEqual(client.get(f"/api/payouts/{payout['id']}")[1]["status"], "paid")


if __name__ == "__main__":
    unittest.main()
