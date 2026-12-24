import contextlib
import io
import os
import smtplib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers

from larkspur import cli, db, util
from larkspur.errors import ConfigError, NotFound
from larkspur.jobs import registry
from larkspur.services import holds, notify
from larkspur.store import users as user_store


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.conn = helpers.make_conn()
        self.config = helpers.make_config()

    def test_names_and_schedules_agree(self):
        schedule = self.config.get("jobs.schedule")
        self.assertEqual(set(schedule), set(registry.JOBS))
        for text in schedule.values():
            registry.parse_schedule(text)

    def test_parse_schedule(self):
        self.assertEqual(registry.parse_schedule("02:30"), ("daily", 150))
        self.assertEqual(registry.parse_schedule("every 10m"), ("every", 10))
        for bad in ("24:00", "every 0m", "hourly", ""):
            with self.subTest(bad), self.assertRaises(ConfigError):
                registry.parse_schedule(bad)

    def test_due(self):
        def due(now):
            return registry.due(self.conn, self.config, now)

        self.assertEqual(due("2025-03-31T00:10:00Z"), ["push-webhooks", "send-mail"])
        for job in ("expire-holds", "push-webhooks"):
            db.insert(self.conn, "job_runs", {"job": job, "started_at": "2025-03-31T01:00:01Z"})
        self.assertEqual(due("2025-03-31T01:04:00Z"), ["send-mail"])
        self.assertEqual(due("2025-03-31T01:05:00Z"), ["push-webhooks", "send-mail"])
        self.assertIn("expire-holds", due("2025-04-01T01:00:00Z"))

    def test_run_keeps_the_note(self):
        row = registry.run("close-statements", self.conn, self.config, "2025-03-31")
        self.assertEqual((row["status"], row["note"]), ("ok", "not the first of the month"))
        self.assertIsNotNone(row["finished_at"])
        with self.assertRaises(NotFound):
            registry.run("make-coffee", self.conn, self.config)

    def test_failed_job_is_rolled_back_and_recorded(self):
        def broken(conn, config, day):
            db.insert(conn, "fx_rates", {"day": day, "quote": "USD", "rate": "1"})
            raise RuntimeError("bank is closed")

        with mock.patch.dict(registry.JOBS, {"send-mail": broken}):
            with self.assertLogs("larkspur.jobs.registry", "ERROR"):
                row = registry.run("send-mail", self.conn, self.config)
        self.assertEqual((row["status"], row["note"]), ("failed", "bank is closed"))
        self.assertEqual(db.many(self.conn, "SELECT * FROM fx_rates"), [])

    def test_admins_are_told_when_a_job_starts_to_fail(self):
        seun = helpers.make_user(self.conn, "admin", "seun@example.com")
        tomas = helpers.make_user(self.conn, "admin", "tomas@example.com", locale="cs")
        approver = helpers.make_user(self.conn, "approver")

        def told_after(name, error=None):
            job = mock.Mock(side_effect=error, return_value="done")
            with mock.patch.dict(registry.JOBS, {name: job}), mock.patch.object(registry, "log"):
                registry.run(name, self.conn, self.config)
            return len(notify.unread(self.conn, seun["id"]))

        locked = sqlite3.OperationalError("database is locked")
        self.assertEqual(told_after("push-webhooks", locked), 1)
        self.assertEqual(told_after("push-webhooks", locked), 1)
        # killed half-way, so nobody knows how it would have ended
        db.insert(self.conn, "job_runs", {"job": "push-webhooks", "started_at": util.now()})
        self.assertEqual(told_after("push-webhooks", locked), 1)
        self.assertEqual(told_after("close-statements", locked), 2)
        self.assertEqual(told_after("push-webhooks"), 2)
        self.assertEqual(told_after("push-webhooks", locked), 3)

        first = notify.unread(self.conn, seun["id"])[-1]
        self.assertEqual(first["subject"], "Job push-webhooks failed")
        self.assertIn("Error: database is locked.", first["body"])
        czech = notify.unread(self.conn, tomas["id"])[-1]
        self.assertEqual(czech["subject"], "Úloha push-webhooks selhala")
        self.assertIn("Chyba: database is locked.", czech["body"])
        self.assertEqual(notify.unread(self.conn, approver["id"]), [])


class NightlyTest(unittest.TestCase):
    def setUp(self):
        self.conn = helpers.make_conn()
        self.config = helpers.make_config()

    @mock.patch("larkspur.util.now", return_value="2025-03-31T10:00:00Z")
    def place_hold(self, name, currency, amount, days, now):
        account = helpers.make_account(self.conn, name=name, currency=currency)
        helpers.fund(self.conn, account["id"], amount)
        data = {"account_id": account["id"], "amount": amount, "reason": "Dispute", "days": days}
        holds.place(self.conn, self.config, data, "clerk@example.com")

    def test_expired_holds_are_listed_for_the_clerks(self):
        clerk = helpers.make_user(self.conn, "clerk")
        tomas = helpers.make_user(self.conn, "clerk", "tomas@example.com", locale="cs")
        self.place_hold("Kiln & Thistle", "EUR", 24000, 7)
        self.place_hold("Dílna U Jeřábu", "CZK", 150000, 8)
        self.place_hold("Pebblewick Prints", "EUR", 1250, 30)
        notes = [registry.run("expire-holds", self.conn, self.config, "2025-04-09")["note"]
                 for _ in range(2)]
        self.assertEqual(notes, ["2 holds expired", "0 holds expired"])
        english = "Holds released (2): Kiln & Thistle 240.00 €; Dílna U Jeřábu 1,500.00 Kč."
        czech = "Uvolněné blokace (2): Kiln & Thistle 240,00 €; Dílna U Jeřábu 1\u00a0500,00 Kč."
        for user, body in ((clerk, english), (tomas, czech)):
            bodies = [row["body"] for row in notify.unread(self.conn, user["id"])]
            self.assertEqual(bodies, [body])


class MailTest(unittest.TestCase):
    def setUp(self):
        self.conn = helpers.make_conn()
        self.config = helpers.make_config(notifications__mail_enabled=True)
        self.clerks = [f"{name}@example.com" for name in ("imogen", "radka", "tomas")]
        for email in self.clerks:
            helpers.make_user(self.conn, "clerk", email)
        notify.send(self.conn, "recon_open_lines", "clerk", filename="march.csv", count=2)

    def send_mail(self, *answers):
        """Run the job. There is one answer per mail, None or what the mail server objects to."""
        with mock.patch("smtplib.SMTP") as server:
            send = server.return_value.__enter__.return_value.send_message
            send.side_effect = answers
            row = registry.run("send-mail", self.conn, self.config)
        return row["status"], row["note"], [call.args[0]["To"] for call in send.call_args_list]

    def test_a_rejected_mail_does_not_stop_the_others(self):
        spam = smtplib.SMTPDataError(554, b"looks like spam")
        with self.assertLogs("larkspur.jobs.delivery", "WARNING"):
            result = self.send_mail(None, spam, None)
        self.assertEqual(result, ("ok", "2 of 3 mails sent", self.clerks))
        self.assertEqual(self.send_mail(None), ("ok", "1 of 1 mails sent", self.clerks[1:2]))

    def test_sent_mails_are_not_repeated_when_the_connection_breaks(self):
        lost = smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        with self.assertLogs("larkspur.jobs.delivery", "WARNING"):
            result = self.send_mail(None, lost)
        self.assertEqual(result, ("ok", "1 of 3 mails sent", self.clerks[:2]))
        with self.assertLogs("larkspur.jobs.registry", "ERROR"):
            self.assertEqual(self.send_mail(lost)[0], "failed")
        self.assertEqual(self.send_mail(None, None)[2], self.clerks[1:])

    def test_a_mail_server_out_of_reach_fails_the_job(self):
        with mock.patch("smtplib.SMTP", side_effect=ConnectionRefusedError("nobody there")):
            with self.assertLogs("larkspur.jobs.registry", "ERROR"):
                row = registry.run("send-mail", self.conn, self.config)
        self.assertEqual((row["status"], row["note"]), ("failed", "nobody there"))


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name) / "ledger.db")
        env = mock.patch.dict(os.environ, {"LARKSPUR_DB": self.path, "LARKSPUR_ENV": "development"})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_migrate(self):
        self.assertIn("003_payouts.sql", self.run_cli("migrate")[1])
        self.assertEqual(self.run_cli("migrate")[:2], (0, "up to date\n"))

    def test_create_user(self):
        argv = ("create-user", "imogen@example.com", "Imogen Tarrow", "approver",
                "--password-stdin")
        self.assertEqual(self.run_cli(*argv, stdin="kettle-and-toast\n")[0], 0)
        code, _, err = self.run_cli(*argv, stdin="kettle-and-toast\n")
        self.assertEqual((code, err), (2, "imogen@example.com already has an account\n"))
        with contextlib.closing(db.connect(self.path)) as conn:
            self.assertEqual(user_store.by_email(conn, "imogen@example.com")["role"], "approver")

    def test_run_job(self):
        code, out, _ = self.run_cli("run-job", "build-payout-batches", "--day", "2025-03-31")
        self.assertEqual((code, out), (0, "build-payout-batches: ok, nothing to pay out\n"))
        self.assertEqual(self.run_cli("run-job", "make-coffee")[0], 2)
        broken = mock.Mock(side_effect=RuntimeError("no luck"))
        with mock.patch.dict(registry.JOBS, {"prune-sessions": broken}):
            with self.assertLogs("larkspur.jobs.registry", "ERROR"):
                self.assertEqual(self.run_cli("run-job", "prune-sessions")[0], 1)


if __name__ == "__main__":
    unittest.main()
