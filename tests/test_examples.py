"""Run all three clients against a local synthetic REST API."""

import json
import os
from pathlib import Path
import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = (
    ("node", "node/mitchi.mjs"),
    ("python3", "python/mitchi.py"),
    ("bash", "curl/mitchi.sh"),
)
CAPTION = 'Draft "with quotes", a slash \\, and a line break.\nFixture text 🌌.'
CHANNEL_ID = "channel_fixture"
OPERATION_ID = "fixture_source_revision_1"
TOKEN = "synthetic-validation-token"
CURSOR = "fixture+cursor/has?symbols==&two\nlines"
TIMESTAMP = "2030-01-15T10:00:00Z"
CHANNEL = {
    "id": CHANNEL_ID,
    "projectKey": "workspace_fixture",
    "remoteAccountId": "provider_fixture",
    "name": "Example workspace",
    "provider": "bluesky",
    "state": "connected",
    "revision": 1,
    "grantedScopes": [],
    "createdAt": TIMESTAMP,
    "updatedAt": TIMESTAMP,
}
CAPABILITIES = {
    "revision": "capability_fixture",
    "verifiedAt": TIMESTAMP,
    "features": [{"feature": "text", "available": True, "requiredScopes": []}],
}
VALIDATION = {"postId": "post_fixture", "revision": 3, "valid": True, "issues": [],
              "validationToken": TOKEN, "expiresAt": TIMESTAMP}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, payload, status=200, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.handle_api()

    def do_POST(self):
        self.handle_api()

    def handle_api(self):
        settings = self.server.settings
        url = urlsplit(self.path)
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"]))) if self.command == "POST" else None
        key = self.headers.get("Idempotency-Key")
        self.server.calls.append((self.command, url.path, parse_qs(url.query), key, payload))
        if self.headers.get("Authorization") != "Bearer fixture-key":
            return self.reply({"code": "INVALID_API_KEY"}, 401)
        if url.path == "/v1/channels":
            if settings == "denied":
                return self.reply({"code": "INSUFFICIENT_SCOPE", "requestId": "req_fixture",
                                   "message": "echo fixture-key"}, 403)
            if settings == "redirect":
                return self.reply({}, 302, {"Location": "/redirect-target"})
            if url.query == "limit=30":
                return self.reply({"items": [CHANNEL], "nextCursor": CURSOR})
            if parse_qs(url.query) == {"limit": ["30"], "cursor": [CURSOR]}:
                channel = {**CHANNEL, "id": "other_fixture", "state": "disabled"}
                return self.reply({"items": [channel], "nextCursor": CURSOR if settings == "loop" else None})
        if url.path == "/v1/channels/" + CHANNEL_ID:
            return self.reply({**CHANNEL, "state": "disabled"} if settings == "disconnected" else CHANNEL)
        if url.path == "/v1/channels/" + CHANNEL_ID + "/capabilities":
            return self.reply({**CAPABILITIES, "features": []} if settings == "no-text" else CAPABILITIES)
        if url.path == "/v1/posts" and self.command == "POST":
            return self.reply({"id": "post_fixture", "revision": 3, "state": "draft",
                               "projectKey": "workspace_fixture", **payload, "createdAt": TIMESTAMP,
                               "updatedAt": TIMESTAMP}, 201)
        if url.path == "/v1/posts/post_fixture/validate" and self.command == "POST":
            if settings == "invalid":
                issue = {"path": "/sharedContent/segments/0/text", "code": "TEXT_TOO_LONG",
                         "severity": "error", "message": "Fixture rejected caption."}
                return self.reply({**VALIDATION, "valid": False, "issues": [issue]})
            if settings == "stale":
                return self.reply({**VALIDATION, "revision": 4})
            return self.reply(VALIDATION)
        return self.reply({"code": "UNEXPECTED_FIXTURE_REQUEST"}, 404)


class ExamplesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def run_client(self, client, *args, scenario="", **overrides):
        self.server.settings = scenario
        self.server.calls = []
        env = {
            **os.environ,
            "MITCHI_TEST_PORT": str(self.server.server_port),
            "MITCHI_REST_KEY": "fixture-key",
            "MITCHI_CHANNEL_ID": CHANNEL_ID,
            "MITCHI_DRAFT_TEXT": CAPTION,
            "MITCHI_OPERATION_ID": OPERATION_ID,
            "NO_PROXY": "127.0.0.1",
            "no_proxy": "127.0.0.1",
            **overrides,
        }
        result = subprocess.run([*client, *args], cwd=ROOT, env=env, timeout=10,
                                capture_output=True, text=True, check=False)
        for sensitive in (TOKEN, "fixture-key"):
            self.assertNotIn(sensitive, result.stdout + result.stderr)
        return result, self.server.calls[:]

    def test_read_default_and_opaque_cursor(self):
        for client in CLIENTS:
            with self.subTest(client=client):
                result, calls = self.run_client(client)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([json.loads(line)["id"] for line in result.stdout.splitlines()],
                                 [CHANNEL_ID, "other_fixture"])
                self.assertEqual([call[0:3] for call in calls], [
                    ("GET", "/v1/channels", {"limit": ["30"]}),
                    ("GET", "/v1/channels", {"limit": ["30"], "cursor": [CURSOR]}),
                ])

    def test_rejects_unapproved_or_incomplete_write_and_real_key_in_loopback(self):
        for client in CLIENTS:
            for args, overrides in (
                (("draft",), {}),
                (("draft", "--approve-draft"), {"MITCHI_CHANNEL_ID": "../posts"}),
                (("draft", "--approve-draft"), {"MITCHI_OPERATION_ID": "short"}),
                (("draft", "--approve-draft"), {"MITCHI_DRAFT_TEXT": "  \n "}),
                (("channels",), {"MITCHI_REST_KEY": "another-synthetic-key"}),
            ):
                with self.subTest(client=client, args=args, overrides=overrides):
                    result, calls = self.run_client(client, *args, **overrides)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(calls, [])

    def test_preflight_blocks_write(self):
        for client in CLIENTS:
            for scenario, expected_requests in (("disconnected", 1), ("no-text", 2)):
                with self.subTest(client=client, scenario=scenario):
                    result, calls = self.run_client(client, "draft", "--approve-draft", scenario=scenario)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual([call[0] for call in calls], ["GET"] * expected_requests)

    def test_create_and_validate_replay_with_stable_keys(self):
        for client in CLIENTS:
            with self.subTest(client=client):
                result, calls = self.run_client(client, "draft", "--approve-draft")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([json.loads(line) for line in result.stdout.splitlines()], [
                    {"id": "post_fixture", "revision": 3, "state": "draft"},
                    {"postId": "post_fixture", "revision": 3, "valid": True, "issues": []},
                ])
                self.assertEqual([call[:2] for call in calls], [
                    ("GET", "/v1/channels/" + CHANNEL_ID),
                    ("GET", "/v1/channels/" + CHANNEL_ID + "/capabilities"),
                    ("POST", "/v1/posts"),
                    ("POST", "/v1/posts/post_fixture/validate"),
                ])
                self.assertEqual(calls[2][3:], (OPERATION_ID + "-create", {
                    "title": "API example draft",
                    "sharedContent": {"segments": [{"text": CAPTION, "media": []}]},
                    "targets": [{"channelId": CHANNEL_ID, "settings": {"provider": "bluesky"}}],
                }))
                self.assertEqual(calls[3][3:], (OPERATION_ID + "-validate", {"expectedRevision": 3}))
                replay, replay_calls = self.run_client(client, "draft", "--approve-draft")
                self.assertEqual(replay.returncode, 0, replay.stderr)
                self.assertEqual(replay_calls, calls)

    def test_safe_errors_and_bounded_reads(self):
        for client in CLIENTS:
            for scenario, expected_requests in (("denied", 1), ("redirect", 1), ("loop", 2)):
                with self.subTest(client=client, scenario=scenario):
                    result, calls = self.run_client(client, scenario=scenario)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual([call[0] for call in calls], ["GET"] * expected_requests)
                    if scenario == "denied":
                        self.assertIn("INSUFFICIENT_SCOPE", result.stderr)
                        self.assertIn("req_fixture", result.stderr)

    def test_invalid_or_mismatched_revision_keeps_original_receipt(self):
        for client in CLIENTS:
            for scenario in ("invalid", "stale"):
                with self.subTest(client=client, scenario=scenario):
                    result, calls = self.run_client(client, "draft", "--approve-draft", scenario=scenario)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(len(calls), 4)
                    receipts = [json.loads(line) for line in result.stdout.splitlines()]
                    self.assertEqual(receipts[0], {"id": "post_fixture", "revision": 3, "state": "draft"})
                    if scenario == "invalid":
                        self.assertIs(receipts[1]["valid"], False)
                        self.assertEqual(receipts[1]["issues"][0]["code"], "TEXT_TOO_LONG")
                    else:
                        self.assertEqual(len(receipts), 1)


if __name__ == "__main__":
    unittest.main()
