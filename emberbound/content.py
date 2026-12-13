"""Versioned authored content for the first Mosswake expedition."""

RULES_VERSION = "1.0.0"
CONTENT_VERSION = "mosswake-1"
ATTRIBUTES = ("might", "vigor", "intellect", "resolve", "charisma")
SLOTS = ("weapon", "guard", "focus", "coat", "charm")
RARITIES = ("common", "uncommon", "rare")
TIERS = {"small": 10, "standard": 20, "substantial": 35, "milestone": 50}


def _template(key, name, tier, split, pattern):
    return {
        "id": key, "name": name, "default_tier": tier, "xp": TIERS[tier],
        "split": split, "pattern": pattern,
    }


TEMPLATES = {
    template["id"]: template for template in (
        _template("workday", "Productive workday", "substantial",
                  {"intellect": 60, "resolve": 40},
                  r"\b(workday|work day|day[- ]job|worked (?:a |the )?(?:full )?day|day (?:of|at) work)\b"),
        _template("project", "Personal or technical project", "standard",
                  {"intellect": 60, "resolve": 40},
                  r"\b(project|coding|programmed|implementation|researched|debugged|built (?:a|the|my))\b"),
        _template("strength", "Strength training", "substantial",
                  {"might": 70, "vigor": 30},
                  r"\b(strength|lifted|lifting|weights|deadlift\w*|squat\w*|strength workout)\b"),
        _template("cardio", "Cardio or outdoor effort", "standard",
                  {"vigor": 75, "resolve": 25},
                  r"\b(cardio|ran|running|run|jog\w*|walk(?:ed|ing)?|hiking|hiked|cycling|bik\w*|swam|swimming)\b"),
        _template("language", "Language study", "standard",
                  {"intellect": 80, "resolve": 20},
                  r"\b(language|spanish|french|german|japanese|chinese|mandarin|hanzi|pinyin|vocabulary|grammar)\b"),
        _template("reading", "Reading and research", "standard",
                  {"intellect": 80, "resolve": 20},
                  r"\b(read|reading|book|studied|research session)\b"),
        _template("connection", "Conversation or connection", "standard",
                  {"charisma": 80, "resolve": 20},
                  r"\b(called|call|conversation|parents|mentored|mentoring|negotiat\w+|caught up)\b"),
        _template("communication", "Communication-heavy work", "substantial",
                  {"charisma": 60, "resolve": 40},
                  r"\b(stakeholder meeting|facilitat\w*|presentation|interviewed|workshop)\b"),
        _template("nutrition", "Chosen nutrition habit", "standard",
                  {"vigor": 70, "resolve": 30},
                  r"\b(nutrition|meal prep|meal plan|cooked)\b"),
        _template("recovery", "Deliberate recovery", "small",
                  {"vigor": 70, "resolve": 30},
                  r"\b(rested|recovery|stretched|stretching|mobility|rest day|sleep routine)\b"),
        _template("routine", "Focused routine", "small",
                  {"resolve": 80, "vigor": 20},
                  r"\b(routine|meditat\w*|focus session|journal\w*)\b"),
        _template("effort", "Physical work", "standard",
                  {"might": 75, "vigor": 25},
                  r"\b(physical work|yard work|yardwork|shoveled|garden\w*|hauled)\b"),
    )
}


def _item(key, name, slot, description, *, rarity="common", check=0, power=0, effect=None, starter=False):
    return {
        "key": key, "name": name, "slot": slot, "rarity": rarity, "check_bonus": check,
        "power": power, "description": description, "effect": effect, "starter": starter,
        "art": slot,
    }


ITEMS = {
    item["key"]: item for item in (
        _item("kindling-spear", "Kindling Spear", "weapon", "A sharpened branch with a coal-warmed point.", starter=True),
        _item("bark-buckler", "Bark Buckler", "guard", "A hand-cut shield from an alder windfall.", starter=True),
        _item("glow-lantern", "Glow Lantern", "focus", "A little light for reading signs in the fog.", starter=True),
        _item("ember-scarf", "Ember Scarf", "coat", "Woven to keep a travelling ember warm.", starter=True),
        _item("seed-charm", "Seed Charm", "charm", "An amber seed on a length of waxed thread.", starter=True),
        _item("flint-spear", "Flint Spear", "weapon", "+1 Strike accuracy and damage.", check=1, power=1),
        _item("reed-lens", "Reed Lens", "focus", "+1 Spell and Intellect check accuracy, +1 Spell damage.", check=1, power=1),
        _item("wayfarer-pin", "Wayfarer Pin", "charm", "+1 Charisma check accuracy.", check=1),
        _item("beetle-shield", "Beetle Shield", "guard", "+1 Defense.", check=1),
        _item("trail-cloak", "Trail Cloak", "coat", "+2 maximum HP.", power=2),
        _item("briar-hook", "Briar Hook", "weapon", "+1 Strike accuracy and damage. Rerolls a power die of 1 once.",
              rarity="uncommon", check=1, power=1, effect="steady"),
        _item("mothglass", "Mothglass Lantern", "focus", "+2 Spell and Intellect check accuracy, +1 Spell damage.",
              rarity="uncommon", check=2, power=1),
        _item("rootmantle", "Rootmantle", "coat", "+3 maximum HP. Recovery restores 1 additional HP.",
              rarity="uncommon", power=3, effect="restorative"),
        _item("crossing-seal", "Crossing Seal", "charm", "+2 Charisma check accuracy.",
              rarity="uncommon", check=2),
        _item("stagpoint", "Stagpoint", "weapon", "+2 Strike accuracy and damage. Rerolls a power die of 1 once.",
              rarity="rare", check=2, power=2, effect="steady"),
        _item("beacon-prism", "Beacon Prism", "focus", "+2 Spell and Intellect check accuracy and +2 Spell damage.",
              rarity="rare", check=2, power=2),
        _item("ember-oath", "Ember Oath", "charm", "+3 Charisma check accuracy.",
              rarity="rare", check=3),
    )
}
STARTER_KEYS = tuple(key for key, item in ITEMS.items() if item["starter"])


def _creature(key, name, hp, defense, accuracy, damage, description):
    return {
        "id": key, "name": name, "hp": hp, "defense": defense, "accuracy": accuracy,
        "damage": damage, "description": description, "art": key,
    }


CREATURES = {
    creature["id"]: creature for creature in (
        _creature("acorn-raider", "Acorn Raider", 11, 10, 1, 5, "A territorial gatherer in a stolen acorn cap."),
        _creature("moss-beetle", "Moss Beetle", 11, 10, 1, 5, "Old lichen grows through the seams of its shell."),
        _creature("lantern-moth", "Lantern Moth", 8, 11, 1, 3, "It mistakes a travelling ember for a rival signal."),
        _creature("bramble-warden", "Bramble Warden", 11, 11, 2, 3, "A beetle carrying a thorn hedge on its back."),
        _creature("hollow-stag", "Hollow Stag", 14, 12, 2, 4, "A keeper of crossings tangled in the old beacon's roots."),
    )
}


def _battle(creature, xp, description, *, kind="combat"):
    enemy = CREATURES[creature]
    return {
        "id": creature, "name": enemy["name"], "kind": kind, "description": description,
        "attribute": None, "dc": enemy["defense"], "xp": xp, "creature": creature,
        "failure": "HP reaching zero causes a rout. An unresolved fight ends in retreat.",
        "art": enemy["art"],
    }


def _check(key, name, description, attribute, dc, xp, art, *, kind="peaceful", failure_hp=0):
    failure = f"Lose {failure_hp} HP and continue." if failure_hp else "Retreat and forfeit unbanked rewards."
    return {
        "id": key, "name": name, "kind": kind, "description": description,
        "attribute": attribute, "dc": dc, "xp": xp, "failure": failure,
        "failure_hp": failure_hp, "art": art,
    }


NODES = {
    node["id"]: node for node in (
        _battle("acorn-raider", 25, "An acorn-capped raider stands watch at the woodland verge."),
        _battle("moss-beetle", 25, "A lichen-covered shell blocks a narrow stretch of trail."),
        _check("reed-bridge", "Reed Bridge", "Cross a failing bridge while the reeds bend underfoot.",
               "vigor", 7, 25, "reed-frog", kind="event", failure_hp=2),
        _battle("bramble-warden", 50, "A thorn-armoured beetle guards the path to camp.", kind="elite"),
        {
            "id": "camp", "name": "Mosswake Camp", "kind": "camp",
            "description": "Bank field loot and Adventure XP. Recover 30% of maximum HP.",
            "attribute": None, "dc": None, "xp": 0, "failure": None, "art": "camp",
        },
        _battle("lantern-moth", 25, "A winged sentry cuts through the dusk."),
        _battle("hollow-stag", 100, "Face the keeper of the crossing and relight the beacon.", kind="boss"),
        _check("acorn-parley", "Acorn Toll", "Offer the raider safe passage for its gatherers.",
               "charisma", 4, 25, "acorn-raider"),
        _check("beetle-parley", "Moss Toll", "Guide the beetle toward a sheltered patch of lichen.",
               "charisma", 4, 25, "moss-beetle"),
        _check("root-market", "Root Market", "Resolve a disagreement over places at the waystation.",
               "charisma", 7, 25, "root-merchant", kind="event", failure_hp=2),
        _check("warden-parley", "Bramble Accord", "Settle a boundary dispute at the hedge.",
               "charisma", 5, 50, "bramble-warden", kind="challenge"),
        _check("moth-parley", "A Moth's Signal", "Return a lantern moth's sign to clear the trail.",
               "charisma", 4, 25, "lantern-moth"),
        _check("stag-parley", "The Keeper's Accord", "Make an agreement with the Hollow Stag and relight the beacon.",
               "charisma", 9, 100, "hollow-stag", kind="climax"),
        _check("waymark", "Overgrown Waymark", "Read the charcoal marks beneath the roots.",
               "intellect", 4, 25, "ink-keeper"),
        _check("reed-script", "Reed Script", "Read the crossings left in an old reed-map.",
               "intellect", 4, 25, "reed-frog"),
        _check("weathered-arch", "Weathered Arch", "Decode a warning inscription above an unstable stair.",
               "intellect", 7, 25, "ink-keeper", kind="event", failure_hp=2),
        _check("root-runes", "Root Runes", "Read the runic account of the collapsed crossing.",
               "intellect", 5, 50, "bramble-warden", kind="challenge"),
        _check("crossing-repair", "Bridge of Cinders", "Repair the Stag's crossing and relight the beacon.",
               "intellect", 9, 100, "hollow-stag", kind="climax"),
    )
}

ROUTES = {
    route["id"]: route for route in (
        {
            "id": "combat", "name": "Bramble Trail", "description": "Fight through Mosswake and face the Hollow Stag.",
            "path": (("acorn-raider", "moss-beetle"), "reed-bridge", "bramble-warden", "camp", "lantern-moth", "hollow-stag"),
        },
        {
            "id": "diplomacy", "name": "Lantern Road", "description": "Make agreements with the keepers of the crossings.",
            "path": (("acorn-parley", "beetle-parley"), "root-market", "warden-parley", "camp", "moth-parley", "stag-parley"),
        },
        {
            "id": "lore", "name": "Runewater Path", "description": "Read the old crossings and meet a moth along the way.",
            "path": (("waymark", "reed-script"), "weathered-arch", "root-runes", "camp", "lantern-moth", "crossing-repair"),
        },
    )
}

LINEAGES = (
    {"id": "emberkin", "name": "Emberkin", "description": "The original travelling ember.", "attributes": []},
    {"id": "briar-guardian", "name": "Briar Guardian", "description": "A woodland lineage shaped by sturdy growth.",
     "attributes": ["might", "vigor"]},
    {"id": "lantern-envoy", "name": "Lantern Envoy", "description": "A lantern-bearing keeper of paths and old stories.",
     "attributes": ["intellect", "charisma"]},
)
