"""Ruling log persistence, corrections, hosted export, and classifier evaluation."""

from hashlib import sha256
import json
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from emberbound import engine, rulings
from emberbound.storage import Storage, encode


NOW = "2026-05-02T15:00:00+00:00"
LATER = "2026-05-02T16:00:00+00:00"


class RulingLogTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Storage(self.temp.name, NOW)

    def command(self, kind, command_id=None, **payload):
        return self.store.command({"type": kind, "command_id": command_id or kind, "actor": "player_ui", **payload}, NOW)

    def test_preview_proposal_is_stored_beside_the_player_ruling(self):
        saved = self.command("record_activities", rows=[{
            "text": "Read a chapter", "template_id": "reading", "tier": "small",
            "proposal": {
                "source": "model", "provider": "openrouter", "model": "openrouter/free",
                "text": "Read a chapter", "template_id": "reading", "tier": "standard",
                "status": None, "confidence": None, "rationale": None,
            },
        }])
        log = saved["state"]["ruling_log"]
        self.assertEqual(len(log), 1)
        entry = log[0]
        self.assertEqual(entry["kind"], "initial")
        self.assertEqual(entry["actor"], "player_ui")
        self.assertEqual(entry["original_text"], "Read a chapter")
        self.assertEqual(entry["proposal"]["source"], "model")
        self.assertEqual(entry["proposal"]["model"], "openrouter/free")
        self.assertEqual(entry["proposal"]["tier"], "standard")
        self.assertEqual(entry["ruling"]["tier"], "small")
        self.assertTrue(entry["disagreement"])
        self.assertEqual(saved["state"]["training_xp"], 10)

    def test_changing_a_ruling_appends_and_recalculates_xp_including_misses(self):
        saved = self.command("record_activities", rows=[{
            "text": "Read a chapter", "template_id": "reading", "tier": "standard",
        }])
        activity_id = saved["result"]["activities"][0]["id"]
        self.assertEqual(saved["state"]["training_xp"], 20)
        missed = self.command("resolve_activity", "mark-missed", id=activity_id, template_id="reading",
                              tier="standard", status="missed")
        self.assertEqual(missed["state"]["training_xp"], 0)
        self.assertEqual(missed["result"]["activity"]["report_status"], "missed")
        self.assertEqual(missed["result"]["activity"]["status"], "recorded")
        restored = self.command("resolve_activity", "mark-done", id=activity_id, template_id="reading",
                                tier="substantial", status="completed")
        self.assertEqual(restored["state"]["training_xp"], 35)
        self.assertEqual(restored["state"]["hero"]["attributes"]["intellect"]["xp"], 28)
        log = restored["state"]["ruling_log"]
        self.assertEqual([row["kind"] for row in log], ["initial", "revision", "revision"])
        self.assertEqual(log[1]["ruling"]["status"], "missed")
        self.assertEqual(log[1]["previous_ruling"]["xp"], 20)
        self.assertEqual(log[2]["ruling"]["tier"], "substantial")
        self.assertEqual(log[0]["proposal"]["source"], "default")

    def test_import_revision_records_actor_and_unknown_or_prior_proposal(self):
        report = {
            "schema_version": 1, "source_id": "walk-1", "revision": 1, "occurred_at": NOW,
            "text": "Walked five miles", "status": "completed", "template_id": "cardio", "tier": "standard",
        }
        first = self.store.import_reports({"source": "fixture", "reports": [report]}, NOW)
        self.assertEqual(first["state"]["ruling_log"][0]["actor"], "import")
        self.assertEqual(first["state"]["ruling_log"][0]["proposal"]["source"], "unknown")
        revised = self.store.import_reports({"source": "fixture", "reports": [{**report, "revision": 2, "status": "missed"}]}, LATER)
        log = revised["state"]["ruling_log"]
        self.assertEqual(len(log), 2)
        self.assertEqual(log[1]["kind"], "revision")
        self.assertEqual(log[1]["actor"], "import")
        self.assertEqual(log[1]["ruling"]["status"], "missed")
        self.assertEqual(revised["state"]["training_xp"], 0)

    def test_old_save_without_ruling_log_backfills_unknown_proposals(self):
        self.command("record_activity", text="Read a chapter", template_id="reading", tier="standard")
        with sqlite3.connect(self.store.path) as db:
            state = json.loads(db.execute("SELECT state FROM save WHERE id = 1").fetchone()[0])
            state.pop("ruling_log", None)
            db.execute("UPDATE save SET state = ? WHERE id = 1", (encode(state),))
        reopened = Storage(self.temp.name, LATER)
        log = reopened.get_state(LATER)["state"]["ruling_log"]
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["kind"], "backfill")
        self.assertEqual(log[0]["actor"], "backfill")
        self.assertEqual(log[0]["proposal"]["source"], "unknown")
        self.assertEqual(log[0]["ruling"]["template_id"], "reading")
        engine.validate_state(reopened.export(LATER)["snapshot"]["state"])

    def test_old_backup_without_ruling_log_restores_and_stays_exportable(self):
        self.command("record_activity", text="Read a chapter", template_id="reading", tier="small")
        backup = self.store.export(NOW)
        del backup["snapshot"]["state"]["ruling_log"]
        del backup["sha256"]
        backup["sha256"] = sha256(encode(backup).encode()).hexdigest()
        restored = self.store.restore(backup, LATER)
        self.assertEqual(restored["state"]["activities"][0]["tier"], "small")
        log = self.store.export(LATER)["snapshot"]["state"]["ruling_log"]
        self.assertEqual(log[0]["proposal"]["source"], "unknown")
        self.assertEqual(self.store.export_ruling_log(LATER)["entries"][0]["activity_id"],
                         restored["state"]["activities"][0]["id"])

    def test_ruling_log_json_and_csv_export_include_eval_fields(self):
        self.command("record_activities", rows=[{
            "text": "Folded towels", "template_id": "other", "tier": None,
            "proposal": {
                "source": "rules", "provider": "local", "model": None, "text": "Folded towels",
                "template_id": "other", "tier": None, "rationale": "Review this activity for a matching category.",
            },
        }])
        document = self.store.export_ruling_log(NOW)
        self.assertEqual(document["format"], rulings.LOG_FORMAT)
        self.assertEqual(document["schema_version"], 1)
        entry = document["entries"][0]
        for key in ("original_text", "proposal", "ruling", "actor", "at", "disagreement"):
            self.assertIn(key, entry)
        csv_text = self.store.export_ruling_log(NOW, "csv")
        header = csv_text.splitlines()[0]
        self.assertIn("proposal_source", header)
        self.assertIn("ruling_tier", header)
        self.assertIn("Folded towels", csv_text)
        self.assertNotIn("OPENROUTER", csv_text)
