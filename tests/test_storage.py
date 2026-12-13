import copy
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from emberbound import engine
from emberbound.storage import Conflict, Storage, encode


NOW = "2026-01-12T16:00:00+00:00"
LATER = "2026-01-12T17:00:00+00:00"
NEXT_DAY = "2026-01-13T16:00:00+00:00"


def activity(command_id="log-1", **changes):
    return {
        "command_id": command_id, "type": "record_activity",
        "text": "Finished a project session.", "template_id": "project", "tier": "standard",
        **changes,
    }


def envelope(source_id="report-1", revision=1, **changes):
    return {
        "schema_version": 1, "source_id": source_id, "revision": revision,
        "occurred_at": NOW, "text": "Finished a project session.",
        "template_id": "project", "tier": "small", "status": "completed",
        **changes,
    }


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Storage(self.temp.name, NOW)

    def import_batch(self, *reports, **options):
        return self.store.import_reports({"source": "fixture", "reports": list(reports), **options}, NOW)

    def test_concurrent_command_retries_and_restart_award_once(self):
        original = activity()
        second_store = Storage(self.temp.name, NOW)
        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(
                lambda i: (self.store if i % 2 else second_store).command(original, NOW), range(24)
            ))
        self.assertTrue(all(response["result"] == responses[0]["result"] for response in responses))
        with self.assertRaises(Conflict):
            self.store.command(activity(tier="milestone"), LATER)
        reopened = Storage(self.temp.name, LATER)
        self.assertEqual(reopened.command(original, LATER)["state"]["training_xp"], 20)
        snapshot = reopened.export(LATER)["snapshot"]
        self.assertEqual(len(snapshot["commands"]), 1)
        self.assertEqual(len(snapshot["state"]["activities"]), 1)

    def test_invalid_command_has_no_side_effects(self):
        with self.assertRaises(ValueError):
            self.store.command(activity(template_id="absent"), NOW)
        snapshot = self.store.export(NOW)["snapshot"]
        self.assertEqual(snapshot["commands"], [])
        self.assertEqual(snapshot["state"]["training_xp"], 0)
        self.assertEqual(self.store.command(activity(), NOW)["state"]["training_xp"], 20)

    def test_award_rolls_back_when_command_ledger_insert_fails(self):
        with sqlite3.connect(self.store.path) as db:
            db.execute("""
                CREATE TRIGGER stop_command BEFORE INSERT ON commands
                BEGIN SELECT RAISE(ABORT, 'fixture'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.command(activity(), NOW)
        with sqlite3.connect(self.store.path) as db:
            db.execute("DROP TRIGGER stop_command")
        self.assertEqual(self.store.get_state(NOW)["state"]["training_xp"], 0)
        self.assertEqual(self.store.command(activity(), NOW)["state"]["training_xp"], 20)

    def test_pending_envelope_and_cursor_persist_and_replay(self):
        pending = envelope(
            text="Completed a useful thing.", template_id=None,
            provenance={"original_timezone": "America/New_York", "duration_minutes": 23},
        )
        response = self.import_batch(pending, cursor="c1", expected_cursor=None)
        self.assertEqual(response["result"]["pending"], 1)
        self.assertEqual(response["state"]["training_xp"], 0)
        reopened = Storage(self.temp.name, LATER)
        monitoring = reopened.get_state(LATER)["monitoring"]
        self.assertEqual(monitoring["transport"]["cursors"], {"fixture": "c1"})
        self.assertEqual(monitoring["last_successful_import"], NOW)
        self.assertIsNotNone(monitoring["oldest_pending_report"])
        self.assertEqual(monitoring["reports"]["pending"], 1)
        export = reopened.export(LATER)
        self.assertEqual(export["snapshot"]["reports"][0]["envelope"], pending)
        retry = self.import_batch(pending, cursor="c1", expected_cursor=None)
        self.assertEqual(retry["result"]["duplicate"], 1)
        self.assertEqual(len(retry["state"]["activities"]), 1)

    def test_revisions_replace_award_and_keep_out_of_order_envelopes(self):
        first = self.import_batch(envelope(), cursor="c1")
        self.assertEqual(first["state"]["training_xp"], 10)
        revised = self.import_batch(envelope(revision=3, tier="substantial"), cursor="c2")
        self.assertEqual(revised["state"]["training_xp"], 35)
        self.assertEqual(revised["state"]["hero"]["growth_xp"], 17.5)
        stale = self.import_batch(envelope(revision=2, tier="milestone"), cursor="c3")
        self.assertEqual(stale["result"]["stale"], 1)
        self.assertEqual(stale["state"]["training_xp"], 35)
        unanswered = self.import_batch(envelope(revision=4, status="unknown"), cursor="c4")
        self.assertEqual(unanswered["state"]["training_xp"], 0)
        self.assertEqual(unanswered["state"]["activities"][0]["status"], "pending")
        snapshot = self.store.export(NOW)["snapshot"]
        self.assertEqual([row["revision"] for row in snapshot["reports"]], [1, 2, 3, 4])
        self.assertEqual(len(snapshot["state"]["activities"]), 1)

    def test_batch_applies_only_highest_revision_for_identity(self):
        result = self.import_batch(envelope(revision=2), envelope(revision=3, tier="milestone"))
        self.assertEqual([row["status"] for row in result["result"]["reports"]], ["stale", "accepted"])
        self.assertEqual(result["state"]["training_xp"], 50)

    def test_failed_award_mid_batch_rolls_back_envelopes_cursor_and_xp(self):
        self.import_batch(cursor="c1")
        with self.assertRaises(ValueError):
            self.import_batch(envelope(), envelope("report-2", template_id="absent"), cursor="c2")
        state = self.store.get_state(NOW)
        self.assertEqual(state["state"]["training_xp"], 0)
        self.assertEqual(state["monitoring"]["transport"]["cursors"], {"fixture": "c1"})
        self.assertEqual(state["monitoring"]["transport"]["status"], "error")
        self.assertEqual(self.store.export(NOW)["snapshot"]["reports"], [])
        result = self.import_batch(envelope(), cursor="c2", expected_cursor="c1")
        self.assertEqual(result["state"]["training_xp"], 10)

    def test_cursor_compare_and_swap_and_envelope_conflict(self):
        self.import_batch(envelope(), cursor="c1")
        with self.assertRaises(Conflict):
            self.import_batch(envelope("new"), cursor="c2", expected_cursor="outdated")
        with self.assertRaises(Conflict):
            self.import_batch(envelope("new"), cursor="c1", expected_cursor="outdated")
        with self.assertRaises(Conflict):
            self.import_batch(envelope(text="Changed without a revision."), cursor="c2", expected_cursor="c1")
        self.assertEqual(self.store.get_state(NOW)["monitoring"]["transport"]["cursors"], {"fixture": "c1"})

    def test_export_restore_round_trip_keeps_ledger_cursors_and_prior_save(self):
        self.store.command(activity(), NOW)
        self.import_batch(envelope(), cursor="c1")
        backup = self.store.export(NOW)
        self.store.command(activity("log-2"), NEXT_DAY)
        before_restore = self.store.export(NEXT_DAY)
        response = self.store.restore(backup, NEXT_DAY)
        self.assertEqual(response["state"]["training_xp"], 30)
        self.assertEqual(self.store.export(NEXT_DAY)["snapshot"], backup["snapshot"])
        path = Path(self.temp.name) / "backups" / response["result"]["pre_restore_backup"]
        self.assertEqual(json.loads(path.read_text())["snapshot"], before_restore["snapshot"])
        self.assertEqual(self.store.get_state(NEXT_DAY)["monitoring"]["last_verified_restore"], NEXT_DAY)
        self.assertEqual(self.store.command(activity(), NEXT_DAY)["state"]["training_xp"], 30)
        self.assertEqual(self.import_batch(envelope(), cursor="c1")["result"]["duplicate"], 1)

    def test_invalid_backup_does_not_touch_existing_save(self):
        self.store.command(activity(), NOW)
        backup = self.store.export(NOW)
        tampered = copy.deepcopy(backup)
        tampered["snapshot"]["state"]["training_xp"] = 10
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.store.restore(tampered, LATER)
        corrupt = copy.deepcopy(backup)
        corrupt["snapshot"]["commands"].append(corrupt["snapshot"]["commands"][0])
        corrupt.pop("sha256")
        corrupt["sha256"] = sha256(encode(corrupt).encode()).hexdigest()
        with self.assertRaisesRegex(ValueError, "conflicting ledger"):
            self.store.restore(corrupt, LATER)
        current = self.store.export(LATER)
        self.assertEqual(current["snapshot"], backup["snapshot"])
        self.assertEqual(list(self.store.backup_dir.glob("before-restore-*.json")), [])

    def test_backup_failure_does_not_undo_successful_command(self):
        with patch.object(self.store, "_save_backup", side_effect=OSError("synthetic failure")):
            self.assertEqual(self.store.command(activity(), NOW)["state"]["training_xp"], 20)
        self.assertIsNotNone(self.store.health(NOW)["monitoring"]["last_backup_error"])
        self.assertEqual(self.store.command(activity(), NOW)["state"]["training_xp"], 20)
        self.store.command(activity("log-2"), LATER)
        self.assertEqual(self.store.health(NOW)["monitoring"]["last_backup"], LATER)
        self.assertIsNone(self.store.health(NOW)["monitoring"]["last_backup_error"])

    def test_restore_fails_closed_when_pre_restore_backup_cannot_be_written(self):
        original = self.store.export(NOW)
        self.store.command(activity(), NOW)
        with patch.object(self.store, "_save_backup", side_effect=OSError("synthetic failure")):
            with self.assertRaisesRegex(ValueError, "before restoring"):
                self.store.restore(original, LATER)
        self.assertEqual(self.store.get_state(NOW)["state"]["training_xp"], 20)


if __name__ == "__main__":
    unittest.main()
