# Mosswake balance review

**Keep first-hit Strain for the prototype.** At Strain 3, completion drops from 51.6% to 45.0%. Per-hit damage cuts it to 21.3% and nearly triples the chance of returning empty. First-hit damage also reduces the 95th percentile cost of reaching another item bank from ten supplies to seven. Replacing a particular rare item could take much longer.

Starter combat meets the proposed entry bands in this sample. The opening encounter succeeds 94.4% of the time. Of those reaching the Stag, 59.1% win. The opening foes have 11 HP and deal 5 damage, the Warden and Moth deal 3, and the Stag deals 4. These values were tuned on seeds 0–1,999. The table uses a separate sample.

## Open balance questions

- Diplomacy averages 13.4% less XP than combat at entry. Its uncertainty interval includes deficits above 15%. With all modifiers at +2, diplomacy trails by 27% and mixed lore by 25%. Combat completion rises to 92.4% while sequential checks still end many peaceful attempts before camp. Test more forgiving early checks for trained heroes and compare per-supply rewards before changing payouts. The peaceful route avoids equipment loss.
- Cautious wins 58.9% of starter runs with a median of one extra combat round over Balanced. Test more builds before making it the default. Per-hit opening success unexpectedly increases from Strain 6 to 9. Check how fixed damage interacts with recovery thresholds.
- Going from d12 to d20 shortens median combat by four rounds. Mosswake already has 93.5% completion at level 99, so it offers limited evidence for late regions. High Charisma guarantees fixed checks here.
- Light calendars can go 20 days between banks at the 95th percentile. Heavy calendars accumulate eight supplies in four weeks. These estimates omit reporting pauses, player decisions and the time needed to replace a specific item.

Run `python3 scripts/simulate.py` from the project root to reproduce the following tables. The runner uses synthetic state only. Seeded scenarios share encounter resolution and drop generation with the game. The calendar uses the live in-memory advancement and training functions. These measurements cover balance only. Save safety, interface checks and trial readiness require separate review.

## Matched departures

Rules 1.0.0, content mosswake-1. Each row uses seeds 2,000 through 3,999 (2,000 departures). Starter combat uses level 1, +1 in all attributes, no gear bonuses, Balanced tactics, first-hit Strain and zero starting Strain unless specified. Camp XP can increase level. Specialists use the route matching their attribute. The stress test uses +20 Charisma. The common set equips one nonstarter common item per slot.

First and elite show success conditional on reaching nodes one and three. Arrivals count attempts at node six. Final wins per departure equal full-route completion. Both win columns show percentages with 95% Wilson intervals. Empty means zero banked XP. XP and items are means per departure, valuing each drop at one salvage unit and taking the first rare reward. Loss counts equipment losses per 100 supplies assuming an eligible item on each rout. Combat rounds show median / 95th percentile.

| Scenario | First | Elite | Arrivals | Win/depart | Win/arrival | Empty | XP | Items | Loss | Rounds |
|---|---|---|---|---|---|---|---|---|---|---|
| first_hit 0 | 94.4% | 93.0% | 1746 | 51.6 [49.4–53.8] | 59.1 [56.8–61.4] | 12.2% | 147.3 | 1.75 | 8.77 | 27 / 36 |
| first_hit 3 | 94.0% | 91.2% | 1706 | 45.0 [42.8–47.2] | 52.8 [50.4–55.1] | 14.3% | 137.1 | 1.65 | 10.10 | 27 / 36 |
| first_hit 6 | 94.0% | 86.0% | 1565 | 37.3 [35.2–39.4] | 47.7 [45.2–50.1] | 20.3% | 122.0 | 1.47 | 11.96 | 26 / 35 |
| first_hit 9 | 94.0% | 80.4% | 1450 | 31.4 [29.4–33.5] | 43.3 [40.8–45.9] | 25.5% | 109.6 | 1.33 | 13.50 | 25 / 34 |
| per_hit 0 | 94.4% | 93.0% | 1746 | 51.6 [49.4–53.8] | 59.1 [56.8–61.4] | 12.2% | 147.3 | 1.75 | 8.77 | 27 / 36 |
| per_hit 3 | 87.2% | 73.8% | 1222 | 21.3 [19.6–23.2] | 34.9 [32.3–37.7] | 35.6% | 87.7 | 1.08 | 16.95 | 22 / 32 |
| per_hit 6 | 69.6% | 57.2% | 701 | 8.0 [6.9–9.3] | 22.8 [19.9–26.1] | 60.2% | 47.6 | 0.60 | 26.00 | 14 / 29 |
| per_hit 9 | 77.6% | 43.5% | 500 | 2.9 [2.2–3.7] | 11.4 [8.9–14.5] | 68.1% | 34.0 | 0.43 | 28.59 | 13 / 26 |
| diplomacy | 90.3% | 83.9% | 1362 | 45.1 [43.0–47.3] | 66.3 [63.7–68.8] | 24.2% | 127.7 | 1.53 | 0.00 | 0 / 0 |
| lore | 90.3% | 83.9% | 1516 | 50.3 [48.1–52.5] | 66.4 [63.9–68.7] | 24.2% | 134.1 | 1.60 | 0.00 | 4 / 9 |
| aggressive | 94.2% | 91.5% | 1704 | 43.5 [41.3–45.6] | 51.0 [48.6–53.4] | 13.9% | 135.6 | 1.62 | 10.35 | 25 / 35 |
| cautious | 94.0% | 94.8% | 1778 | 58.9 [56.7–61.0] | 66.3 [64.0–68.4] | 10.8% | 157.6 | 1.87 | 7.40 | 28 / 37 |
| might +4 | 100.0% | 100.0% | 2000 | 99.2 [98.7–99.5] | 99.2 [98.7–99.5] | 0.0% | 218.1 | 2.51 | 0.13 | 12 / 19 |
| combat all +2 | 99.9% | 99.4% | 1985 | 92.4 [91.2–93.5] | 93.1 [91.9–94.1] | 0.8% | 210.2 | 2.42 | 1.27 | 20 / 29 |
| charisma +4 | 100.0% | 100.0% | 2000 | 81.0 [79.3–82.7] | 81.0 [79.3–82.7] | 0.0% | 198.9 | 2.28 | 0.00 | 0 / 0 |
| diplomacy all +2 | 95.2% | 89.1% | 1607 | 57.8 [55.6–59.9] | 71.9 [69.6–74.0] | 15.2% | 153.2 | 1.80 | 0.00 | 0 / 0 |
| intellect +4 | 100.0% | 100.0% | 2000 | 81.0 [79.3–82.7] | 81.0 [79.3–82.7] | 0.0% | 198.9 | 2.28 | 0.00 | 2 / 5 |
| lore all +2 | 95.2% | 89.1% | 1696 | 61.1 [58.9–63.2] | 72.0 [69.8–74.1] | 15.2% | 157.3 | 1.84 | 0.00 | 3 / 7 |
| fixed DC stress | 100.0% | 100.0% | 2000 | 100.0 [99.8–100.0] | 100.0 [99.8–100.0] | 0.0% | 225.0 | 2.52 | 0.00 | 0 / 0 |
| common set | 99.9% | 99.4% | 1982 | 92.2 [90.9–93.2] | 93.0 [91.8–94.0] | 0.9% | 208.5 | 2.41 | 1.32 | 20 / 29 |
| L9 | 94.4% | 93.0% | 1750 | 65.1 [63.0–67.2] | 74.5 [72.4–76.4] | 12.2% | 164.3 | 1.93 | 6.32 | 25 / 34 |
| L10 | 97.6% | 97.2% | 1894 | 71.8 [69.7–73.7] | 75.8 [73.8–77.6] | 5.1% | 179.1 | 2.10 | 4.87 | 23 / 32 |
| L24 | 97.6% | 97.2% | 1894 | 71.8 [69.7–73.7] | 75.8 [73.8–77.6] | 5.1% | 179.1 | 2.10 | 4.87 | 23 / 32 |
| L25 | 98.7% | 98.3% | 1939 | 84.2 [82.5–85.7] | 86.8 [85.3–88.3] | 3.0% | 196.6 | 2.29 | 2.69 | 19 / 29 |
| L44 | 98.7% | 98.3% | 1939 | 84.2 [82.5–85.7] | 86.8 [85.3–88.3] | 3.0% | 196.6 | 2.29 | 2.69 | 19 / 29 |
| L45 | 99.0% | 99.2% | 1965 | 90.5 [89.1–91.7] | 92.1 [90.8–93.2] | 1.8% | 205.6 | 2.38 | 1.61 | 17 / 27 |
| L69 | 99.0% | 99.2% | 1965 | 90.5 [89.1–91.7] | 92.1 [90.8–93.2] | 1.8% | 205.6 | 2.38 | 1.61 | 17 / 27 |
| L70 | 99.3% | 99.6% | 1979 | 93.5 [92.3–94.5] | 94.5 [93.4–95.4] | 1.1% | 210.0 | 2.43 | 1.09 | 15 / 25 |
| L99 | 99.3% | 99.6% | 1979 | 93.5 [92.3–94.5] | 94.5 [93.4–95.4] | 1.1% | 210.0 | 2.43 | 1.09 | 15 / 25 |
| L100 | 99.5% | 99.9% | 1989 | 97.8 [97.0–98.3] | 98.3 [97.6–98.8] | 0.5% | 215.8 | 2.49 | 0.38 | 11 / 20 |

* Diplomacy vs combat averaged -13.4% XP per departure. Paired difference -19.7 XP (approximate 95% CI -24.8 to -14.6).
* Lore vs combat averaged -9.0% XP per departure. Paired difference -13.2 XP (approximate 95% CI -18.4 to -8.1).
* first_hit had no adjacent band drop of 50% or more.
* per_hit completion fell by at least half from the preceding band at Strain 3, 6, 9.

## Rebuilding after a rout

2,000 independent combat retries per mode start wounded at Strain 4. Rebuild means reaching the first bank with a replacement item, regardless of slot or rarity. Counts include failed attempts. Another rout resets the wound. Events and camp cost supplies but do not count toward encounters. Each pair is median / 95th percentile.

| Mode | Encounters | Supplies |
|---|---|---|
| first_hit | 2 / 4 | 4 / 7 |
| per_hit | 2 / 6 | 4 / 10 |

## Four weeks of travel

100 synthetic calendars per budget start on day one with four supplies. Training is spread evenly across days and attributes. Travel uses up to two combat-route nodes daily, with immediate redeparture, no commitment changes and no gear upgrades. A visible reward means a bank at camp or completion. Day 29 denotes no bank within the observation window. Gaps pool consecutive observed banks only. Pairs give median / 95th percentile. Growth includes Training and Adventure.

| Training/week | First bank day | Gap (days) | Mean Growth XP | Level | Mean supplies left |
|---|---|---|---|---|---|
| 100 | 2 / 9 | 11 / 20 | 490.2 | 9 / 11 | 0.0 |
| 275 | 2 / 4 | 4 / 6 | 1348.8 | 19 / 21 | 0.0 |
| 600 | 2 / 4 | 2 / 3 | 2899.2 | 30 / 32 | 8.0 |
