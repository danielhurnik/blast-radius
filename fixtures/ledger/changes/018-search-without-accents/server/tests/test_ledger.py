import unittest
from unittest import mock

from helpers import Client, fund, make_account, make_conn
from larkspur.errors import Conflict, Invalid
from larkspur.services import accounts, journal
from larkspur.store import accounts as account_store
from larkspur.store import journal as journal_store


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.client = Client()

    def test_open_account(self):
        status, account = self.client.post(
            "/api/accounts",
            {
                "name": "  Dílna  U Jeřábu ",
                "kind": "seller",
                "currency": "czk",
                "owner_email": "Zofie@example.com",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(account["name"], "Dílna U Jeřábu")
        self.assertEqual(account["currency"], "CZK")
        self.assertEqual(account["owner_email"], "zofie@example.com")
        self.assertEqual(account["balances"], {"ledger": 0, "held": 0, "available": 0})
        self.assertEqual(self.client.get(f"/api/accounts/{account['id']}")[1], account)

    def test_open_account_checks_fields(self):
        good = {"name": "Kiln & Thistle", "kind": "seller", "currency": "EUR"}
        for field, value in (("name", " "), ("kind", "fees"), ("currency", "XXX")):
            status, body = self.client.post("/api/accounts", {**good, field: value})
            self.assertEqual((status, body["error"]["field"]), (422, field))

    def test_search(self):
        make_account(self.client.conn, name="Kiln & Thistle")
        make_account(self.client.conn, name="Pebblewick Prints")
        _, found = self.client.get("/api/accounts", q="pebble", kind="seller")
        self.assertEqual([row["name"] for row in found["items"]], ["Pebblewick Prints"])
        self.assertEqual(found["total"], 1)

    def test_search_ignores_accents_and_case(self):
        names = ("Dílna U Jeřábu", "Žofie Křemenová", "Łucja Strauß")
        for name in names:
            make_account(self.client.conn, name=name)
        cases = [("jerabu", names[0]), ("JEŘÁB", names[0]), ("žofie", names[1]),
                 ("zofie kremenova", names[1]), ("lucja strauss", names[2])]
        for q, name in cases:
            with self.subTest(q=q):
                _, found = self.client.get("/api/accounts", q=q)
                self.assertEqual([row["name"] for row in found["items"]], [name])

    def test_search_covers_email_and_seller_id(self):
        make_account(self.client.conn, name="Pebblewick Prints")
        body = {
            "name": "Kiln & Thistle",
            "kind": "seller",
            "currency": "EUR",
            "owner_email": "křemenová@example.com",
            "merchant_ref": "Š-17_a",
        }
        self.client.post("/api/accounts", body)
        for q, total in (("Kremenova@", 1), ("s-17", 1), ("7_A", 1), ("_", 1), ("%", 0)):
            with self.subTest(q=q):
                self.assertEqual(self.client.get("/api/accounts", q=q)[1]["total"], total)

    def test_search_is_counted_and_paged(self):
        for name in ("Dílna 1", "Kiln & Thistle", "Dílna 2", "Dílna 3"):
            make_account(self.client.conn, name=name)
        _, found = self.client.get("/api/accounts", q="dilna", limit=2, offset=2)
        self.assertEqual([row["name"] for row in found["items"]], ["Dílna 1"])
        self.assertEqual(found["total"], 3)

    def test_close_needs_zero_balance(self):
        account = make_account(self.client.conn)
        fund(self.client.conn, account["id"], 5000)
        path = f"/api/accounts/{account['id']}/status"
        self.assertEqual(self.client.post(path, {"status": "closed"})[0], 409)
        self.assertEqual(self.client.post(path, {"status": "frozen"})[1]["status"], "frozen")


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()
        self.seller = make_account(self.conn)
        self.buyer = make_account(self.conn, kind="buyer", name="Pebblewick Prints")

    def post(self, *lines, kind="manual"):
        return journal.post(self.conn, kind, list(lines), "Correction", "tomas@example.com")

    def test_balances_of_seller_and_cash(self):
        fund(self.conn, self.seller["id"], 5000)
        cash = account_store.system(self.conn, "cash", "EUR")
        self.assertEqual(accounts.balances(self.conn, self.seller)["ledger"], 5000)
        self.assertEqual(accounts.balances(self.conn, cash)["ledger"], 5000)
        self.assertEqual(journal_store.bal(self.conn, cash["id"]), -5000)

    def test_unbalanced_entry(self):
        with self.assertRaises(Invalid) as caught:
            self.post((self.seller["id"], 500), (self.buyer["id"], -400))
        self.assertEqual(caught.exception.code, "unbalanced")

    def test_each_currency_has_to_balance(self):
        crowns = make_account(self.conn, currency="CZK", name="Dílna U Jeřábu")
        with self.assertRaises(Invalid) as caught:
            self.post((self.seller["id"], 500), (crowns["id"], -500))
        self.assertEqual(caught.exception.code, "unbalanced")

    def test_frozen_account_takes_credits_only(self):
        account_store.set_status(self.conn, self.seller["id"], "frozen")
        self.post((self.seller["id"], 500), (self.buyer["id"], -500))
        with self.assertRaises(Conflict) as caught:
            self.post((self.seller["id"], -500), (self.buyer["id"], 500))
        self.assertEqual(caught.exception.code, "account_frozen")

    def test_closed_account_takes_nothing(self):
        account_store.set_status(self.conn, self.seller["id"], "closed")
        with self.assertRaises(Conflict) as caught:
            self.post((self.seller["id"], 500), (self.buyer["id"], -500))
        self.assertEqual(caught.exception.code, "account_closed")

    def test_reversal_once_only(self):
        entry = self.post((self.seller["id"], 500), (self.buyer["id"], -500))
        account_store.set_status(self.conn, self.seller["id"], "frozen")
        reversal = journal.reverse(self.conn, entry["id"], "imogen@example.com")
        self.assertEqual((reversal["kind"], reversal["ref"]), ("reversal", entry["id"]))
        self.assertEqual(reversal["memo"], f"Reversal of {entry['id']}")
        self.assertEqual(journal_store.bal(self.conn, self.seller["id"]), 0)
        with self.assertRaises(Conflict):
            journal.reverse(self.conn, entry["id"], "imogen@example.com")


class JournalRoutesTest(unittest.TestCase):
    def test_manual_entry_and_lines(self):
        client = Client("approver")
        seller, buyer = make_account(client.conn), make_account(client.conn, kind="buyer")
        body = {
            "memo": "Vyrovnání",
            "entry_date": "2025-03-31",
            "postings": [
                {"account_id": seller["id"], "amount": 700},
                {"account_id": buyer["id"], "amount": -700},
            ],
        }
        status, entry = client.post("/api/journal", body)
        self.assertEqual((status, entry["created_by"]), (201, "approver@example.com"))
        path = f"/api/accounts/{seller['id']}/lines"
        _, lines = client.get(path, **{"from": "2025-03-01", "to": "2025-03-31"})
        self.assertEqual(
            [(line["memo"], line["amount"]) for line in lines["items"]], [("Vyrovnání", 700)]
        )
        self.assertEqual(client.get(path, to="2025-03-30")[1]["items"], [])
        status, body = client.post("/api/journal", {"memo": "x", "postings": "none"})
        self.assertEqual((status, body["error"]["field"]), (422, "postings"))

    def test_entry_date_defaults_to_today(self):
        conn = make_conn()
        seller = make_account(conn)
        with mock.patch("larkspur.util.now", return_value="2025-03-31T10:00:00Z"):
            fund(conn, seller["id"], 100)
        entries, total = journal_store.entries(conn, account_id=seller["id"])
        self.assertEqual((total, entries[0]["entry_date"]), (1, "2025-03-31"))


if __name__ == "__main__":
    unittest.main()
