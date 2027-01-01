"""Exercise the hosted save adapter's D1 SQL against transactional SQLite."""

import asyncio
from os import urandom
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from emberbound.cloud_save import CloudSave, CloudUnavailable, D1Save
from emberbound.storage import Conflict, Storage

NOW = "2026-04-24T12:00:00Z"
MIGRATION = Path(__file__).resolve().parent.parent / "cloud/migrations/0001_save.sql"


class D1Statement:
    def __init__(self, database, sql, values=()):
        self.database, self.sql, self.values = database, sql, values

    def bind(self, *values):
        return D1Statement(self.database, self.sql, values)

    async def raw(self):
        rows = self.database.execute(self.sql, self.values).fetchall()
        return SimpleNamespace(to_py=lambda: [list(row) for row in rows])


class D1Binding:
    def __init__(self, database):
        self.database = database
        self.fail_during_batch = False
        self.lose_commit_response = False

    def prepare(self, sql):
        return D1Statement(self.database, sql)

    async def batch(self, statements):
        await asyncio.sleep(0)
        with self.database:
            results = []
            for index, statement in enumerate(statements):
                if self.fail_during_batch and index == 2:
                    raise sqlite3.OperationalError("Quota exceeded")
                result = self.database.execute(statement.sql, statement.values)
                results.append(SimpleNamespace(success=True, meta=SimpleNamespace(changes=result.rowcount)))
        if self.lose_commit_response:
            self.lose_commit_response = False
            raise TimeoutError("Response lost after commit")
        return results


class CloudSaveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(MIGRATION.read_text())
        self.binding = D1Binding(db)
        self.first = CloudSave(D1Save(self.binding))
        self.second = CloudSave(D1Save(self.binding))
        self.revision = (await self.first.get_state(NOW))["revision"]

    def command(self, **fields):
        return {
            "type": "record_activities", "command_id": "first-batch", "expected_revision": self.revision,
            "rows": [{"text": "Read a chapter", "template_id": "reading", "tier": "small"}], **fields,
        }

    async def test_same_request_replays_after_lost_response(self):
        self.binding.lose_commit_response = True
        with self.assertRaises(CloudUnavailable):
            await self.first.command(self.command(), NOW)
        retry = await self.second.command(self.command(), NOW)
        self.assertEqual(retry["revision"], self.revision + 1)
        self.assertEqual(retry["state"]["training_xp"], 10)
        self.assertEqual(len(retry["state"]["activities"]), 1)
        with self.assertRaises(Conflict):
            await self.second.command(self.command(rows=[{"text": "Other"}]), NOW)

    async def test_simultaneous_devices_only_commit_one_distinct_mutation(self):
        first, second = await asyncio.gather(
            self.first.command(self.command(), NOW),
            self.second.command(self.command(command_id="second-batch"), NOW),
            return_exceptions=True,
        )
        self.assertEqual(sum(isinstance(result, Conflict) for result in (first, second)), 1)
        state = await self.second.get_state(NOW)
        self.assertEqual(state["revision"], self.revision + 1)
        self.assertEqual(state["state"]["training_xp"], 10)

    async def test_concurrent_identical_retry_does_not_conflict(self):
        first, second = await asyncio.gather(
            self.first.command(self.command(), NOW), self.second.command(self.command(), NOW),
        )
        self.assertEqual(first, second)

    async def test_failed_batch_does_not_publish_partial_snapshot(self):
        self.binding.fail_during_batch = True
        with self.assertRaises(CloudUnavailable):
            await self.first.command(self.command(), NOW)
        unchanged = await self.second.get_state(NOW)
        self.assertEqual(unchanged["revision"], self.revision)
        self.assertEqual(unchanged["state"]["activities"], [])
        self.binding.fail_during_batch = False
        saved = await self.second.command(self.command(), NOW)
        self.assertEqual(saved["state"]["training_xp"], 10)

    async def test_adapter_round_trips_snapshots_with_multiple_ordered_chunks(self):
        snapshot = urandom(200_000)
        adapter = D1Save(self.binding)
        self.assertTrue(await adapter.compare_and_swap(self.revision, snapshot))
        self.assertEqual(await adapter.read(), (self.revision + 1, snapshot))
        self.binding.database.execute("DELETE FROM emberbound_save_chunk WHERE position = 1")
        with self.assertRaises(CloudUnavailable):
            await adapter.read()

    async def test_verified_local_backup_import_and_failed_restore(self):
        with TemporaryDirectory() as directory:
            local = Storage(directory, NOW)
            local.command({"type": "record_activity", "command_id": "local", "text": "Lifted weights"}, NOW)
            backup = local.export(NOW)
        with self.assertRaisesRegex(ValueError, "checksum"):
            await self.first.restore({**backup, "sha256": "bad"}, self.revision, NOW)
        result = await self.first.restore(backup, self.revision, NOW)
        self.assertEqual(result["revision"], self.revision + 1)
        self.assertEqual(result["state"]["training_xp"], 35)
        self.assertEqual(await self.second.export(NOW), backup)
        with self.assertRaises(Conflict):
            await self.second.restore(backup, self.revision, NOW)

    async def test_import_requires_current_revision_and_preserves_report_retries(self):
        report = {"schema_version": 1, "source_id": "xyz", "revision": 1, "occurred_at": NOW,
                  "text": "Read a chapter", "status": "completed"}
        payload = {"reports": [report], "expected_revision": self.revision}
        imported = await self.first.import_reports(payload, NOW)
        with self.assertRaises(Conflict):
            await self.second.import_reports(payload, NOW)
        retry = await self.second.import_reports({**payload, "expected_revision": imported["revision"]}, NOW)
        self.assertEqual(retry["result"]["duplicate"], 1)
        self.assertEqual(len(retry["state"]["activities"]), 1)

    async def test_hosted_ruling_log_survives_revision_and_export(self):
        saved = await self.first.command({
            "type": "record_activities", "command_id": "hosted-batch", "expected_revision": self.revision,
            "actor": "player_ui",
            "rows": [{"text": "Read a chapter", "template_id": "reading", "tier": "small",
                      "proposal": {"source": "rules", "provider": "local", "text": "Read a chapter",
                                   "template_id": "reading", "tier": "standard"}}],
        }, NOW)
        activity_id = saved["state"]["activities"][0]["id"]
        self.assertEqual(saved["state"]["ruling_log"][0]["proposal"]["tier"], "standard")
        missed = await self.first.command({
            "type": "resolve_activity", "command_id": "hosted-miss", "expected_revision": saved["revision"],
            "actor": "player_ui", "id": activity_id, "template_id": "reading", "tier": "small", "status": "missed",
        }, NOW)
        self.assertEqual(missed["state"]["training_xp"], 0)
        document = await self.second.export_ruling_log(NOW)
        self.assertEqual(document["entry_count"], 2)
        self.assertEqual(document["entries"][1]["ruling"]["status"], "missed")
        self.assertIn("missed", await self.second.export_ruling_log(NOW, "csv"))
        exported = await self.second.export(NOW)
        self.assertEqual(exported["snapshot"]["state"]["ruling_log"], missed["state"]["ruling_log"])
