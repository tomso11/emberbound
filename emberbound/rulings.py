"""Append-only activity ruling log for classifier evaluation and later corrections."""

from csv import writer
from io import StringIO

from .content import RULES_VERSION, TIERS

LOG_FORMAT = "emberbound-ruling-log"
LOG_VERSION = 1
SOURCES = ("rules", "model", "default", "unknown")
ACTORS = ("player_ui", "import", "api", "backfill")
KINDS = ("initial", "revision", "backfill")
REPORT_STATUSES = ("completed", "partial", "missed", "unknown")
CSV_FIELDS = (
    "entry_id", "activity_id", "at", "kind", "actor", "original_text",
    "proposal_source", "proposal_provider", "proposal_model", "proposal_text",
    "proposal_template_id", "proposal_tier", "proposal_status",
    "proposal_confidence", "proposal_category_confidence", "proposal_effort_confidence",
    "proposal_rationale", "ruling_text", "ruling_template_id", "ruling_tier",
    "ruling_status", "ruling_interpretation", "ruling_xp",
    "previous_text", "previous_template_id", "previous_tier", "previous_status",
    "disagreement", "rules_version",
)


def _clip(value, limit):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Ruling log text fields must be text.")
    text = value.strip()
    if not text or len(text) > limit:
        raise ValueError("Ruling log text fields are empty or too long.")
    return text


def _optional_text(value, limit):
    if value is None or value == "":
        return None
    return _clip(value, limit)


def _confidence(value):
    if value is None or value == "":
        return None
    if type(value) not in (int, float) or isinstance(value, bool) or not 0 <= float(value) <= 1:
        raise ValueError("Classification confidence must be a number from 0 to 1.")
    return float(value)


def actor_from(command, default="api"):
    actor = command.get("actor", default) if isinstance(command, dict) else default
    if actor not in ACTORS or actor == "backfill":
        raise ValueError("Choose a known ruling actor.")
    return actor


def local_proposal(text, state):
    """Rebuild the local-rules suggestion for a single activity line."""
    from . import classifier, engine

    catalog = engine.catalog(state)
    categories = {row["id"]: row["name"] for row in catalog["templates"]}
    categories[engine.OTHER_ACTIVITY] = "Unmatched, uncertain, or needs category review."
    tiers = {tier: classifier.EFFORT[tier] for tier in catalog["tiers"]}
    row = classifier._local_suggestions([text], state, categories, tiers)[0]
    source = "rules"
    if row["template_id"] != engine.OTHER_ACTIVITY and row["tier"] is not None:
        template = engine._activity_templates(state)[row["template_id"]]
        example = next((item for item in state.get("activity_examples", [])
                        if item["text"].casefold() == text.casefold()), None)
        if example is None and row["tier"] == template.get("default_tier"):
            source = "default"
    return sanitize_proposal({
        "source": source, "provider": "local", "model": None, "text": text,
        "template_id": row["template_id"], "tier": row["tier"], "status": None,
        "confidence": None, "rationale": row.get("reason"),
    }, state)


def sanitize_proposal(proposal, state):
    from . import engine

    if proposal is None:
        return unknown_proposal()
    if not isinstance(proposal, dict):
        raise ValueError("Each classification proposal must be an object.")
    source = proposal.get("source", "unknown")
    if source not in SOURCES:
        raise ValueError("Choose a known classification proposal source.")
    templates = engine._activity_templates(state)
    template_id = proposal.get("template_id")
    if template_id is not None:
        template_id = engine._member(template_id, templates, "Choose a known activity template.")
    tier = proposal.get("tier")
    if tier is not None:
        engine._member(tier, TIERS, "Choose a known activity effort tier.")
    status = proposal.get("status")
    if status is not None:
        engine._member(status, REPORT_STATUSES, "Choose a known report completion status.")
    provider = _optional_text(proposal.get("provider"), 40)
    model = _optional_text(proposal.get("model"), 150)
    if source == "model" and provider not in ("openrouter", "jev"):
        raise ValueError("Model proposals must name OpenRouter or Jev.")
    if source != "model":
        model = None if source != "rules" else model
        if source in ("rules", "default") and provider is None:
            provider = "local"
    return {
        "source": source,
        "provider": provider,
        "model": model if source == "model" else None,
        "text": _optional_text(proposal.get("text"), 2000),
        "template_id": template_id,
        "tier": tier,
        "status": status,
        "confidence": _confidence(proposal.get("confidence")),
        "category_confidence": _confidence(proposal.get("category_confidence")),
        "effort_confidence": _confidence(proposal.get("effort_confidence")),
        "rationale": _optional_text(proposal.get("rationale"), 500),
    }


def unknown_proposal():
    return {
        "source": "unknown", "provider": None, "model": None, "text": None,
        "template_id": None, "tier": None, "status": None, "confidence": None,
        "category_confidence": None, "effort_confidence": None, "rationale": None,
    }


def ruling_from(activity):
    return {
        "text": activity["text"],
        "template_id": activity.get("template_id"),
        "tier": activity.get("tier"),
        "status": activity.get("report_status", "completed"),
        "interpretation": activity.get("status"),
        "xp": activity.get("xp", 0),
    }


def disagrees(proposal, ruling):
    if not proposal or proposal.get("source") == "unknown":
        return False
    if proposal.get("text") and proposal["text"] != ruling.get("text"):
        return True
    if proposal.get("template_id") != ruling.get("template_id"):
        return True
    if proposal.get("tier") != ruling.get("tier"):
        return True
    return bool(proposal.get("status") and proposal["status"] != ruling.get("status"))


def _ruling_changed(previous, ruling):
    if previous is None:
        return True
    keys = ("text", "template_id", "tier", "status", "interpretation", "xp")
    return any(previous.get(key) != ruling.get(key) for key in keys)


def append_entry(state, instant, activity, *, kind, actor, proposal, previous=None, original_text=None):
    log = state.setdefault("ruling_log", [])
    ruling = ruling_from(activity)
    previous_ruling = ruling_from(previous) if previous else None
    if kind == "revision" and not _ruling_changed(previous_ruling, ruling):
        return None
    first = next((row for row in log if row["activity_id"] == activity["id"]), None)
    entry = {
        "id": _new_id(state),
        "activity_id": activity["id"],
        "at": instant.isoformat() if hasattr(instant, "isoformat") else instant,
        "kind": kind,
        "actor": actor,
        "original_text": original_text or (first["original_text"] if first else activity["text"]),
        "proposal": proposal if kind != "revision" else (first["proposal"] if first else unknown_proposal()),
        "ruling": ruling,
        "previous_ruling": previous_ruling,
        "disagreement": disagrees(
            proposal if kind != "revision" else (first["proposal"] if first else unknown_proposal()),
            ruling,
        ),
        "rules_version": activity.get("rules_version", RULES_VERSION),
    }
    log.append(entry)
    return entry


def _new_id(state):
    state["next_id"] += 1
    return f"ruling-{state['next_id']}"


def proposal_for_command(command, text, state):
    if command.get("proposal") is not None:
        proposal = sanitize_proposal(command.get("proposal"), state)
        if proposal["text"] is None:
            proposal["text"] = text
        return proposal
    if command.get("actor") == "import":
        return unknown_proposal()
    return local_proposal(text, state)


def record_initial(state, instant, activity, command):
    default = "import" if command.get("actor") == "import" else "api"
    actor = actor_from(command, default)
    proposal = proposal_for_command({**command, "actor": actor}, activity["text"], state)
    original = proposal.get("text") or activity["text"]
    return append_entry(
        state, instant, activity, kind="initial", actor=actor, proposal=proposal, original_text=original,
    )


def record_revision(state, instant, activity, previous, command, *, default_actor="api"):
    actor = actor_from(command, default_actor)
    return append_entry(
        state, instant, activity, kind="revision", actor=actor,
        proposal=None, previous=previous,
    )


def _history_events(state, activity_id):
    events = []
    for event in state.get("history", []):
        activity = event.get("activity") if isinstance(event, dict) else None
        if event.get("type") == "activity" and isinstance(activity, dict) and activity.get("id") == activity_id:
            events.append(event)
    return events


def ensure_ruling_log(state):
    """Backfill unknown proposals for activities that predate the ruling log."""
    changed = False
    if "ruling_log" not in state or not isinstance(state.get("ruling_log"), list):
        state["ruling_log"] = []
        changed = True
    logged = {row.get("activity_id") for row in state["ruling_log"] if isinstance(row, dict)}
    for activity in state.get("activities", []):
        if activity.get("id") in logged:
            continue
        events = _history_events(state, activity["id"])
        if events:
            previous = None
            for index, event in enumerate(events):
                snapshot = event["activity"]
                append_entry(
                    state, event.get("at") or snapshot.get("received_at") or activity["occurred_at"],
                    snapshot, kind="backfill" if index == 0 else "revision", actor="backfill",
                    proposal=unknown_proposal(), previous=previous,
                    original_text=events[0]["activity"].get("text") or activity["text"],
                )
                previous = snapshot
        else:
            append_entry(
                state, activity.get("received_at") or activity.get("occurred_at"),
                activity, kind="backfill", actor="backfill", proposal=unknown_proposal(),
                original_text=activity["text"],
            )
        logged.add(activity["id"])
        changed = True
    return changed


def validate_log(state, identifiers):
    from . import engine

    log = state.get("ruling_log", [])
    if not isinstance(log, list):
        raise ValueError("Inconsistent Emberbound save.")
    templates = engine._activity_templates(state)
    activities = {row["id"] for row in state.get("activities", [])}
    seen_activity_initial = set()
    for row in log:
        identifier = engine._text(row["id"], "Record ID", 100)
        if identifier in identifiers or int(identifier.rsplit("-", 1)[1]) > state["next_id"]:
            raise ValueError("Inconsistent Emberbound save.")
        identifiers.add(identifier)
        if not identifier.startswith("ruling-"):
            raise ValueError("Inconsistent Emberbound save.")
        if row.get("activity_id") not in activities:
            raise ValueError("Inconsistent Emberbound save.")
        if row.get("kind") not in KINDS or row.get("actor") not in ACTORS:
            raise ValueError("Inconsistent Emberbound save.")
        engine._clock(row["at"])
        engine._text(row["original_text"], "Activity summary", 2000)
        proposal = sanitize_proposal(row.get("proposal"), state)
        if proposal != row.get("proposal"):
            raise ValueError("Inconsistent Emberbound save.")
        ruling = row.get("ruling")
        if not isinstance(ruling, dict):
            raise ValueError("Inconsistent Emberbound save.")
        engine._text(ruling.get("text"), "Activity summary", 2000)
        if ruling.get("template_id") is not None and ruling["template_id"] not in templates:
            raise ValueError("Inconsistent Emberbound save.")
        if ruling.get("tier") is not None and ruling["tier"] not in TIERS:
            raise ValueError("Inconsistent Emberbound save.")
        if ruling.get("status") not in REPORT_STATUSES:
            raise ValueError("Inconsistent Emberbound save.")
        if type(ruling.get("xp")) is not int or ruling["xp"] < 0:
            raise ValueError("Inconsistent Emberbound save.")
        previous = row.get("previous_ruling")
        if previous is not None and not isinstance(previous, dict):
            raise ValueError("Inconsistent Emberbound save.")
        if type(row.get("disagreement")) is not bool:
            raise ValueError("Inconsistent Emberbound save.")
        if row["kind"] in ("initial", "backfill"):
            if row["activity_id"] in seen_activity_initial:
                raise ValueError("Inconsistent Emberbound save.")
            seen_activity_initial.add(row["activity_id"])
        elif row["activity_id"] not in seen_activity_initial:
            raise ValueError("Inconsistent Emberbound save.")


def export_document(state, exported_at):
    ensure_ruling_log(state)
    entries = []
    for row in state.get("ruling_log", []):
        entries.append({
            **row,
            "proposal": dict(row["proposal"]),
            "ruling": dict(row["ruling"]),
            "previous_ruling": dict(row["previous_ruling"]) if row.get("previous_ruling") else None,
        })
    return {
        "format": LOG_FORMAT,
        "schema_version": LOG_VERSION,
        "exported_at": exported_at,
        "rules_version": state.get("rules_version", RULES_VERSION),
        "entry_count": len(entries),
        "disagreement_count": sum(1 for row in entries if row.get("disagreement")),
        "entries": entries,
    }


def _csv_cell(value):
    if value is None:
        text = ""
    elif isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = str(value)
    if text[:1] in "=+-@":
        return "'" + text
    return text


def export_csv(state, exported_at):
    document = export_document(state, exported_at)
    buffer = StringIO()
    out = writer(buffer)
    out.writerow(CSV_FIELDS)
    for row in document["entries"]:
        proposal, ruling = row["proposal"], row["ruling"]
        previous = row.get("previous_ruling") or {}
        out.writerow([_csv_cell(value) for value in (
            row["id"], row["activity_id"], row["at"], row["kind"], row["actor"], row["original_text"],
            proposal.get("source"), proposal.get("provider"), proposal.get("model"), proposal.get("text"),
            proposal.get("template_id"), proposal.get("tier"), proposal.get("status"),
            proposal.get("confidence"), proposal.get("category_confidence"), proposal.get("effort_confidence"),
            proposal.get("rationale"), ruling.get("text"), ruling.get("template_id"), ruling.get("tier"),
            ruling.get("status"), ruling.get("interpretation"), ruling.get("xp"),
            previous.get("text"), previous.get("template_id"), previous.get("tier"), previous.get("status"),
            row.get("disagreement"), row.get("rules_version"),
        )])
    return buffer.getvalue()
