import unittest

from emberbound import engine
from emberbound.commitments import preview_commitment


class CommitmentTests(unittest.TestCase):
    NOW = "2026-12-15T03:00:00+00:00"

    def setUp(self):
        self.state = engine.initial_state(self.NOW)

    def apply(self, kind, *, now=None, **data):
        self.state, result = engine.apply_command(self.state, {"type": kind, **data}, now or self.NOW)
        return result

    def create(self, deadline):
        return self.apply("create_commitment", title="Finish the proposal", deadline=deadline, stake=2)["commitment"]

    def project(self, now):
        return engine.view_state(self.state, now)

    def test_follow_up_uses_deadline_and_game_day_boundary(self):
        self.create("2026-12-15T02:00")
        before = self.project("2026-12-15T06:59:00Z")
        self.assertFalse(before["commitments"][0]["due"])
        on_deadline = self.project("2026-12-15T07:00:00Z")
        self.assertTrue(on_deadline["commitments"][0]["due"])
        self.assertEqual(on_deadline["commitments"][0]["day"], "2026-12-14")
        self.assertEqual(on_deadline["game_day"], "2026-12-14")
        self.assertFalse(on_deadline["travel"]["blocked"])
        overdue = self.project("2026-12-19T09:00:00Z")
        self.assertTrue(overdue["commitments"][0]["due"])
        self.assertEqual(overdue["commitments"][0]["status"], "unknown")
        self.assertEqual(overdue["strain"], 0)
        self.assertTrue(overdue["travel"]["blocked"])

    def test_postponing_overdue_row_preserves_history_without_strain(self):
        old = self.create("2026-12-15T02:00")
        # A save created before rescheduling supported neither of these fields.
        self.state["commitments"][0].pop("original_deadline")
        self.state["commitments"][0].pop("reschedule_history")
        engine.validate_state(self.state)
        now = "2026-12-19T09:00:00Z"
        postponed = self.apply("postpone_commitment", now=now, id=old["id"], deadline="2026-12-20T18:00",
                               expected_deadline=old["deadline"])["commitment"]
        later = self.apply("postpone_commitment", now=now, id=old["id"], deadline="2026-12-21T18:00",
                           expected_deadline=postponed["deadline"])["commitment"]
        self.assertEqual(later["id"], old["id"])
        self.assertEqual(later["original_deadline"], old["deadline"])
        first, second = later["reschedule_history"]
        self.assertEqual(first["from_deadline"], old["deadline"])
        self.assertEqual(first["to_deadline"], second["from_deadline"])
        self.assertEqual(second["to_deadline"], later["deadline"])
        before = self.project(now)
        self.assertFalse(before["commitments"][0]["due"])
        self.assertFalse(before["travel"]["blocked"])
        self.assertEqual(before["strain"], 0)
        engine.validate_state(self.state)
        self.assertTrue(self.project(later["deadline"])["commitments"][0]["due"])
        self.apply("resolve_commitment", now=later["deadline"], id=later["id"], status="completed")
        self.assertFalse(self.project(later["deadline"])["commitments"][0]["due"])

    def test_postpone_rejects_stale_deadline_and_settled_outcome(self):
        row = self.create("2026-12-14T22:00")
        with self.assertRaisesRegex(ValueError, "deadline changed"):
            self.apply("postpone_commitment", id=row["id"], deadline="2026-12-20T18:00",
                       expected_deadline="2026-12-21T18:00")
        with self.assertRaisesRegex(ValueError, "after the current deadline"):
            self.apply("postpone_commitment", id=row["id"], deadline="2026-12-14T22:00",
                       expected_deadline=row["deadline"])
        self.apply("resolve_commitment", id=row["id"], status="missed")
        self.apply("settle_day", early=True)
        with self.assertRaisesRegex(ValueError, "Only unresolved"):
            self.apply("postpone_commitment", id=row["id"], deadline="2026-12-20T18:00",
                       expected_deadline=row["deadline"])
        self.assertEqual(self.state["strain"], 2)
        self.assertEqual(self.state["commitments"][0]["deadline"], row["deadline"])

    def test_relative_description_resolves_in_game_timezone(self):
        draft = preview_commitment("Finish the proposal next Friday at 5 pm.", now=self.NOW)
        self.assertEqual(draft, {"title": "Finish the proposal", "deadline": "2026-12-25T17:00",
                                 "timezone": "America/New_York", "stake": 1, "needs_review": []})
        draft = preview_commitment("Review the draft by noon tomorrow, stake 2", now=self.NOW)
        self.assertEqual(draft["deadline"], "2026-12-15T12:00")
        self.assertEqual(draft["stake"], 2)
        self.assertEqual(self.create(draft["deadline"])["deadline"], "2026-12-15T17:00:00+00:00")

    def test_missing_or_ambiguous_details_remain_editable(self):
        for description in ("Finish the proposal", "Finish the proposal tomorrow at 5",
                            "Finish the proposal Friday or Saturday at 5 pm",
                            "Finish the proposal 2027-03-14 at 02:30",
                            "Finish the proposal 2027-11-07 at 1:30 am"):
            with self.subTest(description=description):
                draft = preview_commitment(description, now=self.NOW)
                self.assertIsNone(draft["deadline"])
                self.assertTrue(draft["needs_review"])
        draft = preview_commitment("Finish the proposal 2026-12-31T17:00 (stake 9)", now=self.NOW)
        self.assertEqual(draft["deadline"], "2026-12-31T17:00")
        self.assertEqual(draft["title"], "Finish the proposal")
        self.assertIsNone(draft["stake"])

    def test_ambiguous_wall_time_requires_an_explicit_offset(self):
        with self.assertRaisesRegex(ValueError, "occurs twice"):
            self.create("2027-11-07T01:30")
        self.assertEqual(self.create("2027-11-07T01:30-05:00")["deadline"], "2027-11-07T06:30:00+00:00")


if __name__ == "__main__":
    unittest.main()
