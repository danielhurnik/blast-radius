import tempfile
import unittest
from pathlib import Path

from helpers import Client, make_config
from larkspur.config import load_config, parse_yaml
from larkspur.errors import ConfigError, MethodNotAllowed, NotFound
from larkspur.web.router import Router


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.router = Router()
        self.router.add("GET", "/things/latest", "latest", role=None)
        self.router.add("GET", "/things/{id}", "show")
        self.router.add("POST", "/things/{id}/parts/{part}", "part", role="admin")

    def test_first_match_wins(self):
        route, params = self.router.match("GET", "/things/latest")
        self.assertEqual((route.handler, route.role, params), ("latest", None, {}))

    def test_placeholders(self):
        route, params = self.router.match("POST", "/things/7/parts/a-b")
        self.assertEqual(route.role, "admin")
        self.assertEqual(params, {"id": "7", "part": "a-b"})

    def test_unknown_path_and_method(self):
        with self.assertRaises(NotFound):
            self.router.match("GET", "/things/7/parts")
        with self.assertRaises(MethodNotAllowed):
            self.router.match("DELETE", "/things/7")


class RequestTest(unittest.TestCase):
    def test_unknown_route_and_method(self):
        client = Client()
        status, body = client.get("/api/nothing")
        self.assertEqual((status, body["error"]["code"]), (404, "not_found"))
        status, body = client.delete("/api/accounts")
        self.assertEqual((status, body["error"]["code"]), (405, "method_not_allowed"))

    def test_malformed_json(self):
        client = Client()
        for body in (b"{", b"[1]"):
            self.assertEqual(client.raw("POST", "/api/accounts", body=body).status, 422)

    def test_session_and_role_are_required(self):
        client = Client("viewer")
        status, body = client.post("/api/accounts", {"name": "Pebblewick Prints"})
        self.assertEqual((status, body["error"]["code"]), (403, "forbidden"))
        client.token = None
        status, body = client.get("/api/accounts")
        self.assertEqual((status, body["error"]["code"]), (401, "unauthorized"))

    def test_paging_limits(self):
        client = Client(config=make_config(server__page_size=2, server__max_page_size=3))
        for query, expected in (({}, 2), ({"limit": 1}, 1), ({"limit": 500}, 3)):
            self.assertEqual(client.get("/api/accounts", **query)[1]["limit"], expected)
        status, body = client.get("/api/accounts", offset="-1")
        self.assertEqual((status, body["error"]["field"]), (422, "offset"))


class ConfigTest(unittest.TestCase):
    def test_yaml_subset(self):
        text = (
            "# head\n"
            "a:\n"
            "  b: 12  # unit\n"
            '  c: "01:00"\n'
            '  d: "# kept"\n'
            "  list:\n"
            "    - EUR\n"
            "    - 5\n"
            "e: true\n"
            "f: null\n"
            "g: every 5m\n"
        )
        self.assertEqual(
            parse_yaml(text),
            {
                "a": {"b": 12, "c": "01:00", "d": "# kept", "list": ["EUR", 5]},
                "e": True,
                "f": None,
                "g": "every 5m",
            },
        )

    def test_yaml_errors_name_the_line(self):
        for text in ("a: 1\n b: 2\n", "a: 1\nb\n", "a: 1\nb: [1, 2]\n", "a: 1\na: 2\n"):
            with self.subTest(text=text), self.assertRaisesRegex(ConfigError, "line 2"):
                parse_yaml(text)

    def test_files_are_layered(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "base.yaml").write_text(
                "x:\n  one: 1\n  two: 2\nlist:\n  - a\n  - b\n", encoding="utf-8"
            )
            Path(folder, "qa.yaml").write_text("x:\n  two: 3\nlist:\n  - c\n", encoding="utf-8")
            config = load_config("qa", directory=folder, environ={})
            self.assertEqual(config.get("x"), {"one": 1, "two": 3})
            self.assertEqual(config.get("list"), ["c"])
            with self.assertRaises(ConfigError):
                load_config("elsewhere", directory=folder, environ={})

    def test_environment_overrides(self):
        environ = {
            "LARKSPUR_ENV": "production",
            "LARKSPUR_DB": "/tmp/other.db",
            "LARKSPUR_PORT": "9000",
            "LARKSPUR_SMTP_PASSWORD": "not-a-real-one",
        }
        config = load_config(environ=environ)
        self.assertEqual(config.env, "production")
        self.assertEqual(config.get("database.path"), "/tmp/other.db")
        self.assertEqual(config.get("server.port"), 9000)
        self.assertEqual(config.get("notifications.smtp_password"), "not-a-real-one")
        with self.assertRaises(ConfigError):
            load_config(environ={"LARKSPUR_PORT": "http"})

    def test_staging_has_a_low_approval_limit_for_every_currency(self):
        usual = load_config("production", environ={}).get("payouts.approval_limit")
        staging = load_config("staging", environ={})
        limits = staging.get("payouts.approval_limit")
        self.assertEqual(set(limits), set(staging.get("ledger.currencies")))
        for currency, limit in limits.items():
            self.assertLess(limit, usual[currency] / 10, currency)

    def test_missing_key(self):
        config = make_config()
        self.assertEqual(config.get("server.nothing", 5), 5)
        with self.assertRaises(ConfigError):
            config.get("server.nothing")


if __name__ == "__main__":
    unittest.main()
