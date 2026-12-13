"""Seeded Mosswake scenarios. Writes Markdown to stdout and never opens a save."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from math import ceil, sqrt
from pathlib import Path
from statistics import mean, stdev
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from emberbound import engine as game
from emberbound.content import ATTRIBUTES, CONTENT_VERSION, ITEMS, RULES_VERSION


def interval(wins, n):
    """Wilson score interval, as percentages."""
    if not n:
        return "—"
    p, z = wins / n, 1.96
    center = (p + z*z / (2*n)) / (1 + z*z/n)
    half = z * sqrt((p*(1-p) + z*z/(4*n))/n) / (1 + z*z/n)
    return f"{100*p:.1f} [{100*(center-half):.1f}–{100*(center+half):.1f}]"


def tails(values):
    ordered = sorted(values)
    return " / ".join(str(ordered[ceil(len(values)*q)-1]) for q in (.5, .95))


def scenarios():
    for mode in game.STRATEGIES:
        for strain in (0, 3, 6, 9):
            yield f"{mode} {strain}", dict(strain=strain, strain_mode=mode)
    for route in ("diplomacy", "lore"):
        yield route, dict(route_type=route)
    for tactic in ("aggressive", "cautious"):
        yield tactic, dict(tactic=tactic)
    for route, attr in (("combat", "might"), ("diplomacy", "charisma"), ("lore", "intellect")):
        yield f"{attr} +4", dict(route_type=route, modifiers={attr: 4})
        yield f"{route} all +2", dict(route_type=route, modifiers=dict.fromkeys(ATTRIBUTES, 2))
    yield "fixed DC stress", dict(route_type="diplomacy", modifiers={"charisma": 20})
    yield "common set", dict(gear={ITEMS[key]["slot"]: key for key in
                                  ("flint-spear", "reed-lens", "wayfarer-pin", "beetle-shield", "trail-cloak")})
    for threshold, die in reversed(game.DIE_LEVELS):
        if threshold > 1:
            for level in (threshold-1, threshold):
                yield f"L{level}", dict(level=level)


def sample(task):
    name, options, runs = task
    wins = arrivals = empty = spent = losses = items = first = elite = reached = 0
    xp, rounds = [], []
    for seed in range(2000, 2000 + runs):
        run = game.simulate(seed, **options)
        logs = run["logs"]
        first += logs[0]["outcome"] == "victory"
        if len(logs) >= 3:
            reached += 1
            elite += logs[2]["outcome"] == "victory"
        arrivals += len(logs) == 6
        wins += run["status"] == "completed"
        losses += run["status"] == "routed"
        empty += not run["banked_xp"]
        xp.append(run["banked_xp"])
        items += len(run["banked_loot"])
        spent += run["supplies_spent"]
        rounds.append(sum("round" in frame for log in logs for frame in log["rounds"]))
    row = [name, f"{first/runs:.1%}", f"{elite/reached:.1%}" if reached else "—",
           arrivals, interval(wins, runs), interval(wins, arrivals), f"{empty/runs:.1%}",
           f"{mean(xp):.1f}", f"{items/runs:.2f}", f"{100*losses/spent:.2f}", tails(rounds)]
    return row, xp, wins


def table(header, rows):
    print("| " + " | ".join(header) + " |")
    print("|" + "---|" * len(header))
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")
    print()


def compare(results):
    baseline = results["first_hit 0"][1]
    for route in ("diplomacy", "lore"):
        xp = results[route][1]
        delta = [a-b for a, b in zip(xp, baseline)]
        half = 1.96 * stdev(delta) / sqrt(len(delta))
        print(f"* {route.title()} vs combat averaged {mean(xp)/mean(baseline)-1:+.1%} "
              f"XP per departure. Paired difference {mean(delta):+.1f} XP "
              f"(approximate 95% CI {mean(delta)-half:+.1f} to {mean(delta)+half:+.1f}).")
    for mode in game.STRATEGIES:
        rates = [results[f"{mode} {s}"][2] for s in (0, 3, 6, 9)]
        halves = [str(s) for s, a, b in zip((3, 6, 9), rates, rates[1:]) if a and b*2 <= a]
        print(f"* {mode} completion fell by at least half from the preceding band "
              f"at Strain {', '.join(halves)}." if halves else
              f"* {mode} had no adjacent band drop of 50% or more.")
    print()

def recovery(task):
    mode, runs = task
    encounters, supplies = [], []
    for seed in range(2000, 2000 + runs):
        attempts = spent = 0
        remaining = 2
        for retry in range(100):
            run = game.simulate(game._derived_seed(seed, "rebuild", retry), wound=remaining,
                                strain_mode=mode, strain=4)
            for node in run["logs"]:
                spent += 1
                if node["kind"] == "camp":
                    encounters.append(attempts)
                    supplies.append(spent)
                    break
                if node["kind"] != "event":
                    attempts += 1
                    if node["outcome"] == "victory":
                        remaining -= 1
            else:
                if run["status"] == "routed":
                    remaining = 2
                continue
            break
        else:
            raise RuntimeError("Rebuild exceeded retry horizon")
    return [mode, tails(encounters), tails(supplies)]


def pace(task):
    weekly, count = task
    first, gaps, growth, stock, levels = [], [], [], [], []
    for seed in range(count):
        start = game.datetime(2026, 1, 1, 16, tzinfo=game.UTC) + game.timedelta(seconds=seed)
        state = game.initial_state(start.isoformat())
        days = []
        for day in range(1, 29):
            instant = start + game.timedelta(days=day-1)
            xp = day * weekly // 7 - state["training_xp"]
            game._apply_activity_delta(state, None, {"xp": xp, "allocation": game._allocate(
                xp, dict.fromkeys(ATTRIBUTES, 20))})
            game._refresh_hero(state)
            for _ in range(min(state["settings"]["max_nodes_per_day"], state["supplies"])):
                if not game._active(state):
                    game._depart(state, {"route_type": "combat"}, instant)
                result = game._advance(state, instant)
                if "bank_id" in result["log"]:
                    days.append(day)
        first.append(days[0] if days else 29)
        gaps.extend(b-a for a, b in zip(days, days[1:]))
        growth.append(state["growth_units"] / 2)
        levels.append(state["hero"]["level"])
        stock.append(state["supplies"])
    return [weekly, tails(first), tails(gaps), f"{mean(growth):.1f}", tails(levels), f"{mean(stock):.1f}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=2000)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 2 or args.workers < 1:
        parser.error("Use at least two runs and one worker.")
    runs = args.runs
    calendars = min(100, runs)
    with ProcessPoolExecutor(args.workers) as pool:
        results = {r[0][0]: r for r in pool.map(sample, ((name, options, runs)
                                                       for name, options in scenarios()))}
        recovery_rows = list(pool.map(recovery, [(m, runs) for m in game.STRATEGIES]))
        pacing_rows = list(pool.map(pace, [(xp, calendars) for xp in (100, 275, 600)]))

    print(f"## Matched departures\n\nRules {RULES_VERSION}, content {CONTENT_VERSION}. "
          f"Each row uses seeds 2,000 through {runs+1999:,} ({runs:,} departures). "
          "Starter combat uses level 1, +1 in all attributes, no gear bonuses, Balanced tactics, "
          "first-hit Strain and zero starting Strain unless specified. Camp XP can increase level. "
          "Specialists use the route matching their attribute. The stress test uses +20 Charisma. "
          "The common set equips one nonstarter common item per slot.\n")
    print("First and elite show success conditional on reaching nodes one and three. "
          "Arrivals count attempts at node six. Final wins per departure equal full-route completion. "
          "Both win columns show percentages with 95% Wilson intervals. Empty means zero banked XP. "
          "XP and items are means per departure, valuing each drop at one salvage unit "
          "and taking the first rare reward. Loss counts equipment losses per 100 supplies "
          "assuming an eligible item on each rout. Combat rounds show median / 95th percentile.\n")
    table(["Scenario", "First", "Elite", "Arrivals", "Win/depart", "Win/arrival", "Empty",
           "XP", "Items", "Loss", "Rounds"], (r[0] for r in results.values()))
    compare(results)
    print("## Rebuilding after a rout\n\n"
          f"{runs:,} independent combat retries per mode start wounded at Strain 4. "
          "Rebuild means reaching the first bank with a replacement item, regardless of slot or rarity. "
          "Counts include failed attempts. Another rout resets the wound. Events and camp cost "
          "supplies but do not count toward encounters. Each pair is median / 95th percentile.\n")
    table(["Mode", "Encounters", "Supplies"], recovery_rows)
    print(f"## Four weeks of travel\n\n{calendars} synthetic calendars per budget start on day one "
          "with four supplies. Training is spread evenly across days and attributes. Travel uses "
          "up to two combat-route nodes daily, with immediate redeparture, no commitment changes "
          "and no gear upgrades. A visible reward means a bank at camp or completion. "
          "Day 29 denotes no bank within the observation window. Gaps pool consecutive observed "
          "banks only. Pairs give median / 95th percentile. Growth includes Training and Adventure.\n")
    table(["Training/week", "First bank day", "Gap (days)", "Mean Growth XP", "Level",
           "Mean supplies left"], pacing_rows)


if __name__ == "__main__":
    main()
