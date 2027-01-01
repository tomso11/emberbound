from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from emberbound import classifier
from emberbound.commitments import preview_commitment
from emberbound.server import BODY_LIMITS, EmberboundServer
from emberbound.storage import Storage, _timestamp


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

        log_status, log_headers, ruling_log = self.request("GET", "/api/ruling-log")
        self.assertEqual(log_status, 200)
        self.assertEqual(ruling_log["format"], "emberbound-ruling-log")
        self.assertEqual(ruling_log["entry_count"], 1)
        self.assertTrue(log_headers["Content-Disposition"].startswith("attachment;"))
        csv_status, csv_headers, csv_body = self.request("GET", "/api/ruling-log.csv")
        self.assertEqual(csv_status, 200)
        self.assertIn("text/csv", csv_headers["Content-Type"])
        self.assertIn(b"proposal_source", csv_body if isinstance(csv_body, bytes) else csv_body.encode())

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

    def test_classification_failure_and_retry_preserve_state(self):
        payload = {"text": " Read a chapter \r\n\r\nWalked five miles\n Folded towels ", "provider": "openrouter"}
        labeled = [{"index": 0, "template_id": "reading", "tier": "small"},
                   {"index": 1, "template_id": "cardio", "tier": "standard"},
                   {"index": 2, "template_id": "unknown_category", "tier": None}]
        upstream = {"choices": [{"message": {"content": json.dumps({"rows": labeled})}}]}
        with patch.dict("os.environ", {"OPENROUTER_API_KEY": "http-test-fake-key"}), \
                patch.object(classifier, "_post_json", side_effect=[classifier.provider_error("openrouter", 429), upstream]) as post:
            status, _, before = self.request("GET", "/api/state")
            self.assertEqual(status, 200)
            openrouter = next(option for option in before["providers"] if option["id"] == "openrouter")
            self.assertTrue(openrouter["configured"])
            self.assertNotIn("http-test-fake-key", json.dumps(before))
            self.assertEqual(self.request("POST", "/api/classify", payload)[0], 400)
            post.assert_not_called()
            payload["confirm_destination"] = True
            status, _, error = self.request("POST", "/api/classify", payload)
            self.assertEqual(status, 502)
            self.assertIn("Retry", error["error"])
            status, _, preview = self.request("POST", "/api/classify", payload)
            self.assertEqual(status, 200)
            self.assertEqual(post.call_count, 2)
        self.assertEqual(self.request("GET", "/api/state")[2]["state"]["activities"], [])
        rows = preview["rows"]
        self.assertEqual([row["text"] for row in rows], ["Read a chapter", "Walked five miles", "Folded towels"])
        self.assertEqual(rows[2]["template_id"], "other")
        reviewed = {"type": "record_activities", "command_id": "reviewed-batch",
                    "rows": [{key: row[key] for key in ("text", "template_id", "tier")} for row in rows]}
        first = self.request("POST", "/api/command", reviewed)
        replay = self.request("POST", "/api/command", reviewed)
        self.assertEqual(first[0], 200)
        self.assertEqual(first[2]["result"], replay[2]["result"])
        self.assertEqual(len(replay[2]["state"]["activities"]), 3)
        self.assertEqual(replay[2]["state"]["training_xp"], 30)
        self.assertNotIn("http-test-fake-key", json.dumps(self.request("GET", "/api/export")[2]))

    def test_commitment_preview_due_postpone_and_complete(self):
        now = "2026-12-14T17:00:00Z"
        def timestamp(explicit=None):
            return _timestamp(explicit or now)

        with patch("emberbound.storage._timestamp", side_effect=timestamp), patch(
            "emberbound.server.preview_commitment", side_effect=lambda text, timezone: preview_commitment(text, timezone, now),
        ):
            status, _, draft = self.request("POST", "/api/commitment-preview", {"text": "Finish the proposal today at 1 pm"})
            self.assertEqual(status, 200)
            self.assertEqual(draft["preview"]["deadline"], "2026-12-14T13:00")
            self.assertEqual(draft["preview"]["timezone"], "America/New_York")
            fields = {key: draft["preview"][key] for key in ("title", "deadline", "stake")}
            status, _, created = self.request("POST", "/api/command", {"type": "create_commitment", "command_id": "fixture", **fields})
            self.assertEqual(status, 200)
            commitment = created["state"]["commitments"][0]
            self.assertFalse(commitment["due"])
            now = "2026-12-14T18:00:00Z"
            self.assertTrue(self.request("GET", "/api/state")[2]["state"]["commitments"][0]["due"])
            status, _, updated = self.request("POST", "/api/command", {"type": "postpone_commitment", "command_id": "later",
                                                    "id": commitment["id"], "expected_deadline": commitment["deadline"],
                                                    "deadline": "2026-12-15T13:00"})
            self.assertEqual(status, 200)
            [moved] = updated["state"]["commitments"]
            self.assertEqual(moved["id"], commitment["id"])
            self.assertFalse(moved["due"])
            self.assertEqual(moved["reschedule_history"][0]["from_deadline"], commitment["deadline"])
            now = "2026-12-15T18:00:00Z"
            self.assertTrue(self.request("GET", "/api/state")[2]["state"]["commitments"][0]["due"])
            status, _, completed = self.request("POST", "/api/command", {"type": "resolve_commitment", "command_id": "done",
                                                     "id": moved["id"], "status": "completed"})
            self.assertEqual(status, 200)
            self.assertFalse(completed["state"]["commitments"][0]["due"])
            self.assertEqual(completed["state"]["strain"], 0)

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
