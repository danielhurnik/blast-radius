import hashlib
import hmac
import json
import shutil
import tempfile
import unittest
from unittest import mock

import helpers

from larkspur import db
from larkspur.errors import Invalid
from larkspur.jobs import delivery
from larkspur.services import activity, notify, webhooks
from larkspur.store import users as user_store
from larkspur.store import webhooks as webhook_store
from larkspur.web import auth

URL = "https://shop.example.com/hooks"
PASSWORD = "modry-hrnek-7"


class WebhookTest(unittest.TestCase):
    def setUp(self):
        self.conn = helpers.make_conn()
        self.config = helpers.make_config(webhooks__max_attempts=2)
        self.seller = helpers.make_account(self.conn)
        self.statement = {"account_id": self.seller["id"], "period": "2025-03",
                          "currency": "EUR", "closing": 4845}

    def subscribe(self, events=("statement.ready",), account_id=None, url=URL):
        data = {"url": url, "events": list(events), "account_id": account_id}
        return webhooks.subscribe(self.conn, data, "seun@example.com")

    def queued(self, endpoint):
        return webhook_store.deliveries(self.conn, endpoint["id"])[0]

    def test_emit_filters_by_account_and_event(self):
        other = helpers.make_account(self.conn, name="Pebblewick Prints")
        everyone = self.subscribe()
        own = self.subscribe(account_id=self.seller["id"])
        foreign = self.subscribe(account_id=other["id"])
        payouts_only = self.subscribe(["payout.paid", "payout.failed"])
        self.assertEqual(webhooks.emit(self.conn, "statement.ready", self.statement), 2)
        counts = [len(self.queued(e)) for e in (everyone, own, foreign, payouts_only)]
        self.assertEqual(counts, [1, 1, 0, 0])
        webhooks.unsubscribe(self.conn, everyone["id"], "seun@example.com")
        self.assertEqual(webhooks.emit(self.conn, "statement.ready", self.statement), 1)

    def test_subscription_is_checked(self):
        ftp = "ftp://example.com/hooks"
        for url, events in ((URL, []), (URL, ["payout.lost"]), (ftp, ["payout.paid"])):
            with self.subTest(url=url, events=events), self.assertRaises(Invalid):
                webhooks.validate_subscription(url, events)

    def test_delivery_is_signed(self):
        endpoint = self.subscribe()
        webhooks.emit(self.conn, "statement.ready", self.statement)
        post = mock.Mock(return_value=204)
        self.assertTrue(webhooks.deliver(self.conn, self.config, self.queued(endpoint)[0], post))
        url, body, headers, _ = post.call_args.args
        self.assertEqual((url, json.loads(body)["data"]), (URL, self.statement))
        digest = hmac.new(endpoint["secret"].encode(), body, hashlib.sha256).hexdigest()
        self.assertEqual(headers["X-Larkspur-Signature"], f"sha256={digest}")
        self.assertEqual(headers["X-Larkspur-Event"], "statement.ready")
        self.assertEqual(self.queued(endpoint)[0]["status"], "delivered")

    def test_addresses_are_sent_in_ascii(self):
        cases = {
            "https://shop.example.com/příjem": "https://shop.example.com/p%C5%99%C3%ADjem",
            "https://dílna.example.com:8443/a%20b?stav=nový&x=1":
                "https://xn--dlna-vpa.example.com:8443/a%20b?stav=nov%C3%BD&x=1",
            "http://[::1]:8080/příjem": "http://[::1]:8080/p%C5%99%C3%ADjem",
            URL: URL,
        }
        for url, sent in cases.items():
            with self.subTest(url=url), mock.patch("urllib.request.urlopen") as urlopen:
                urlopen.return_value.__enter__.return_value.status = 204
                self.assertEqual(webhooks.post_json(url, b"{}", {}, 5), 204)
                self.assertEqual(urlopen.call_args.args[0].full_url, sent)

    def test_a_bad_address_does_not_stop_the_others(self):
        good = self.subscribe()
        bad = self.subscribe(url=f"https://{'x' * 64}.example.com/hooks")
        webhooks.emit(self.conn, "statement.ready", self.statement)
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.status = 204
            note = delivery.push_webhooks(self.conn, self.config, "2025-03-31")
        self.assertEqual(note, "1 of 2 delivered")
        self.assertEqual(self.queued(good)[0]["status"], "delivered")
        row = self.queued(bad)[0]
        self.assertEqual((row["status"], row["attempts"]), ("pending", 1))
        self.assertIsNone(row["response_code"])

    @mock.patch("larkspur.util.now", return_value="2025-03-31T10:00:00Z")
    def test_retries_and_gives_up(self, now):
        endpoint = self.subscribe()
        webhooks.emit(self.conn, "statement.ready", self.statement)
        webhooks.deliver(self.conn, self.config, self.queued(endpoint)[0], lambda *a: 500)
        row = self.queued(endpoint)[0]
        self.assertEqual((row["status"], row["response_code"]), ("pending", 500))
        self.assertEqual(row["next_attempt_at"], "2025-03-31T10:01:00Z")
        self.assertEqual(webhook_store.due(self.conn, "2025-03-31T10:00:59Z"), [])
        webhooks.deliver(self.conn, self.config, row, lambda *a: 0)
        row = self.queued(endpoint)[0]
        self.assertEqual((row["status"], row["response_code"]), ("failed", None))
        row = webhooks.requeue(self.conn, row["id"])
        self.assertEqual((row["status"], row["attempts"]), ("pending", 0))
        self.assertEqual([webhooks.backoff(n, 60) for n in (1, 2, 3)], [60, 120, 240])


class UserTest(unittest.TestCase):
    def setUp(self):
        self.admin = helpers.Client()

    def create(self, **values):
        body = {"email": "Tomas@example.com", "name": "Tomáš Vlnovský", "role": "clerk",
                "password": PASSWORD, "locale": "cs", **values}
        return self.admin.post("/api/users", body)

    def test_sign_in(self):
        status, user = self.create()
        self.assertEqual((status, user["email"], user["active"]), (201, "tomas@example.com", True))
        self.assertNotIn("password_hash", user)
        login = {"email": "tomas@example.com", "password": PASSWORD}
        status, session = self.admin.post("/api/session", login)
        self.assertEqual((status, session["user"]["locale"]), (201, "cs"))
        headers = {"authorization": f"Bearer {session['token']}"}
        self.assertEqual(auth.authenticate(self.admin.conn, headers)["id"], user["id"])
        self.admin.patch(f"/api/users/{user['id']}", {"active": False})
        self.assertIsNone(auth.authenticate(self.admin.conn, headers))
        status, body = self.admin.post("/api/session", login)
        self.assertEqual((status, body["error"]["code"]), (401, "bad_credentials"))

    def test_last_sign_in_is_kept(self):
        self.assertIsNone(self.create()[1]["last_sign_in_at"])

        def sign_in(day, password=PASSWORD):
            login = {"email": "tomas@example.com", "password": password}
            with mock.patch("larkspur.util.now", return_value=f"{day}T08:00:00Z"):
                return self.admin.post("/api/session", login)[1]

        def listed():
            users = self.admin.get("/api/users")[1]["items"]
            return {user["email"]: user["last_sign_in_at"] for user in users}

        session = sign_in("2025-03-03")
        self.assertEqual(session["user"]["last_sign_in_at"], "2025-03-03T08:00:00Z")
        sign_in("2025-03-10")
        sign_in("2025-03-12", password="not-the-one")
        self.assertEqual(listed(), {"admin@example.com": None,
                                    "tomas@example.com": "2025-03-10T08:00:00Z"})

    def test_earlier_sign_ins_are_taken_from_the_activity_log(self):
        conn = db.connect(":memory:")
        with tempfile.TemporaryDirectory() as folder:
            for path in db.MIGRATIONS_DIR.glob("00[1-6]_*.sql"):
                shutil.copy(path, folder)
            db.migrate(conn, folder)
        tomas, auditor = helpers.make_user(conn, "clerk"), helpers.make_user(conn, "viewer")
        for day, action in (("2025-03-03", "user.signed_in"), ("2025-03-10", "user.signed_in"),
                            ("2025-03-12", "user.updated")):
            with mock.patch("larkspur.util.now", return_value=f"{day}T08:00:00Z"):
                activity.record(conn, "admin@example.com", action, "user", tomas["id"])
        db.migrate(conn)
        last = [user_store.get(conn, user["id"])["last_sign_in_at"] for user in (tomas, auditor)]
        self.assertEqual(last, ["2025-03-10T08:00:00Z", None])

    def test_new_users_are_checked(self):
        self.assertEqual(self.create(password="short")[1]["error"]["field"], "password")
        self.assertEqual(self.create(role="owner")[0], 422)
        self.create()
        self.assertEqual(self.create()[0], 409)

    def test_roles_include_the_weaker_ones(self):
        self.assertTrue(auth.has_role({"role": "approver"}, "clerk"))
        self.assertFalse(auth.has_role({"role": "clerk"}, "approver"))
        self.assertEqual(self.admin.as_role("approver").get("/api/users")[0], 403)

    def test_admins_cannot_lock_themselves_out(self):
        path = f"/api/users/{self.admin.user['id']}"
        self.assertEqual(self.admin.patch(path, {"role": "viewer"})[0], 409)
        self.assertEqual(self.admin.patch(path, {"active": False})[0], 409)
        self.assertEqual(self.admin.patch(path, {"name": "Oluwaseun Brackley"})[0], 200)

    def test_notifications_in_the_users_language(self):
        conn = self.admin.conn
        tomas = helpers.make_user(conn, "clerk", "tomas@example.com", locale="cs")
        helpers.make_user(conn, "viewer")
        values = {"count": 1, "holds": [["Kiln & Thistle", (4000, "EUR")]]}
        self.assertEqual(notify.send(conn, "holds_expired", "clerk", **values), 2)
        mine = notify.unread(conn, tomas["id"])
        self.assertEqual(mine[0]["subject"], "Vypršela platnost blokací")
        self.assertEqual(mine[0]["body"], "Uvolněné blokace (1): Kiln & Thistle 40,00 €.")
        self.admin.post(f"/api/notifications/{mine[0]['id']}/read")
        self.assertEqual(len(notify.unread(conn, tomas["id"])), 1)
        own = self.admin.get("/api/notifications")[1]["items"]
        self.assertEqual(self.admin.post(f"/api/notifications/{own[0]['id']}/read")[0], 204)
        self.assertEqual(self.admin.get("/api/notifications")[1]["items"], [])


if __name__ == "__main__":
    unittest.main()
