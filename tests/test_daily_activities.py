"""Regression coverage for reviewed activity batches and local examples."""

from hashlib import sha256
from tempfile import TemporaryDirectory
import unittest

from emberbound import engine
from emberbound.storage import Conflict, Storage, encode


NOW = "2026-04-24T12:00:00Z"


class DailyActivityTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Storage(directory.name, NOW)

    def command(self, kind, command_id=None, **payload):
        return self.store.command({"type": kind, "command_id": command_id or kind, **payload}, NOW)

    def test_batch_is_atomic_idempotent_and_keeps_pending_rows(self):
        rows = [
            {"text": "  A chapter over lunch  ", "template_id": "reading", "tier": "small", "save_example": True},
            {"text": "Sorted the storage room", "template_id": "other", "tier": "milestone"},
            {"text": "Weight training", "template_id": "strength", "tier": None},
        ]
        with self.assertRaisesRegex(ValueError, "known activity template"):
            self.command("record_activities", rows=[rows[0], {**rows[1], "template_id": "made-up"}])
        before = self.store.get_state(NOW)["state"]
        self.assertEqual((before["activities"], before["activity_examples"]), ([], []))

        first = self.command("record_activities", rows=rows)
        retry = self.command("record_activities", rows=rows)
        self.assertEqual(first, retry)
        saved = retry["state"]["activities"]
        self.assertEqual([row["text"] for row in saved], [row["text"].strip() for row in rows])
        self.assertEqual([row["xp"] for row in saved], [10, 0, 0])
        self.assertEqual([row["status"] for row in saved], ["confirmed", "pending", "pending"])
        self.assertEqual(retry["result"]["pending"], 2)
        self.assertEqual(len(retry["state"]["activity_examples"]), 1)
        with self.assertRaises(Conflict):
            self.command("record_activities", rows=rows[:2])

        no_tier = self.command("resolve_activity", id=saved[2]["id"], template_id="strength")
        self.assertEqual(no_tier["result"]["activity"]["xp"], 0)
        rated = self.command("resolve_activity", "now-rated", id=saved[2]["id"], tier="standard")
        self.assertEqual(rated["state"]["training_xp"], 30)

    def test_reassign_other_to_custom_category_and_edit_or_remove_example(self):
        pending = self.command("record_activities", rows=[{"text": "Dusted the shelves", "template_id": "other"}])
        activity_id = pending["result"]["activities"][0]["id"]
        created = self.command("create_activity_category", name="Home maintenance", attribute="resolve", default_tier="small")
        category = created["result"]["category"]
        self.assertIn(category, created["catalog"]["templates"])
        resolved = self.command("resolve_activity", id=activity_id, template_id=category["id"], tier="standard",
                                save_example=True)
        self.assertEqual(resolved["result"]["activity"]["allocation"], {"resolve": 20})
        example = resolved["state"]["activity_examples"][0]
        updated = self.command("save_activity_example", id=example["id"], text="Dusted the bookcase",
                               template_id=category["id"], tier="small")
        self.assertEqual(updated["result"]["example"], {**example, "text": "Dusted the bookcase", "tier": "small"})
        self.assertEqual(updated["state"]["training_xp"], 20)

        exported = self.store.export(NOW)
        restored = self.store.restore(exported, NOW)
        self.assertEqual(restored["state"]["activity_examples"], updated["state"]["activity_examples"])
        self.assertIn(category, restored["catalog"]["templates"])
        removed = self.command("delete_activity_example", id=example["id"])
        self.assertEqual(removed["state"]["activity_examples"], [])

    def test_backup_created_before_examples_and_categories_still_restores(self):
        backup = self.store.export(NOW)
        del backup["snapshot"]["state"]["activity_examples"]
        del backup["snapshot"]["state"]["activity_categories"]
        backup["snapshot"]["state"].pop("ruling_log", None)
        del backup["sha256"]
        backup["sha256"] = sha256(encode(backup).encode()).hexdigest()
        restored = self.store.restore(backup, NOW)
        self.assertEqual(restored["state"]["activity_examples"], [])
        self.assertEqual(restored["state"]["activity_categories"], [])
        self.assertIn(engine.OTHER_ACTIVITY, {row["id"] for row in restored["catalog"]["templates"]})
