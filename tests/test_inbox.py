import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emberbound.inbox import ingest
from emberbound.storage import Storage


class InboxTests(unittest.TestCase):
    def test_offline_retry_amendment_and_bad_input(self):
        with TemporaryDirectory() as tmp:
            inbox = Path(tmp) / "incoming"
            inbox.mkdir()
            report = dict(schema_version=1, source_id="session", revision=1,
                          text="Read a book", status="completed", template_id="reading",
                          occurred_at="2026-01-02T12:00:00Z", tier="small")
            for name, item in [("01", report), ("02", report),
                               ("03", dict(report, revision=2, tier="standard"))]:
                (inbox / (name + ".json")).write_text(json.dumps({"source": "fixture", "reports": [item]}))
            (inbox / "broken.json").write_text("{")
            store = Storage(tmp)
            counts = ingest(store, inbox)
            self.assertEqual((counts["accepted"], counts["duplicate"], counts["rejected"]), (2, 1, 1))
            self.assertEqual(len(list((inbox / "processed").glob("*.json"))), 3)
            self.assertTrue((inbox / "broken.json").exists())
            self.assertEqual(ingest(store, inbox)["accepted"], 0)
            self.assertEqual(Storage(tmp).get_state()["state"]["training_xp"], 20)
