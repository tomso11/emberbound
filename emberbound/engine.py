"""Deterministic, serializable rules for the Emberbound local game."""

from copy import deepcopy
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from math import isqrt
import random
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .content import (
    ATTRIBUTES, CONTENT_VERSION, CREATURES, ITEMS, LINEAGES, NODES, RARITIES,
    ROUTES, RULES_VERSION, SLOTS, STARTER_KEYS, TEMPLATES, TIERS,
)
from . import rulings

SCHEMA_VERSION = 1
TIMEZONE = "America/New_York"
REPORT_STATUSES = ("completed", "partial", "missed", "unknown")
ACTIVITY_BATCH_LIMIT = 40
ACTIVITY_EXAMPLE_LIMIT = 30
ACTIVITY_CATEGORY_LIMIT = 24
OTHER_ACTIVITY = "other"
_OTHER_TEMPLATE = {"id": OTHER_ACTIVITY, "name": "Other", "default_tier": None, "xp": 0, "split": {}}
COMMITMENT_STATUSES = ("completed", "missed", "neutral", "unknown")
STRATEGIES = ("first_hit", "per_hit")
DIE_LEVELS = ((100, 20), (70, 12), (45, 10), (25, 8), (10, 6), (1, 4))
ROUND_LIMIT = 20
SUPPLY_COST = 40
STARTER_HP = 20
RECOVERY_HP = 6
RECOVERY_THRESHOLD = 7
RECOVERY_USES = 2
_PATTERN = {key: re.compile(template["pattern"], re.I) for key, template in TEMPLATES.items()}
_NEGATION = re.compile(r"\b(didn.t|did not|couldn.t|could not|haven.t|have not|never|not|missed|skipped|might|will|planning to|plan to|going to|hope to)\b", re.I)
_CONNECTORS = re.compile(r"\n|;|\b(?:and then|then|plus|also|and)\b|(?<=[.!?])\s+", re.I)


def _datetime(value, label, timezone=TIMEZONE):
    if not isinstance(value, str) or len(value) < 11:
        raise ValueError(f"{label} must be an ISO date and time.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{label} must be an ISO date and time.") from error
    if parsed.tzinfo is None:
        zone = ZoneInfo(timezone)
        aware = parsed.replace(tzinfo=zone)
        if aware.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != parsed:
            raise ValueError(f"{label} falls in the local daylight-saving gap.")
        parsed = aware
    if parsed.year in (1, 9999):
        raise ValueError(f"{label} is outside the supported date range.")
    return parsed.astimezone(UTC)


def _clock(now, timezone=TIMEZONE):
    return datetime.now(UTC) if now is None else _datetime(now, "Current time", timezone)


def _game_day(instant, timezone):
    local = instant.astimezone(ZoneInfo(timezone))
    day = local.date() - timedelta(days=local.hour < 4)
    return day.isoformat()


def _boundary(day, timezone):
    following = date.fromisoformat(day) + timedelta(days=1)
    return datetime.combine(following, time(hour=4), ZoneInfo(timezone)).astimezone(UTC)


def _date_string(value):
    if not isinstance(value, str):
        raise ValueError("Game day must be YYYY-MM-DD.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("Game day must be YYYY-MM-DD.") from error
    if parsed.isoformat() != value:
        raise ValueError("Game day must be YYYY-MM-DD.")
    return value


def _text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{label} must contain 1 to {limit} characters.")
    return value.strip()


def _member(value, options, message):
    if not isinstance(value, str) or value not in options:
        raise ValueError(message)
    return value


def _integer(value, label, minimum, maximum=None):
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        limit = f"{minimum} through {maximum}" if maximum is not None else f"at least {minimum}"
        raise ValueError(f"{label} must be a whole number {limit}.")
    return value


def _new_id(state, prefix):
    state["next_id"] += 1
    return f"{prefix}-{state['next_id']}"


def _history(state, instant, kind, **detail):
    row = {"id": _new_id(state, "event"), "at": instant.isoformat(), "type": kind, **detail}
    state["history"].append(row)
    return row


def _attribute(xp):
    rank = (isqrt(1600 + 20 * xp) - 40) // 20 + 1
    cumulative = 20 * (rank - 1) ** 2 + 80 * (rank - 1)
    return {"xp": xp, "rank": rank, "modifier": (rank + 1) // 2,
            "progress": xp - cumulative, "next": 100 + 40 * (rank - 1)}


def _growth(units):
    level = (isqrt(1444 + 4 * units) - 38) // 4 + 1
    cumulative = 4 * (level - 1) ** 2 + 76 * (level - 1)
    return {
        "level": level, "growth_xp": units / 2, "growth_next": 40 + 4 * (level - 1),
        "growth_progress": (units - cumulative) / 2,
        "power_die": next(die for threshold, die in DIE_LEVELS if level >= threshold),
        "mastery": max(0, (level - 100) // 10),
        "art_stage": max(1, min(30, 10 * (level // 10))),
    }


def _inventory_item(state, key, location="bank"):
    return {**ITEMS[key], "id": _new_id(state, "item"), "location": location}


def _owned(state, item_id):
    return next((item for item in state["inventory"] if item["id"] == item_id), None)


def _active(state):
    expedition = state["expedition"]
    return expedition if expedition and expedition["status"] == "active" else None


def _equipment(state, expedition=None):
    if expedition is not None:
        return expedition["loadout"]
    return {slot: _owned(state, state["equipped"][slot]) for slot in SLOTS}


def _gear_value(equipment, slot, field):
    return (equipment.get(slot) or {}).get(field, 0)


def _modifiers(state):
    return {attr: _attribute(value["xp"])["modifier"] for attr, value in state["hero"]["attributes"].items()}


def _max_hp(state, expedition=None):
    coat = _gear_value(_equipment(state, expedition), "coat", "power")
    base = STARTER_HP + 2 * _attribute(state["hero"]["attributes"]["vigor"]["xp"])["modifier"] + coat
    return base if not state["wound"]["remaining"] else max(1, base * 9 // 10)


def _refresh_hero(state):
    hero = state["hero"]
    hero["attributes"] = {attr: _attribute(hero["attributes"][attr]["xp"]) for attr in ATTRIBUTES}
    hero.update(_growth(state["growth_units"]))
    expedition = _active(state)
    hero["max_hp"] = _max_hp(state, expedition)
    hero["hp"] = min(hero["max_hp"], expedition["hp"]) if expedition else hero["max_hp"]
    hero["defense"] = 11 + hero["attributes"]["resolve"]["modifier"] + _gear_value(
        _equipment(state, expedition), "guard", "check_bonus"
    )
    if expedition:
        expedition["hp"] = hero["hp"]
        expedition["max_hp"] = hero["max_hp"]


def initial_state(now=None):
    """Create an empty save, with starter equipment and four travel supplies."""
    instant = _clock(now)
    state = {
        "schema_version": SCHEMA_VERSION, "rules_version": RULES_VERSION,
        "content_version": CONTENT_VERSION, "created_at": instant.isoformat(),
        "last_updated_at": instant.isoformat(), "next_id": 0, "run_count": 0,
        "hero": {"name": "Ember", "lineage": "emberkin", "attributes": {attr: {"xp": 0} for attr in ATTRIBUTES}},
        "growth_units": 0, "training_xp": 0, "supplies": 4, "supply_progress": 0, "supply_debt": 0,
        "strain": 0, "wound": {"remaining": 0, "source": None},
        "inventory": [], "equipped": dict.fromkeys(SLOTS), "heirloom_id": None,
        "activities": [], "activity_examples": [], "activity_categories": [], "ruling_log": [],
        "commitments": [], "settlements": [], "settled_through": None,
        "strain_events": [], "expedition": None, "expeditions": [], "history": [], "losses": [],
        "materials": dict.fromkeys(RARITIES, 0), "rewards": [],
        "world": {"mosswake_restored": False, "beacons_restored": 0},
        "travel_usage": {"day": None, "used": 0}, "monitoring": {},
        "settings": {"timezone": TIMEZONE, "auto_advance": False, "max_nodes_per_day": 2, "strain_mode": "first_hit"},
    }
    for key in STARTER_KEYS:
        item = _inventory_item(state, key, "carried")
        state["inventory"].append(item)
        state["equipped"][item["slot"]] = item["id"]
    state["heirloom_id"] = state["equipped"]["weapon"]
    _refresh_hero(state)
    return state


def _activity_templates(state=None):
    custom = state.get("activity_categories", []) if state is not None else []
    return TEMPLATES | {row["id"]: row for row in custom} | {OTHER_ACTIVITY: _OTHER_TEMPLATE}


def catalog(state=None):
    """Return the authored content and any categories in this save."""
    routes = []
    for route in ROUTES.values():
        nodes = []
        for step in route["path"]:
            if isinstance(step, tuple):
                node = {**NODES[step[0]], "alternatives": [NODES[key] for key in step]}
            else:
                node = NODES[step]
            nodes.append(node)
        routes.append({key: route[key] for key in ("id", "name", "description")} | {"nodes": nodes})
    return deepcopy({
        "templates": [{key: value for key, value in template.items() if key != "pattern"}
                      for template in _activity_templates(state).values()],
        "tiers": TIERS, "attributes": list(ATTRIBUTES), "items": list(ITEMS.values()),
        "creatures": list(CREATURES.values()),
        "routes": routes, "route_nodes": list(NODES.values()), "lineages": list(LINEAGES),
        "rarities": list(RARITIES), "slots": list(SLOTS),
    })


def _allocate(xp, split):
    values = {attr: (xp * percent + 50) // 100 for attr, percent in split.items()}
    difference = xp - sum(values.values())
    if difference:
        last = next(reversed(values))
        values[last] += difference
    return values


def _matches(text):
    matches = [key for key, pattern in _PATTERN.items() if pattern.search(text)]
    # Reading in a language and recovering with a sleep routine each name a single activity.
    if "language" in matches and "reading" in matches:
        matches.remove("reading")
    if "recovery" in matches and "routine" in matches:
        matches.remove("routine")
    return matches


def preview_activity(text, template_id=None, tier=None, *, state=None, require_tier=False):
    """Explain a proposed interpretation without creating an award."""
    text = _text(text, "Activity summary", 2000)
    templates = _activity_templates(state)
    if template_id is not None:
        _member(template_id, templates, "Choose a known activity template.")
    if tier is not None:
        _member(tier, TIERS, "Choose a known activity effort tier.")
    choices = _matches(text)
    clauses = [_matches(part) for part in _CONNECTORS.split(text) if part.strip()]
    separate = [set(clause) for clause in clauses if clause]
    explicit_sequence = bool(re.search(r"\n|;|\band then\b|\bthen\b|\bplus\b|\balso\b", text, re.I))
    compound = (len(separate) > 1 and
                (explicit_sequence or any(clause.isdisjoint(separate[0]) for clause in separate[1:])))
    base = {"text": text, "template_id": template_id, "tier": tier,
            "xp": 0, "allocation": {}, "choices": choices, "compound": compound}
    if template_id == OTHER_ACTIVITY:
        return {**base, "status": "pending", "reason": "Assign an activity category to review this entry."}
    if compound:
        return {**base, "status": "pending", "reason": "Split this summary into one report per activity."}
    if template_id is None and _NEGATION.search(text):
        return {**base, "status": "pending", "reason": "Confirm whether the activity was completed."}
    if template_id is None and len(choices) == 1:
        template_id = choices[0]
    if template_id is None:
        reason = "Choose the template that best matches this activity." if choices else "Choose a template to score this activity."
        return {**base, "status": "pending", "reason": reason}
    if require_tier and tier is None:
        return {**base, "template_id": template_id, "status": "pending", "reason": "Choose an effort tier to award XP."}
    template = templates[template_id]
    tier = tier or template["default_tier"]
    xp = TIERS[tier]
    return {**base, "status": "confirmed", "reason": f"{template['name']} at {tier} effort.",
            "template_id": template_id, "tier": tier, "xp": xp,
            "allocation": _allocate(xp, template["split"])}


def _balances(state):
    return {
        "training_xp": state["training_xp"], "growth_xp": state["growth_units"] / 2,
        "supplies": state["supplies"], "supply_progress": state["supply_progress"],
        "supply_debt": state["supply_debt"],
    }


def _apply_activity_delta(state, previous, activity):
    before = _balances(state)
    old_xp = previous["xp"] if previous else 0
    old_allocation = previous["allocation"] if previous else {}
    change = activity["xp"] - old_xp
    for attr in ATTRIBUTES:
        state["hero"]["attributes"][attr]["xp"] += activity["allocation"].get(attr, 0) - old_allocation.get(attr, 0)
    state["training_xp"] += change
    state["growth_units"] += change
    earned_before = before["training_xp"] // SUPPLY_COST
    earned_now, state["supply_progress"] = divmod(state["training_xp"], SUPPLY_COST)
    supply_balance = state["supplies"] - state["supply_debt"] + earned_now - earned_before
    state["supplies"] = max(0, supply_balance)
    state["supply_debt"] = max(0, -supply_balance)
    activity["award"] = {
        "training_xp": activity["xp"], "growth_xp": activity["xp"] / 2,
        "allocation": activity["allocation"].copy(), "delta_training_xp": change,
        "before": before, "after": _balances(state), "rules_version": RULES_VERSION,
    }


def _record_activity(state, command, instant, *, reviewed=False):
    report_status = _member(command.get("status", "completed"), REPORT_STATUSES, "Choose a known report completion status.")
    source = _text(command.get("source", "local"), "Activity source", 100)
    source_id = command.get("source_id")
    if source_id is not None:
        source_id = _text(source_id, "Source activity ID", 200)
    revision = _integer(command.get("revision", 1), "Report revision", 1)
    previous = next((activity for activity in state["activities"]
                     if source_id is not None and (activity["source"], activity["source_id"]) == (source, source_id)), None)
    if previous and revision <= previous["revision"]:
        if revision < previous["revision"]:
            return {"status": "stale", "duplicate": True, "activity": deepcopy(previous)}
        return {"status": "duplicate", "duplicate": True, "activity": deepcopy(previous)}
    preview = preview_activity(command.get("text"), command.get("template_id"), command.get("tier"),
                               state=state, require_tier=reviewed)
    timezone = state["settings"]["timezone"]
    occurred_at = command.get("occurred_at")
    if occurred_at is None and previous:
        occurred_at = previous["occurred_at"]
    occurred = _datetime(occurred_at, "Activity time", timezone) if occurred_at else instant
    commitment_id = command.get("commitment_id", previous.get("commitment_id") if previous else None)
    if commitment_id is not None:
        _find(state["commitments"], commitment_id, "commitment")
    status = preview["status"]
    if report_status != "completed":
        status = "pending" if report_status == "unknown" else "recorded"
        preview.update(xp=0, allocation={}, reason=f"Reported as {report_status}.")
    activity = {
        **preview, "id": previous["id"] if previous else _new_id(state, "activity"),
        "source": source, "source_id": source_id, "revision": revision,
        "report_status": report_status, "status": status, "interpretation_status": status,
        "occurred_at": occurred.isoformat(), "received_at": instant.isoformat(),
        "day": _game_day(occurred, timezone), "commitment_id": commitment_id,
        "late": instant >= _boundary(_game_day(occurred, timezone), timezone),
        "parser_version": RULES_VERSION, "rules_version": RULES_VERSION,
    }
    if reviewed:
        activity["reviewed_batch"] = True
    result = _save_activity(state, instant, previous, activity)
    saved = result["activity"]
    if previous:
        rulings.record_revision(state, instant, saved, previous, command)
    else:
        rulings.record_initial(state, instant, saved, command)
    return result


def _record_activities(state, command, instant):
    rows = command.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= ACTIVITY_BATCH_LIMIT:
        raise ValueError(f"Review 1 to {ACTIVITY_BATCH_LIMIT} activities before saving.")
    activities = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each reviewed activity must be an object.")
        text = _one_activity_line(row.get("text"))
        template_id = row.get("template_id")
        payload = {
            "text": text, "template_id": OTHER_ACTIVITY if template_id is None else template_id,
            "tier": row.get("tier"), "actor": command.get("actor", "api"),
        }
        if "status" in row:
            payload["status"] = row.get("status")
        if "proposal" in row:
            payload["proposal"] = row.get("proposal")
        result = _record_activity(state, payload, instant, reviewed=True)
        activity = result["activity"]
        _maybe_save_activity_example(state, row, activity)
        activities.append(activity)
    return {"status": "saved", "activities": activities,
            "pending": sum(row["status"] == "pending" for row in activities)}


def _resolve_activity(state, command, instant):
    previous = _find(state["activities"], command.get("id"), "activity")
    report_status = _member(command.get("status", "completed"), REPORT_STATUSES, "Choose a known report completion status.")
    text = command.get("text", previous["text"])
    template_id = command.get("template_id", previous["template_id"])
    reviewed = previous.get("reviewed_batch", False)
    if reviewed:
        text = _one_activity_line(text)
        if template_id is None:
            template_id = OTHER_ACTIVITY
    preview = preview_activity(text, template_id, command.get("tier", previous["tier"]),
                               state=state, require_tier=reviewed)
    status = preview["status"]
    if report_status != "completed":
        status = "pending" if report_status == "unknown" else "recorded"
        preview.update(xp=0, allocation={}, reason=f"Reported as {report_status}.")
    activity = {**previous, **preview, "report_status": report_status, "status": status,
                "interpretation_status": status, "interpreted_at": instant.isoformat(),
                "interpretation_revision": previous.get("interpretation_revision", 0) + 1}
    _maybe_save_activity_example(state, command, activity)
    result = _save_activity(state, instant, previous, activity)
    rulings.record_revision(state, instant, result["activity"], previous, command)
    return result


def _save_activity(state, instant, previous, activity):
    _apply_activity_delta(state, previous, activity)
    index = state["activities"].index(previous) if previous else len(state["activities"])
    state["activities"][index:index + int(previous is not None)] = [activity]
    _history(state, instant, "activity", activity=deepcopy(activity),
             previous=deepcopy(previous) if previous else None)
    affected = {linked["commitment_id"] for linked in (previous, activity) if linked and linked["commitment_id"]}
    for commitment_id in sorted(affected):
        _refresh_report_commitment(state, instant, commitment_id)
    return {"status": activity["status"], "activity": deepcopy(activity),
            "pending": activity["status"] == "pending", "applied": activity["xp"] > 0, "reason": activity["reason"]}


def _find(rows, row_id, label):
    row = next((row for row in rows if row["id"] == row_id), None)
    if row is None:
        raise ValueError(f"Choose an existing {label}.")
    return row


def _one_activity_line(value):
    text = _text(value, "Activity summary", 2000)
    if len(text.splitlines()) != 1:
        raise ValueError("Enter one activity per row.")
    return text


def _activity_example_fields(state, command):
    template_id = _member(command.get("template_id"), _activity_templates(state), "Choose a known activity template.")
    tier = command.get("tier")
    if tier is not None or template_id != OTHER_ACTIVITY:
        _member(tier, TIERS, "Choose an effort tier for the example.")
    return {"text": _one_activity_line(command.get("text")), "template_id": template_id, "tier": tier}


def _save_activity_example(state, command, _instant=None):
    fields = _activity_example_fields(state, command)
    examples = state.setdefault("activity_examples", [])
    existing = next((row for row in examples if row["text"].casefold() == fields["text"].casefold()), None)
    example_id = command.get("id")
    if example_id is not None:
        old = _find(examples, example_id, "activity example")
        if existing and old is not existing:
            raise ValueError("An example already uses that activity text.")
        existing = old
    if existing is None:
        if len(examples) >= ACTIVITY_EXAMPLE_LIMIT:
            raise ValueError(f"Keep up to {ACTIVITY_EXAMPLE_LIMIT} activity examples.")
        existing = {"id": _new_id(state, "example")}
        examples.append(existing)
    existing.update(fields)
    return {"status": "saved", "example": deepcopy(existing)}


def _maybe_save_activity_example(state, command, activity):
    learn = command.get("save_example", False)
    if type(learn) is not bool:
        raise ValueError("Saving an activity example must be true or false.")
    if learn:
        _save_activity_example(state, {key: activity[key] for key in ("text", "template_id", "tier")})


def _delete_activity_example(state, command, _instant):
    examples = state.get("activity_examples", [])
    example = _find(examples, command.get("id"), "activity example")
    examples.remove(example)
    return {"status": "deleted"}


def _activity_category_fields(name, attribute, default_tier):
    name = _text(name, "Category name", 60)
    if len(name.splitlines()) != 1:
        raise ValueError("Category names must fit on one line.")
    attribute = _member(attribute, ATTRIBUTES, "Choose the attribute this category trains.")
    tier = _member(default_tier, TIERS, "Choose a default effort tier for this category.")
    return {"name": name, "default_tier": tier, "xp": TIERS[tier], "split": {attribute: 100}}


def _create_activity_category(state, command, _instant):
    fields = _activity_category_fields(command.get("name"), command.get("attribute"), command.get("default_tier"))
    categories = state.setdefault("activity_categories", [])
    if len(categories) >= ACTIVITY_CATEGORY_LIMIT:
        raise ValueError(f"Keep up to {ACTIVITY_CATEGORY_LIMIT} custom activity categories.")
    if any(template["name"].casefold() == fields["name"].casefold()
           for template in _activity_templates(state).values()):
        raise ValueError("An activity category already uses that name.")
    row = {"id": _new_id(state, "category"), **fields}
    categories.append(row)
    return {"status": "created", "category": deepcopy(row)}


def _commitment_datetime(value, timezone):
    deadline = _datetime(value, "Commitment deadline", timezone)
    local = datetime.fromisoformat(value)
    if local.tzinfo is None:
        zone = ZoneInfo(timezone)
        if local.replace(tzinfo=zone, fold=0).utcoffset() != local.replace(tzinfo=zone, fold=1).utcoffset():
            raise ValueError("That local deadline occurs twice at the daylight-saving change. Choose a different time or specify a UTC offset.")
    return deadline


def _create_commitment(state, command, instant):
    title = _text(command.get("title"), "Commitment title", 300)
    stake = _integer(command.get("stake"), "Commitment stake", 1, 3)
    timezone = state["settings"]["timezone"]
    deadline = _commitment_datetime(command.get("deadline"), timezone)
    day = _game_day(deadline, timezone)
    if state["settled_through"] is not None and day <= state["settled_through"]:
        raise ValueError("That game day has already closed. Resolve an existing commitment or choose a future deadline.")
    commitment = {
        "id": _new_id(state, "commitment"), "title": title, "deadline": deadline.isoformat(),
        "day": day, "stake": stake, "status": "unknown", "settled": False,
        "settled_status": None, "resolution_source": None, "created_at": instant.isoformat(),
        "original_deadline": deadline.isoformat(), "reschedule_history": [],
    }
    state["commitments"].append(commitment)
    _history(state, instant, "commitment_created", commitment=deepcopy(commitment))
    return {"status": "created", "commitment": deepcopy(commitment)}


def _postpone_commitment(state, command, instant):
    commitment = _find(state["commitments"], command.get("id"), "commitment")
    if commitment["settled"] or commitment["status"] != "unknown":
        raise ValueError("Only unresolved commitments on open game days can be postponed.")
    previous = commitment["deadline"]
    if command.get("expected_deadline") != previous:
        raise ValueError("This commitment's deadline changed. Refresh the save and review the current deadline.")
    timezone = state["settings"]["timezone"]
    deadline = _commitment_datetime(command.get("deadline"), timezone)
    if deadline <= max(instant, _commitment_datetime(previous, timezone)):
        raise ValueError("Choose a future time after the current deadline.")
    day = _game_day(deadline, timezone)
    if state["settled_through"] is not None and day <= state["settled_through"]:
        raise ValueError("That game day has already closed. Choose a later deadline.")
    change = {"from_deadline": previous, "to_deadline": deadline.isoformat(), "at": instant.isoformat()}
    commitment.setdefault("original_deadline", previous)
    commitment.setdefault("reschedule_history", []).append(change)
    commitment.update(deadline=change["to_deadline"], day=day)
    _history(state, instant, "commitment_postponed", commitment_id=commitment["id"], **change)
    return {"status": "postponed", "commitment": deepcopy(commitment)}


def _strain_after(before, commitments):
    completed = sum(row["settled_status"] == "completed" for row in commitments)
    missed = sum(row["stake"] for row in commitments if row["settled_status"] == "missed")
    return min(10, max(0, before - completed) + missed), completed, missed


def _snapshot(state, expedition):
    return {
        "hp": expedition["hp"], "strain": state["strain"], "wound": deepcopy(state["wound"]),
        "node_index": expedition["node_index"], "next_random_seed": _derived_seed(
            expedition["seed"], "node", expedition["node_index"],
        ), "provisional_xp": expedition["provisional_xp"],
        "provisional_loot": deepcopy(expedition["provisional_loot"]),
        "equipped": expedition["equipped"].copy(), "heirloom_id": expedition["heirloom_id"],
        "loadout": deepcopy(expedition["loadout"]),
        "ownership": {item["id"]: item["location"] for item in state["inventory"]},
        "rules_version": expedition["rules_version"], "content_version": expedition["content_version"],
    }


def _settle(state, instant, day, commitments, early=False):
    before = state["strain"]
    expedition = _active(state)
    snapshot = _snapshot(state, expedition) if expedition else None
    for row in commitments:
        row["settled"] = True
        row["settled_status"] = row["status"]
    after, completed, missed = _strain_after(before, commitments)
    settlement = {
        "id": _new_id(state, "settlement"), "day": day, "at": instant.isoformat(),
        "early": early, "before": before, "after": after, "effective_before": before,
        "effective_after": after, "completed": completed, "missed_stakes": missed,
        "commitment_ids": [row["id"] for row in commitments], "snapshot": snapshot, "corrections": [],
    }
    state["settlements"].append(settlement)
    state["strain_events"].append({"kind": "settlement", "id": settlement["id"]})
    state["strain"] = after
    _history(state, instant, "settlement", settlement=deepcopy(settlement))
    if expedition and (after == 10 or expedition["hp"] <= 0):
        _rout(state, expedition, instant, "strain" if after == 10 else "hp",
              settlement["id"], snapshot=snapshot)
    return settlement


def _overdue_unknowns(state, instant):
    timezone = state["settings"]["timezone"]
    today = _game_day(instant, timezone)
    groups = {}
    for row in state["commitments"]:
        if row["status"] == "unknown" and (row["day"] < today or row["settled"]):
            groups.setdefault(row["day"], []).append(row["id"])
    return dict(sorted(groups.items()))


def _expire_days(state, instant, through=None, *, explicit=False, early=False):
    timezone = state["settings"]["timezone"]
    today = _game_day(instant, timezone)
    yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    end = through or yesterday
    grouped = {}
    for row in state["commitments"]:
        if not row["settled"] and row["day"] <= end:
            grouped.setdefault(row["day"], []).append(row)
    if explicit and (state["settled_through"] is None or end > state["settled_through"]):
        grouped.setdefault(end, [])
    overdue = _overdue_unknowns(state, instant)
    blocked_day = next(iter(overdue), None)
    added = []
    for day, commitments in sorted(grouped.items()):
        if blocked_day is not None and day >= blocked_day:
            break
        if any(row["status"] == "unknown" for row in commitments):
            blocked_day = day
            break
        added.append(_settle(state, instant, day, commitments, early=early and day == today))
    if blocked_day is not None and blocked_day <= end:
        end = (date.fromisoformat(blocked_day) - timedelta(days=1)).isoformat()
    if state["settled_through"] is None or state["settled_through"] < end:
        state["settled_through"] = end
    return added, blocked_day


def _settle_command(state, command, instant):
    timezone = state["settings"]["timezone"]
    today = _game_day(instant, timezone)
    early = command.get("early", False)
    if type(early) is not bool:
        raise ValueError("Early close must be true or false.")
    default = today if early else (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    day = _date_string(command.get("day", default))
    if day > today or (day == today and not early):
        raise ValueError("This game day is still open. Use early close after all outcomes are known.")
    settlements, blocked_day = _expire_days(state, instant, day, explicit=True, early=early)
    return {"status": "blocked" if blocked_day and blocked_day <= day else "settled",
            "day": day, "blocked_day": blocked_day, "settlements": deepcopy(settlements)}


def _change_commitment(state, instant, commitment, status, source):
    before = commitment["status"]
    if before == status and commitment["resolution_source"] == source:
        return []
    commitment["status"] = status
    commitment["resolution_source"] = source
    commitment["resolved_at"] = instant.isoformat()
    event = _history(state, instant, "commitment_corrected" if commitment["settled"] else "commitment_resolved",
                     commitment_id=commitment["id"], before=before, status=status, source=source)
    if commitment["settled"] and status != "unknown" and commitment["settled_status"] != status:
        previous_effective = commitment["settled_status"]
        commitment["settled_status"] = status
        settlement = next(row for row in state["settlements"] if commitment["id"] in row["commitment_ids"])
        settlement["corrections"].append({"event_id": event["id"], "commitment_id": commitment["id"],
                                          "before": previous_effective, "status": status})
        return _recompute_strain(state, instant, event["id"])
    return []


def _resolve_commitment(state, command, instant):
    commitment = _find(state["commitments"], command.get("id"), "commitment")
    status = _member(command.get("status"), COMMITMENT_STATUSES, "Choose completed, missed, neutral, or unknown.")
    repaired = _change_commitment(state, instant, commitment, status, "manual")
    return {"status": status, "commitment": deepcopy(commitment), "repaired_losses": repaired}


def _refresh_report_commitment(state, instant, commitment_id):
    commitment = _find(state["commitments"], commitment_id, "commitment")
    if commitment["resolution_source"] == "manual":
        return
    matching = [row for row in state["activities"] if row["commitment_id"] == commitment_id]
    deadline = _datetime(commitment["deadline"], "Commitment deadline")
    completed = any(row["status"] == "confirmed" and _datetime(row["occurred_at"], "Activity time") <= deadline
                    for row in matching)
    missed = any(row["report_status"] == "missed" for row in matching)
    if completed or missed or commitment["resolution_source"] == "report":
        _change_commitment(state, instant, commitment, "completed" if completed else "missed" if missed else "unknown", "report")


def _recompute_strain(state, instant, correction_id):
    strain = 0
    repaired = []
    settlements = {row["id"]: row for row in state["settlements"]}
    losses = {row["id"]: row for row in state["losses"]}
    commitments = {row["id"]: row for row in state["commitments"]}
    for event in state["strain_events"]:
        if event["kind"] == "settlement":
            settlement = settlements[event["id"]]
            settlement["effective_before"] = strain
            strain, completed, missed = _strain_after(strain, [commitments[key] for key in settlement["commitment_ids"]])
            settlement.update(effective_after=strain, effective_completed=completed, effective_missed_stakes=missed)
        else:
            loss = losses[event["id"]]
            if loss["repaired"]:
                continue
            if loss["cause"] == "strain" and loss["snapshot"]["hp"] > 0 and strain < 10:
                _repair_loss(state, instant, loss, correction_id)
                repaired.append(loss["id"])
            else:
                strain = 4
    state["strain"] = strain
    expedition = _active(state)
    if strain == 10 and expedition:
        _rout(state, expedition, instant, "strain", correction_id)
    return repaired


def _derived_seed(seed, *parts):
    tokens = ":".join(str(part) for part in (seed, *parts))
    return int.from_bytes(sha256(tokens.encode()).digest()[:8], "big")


def _route_nodes(route_type, seed):
    rng = random.Random(_derived_seed(seed, "route"))
    return [deepcopy(NODES[rng.choice(step) if isinstance(step, tuple) else step])
            for step in ROUTES[route_type]["path"]]


def _supplies_to_bank(expedition):
    if not expedition or expedition["status"] != "active":
        return 0
    index = expedition["node_index"]
    for offset, node in enumerate(expedition["nodes"][index:], start=1):
        if node["kind"] in {"camp", "boss", "climax"}:
            return offset
    return 0


def _depart(state, command, instant):
    if _active(state):
        raise ValueError("An expedition is already active.")
    route_type = _member(command.get("route_type"), ROUTES, "Choose combat, diplomacy, or lore.")
    if state["strain"] == 10:
        raise ValueError("Reduce Strain below 10 before departing.")
    if state["supplies"] < 1:
        raise ValueError("Earn one supply before departing.")
    state["run_count"] += 1
    seed = _derived_seed(state["created_at"], "expedition", state["run_count"])
    expedition = {
        "id": _new_id(state, "expedition"), "status": "active", "route_type": route_type,
        "name": ROUTES[route_type]["name"], "node_index": 0, "nodes": _route_nodes(route_type, seed),
        "seed": seed, "hp": _max_hp(state), "max_hp": _max_hp(state), "provisional_xp": 0,
        "provisional_loot": [], "banked_xp": 0, "banked_loot": [], "logs": [],
        "equipped": state["equipped"].copy(), "heirloom_id": state["heirloom_id"],
        "loadout": deepcopy(_equipment(state)), "rules_version": RULES_VERSION,
        "content_version": CONTENT_VERSION, "strain_mode": state["settings"]["strain_mode"],
        "tactic": _member(command.get("tactic", "balanced"), TACTICS, "Unknown tactic."), "started_at": instant.isoformat(), "supplies_spent": 0,
    }
    state["expedition"] = expedition
    _history(state, instant, "departure", expedition_id=expedition["id"], route_type=route_type,
             rules_version=RULES_VERSION, content_version=CONTENT_VERSION)
    return {"status": "departed", "expedition_id": expedition["id"], "route_type": route_type}


TACTICS = {"aggressive": 4, "balanced": RECOVERY_THRESHOLD, "cautious": 10}


def _fight(rng, run, enemy, modifiers, growth, strain):
    gear = run["loadout"]
    defense = 11 + modifiers["resolve"] + _gear_value(gear, "guard", "check_bonus")
    die = growth["power_die"]
    choices = []
    for action, attr, slot in (("strike", "might", "weapon"), ("spell", "intellect", "focus")):
        accuracy = modifiers[attr] + _gear_value(gear, slot, "check_bonus")
        power = modifiers[attr] + _gear_value(gear, slot, "power") + growth["mastery"]
        steady = (gear.get(slot) or {}).get("effect") == "steady"
        hit_faces = max(0, min(20, 21 + accuracy - enemy["defense"]))
        mean = (die + 1) / 2 + power + (die - 1) / (2 * die) * steady
        choices.append((hit_faces * mean, action, accuracy, power, steady))
    _, action, accuracy, power, steady = max(choices, key=lambda option: option[0])
    remaining = enemy["hp"]
    recoveries = RECOVERY_USES
    first = True
    rounds = []
    for turn in range(1, ROUND_LIMIT + 1):
        bonus = strain // 3 if first or run["strain_mode"] == "per_hit" else 0
        frame = {"round": turn, "intent": "attack", "incoming_damage": enemy["damage"] + bonus,
                 "hero_hp": run["hp"], "enemy_hp": remaining}
        rounds.append(frame)
        if run["hp"] <= TACTICS[run["tactic"]] and recoveries and turn < ROUND_LIMIT:
            recoveries -= 1
            amount = RECOVERY_HP + int((gear.get("coat") or {}).get("effect") == "restorative")
            healed = min(amount, run["max_hp"] - run["hp"])
            run["hp"] += healed
            frame.update(action="recover", healed=healed, uses_left=recoveries)
        else:
            roll = rng.randint(1, 20)
            frame.update(action=action, roll=roll, accuracy=accuracy, target=enemy["defense"],
                         hit=roll + accuracy >= enemy["defense"])
            if frame["hit"]:
                effect = rng.randint(1, die)
                if steady and effect == 1:
                    frame["rerolled"] = effect
                    effect = rng.randint(1, die)
                remaining = max(0, remaining - effect - power)
                frame.update(die=die, power_roll=effect, power_bonus=power, damage=effect + power)
        if remaining:
            enemy_roll = rng.randint(1, 20)
            hit = enemy_roll + enemy["accuracy"] >= defense
            frame.update(enemy_roll=enemy_roll, enemy_accuracy=enemy["accuracy"], defense=defense,
                         enemy_hit=hit, strain_damage=bonus if hit else 0)
            if hit:
                first = False
                run["hp"] = max(0, run["hp"] - frame["incoming_damage"])
        frame.update(hp_after=run["hp"], enemy_hp_after=remaining)
        if not remaining or not run["hp"]:
            return ("victory" if not remaining else "routed"), rounds
    return "retreated", rounds


def _encounter(run, node, modifiers, growth, strain):
    seed = _derived_seed(run["seed"], "node", run["node_index"])
    rng = random.Random(seed)
    before = run["hp"]
    if node["kind"] == "camp":
        run["hp"] = min(run["max_hp"], before + run["max_hp"] * 3 // 10)
        outcome, rounds = "camp", [{"healed": run["hp"] - before}]
    elif "creature" in node:
        outcome, rounds = _fight(rng, run, CREATURES[node["creature"]], modifiers, growth, strain)
    else:
        attr = node["attribute"]
        slot = {"charisma": "charm", "intellect": "focus"}.get(attr)
        check = _gear_value(run["loadout"], slot, "check_bonus")
        roll = rng.randint(1, 20)
        total = roll + modifiers[attr] + check
        outcome = "victory"
        if total < node["dc"]:
            run["hp"] = max(0, before - node["failure_hp"])
            outcome = "failure" if node["failure_hp"] else "retreated"
            if not run["hp"]:
                outcome = "routed"
        rounds = [{"attribute": attr, "modifier": modifiers[attr], "equipment": check, "roll": roll,
                   "total": total, "target": node["dc"], "damage": before - run["hp"]}]
    return {"node_name": node["name"], "kind": node["kind"], "seed": seed, "outcome": outcome,
            "hp_before": before, "hp_after": run["hp"], "rounds": rounds,
            "xp": node["xp"] if outcome == "victory" else 0}


def simulate(seed, route_type="combat", strain=0, strain_mode="first_hit", level=1,
             modifiers=None, gear=None, tactic="balanced", wound=0):
    """Resolve a funded unwounded run without the save ledger or calendar."""
    stats = dict.fromkeys(ATTRIBUTES, 1) | (modifiers or {})
    equipment = {slot: ITEMS[key] if key else None for slot, key in (gear or {}).items()}
    hp = STARTER_HP + 2 * stats["vigor"] + _gear_value(equipment, "coat", "power")
    base_hp = hp
    if wound:
        hp = max(1, hp * 9 // 10)
    loot = []
    run = dict(banked_loot=[], seed=seed, hp=hp, max_hp=hp, strain_mode=strain_mode, loadout=equipment, tactic=tactic,
               status="completed", logs=[], banked_xp=0)
    units = 4 * (level - 1) ** 2 + 76 * (level - 1)
    provisional = 0
    rng = random.Random(_derived_seed(seed, "route"))
    for index, step in enumerate(ROUTES[route_type]["path"]):
        run["node_index"] = index
        node = NODES[rng.choice(step) if isinstance(step, tuple) else step]
        log = _encounter(run, node, stats, _growth(units), strain)
        run["logs"].append(log)
        if log["outcome"] in ("retreated", "routed"):
            run["status"] = log["outcome"]
            break
        if log["outcome"] == "victory" and node["kind"] != "event":
            loot.extend(ITEMS[key].copy() for key in _drops(seed, index, node["kind"])[:1])
            if wound:
                wound -= 1
                if not wound:
                    run["max_hp"] = base_hp
        provisional += log["xp"]
        if node["kind"] in ("camp", "boss", "climax"):
            run["banked_loot"].extend(loot)
            loot = []
            run["banked_xp"] += provisional
            units += provisional * 2
            provisional = 0
    run["supplies_spent"] = len(run["logs"])
    run["node_index"] = run["supplies_spent"]
    return run


_DROP_TABLE = {tier: [key for key, item in ITEMS.items() if item["rarity"] == tier and not item["starter"]]
               for tier in RARITIES}


def _drops(seed, index, kind):
    rng = random.Random(_derived_seed(seed, "loot", index))
    if kind in ("boss", "climax"):
        rare = rng.choice(_DROP_TABLE["rare"])
        return [rare, *rng.sample([key for key, item in ITEMS.items() if key != rare and not item["starter"]], 2)]
    if kind in ("elite", "challenge") or rng.random() < .25:
        return [rng.choice(_DROP_TABLE[rng.choices(RARITIES, (70, 25, 5))[0]])]
    return []


def _credit(state, instant, run_id, xp, items, loss_id=None):
    state["growth_units"] += xp * 2
    banked = [dict(item, location="bank") for item in items]
    state["inventory"].extend(banked)
    return _history(state, instant, "recovery_bank" if loss_id else "bank", expedition_id=run_id,
                    xp=xp, items=deepcopy(banked), loss_id=loss_id)


def _close(state, run, instant, status):
    run.update(status=status, ended_at=instant.isoformat(), forfeited_xp=run["provisional_xp"],
               forfeited_loot=run["provisional_loot"], provisional_xp=0, provisional_loot=[])
    state["expeditions"].append(run)
    state["expedition"] = None
    _history(state, instant, status, expedition_id=run["id"], banked_xp=run["banked_xp"],
             forfeited_xp=run["forfeited_xp"], route_type=run["route_type"])


def _rout(state, run, instant, cause, trigger_id, snapshot=None):
    eligible = [item_id for slot in SLOTS if (item_id := run["equipped"][slot])
                and item_id != run["heirloom_id"] and _owned(state, item_id)["location"] == "carried"]
    rng = random.Random(_derived_seed(run["seed"], "loss", run["node_index"]))
    lost = _owned(state, rng.choice(eligible)) if eligible else None
    loss = {"id": _new_id(state, "loss"), "cause": cause, "trigger_id": trigger_id, "at": instant.isoformat(),
            "expedition_id": run["id"], "snapshot": snapshot or _snapshot(state, run),
            "item": deepcopy(lost), "xp": run["provisional_xp"], "loot": deepcopy(run["provisional_loot"]),
            "repaired": False}
    if lost:
        state["equipped"][lost["slot"]] = None
        state["inventory"].remove(lost)
    state["losses"].append(loss)
    state["strain_events"].append({"kind": "rout", "id": loss["id"]})
    state["strain"] = 4
    state["wound"] = {"remaining": 2, "source": loss["id"]}
    run["loss_id"] = loss["id"]
    _close(state, run, instant, "routed")


def _repair_loss(state, instant, loss, correction_id):
    if loss["repaired"]:
        return
    items = loss["loot"] + ([loss["item"]] if loss["item"] else [])
    event = _credit(state, instant, loss["expedition_id"], loss["xp"], items, loss["id"])
    loss.update(repaired=True, compensation_id=event["id"], correction_id=correction_id)
    if state["wound"]["source"] == loss["id"]:
        state["wound"] = {"remaining": 0, "source": None}


def _advance(state, instant):
    run = _active(state)
    if not run:
        raise ValueError("Depart before advancing.")
    travel = _travel(state, instant)
    if travel["blocked"]:
        raise ValueError(travel["reason"])
    index = run["node_index"]
    node = run["nodes"][index]
    snapshot = _snapshot(state, run)
    state["travel_usage"] = {"day": travel["day"], "used": travel["used"] + 1}
    state["supplies"] -= 1
    run["supplies_spent"] += 1
    log = _encounter(run, node, _modifiers(state), state["hero"], state["strain"])
    log.update(id=_new_id(state, "node"), at=instant.isoformat(), snapshot=snapshot)
    run["logs"].append(log)
    run["node_index"] += 1
    outcome = log["outcome"]
    if outcome == "routed":
        _rout(state, run, instant, "hp", log["id"], snapshot)
    elif outcome == "retreated":
        _close(state, run, instant, "retreated")
    else:
        run["provisional_xp"] += log["xp"]
        final = node["kind"] in ("climax", "boss")
        if outcome == "victory" and node["kind"] != "event":
            if state["wound"]["remaining"]:
                state["wound"]["remaining"] -= 1
                if not state["wound"]["remaining"]:
                    state["wound"]["source"] = None
            items = [_inventory_item(state, key, "provisional") for key in _drops(run["seed"], index, node["kind"])]
            log["drops"] = deepcopy(items)
            if final:
                state["rewards"].append({"id": _new_id(state, "reward"), "expedition_id": run["id"], "options": items})
            else:
                run["provisional_loot"].extend(items)
        if final or node["kind"] == "camp":
            bank = _credit(state, instant, run["id"], run["provisional_xp"], run["provisional_loot"])
            log["bank_id"] = bank["id"]
            run["banked_xp"] += bank["xp"]
            run["banked_loot"].extend(bank["items"])
            run.update(provisional_xp=0, provisional_loot=[])
        if final:
            state["world"].update(mosswake_restored=True, beacons_restored=1)
            _close(state, run, instant, "completed")
    _history(state, instant, "node", node_id=log["id"], expedition_id=run["id"], outcome=outcome)
    _refresh_hero(state)
    return {"status": run["status"], "log": deepcopy(log),
            "message": f"{node['name']} · {outcome} · {log['xp']} Adventure XP"}


def _lineages(state):
    return [lineage["id"] for lineage in LINEAGES
            if all(state["hero"]["attributes"][attr]["rank"] >= 2 for attr in lineage["attributes"])]


def _inventory_command(state, command, instant):
    kind = command["type"]
    item_id = command.get("id")
    if _active(state) and kind != "choose_loot":
        raise ValueError("Return to the waystation before changing your loadout.")
    if kind == "lineage":
        state["hero"]["lineage"] = _member(item_id, _lineages(state), "Reach rank 2 in both lineage attributes.")
    elif kind == "choose_loot":
        reward = next((row for row in state["rewards"] if any(i["id"] == item_id for i in row["options"])), None)
        if not reward:
            raise ValueError("Choose an available reward.")
        item = _find(reward["options"], item_id, "reward")
        _credit(state, instant, reward["expedition_id"], 0, [item])
        _find(state["expeditions"], reward["expedition_id"], "expedition")["banked_loot"].append(dict(item, location="bank"))
        state["rewards"].remove(reward)
    elif kind in ("craft", "recover_starter"):
        key = _member(command.get("key"), ITEMS, "Choose known gear.")
        rarity = ITEMS[key]["rarity"]
        if kind == "craft":
            if ITEMS[key]["starter"] or state["materials"][rarity] < 5:
                raise ValueError("Choose non-starter gear and spend five matching scraps.")
            state["materials"][rarity] -= 5
        elif key not in STARTER_KEYS or any(item["key"] == key for item in state["inventory"]):
            raise ValueError("Only missing starter gear can be recovered.")
        item = _inventory_item(state, key)
        state["inventory"].append(item)
        item_id = item["id"]
    else:
        item = _find(state["inventory"], item_id, "item")
        slot = item["slot"]
        current = _owned(state, state["equipped"][slot])
        if kind == "equip":
            if current:
                current["location"] = "bank"
                if current["id"] == state["heirloom_id"]:
                    state["heirloom_id"] = item_id
            state["equipped"][slot] = item_id
            item["location"] = "carried"
        elif kind == "heirloom":
            if item != current:
                raise ValueError("Equip your heirloom first.")
            state["heirloom_id"] = item_id
        elif kind == "salvage":
            if item == current or item["starter"]:
                raise ValueError("Only banked, non-starter gear can be salvaged.")
            state["inventory"].remove(item)
            state["materials"][item["rarity"]] += 1
    _history(state, instant, kind, selection=item_id)
    return {"status": kind, "id": item_id}


def _travel(state, instant):
    settings = state["settings"]
    day = _game_day(instant, settings["timezone"])
    usage = state["travel_usage"]
    used = usage["used"] if usage["day"] == day else 0
    remaining = max(0, settings["max_nodes_per_day"] - used)
    run = _active(state)
    reason = None
    if _overdue_unknowns(state, instant):
        reason = "Resolve overdue commitments before travelling."
    elif state["strain"] == 10:
        reason = "Lower Strain before departure."
    elif state["supplies"] == 0:
        reason = "Earn a supply to continue."
    elif run and not remaining:
        reason = "Travel resumes at 4 a.m. local game time."
    return {"day": day, "used": used, "nodes_remaining": remaining, "blocked": bool(reason),
            "reason": reason, "supplies_to_bank": _supplies_to_bank(run) if run else 4,
            "next_node": run["nodes"][run["node_index"]] if run else None}


def _settings(state, command):
    if "auto_advance" in command:
        if type(command["auto_advance"]) is not bool:
            raise ValueError("Queued travel must be true or false.")
        state["settings"]["auto_advance"] = command["auto_advance"]
    if "strain_mode" in command:
        state["settings"]["strain_mode"] = _member(command["strain_mode"], STRATEGIES, "Choose a Strain mode.")
    if "max_nodes_per_day" in command:
        state["settings"]["max_nodes_per_day"] = _integer(command["max_nodes_per_day"], "Daily nodes", 1)
    return {"status": "updated", "settings": state["settings"].copy()}


def apply_command(state, command, now=None):
    """Apply one intent to an isolated copy. Storage commits the result atomically."""
    if not isinstance(command, dict) or not isinstance(command.get("type"), str):
        raise ValueError("Provide a command type.")
    state = deepcopy(state)
    rulings.ensure_ruling_log(state)
    instant = _clock(now, state["settings"]["timezone"])
    kind = command["type"]
    handlers = {"record_activity": _record_activity, "record_activities": _record_activities,
                "resolve_activity": _resolve_activity, "save_activity_example": _save_activity_example,
                "delete_activity_example": _delete_activity_example, "create_activity_category": _create_activity_category,
                "create_commitment": _create_commitment, "resolve_commitment": _resolve_commitment}
    handlers["postpone_commitment"] = _postpone_commitment
    if kind == "settle_day":
        result = _settle_command(state, command, instant)
        if result["status"] == "blocked":
            result["message"] = "Resolve unknown outcomes before closing this day."
    elif kind in handlers:
        # Apply already-known outcomes before a late report can amend them.
        # This preserves the same loss IDs shown by the read-only projection.
        if kind != "create_commitment":
            _expire_days(state, instant)
        result = handlers[kind](state, command, instant)
        _expire_days(state, instant)
    else:
        previous = _active(state)
        _expire_days(state, instant)
        _refresh_hero(state)
        if previous and not _active(state) and kind in ("advance", "auto_advance", "retreat"):
            result = {"status": "routed", "message": "Settlement caused a rout before travel."}
        elif kind == "depart":
            if _overdue_unknowns(state, instant):
                raise ValueError("Resolve overdue commitments before departing.")
            result = _depart(state, command, instant)
        elif kind == "advance":
            result = _advance(state, instant)
        elif kind == "auto_advance":
            if not state["settings"]["auto_advance"]:
                raise ValueError("Enable queued travel first.")
            results = [_advance(state, instant)]
            while _active(state) and not _travel(state, instant)["blocked"]:
                results.append(_advance(state, instant))
            result = {"status": results[-1]["status"], "nodes": results,
                      "message": f"Resolved {len(results)} queued nodes."}
        elif kind == "retreat":
            if not _active(state):
                raise ValueError("No active expedition.")
            _close(state, _active(state), instant, "retreated")
            result = {"status": "retreated"}
        elif kind in ("lineage", "craft", "recover_starter", "equip", "heirloom", "salvage", "choose_loot"):
            result = _inventory_command(state, command, instant)
        elif kind == "update_settings":
            result = _settings(state, command)
        else:
            raise ValueError("Unknown command.")
    _refresh_hero(state)
    state["last_updated_at"] = instant.isoformat()
    return state, result


def _run_metrics(state):
    groups = {}
    losses = {loss["expedition_id"]: loss for loss in state["losses"]}
    for run in state["expeditions"] + ([_active(state)] if _active(state) else []):
        key = run["rules_version"], run["route_type"]
        group = groups.setdefault(key, dict(rules_version=key[0], route_type=key[1], departures=0,
                                            camps=0, climaxes=0, completions=0, zero_bank_returns=0,
                                            supplies_spent=0, equipment_lost=0, repaired_losses=0))
        group["departures"] += 1
        group["camps"] += run["node_index"] >= 4
        group["climaxes"] += run["node_index"] == 6
        group["completions"] += run["status"] == "completed"
        group["zero_bank_returns"] += run["status"] != "active" and not run["banked_xp"]
        group["supplies_spent"] += run["supplies_spent"]
        loss = losses.get(run["id"])
        if loss and loss["item"]:
            group["equipment_lost"] += 1
            group["repaired_losses"] += loss["repaired"]
    return list(groups.values())


def view_state(state, now=None):
    """Project due settlements and the current travel allowance without spending supplies."""
    state = deepcopy(state)
    state.setdefault("activity_examples", [])
    state.setdefault("activity_categories", [])
    rulings.ensure_ruling_log(state)
    timezone = state["settings"]["timezone"]
    instant = _clock(now, timezone)
    _expire_days(state, instant)
    _refresh_hero(state)
    state["travel"] = travel = _travel(state, instant)
    state["game_day"] = travel["day"]
    state["unlocked_lineages"] = _lineages(state)
    for commitment in state["commitments"]:
        expiry = _boundary(commitment["day"], timezone) + timedelta(hours=72)
        commitment["grace_expires_at"] = expiry.isoformat()
        commitment["due"] = (commitment["status"] == "unknown" and
                             instant >= _datetime(commitment["deadline"], "Commitment deadline", timezone))
        commitment["can_postpone"] = commitment["status"] == "unknown" and not commitment["settled"]
        commitment.setdefault("original_deadline", commitment["deadline"])
        commitment.setdefault("reschedule_history", [])
    state["reconciliation"] = []
    for day, ids in _overdue_unknowns(state, instant).items():
        expiry = _boundary(day, timezone) + timedelta(hours=72)
        if instant >= expiry:
            state["reconciliation"].append({"day": day, "commitment_ids": ids, "grace_ends": expiry.isoformat()})
    for row in state["settlements"]:
        row.update(strain_before=row["effective_before"], strain_after=row["effective_after"],
                   completed=row.get("effective_completed", row["completed"]),
                   missed_stakes=row.get("effective_missed_stakes", row["missed_stakes"]))
    state["monitoring"].update(
        oldest_pending_report=min((row["received_at"] for row in state["activities"] if row["status"] == "pending"), default=None),
        late_report_count=sum(row["late"] for row in state["activities"]),
        expeditions=_run_metrics(state),
        last_settled_day=state["settled_through"], next_node=travel["next_node"], delay_reason=travel["reason"])
    return state


def validate_state(state):
    """Reject unsupported, incomplete or internally inconsistent restored saves."""
    def require(condition):
        if not condition:
            raise ValueError("Inconsistent Emberbound save.")

    try:
        require(isinstance(state, dict))
        baseline = initial_state(state["created_at"])
        _clock(state["last_updated_at"])
        for key, value in baseline.items():
            if key in ("activity_examples", "activity_categories", "ruling_log") and key not in state:
                continue
            require(key in state and (value is None or type(state[key]) is type(value)))
        for key in ("schema_version", "content_version", "rules_version"):
            require(state[key] == baseline[key])
        for key in ("training_xp", "growth_units", "supplies", "supply_debt", "next_id", "run_count"):
            _integer(state[key], key, 0)
        _integer(state["strain"], "Strain", 0, 10)
        _integer(state["wound"]["remaining"], "Wound", 0, 2)
        settings = state["settings"]
        require(settings["timezone"] == TIMEZONE and set(settings) == set(baseline["settings"]))
        _settings(baseline, settings)
        for rarity in RARITIES:
            _integer(state["materials"][rarity], "Scraps", 0)
        if state["settled_through"] is not None:
            _date_string(state["settled_through"])
        _integer(state["travel_usage"]["used"], "Travel usage", 0)
        if state["travel_usage"]["day"] is not None:
            _date_string(state["travel_usage"]["day"])
        identifiers = set()
        for table in ("commitments", "activities", "inventory", "settlements", "history", "rewards", "losses",
                      "expeditions", "activity_categories", "activity_examples"):
            for row in state.get(table, []):
                identifier = _text(row["id"], "Record ID", 100)
                require(identifier not in identifiers and int(identifier.rsplit("-", 1)[1]) <= state["next_id"])
                identifiers.add(identifier)
        equipped = state["equipped"]
        require(set(equipped) == set(SLOTS))
        require(state["heirloom_id"] is None or state["heirloom_id"] in equipped.values())
        for slot, item_id in equipped.items():
            if item_id is not None:
                require(_owned(state, item_id)["slot"] == slot)
        for item in state["inventory"]:
            require(ITEMS[item["key"]].items() <= item.items())
            require(item["location"] == ("carried" if item["id"] in equipped.values() else "bank"))
        for row in state["commitments"]:
            _integer(row["stake"], "Stake", 1, 3)
            require(row["status"] in COMMITMENT_STATUSES)
            require(row["day"] == _game_day(_clock(row["deadline"]), TIMEZONE))
            if row["settled"]:
                require(row["settled_status"] in ("completed", "neutral", "missed"))
            deadline = row.get("original_deadline", row["deadline"])
            reschedules = row.get("reschedule_history", [])
            require(isinstance(reschedules, list))
            for reschedule in reschedules:
                require(reschedule["from_deadline"] == deadline)
                postponed_to = _clock(reschedule["to_deadline"])
                require(postponed_to > max(_clock(deadline), _clock(reschedule["at"])))
                deadline = reschedule["to_deadline"]
            require(deadline == row["deadline"])
        for row in state["settlements"]:
            _date_string(row["day"])
            for identifier in row["commitment_ids"]:
                require(_find(state["commitments"], identifier, "commitment")["day"] == row["day"])
        for event in state["strain_events"]:
            require(event["kind"] in ("settlement", "rout"))
            _find(state["settlements" if event["kind"] == "settlement" else "losses"], event["id"], "strain event")
        categories = state.get("activity_categories", [])
        require(len(categories) <= ACTIVITY_CATEGORY_LIMIT)
        names = {template["name"].casefold() for template in _activity_templates().values()}
        for row in categories:
            require(row["id"].startswith("category-") and len(row["split"]) == 1)
            fields = _activity_category_fields(row["name"], next(iter(row["split"])), row["default_tier"])
            require(row == {"id": row["id"], **fields} and row["name"].casefold() not in names)
            names.add(row["name"].casefold())
        examples = state.get("activity_examples", [])
        require(len(examples) <= ACTIVITY_EXAMPLE_LIMIT)
        example_texts = set()
        for row in examples:
            fields = _activity_example_fields(state, row)
            require(row["id"].startswith("example-") and row == {"id": row["id"], **fields})
            require(row["text"].casefold() not in example_texts)
            example_texts.add(row["text"].casefold())
        templates = _activity_templates(state)
        for row in state["activities"]:
            require(row["status"] in ("confirmed", "pending", "recorded"))
            require(row["template_id"] is None or row["template_id"] in templates)
            require(row["tier"] is None or row["tier"] in TIERS)
            if row["status"] == "confirmed":
                require(row["template_id"] not in (None, OTHER_ACTIVITY))
                require(row["xp"] == TIERS[row["tier"]])
                require(row["allocation"] == _allocate(row["xp"], templates[row["template_id"]]["split"]))
            else:
                require(row["xp"] == 0 and not row["allocation"])
            _clock(row["occurred_at"])
        if "ruling_log" in state:
            rulings.validate_log(state, identifiers)
        training = sum(row["xp"] for row in state["activities"])
        require(training == state["training_xp"] and training % SUPPLY_COST == state["supply_progress"])
        for attr in ATTRIBUTES:
            total = sum(row["allocation"].get(attr, 0) for row in state["activities"])
            require(state["hero"]["attributes"][attr] == _attribute(total))
        banked = sum(row["xp"] for row in state["history"] if row["type"] in ("bank", "recovery_bank"))
        require(state["growth_units"] == training + 2 * banked)
        runs = list(state["expeditions"])
        if state["expedition"] is not None:
            run = _active(state)
            require(run and run["equipped"] == equipped and run["loadout"] == _equipment(state))
            require(run["heirloom_id"] == state["heirloom_id"] and run["hp"] > 0)
            require(0 <= run["node_index"] < len(run["nodes"]))
            runs.append(run)
        require(state["run_count"] == len(runs))
        for index, run in enumerate(runs, 1):
            require(run["seed"] == _derived_seed(state["created_at"], "expedition", index))
            require(run["nodes"] == _route_nodes(run["route_type"], run["seed"]))
            require(run["node_index"] == len(run["logs"]) == run["supplies_spent"])
            require(run["tactic"] in TACTICS and run["strain_mode"] in STRATEGIES)
            require(run["content_version"] == CONTENT_VERSION and run["rules_version"] == RULES_VERSION)
        net = 4 + training // SUPPLY_COST - sum(run["supplies_spent"] for run in runs)
        require(state["supplies"] == max(0, net) and state["supply_debt"] == max(0, -net))
        check = deepcopy(state)
        _refresh_hero(check)
        require(state["hero"] == check["hero"])
        view_state(state, state["last_updated_at"])
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, ZoneInfoNotFoundError) as error:
        raise ValueError("Invalid Emberbound save structure.") from error
