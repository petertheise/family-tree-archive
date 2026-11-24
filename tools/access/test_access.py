"""Tests for access.py against a fake Cloudflare API. Run: python3 -m unittest tools/access/test_access.py"""

import contextlib
import io
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(__file__))

ACCT = "acct123"
STATE = {}


def reset():
    STATE.clear()
    STATE["group"] = {
        "id": "grp1",
        "name": "family-archive-users",
        "include": [
            {"email": {"email": "alice@example.com"}},
            {"email": {"email": "Bob@Example.com"}},
            {"email_domain": {"domain": "never-touch.example"}},
        ],
        "exclude": [],
        "require": [],
    }
    STATE["puts"] = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, result, ok=True):
        body = json.dumps({"success": ok, "errors": [] if ok else [{"code": 1, "message": "bad"}], "result": result}).encode()
        self.send_response(200 if ok else 400)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/accounts?"):
            return self._send([{"id": ACCT, "name": "Family"}])
        if self.path.startswith(f"/accounts/{ACCT}/access/groups?"):
            return self._send([STATE["group"], {"id": "grp2", "name": "other", "include": []}])
        self._send(None, ok=False)

    def do_PUT(self):
        if self.path == f"/accounts/{ACCT}/access/groups/grp1":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            STATE["puts"].append(body)
            STATE["group"] = {**STATE["group"], **body}
            return self._send(STATE["group"])
        self._send(None, ok=False)


class AccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.environ["CF_API_BASE"] = f"http://127.0.0.1:{cls.srv.server_port}"
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
        os.environ.pop("CF_ACCOUNT_ID", None)
        import access
        access.API_BASE = os.environ["CF_API_BASE"]
        cls.access = access

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        reset()

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = self.access.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_list_lowercases_and_ignores_non_email_rules(self):
        code, out = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("2 address(es)", out)
        self.assertIn("bob@example.com", out)
        self.assertNotIn("never-touch", out)

    def test_check_is_case_insensitive(self):
        self.assertEqual(self.run_cli("check", "BOB@example.com")[0], 0)
        self.assertEqual(self.run_cli("check", "carol@example.com")[0], 1)

    def test_add_is_dry_run_without_yes(self):
        code, out = self.run_cli("add", "carol@example.com")
        self.assertEqual(code, 0)
        self.assertIn("dry run", out)
        self.assertEqual(STATE["puts"], [])

    def test_add_applies_and_preserves_other_rules(self):
        code, out = self.run_cli("add", "Carol@Example.com", "--yes")
        self.assertEqual(code, 0, out)
        include = STATE["puts"][0]["include"]
        self.assertIn({"email": {"email": "carol@example.com"}}, include)
        self.assertIn({"email_domain": {"domain": "never-touch.example"}}, include)
        self.assertEqual(STATE["puts"][0]["name"], "family-archive-users")

    def test_add_existing_is_noop(self):
        code, out = self.run_cli("add", "alice@example.com", "--yes")
        self.assertIn("no change", out)
        self.assertEqual(STATE["puts"], [])

    def test_remove_matches_case_insensitively(self):
        code, out = self.run_cli("remove", "bob@example.com", "--yes")
        self.assertEqual(code, 0, out)
        emails = [r["email"]["email"] for r in STATE["puts"][0]["include"] if "email" in r]
        self.assertEqual(emails, ["alice@example.com"])

    def test_refuses_to_remove_last_address(self):
        self.run_cli("remove", "bob@example.com", "--yes")
        code, out = self.run_cli("remove", "alice@example.com", "--yes")
        self.assertIn("last address", out)
        self.assertEqual(len(STATE["puts"]), 1)

    def test_rejects_non_email_input(self):
        for bad in ("*@example.com", "example.com", "Jody <j@example.com>", "a@b.com,c@d.com"):
            code, out = self.run_cli("add", bad, "--yes")
            self.assertNotEqual(code, 0, bad)
        self.assertEqual(STATE["puts"], [])


if __name__ == "__main__":
    unittest.main()
