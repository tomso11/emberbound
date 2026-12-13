"""Domain invariants and reproducible end-to-end journeys."""

from copy import deepcopy
import json
import unittest

from emberbound import engine as game


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.now = "2026-04-24T12:00:00Z"
        self.state = game.initial_state(self.now)

    def command(self, kind, **payload):
        before = deepcopy(self.state)
        changed, result = game.apply_command(self.state, {"type": kind, **payload}, self.now)
        self.assertEqual(before, self.state)
        self.state = changed
        game.validate_state(json.loads(json.dumps(changed)))
        return result

    def promise(self, stake, status="unknown"):
        row = self.command("create_commitment", title="Walk", stake=stake, deadline=self.now)["commitment"]
        if status != "unknown":
            self.command("resolve_commitment", id=row["id"], status=status)
        return row["id"]

    def test_exact_curves_and_uncapped_growth(self):
        for value in (2, 3, 5, 10, 25, 45, 70, 100, 110, 100000):
            n = value - 1
            xp = 20 * n * n + 80 * n
            units = 4 * n * n + 76 * n
            self.assertEqual(game._attribute(xp)["rank"], value)
            self.assertEqual(game._attribute(xp - 1)["rank"], value - 1)
            self.assertEqual(game._growth(units)["level"], value)
            self.assertEqual(game._growth(units - 1)["level"], value - 1)
        self.assertEqual(game._growth(46728)["power_die"], 20)
        self.assertEqual(game._growth(4 * 109**2 + 76 * 109)["mastery"], 1)

    def test_conservation_revision_and_pending(self):
        for key in game.TEMPLATES:
            for tier, xp in game.TIERS.items():
                preview = game.preview_activity("Done", key, tier)
                self.assertEqual(sum(preview["allocation"].values()), xp)
        self.assertEqual(game.preview_activity("Lifted weights")["allocation"], {"might": 25, "vigor": 10})
        for text in ("Did not run", "Ran and read a book", "Had a nice afternoon"):
            self.assertEqual(self.command("record_activity", text=text)["status"], "pending")
        self.command("record_activity", text="Lifted weights", source_id="one")
        self.assertEqual(self.state["hero"]["growth_xp"], 17.5)
        self.command("record_activity", text="Walked", source_id="two")
        self.assertEqual((self.state["supplies"], self.state["supply_progress"]), (5, 15))
        self.command("record_activity", text="Lifted weights", source_id="one", status="partial", revision=2)
        self.assertEqual(self.state["training_xp"], 20)
        self.assertEqual(self.command("record_activity", text="Lifted weights", source_id="one")["status"], "stale")

    def test_dst_grace_overdue_and_no_catch_up(self):
        self.now = "2026-03-05T12:00:00Z"
        first = self.promise(3)
        self.now = "2026-03-06T12:00:00Z"
        self.promise(2, "missed")
        self.command("record_activity", text="Ran")
        self.assertEqual(self.state["training_xp"], 20)
        self.assertEqual(game.view_state(self.state, "2026-03-09T08:59:59Z")["reconciliation"], [])
        self.now = "2026-03-09T09:00:00Z"
        review = game.view_state(self.state, self.now)
        self.assertEqual(review["reconciliation"][0]["commitment_ids"], [first])
        self.assertEqual(review["strain"], 0)
        with self.assertRaises(ValueError):
            self.command("depart", route_type="combat")
        self.command("resolve_commitment", id=first, status="neutral")
        self.assertEqual(self.state["strain"], 2)
        self.assertEqual(game.view_state(self.state, self.now)["travel"]["nodes_remaining"], 2)
        with self.assertRaises(ValueError):
            self.command("create_commitment", title="Walk", stake=1, deadline="2027-03-14T02:30:00")

    def test_early_close_and_home_strain(self):
        pending = self.promise(1)
        for stake in [3, 3, 3]:
            self.promise(stake, "missed")
        self.assertEqual(self.command("settle_day", early=True)["status"], "blocked")
        self.command("resolve_commitment", id=pending, status="missed")
        self.command("settle_day", early=True)
        self.assertEqual(self.state["strain"], 10)
        self.assertFalse(self.state["losses"])
        with self.assertRaises(ValueError):
            self.command("depart", route_type="lore")
        self.command("resolve_commitment", id=pending, status="completed")
        self.assertEqual(self.state["strain"], 9)

    def create_rout(self):
        for stake in (3, 1):
            self.promise(stake, "missed")
        self.command("settle_day", early=True)
        self.command("depart", route_type="diplomacy")
        self.command("advance")
        self.command("advance")
        with self.assertRaises(ValueError):
            self.command("advance")
        self.now = "2026-04-25T12:00:00Z"
        self.command("advance")
        ids = [self.promise(stake, "missed") for stake in (3, 2, 1)]
        self.command("settle_day", early=True)
        loss = self.state["losses"][0]
        self.assertEqual(loss["item"]["key"], "glow-lantern")
        self.assertNotEqual(loss["item"]["id"], self.state["heirloom_id"])
        self.assertTrue(loss["loot"])
        self.assertEqual(self.state["strain"], 4)
        self.assertEqual(self.state["hero"]["max_hp"], 19)
        return ids[0], loss

    def test_exact_repair_once(self):
        promise, loss = self.create_rout()
        self.command("recover_starter", key=loss["item"]["key"])
        self.command("resolve_commitment", id=promise, status="completed")
        self.assertEqual(self.state["strain"], 6)
        self.assertEqual(self.state["wound"]["remaining"], 0)
        self.assertEqual(self.state["hero"]["growth_xp"], loss["xp"])
        for item in [loss["item"], *loss["loot"]]:
            self.assertEqual(game._owned(self.state, item["id"]), dict(item, location="bank"))
        repaired = deepcopy(self.state)
        self.command("resolve_commitment", id=promise, status="completed")
        self.assertEqual(repaired, self.state)

    def test_later_independent_hp_loss_stays_fixed(self):
        promise, _ = self.create_rout()
        self.now = "2026-04-26T12:00:00Z"
        self.command("record_activity", text="Called parents", tier="milestone")
        self.command("record_activity", text="Read a book", tier="milestone")
        self.command("update_settings", auto_advance=True, max_nodes_per_day=6)
        self.command("depart", route_type="combat")
        self.command("auto_advance")
        second = self.state["losses"][-1]
        self.assertEqual(second["cause"], "hp")
        archive = deepcopy(self.state["expeditions"])
        self.command("resolve_commitment", id=promise, status="completed")
        self.assertEqual(self.state["strain"], 4)
        self.assertEqual(self.state["wound"]["source"], second["id"])
        self.assertEqual(self.state["expeditions"], archive)

    def test_camp_climax_and_reward_choice(self):
        self.command("update_settings", auto_advance=True)
        self.command("depart", route_type="diplomacy")
        with self.assertRaises(ValueError):
            self.command("heirloom", id=self.state["equipped"]["coat"])
        self.command("auto_advance")
        self.assertEqual(self.state["growth_units"], 0)
        self.now = "2026-04-25T12:00:00Z"
        self.command("auto_advance")
        self.assertEqual(self.state["growth_units"], 150)
        self.assertEqual(self.state["supplies"], 0)
        self.assertEqual(self.state["expedition"]["hp"], 22)
        self.now = "2026-04-26T12:00:00Z"
        for _ in range(2):
            self.command("record_activity", text="Read", tier="milestone")
        self.command("auto_advance")
        self.assertEqual(self.state["world"]["beacons_restored"], 1)
        self.assertEqual(self.state["hero"]["growth_xp"], 250)
        choices = self.state["rewards"][0]["options"]
        self.assertEqual(len({item["key"] for item in choices}), 3)
        self.assertIn("rare", {item["rarity"] for item in choices})
        self.command("choose_loot", id=choices[0]["id"])
        with self.assertRaises(ValueError):
            self.command("choose_loot", id=choices[1]["id"])

    def test_retreat_and_workshop(self):
        self.command("depart", route_type="diplomacy")
        self.command("advance")
        self.command("retreat")
        self.assertEqual(self.state["hero"]["growth_xp"], 0)
        for _ in range(5):
            item = game._inventory_item(self.state, "flint-spear")
            self.state["inventory"].append(item)
            self.command("salvage", id=item["id"])
        crafted = self.command("craft", key="trail-cloak")
        self.command("equip", id=crafted["id"])
        self.assertEqual(self.state["hero"]["max_hp"], 24)
        with self.assertRaises(ValueError):
            self.command("salvage", id=crafted["id"])

    def test_node_replay_and_simulation_agree(self):
        self.command("depart", route_type="combat")
        run = self.state["expedition"]
        forecast = game.simulate(run["seed"])
        restored = json.loads(json.dumps(self.state, sort_keys=True))
        result = self.command("advance")
        self.assertEqual(result["log"]["rounds"], forecast["logs"][0]["rounds"])
        self.assertEqual(result, game.apply_command(restored, {"type": "advance"}, self.now)[1])
        for frame in result["log"]["rounds"]:
            if not frame["enemy_hp_after"]:
                self.assertNotIn("enemy_roll", frame)

    def test_strain_damage_only_on_landed_hits(self):
        for mode in game.STRATEGIES:
            for seed in range(30):
                run = game.simulate(seed, strain=6, strain_mode=mode)
                for log in run["logs"]:
                    hits = [frame["strain_damage"] for frame in log["rounds"] if frame.get("enemy_hit")]
                    if hits:
                        self.assertEqual(hits, [2] + [0 if mode == "first_hit" else 2] * (len(hits) - 1))
                    self.assertLessEqual(len(log["rounds"]), 20)

    def test_restore_validation(self):
        for key, value in (("supplies", -1), ("strain", 11), ("hero", {}), ("schema_version", 3)):
            with self.assertRaises(ValueError):
                game.validate_state(dict(self.state, **{key: value}))

    def test_linked_report_revision_updates_settled_outcome(self):
        promise = self.promise(3)
        report = dict(text="Walked", source_id="walk", commitment_id=promise)
        self.command("record_activity", **report, status="missed")
        self.now = "2026-04-28T12:00:00Z"
        self.assertEqual(game.view_state(self.state, self.now)["strain"], 3)
        self.command("record_activity", **report, revision=2)
        self.assertEqual(self.state["strain"], 0)
        self.assertEqual(self.state["settlements"][0]["after"], 3)
        self.assertEqual(self.state["settlements"][0]["effective_after"], 0)
        self.assertEqual(self.state["training_xp"], 20)
        self.assertEqual(game.view_state(self.state, self.now)["monitoring"]["late_report_count"], 1)

    def test_supply_correction_after_spending(self):
        self.command("record_activity", source_id="walk", text="Walked", tier="milestone")
        self.command("update_settings", max_nodes_per_day=6, auto_advance=True)
        self.command("depart", route_type="diplomacy")
        self.command("auto_advance")
        self.command("record_activity", source_id="walk", text="Walked", revision=2, status="unknown")
        self.assertEqual((self.state["supplies"], self.state["supply_debt"]), (0, 1))
        self.command("record_activity", text="Walked", tier="milestone")
        self.assertEqual((self.state["supplies"], self.state["supply_debt"]), (0, 0))
        self.assertEqual(self.state["expedition"]["node_index"], 5)

    def test_pending_review_and_repeat_verdict(self):
        result = self.command("record_activity", text="Finished a chapter")
        self.assertTrue(result["pending"])
        for _ in range(2):
            self.command("resolve_activity", id=result["activity"]["id"], template_id="reading")
            self.assertEqual(self.state["training_xp"], 20)

    def test_simulated_and_live_routes_match_with_mid_run_level_gain(self):
        for route in game.ROUTES:
            self.setUp()
            for _ in range(2):
                self.command("record_activity", text="Read", tier="milestone")
            self.command("update_settings", auto_advance=True, max_nodes_per_day=6)
            self.command("depart", route_type=route)
            simulated = game.simulate(self.state["expedition"]["seed"], route, level=2)
            self.command("auto_advance")
            actual = self.state["expeditions"][-1]
            for key in ("status", "banked_xp", "supplies_spent", "hp"):
                self.assertEqual(actual[key], simulated[key])
            self.assertEqual([log["rounds"] for log in actual["logs"]],
                             [log["rounds"] for log in simulated["logs"]])
