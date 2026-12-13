from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from emberbound.server import BODY_LIMITS, EmberboundServer
from emberbound.storage import Storage


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.web = Path(cls.temp.name) / "web"
        cls.web.mkdir()
        cls.web.joinpath("index.html").write_text("<!doctype html><title>Fixture</title>")
        cls.web.joinpath("assets").mkdir()
        cls.web.joinpath("assets/safe.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        cls.web.joinpath("hidden.txt").write_text("unserved")
        cls.web.joinpath("assets/escape.svg").symlink_to(cls.web.parent / "outside.svg")
        cls.web.parent.joinpath("outside.svg").write_text("unserved")

    def setUp(self):
        data = TemporaryDirectory(dir=self.temp.name)
        self.addCleanup(data.cleanup)
        self.server = EmberboundServer(Storage(data.name), port=0, web_dir=self.web)
        self.port = self.server.server_port
        thread = Thread(target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            request_headers = dict(headers or {})
            if isinstance(body, dict):
                request_headers.setdefault("Content-Type", "application/json")
                body = json.dumps(body)
            connection.request(method, path, body, request_headers)
            response = connection.getresponse()
            data = response.read()
            if data and response.getheader("Content-Type", "").startswith("application/json"):
                data = json.loads(data)
            return response.status, dict(response.getheaders()), data
        finally:
            connection.close()

    def test_home_assets_and_no_directory_escape(self):
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Fixture", body)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(self.request("GET", "/assets/safe.svg")[0], 200)
        self.assertEqual(self.request("GET", "/assets/%2e%2e/hidden.txt")[0], 404)
        self.assertEqual(self.request("GET", "/assets/escape.svg")[0], 404)
        self.assertEqual(self.request("GET", "/hidden.txt")[0], 404)

    def test_loopback_and_origin_protection(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.request("GET", "/api/state", headers={"Host": "foreign.example"})[0], 403)
        self.assertEqual(self.request("GET", "/api/state", headers={"Host": "127.0.0.1:1"})[0], 403)
        status, headers, _ = self.request(
            "POST", "/api/command", {"command_id": "foreign", "type": "depart", "route_type": "combat"},
            headers={"Origin": "https://foreign.example"},
        )
        self.assertEqual(status, 403)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(self.request("GET", "/api/state", headers={"Origin": "null"})[0], 403)
        self.assertEqual(self.request("GET", "/api/state", headers={
            "Host": f"localhost:{self.port}", "Origin": f"http://localhost:{self.port}",
        })[0], 200)
        self.assertIsNone(self.request("GET", "/api/state")[2]["state"]["expedition"])

    def test_json_validation_and_size_limit(self):
        json_header = {"Content-Type": "application/json"}
        for malformed in ('{"text":', '{"text":"one","text":"two"}', '{"text":"a","n":1e999}', '[]'):
            with self.subTest(malformed=malformed):
                self.assertEqual(self.request("POST", "/api/preview", malformed, json_header)[0], 400)
        self.assertEqual(self.request("POST", "/api/preview", '{}', {"Content-Type": "text/plain"})[0], 400)
        oversized = {**json_header, "Content-Length": str(BODY_LIMITS["/api/preview"] + 1)}
        self.assertEqual(self.request("POST", "/api/preview", b"", oversized)[0], 413)
        self.assertEqual(self.request("POST", "/api/unknown", {})[0], 404)

    def test_preview_command_idempotency_export_and_restore(self):
        before = self.request("GET", "/api/state")[2]
        self.assertIn("templates", before["catalog"])
        self.assertEqual(before["state"]["training_xp"], 0)
        status, headers, backup = self.request("GET", "/api/export")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Disposition"].startswith("attachment;"))

        activity = {"text": "Worked on a project.", "template_id": "project", "tier": "substantial"}
        status, _, result = self.request("POST", "/api/preview", activity)
        self.assertEqual(status, 200)
        self.assertEqual(result["preview"]["xp"], 35)
        self.assertEqual(self.request("GET", "/api/state")[2]["state"]["training_xp"], 0)

        command = {**activity, "command_id": "fixture", "type": "record_activity"}
        first = self.request("POST", "/api/command", command)
        second = self.request("POST", "/api/command", command)
        self.assertEqual(first[0], 200)
        self.assertEqual(first[2]["result"], second[2]["result"])
        self.assertEqual(second[2]["state"]["training_xp"], 35)
        self.assertEqual(self.request("POST", "/api/command", {**command, "tier": "small"})[0], 409)

        restored = self.request("POST", "/api/restore", {"backup": backup})
        self.assertEqual(restored[0], 200)
        self.assertEqual(restored[2]["state"]["training_xp"], 0)
        health = self.request("GET", "/api/health")[2]
        self.assertTrue(health["ok"])
        self.assertIsNotNone(health["monitoring"]["last_verified_restore"])

    def test_browser_restore_preserves_expedition_seed(self):
        command = {"command_id": "begin", "type": "depart", "route_type": "combat"}
        started = self.request("POST", "/api/command", command)[2]["state"]
        exported = self.request("GET", "/api/export")[2]
        body = {"backup_json": json.dumps(exported)}
        restored = self.request("POST", "/api/restore", body)
        self.assertEqual(restored[0], 200)
        self.assertEqual(restored[2]["state"]["expedition"], started["expedition"])
        self.assertEqual(self.request("POST", "/api/restore", {"backup_json": "{"})[0], 400)

    def test_import_and_conflict(self):
        report = {
            "schema_version": 1, "source_id": "remote-activity", "revision": 1,
            "text": "Completed a strength workout.", "template_id": "strength", "tier": "small",
            "status": "completed", "occurred_at": "2026-01-12T11:00:00-05:00",
        }
        body = {"reports": [report], "source": "fixture", "cursor": "first"}
        status, _, imported = self.request("POST", "/api/import", body)
        self.assertEqual(status, 200)
        self.assertEqual(imported["state"]["training_xp"], 10)
        amended = {**body, "reports": [{**report, "tier": "substantial"}], "cursor": "next"}
        self.assertEqual(self.request("POST", "/api/import", amended)[0], 409)
        monitoring = self.request("GET", "/api/health")[2]["monitoring"]
        self.assertEqual(monitoring["transport"]["cursors"]["fixture"], "first")


if __name__ == "__main__":
    unittest.main()
