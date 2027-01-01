"""Transactional local saves, report ingestion, and portable backups."""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import RLock
from uuid import uuid4

from . import engine, rulings

SAVE_FORMAT = "emberbound-save"
SAVE_VERSION = 1
BACKUP_RETENTION = 14

SCHEMA = """
CREATE TABLE save (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL
);
CREATE TABLE commands (
    id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    result TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
CREATE TABLE reports (
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    envelope TEXT NOT NULL,
    result TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (source, source_id, revision)
);
CREATE TABLE imports (
    source TEXT PRIMARY KEY,
    cursor TEXT,
    last_attempt_at TEXT NOT NULL,
    last_success_at TEXT,
    last_error TEXT
);
CREATE TABLE operations (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# The first three tables below are portable ledgers. The operations table
# describes physical backups on this machine and remains with the local DB.
LEDGERS = {
    "commands": ("id", "payload", "result", "applied_at"),
    "reports": ("source", "source_id", "revision", "envelope", "result", "received_at"),
    "imports": ("source", "cursor", "last_attempt_at", "last_success_at", "last_error"),
}
LEDGER_KEYS = {"commands": "id", "reports": "source, source_id, revision", "imports": "source"}
JSON_FIELDS = {"payload", "result", "envelope"}


class Conflict(ValueError):
    """An idempotency key or cursor conflicts with the stored value."""


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _timestamp(value=None):
    if value is None:
        return datetime.now(timezone.utc).isoformat()
    if not isinstance(value, str):
        raise ValueError("Expected an ISO timestamp with a UTC offset.")
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            raise ValueError
        return parsed.astimezone(timezone.utc).isoformat()
    except (OverflowError, ValueError):
        raise ValueError("Expected an ISO timestamp with a UTC offset.") from None


def _require_text(value, label, max_length=256):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{label} must be nonempty text up to {max_length} characters.")
    # SQLite binds text as UTF-8. Reject lone surrogates before binding keys.
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise ValueError(f"{label} contains invalid Unicode.") from None
    return value


def _cursor(value):
    return None if value is None else _require_text(value, "Cursor", 4096)


def _report_command(envelope, source, allow_source_override):
    if not isinstance(envelope, dict):
        raise ValueError("Each report must be an object.")
    if type(envelope.get("schema_version")) is not int or envelope["schema_version"] != 1:
        raise ValueError("Each report must use schema_version 1.")
    report_source = _require_text(envelope.get("source", source), "Source", 100)
    if report_source != source and not allow_source_override:
        raise ValueError("Report source must match the request source.")
    source_id = _require_text(envelope.get("source_id"), "Source activity ID", 200)
    revision = envelope.get("revision")
    if type(revision) is not int or not 1 <= revision <= 2**63 - 1:
        raise ValueError("Report revision must be a positive integer.")
    text = _require_text(envelope.get("text"), "Report text", 2000)
    occurred_at = _timestamp(_require_text(envelope.get("occurred_at"), "Occurred-at timestamp"))
    status = envelope.get("status")
    if status not in ("completed", "partial", "missed", "unknown"):
        raise ValueError("Report status must be completed, partial, missed, or unknown.")

    command = {
        "type": "record_activity",
        "source": report_source,
        "source_id": source_id,
        "revision": revision,
        "text": text,
        "occurred_at": occurred_at,
        "status": status,
        "actor": "import",
    }
    # Preserve original envelopes for audit but give the engine only its known fields.
    for key in ("template_id", "tier", "commitment_id"):
        if key in envelope and (envelope[key] is not None or key == "commitment_id"):
            if envelope[key] is None:
                command[key] = None
                continue
            command[key] = _require_text(envelope[key], key)
    return command


class Storage:
    """SQLite is authoritative. Each mutation acquires its write lock up front."""

    def __init__(self, data_dir, now=None):
        self.data_dir = Path(data_dir)
        self.backup_dir = self.data_dir / "backups"
        self.data_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path = self.data_dir / "emberbound.sqlite3"
        self.path.touch(mode=0o600, exist_ok=True)
        self._lock = RLock()
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            with db:
                db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    for statement in SCHEMA.split(";"):
                        if statement.strip():
                            db.execute(statement)
                    state = engine.initial_state(_timestamp(now))
                    db.execute("INSERT INTO save VALUES (1, ?)", (encode(state),))
                    db.execute(f"PRAGMA user_version = {SAVE_VERSION}")
                elif version != SAVE_VERSION:
                    raise ValueError(f"Unsupported save database version {version}.")
                else:
                    state = json.loads(db.execute("SELECT state FROM save WHERE id = 1").fetchone()[0])
                    if rulings.ensure_ruling_log(state):
                        db.execute("UPDATE save SET state = ? WHERE id = 1", (encode(state),))

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous = FULL")
            yield db
        finally:
            db.close()

    @contextmanager
    def _transaction(self, write=False):
        with self._connect() as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def _state(self, db):
        row = db.execute("SELECT state FROM save WHERE id = 1").fetchone()
        if row is None:
            raise sqlite3.DatabaseError("Save state is missing.")
        return json.loads(row["state"])

    def _write_state(self, db, state):
        db.execute("UPDATE save SET state = ? WHERE id = 1", (encode(state),))

    def _set_operation(self, db, name, value):
        db.execute("INSERT OR REPLACE INTO operations VALUES (?, ?)", (name, encode(value)))

    def get_state(self, now=None):
        now = _timestamp(now)
        with self._transaction() as db:
            state = engine.view_state(self._state(db), now)
            monitoring = self._monitoring(db, state)
        return {"state": state, "catalog": engine.catalog(state), "monitoring": monitoring}

    def _monitoring(self, db, state):
        sources = [dict(row) for row in db.execute("SELECT * FROM imports ORDER BY source")]
        operations = {row["name"]: json.loads(row["value"]) for row in db.execute("SELECT * FROM operations")}
        last_attempt = max(sources, key=lambda row: row["last_attempt_at"], default=None)
        activities = state.get("activities", [])
        return {
            **state.get("monitoring", {}),
            "last_successful_import": max(
                (row["last_success_at"] for row in sources if row["last_success_at"]), default=None
            ),
            "last_backup": operations.get("last_backup"),
            "last_backup_error": operations.get("last_backup_error"),
            "last_verified_restore": operations.get("last_verified_restore"),
            "transport": {
                "status": "idle" if last_attempt is None else "error" if last_attempt["last_error"] else "ok",
                "last_error": last_attempt["last_error"] if last_attempt else None,
                "last_attempt_at": last_attempt["last_attempt_at"] if last_attempt else None,
                "cursors": {row["source"]: row["cursor"] for row in sources},
                "sources": sources,
            },
            "reports": {
                "pending": sum(row.get("status") == "pending" for row in activities),
                "latest_activity_at": max(
                    (row["occurred_at"] for row in activities if row.get("occurred_at")), default=None
                ),
            },
        }

    def health(self, now=None):
        with self._transaction() as db:
            check = db.execute("PRAGMA quick_check").fetchone()[0]
            state = engine.view_state(self._state(db), _timestamp(now))
            return {
                "ok": check == "ok",
                "schema_version": SAVE_VERSION,
                "rules_version": state["rules_version"],
                "monitoring": self._monitoring(db, state),
            }

    def command(self, command, now=None):
        if not isinstance(command, dict):
            raise ValueError("Command must be an object.")
        command_id = _require_text(command.get("command_id"), "Command ID")
        payload = {key: value for key, value in command.items() if key != "command_id"}
        _require_text(payload.get("type"), "Command type")
        payload_json = encode(payload)
        now = _timestamp(now)
        with self._lock:
            with self._transaction(write=True) as db:
                state = self._state(db)
                rulings.ensure_ruling_log(state)
                previous = db.execute("SELECT * FROM commands WHERE id = ?", (command_id,)).fetchone()
                if previous is not None:
                    if previous["payload"] != payload_json:
                        raise Conflict("Command ID was already used for a different action.")
                    result = json.loads(previous["result"])
                else:
                    state, result = engine.apply_command(state, payload, now)
                    self._write_state(db, state)
                    db.execute(
                        "INSERT INTO commands VALUES (?, ?, ?, ?)",
                        (command_id, payload_json, encode(result), now),
                    )
            if previous is None:
                self._daily_backup(now)
        return {"result": result, "state": engine.view_state(state, now), "catalog": engine.catalog(state)}

    def import_reports(self, payload, now=None):
        if not isinstance(payload, dict):
            raise ValueError("Import must be an object.")
        now = _timestamp(now)
        source = _require_text(payload.get("source", "file"), "Source", 100)
        try:
            reports = payload.get("reports")
            if not isinstance(reports, list) or len(reports) > 500:
                raise ValueError("Import requires a reports array with at most 500 envelopes.")
            cursor = _cursor(payload.get("cursor"))
            expected_cursor = _cursor(payload.get("expected_cursor"))
            mixed_sources = not {"source", "cursor", "expected_cursor"} & payload.keys()
            commands = [
                _report_command(report, source, mixed_sources) for report in reports
            ]
            newest = {}
            for command in commands:
                identity = (command["source"], command["source_id"])
                newest[identity] = max(newest.get(identity, 0), command["revision"])
            with self._lock:
                with self._transaction(write=True) as db:
                    state = self._state(db)
                    rulings.ensure_ruling_log(state)
                    previous = db.execute("SELECT cursor FROM imports WHERE source = ?", (source,)).fetchone()
                    current_cursor = previous["cursor"] if previous else None
                    replay = "expected_cursor" in payload and expected_cursor != current_cursor
                    if replay and ("cursor" not in payload or cursor != current_cursor):
                        raise Conflict("The import cursor changed. Read the current cursor and retry.")
                    outcomes = []
                    for report, command in zip(reports, commands):
                        identity = (command["source"], command["source_id"])
                        state, outcome = self._ingest(db, state, report, command, now, replay, newest[identity])
                        outcomes.append(outcome)
                    self._write_state(db, state)
                    sources = {command["source"] for command in commands} | {source}
                    for report_source in sources:
                        if report_source == source and "cursor" in payload:
                            self._mark_import(db, source, now, cursor, set_cursor=True)
                        else:
                            self._mark_import(db, report_source, now)
                self._daily_backup(now)
        except ValueError:
            # The failed batch and cursor roll back together. Only the attempt
            # itself is recorded, with no report text or exception detail.
            with self._transaction(write=True) as db:
                self._mark_import(db, source, now, error="Import rejected.")
            raise

        result = {
            "reports": outcomes,
            "cursor": cursor if "cursor" in payload else current_cursor,
            "accepted": sum(item["status"] == "accepted" for item in outcomes),
            "duplicate": sum(item["status"] == "duplicate" for item in outcomes),
            "stale": sum(item["status"] == "stale" for item in outcomes),
            "pending": sum(item.get("result", {}).get("pending", False) for item in outcomes),
        }
        return {"result": result, "state": engine.view_state(state, now)}

    def _mark_import(self, db, source, now, cursor=None, set_cursor=False, error=None):
        db.execute(
            """
            INSERT INTO imports VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(source) DO UPDATE SET
                cursor = CASE WHEN ? THEN excluded.cursor ELSE imports.cursor END,
                last_attempt_at = excluded.last_attempt_at,
                last_success_at = coalesce(excluded.last_success_at, imports.last_success_at),
                last_error = excluded.last_error
            WHERE excluded.last_error IS NULL OR excluded.last_attempt_at >= imports.last_attempt_at
            """,
            (source, cursor, now, now if error is None else None, error, set_cursor),
        )

    def _ingest(self, db, state, report, command, now, replay, newest_revision):
        source, source_id, revision = (command[key] for key in ("source", "source_id", "revision"))
        report_json = encode(report)
        saved = db.execute(
            """
            SELECT envelope FROM reports WHERE source = ? AND source_id = ? AND revision = ?
            """,
            (source, source_id, revision),
        ).fetchone()
        outcome = {"source": source, "source_id": source_id, "revision": revision}
        if saved is not None:
            if saved["envelope"] != report_json:
                raise Conflict("A report revision was already used for a different envelope.")
            return state, {**outcome, "status": "duplicate"}
        if replay:
            raise Conflict("The import cursor changed before these reports were received.")
        status = "stale"
        result = {}
        latest = db.execute(
            "SELECT max(revision) FROM reports WHERE source = ? AND source_id = ?", (source, source_id)
        ).fetchone()[0]
        if revision == newest_revision and (latest is None or revision > latest):
            state, result = engine.apply_command(state, command, now)
            status = result["status"] if result.get("duplicate") else "accepted"
        outcome.update(status=status, result=result)
        db.execute(
            "INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?)",
            (source, source_id, revision, report_json, encode(outcome), now),
        )
        return state, outcome

    def _export(self, db, now):
        state = self._state(db)
        rulings.ensure_ruling_log(state)
        snapshot = {"state": state}
        for table, columns in LEDGERS.items():
            rows = db.execute(f"SELECT * FROM {table} ORDER BY {LEDGER_KEYS[table]}")
            snapshot[table] = [
                {key: json.loads(row[key]) if key in JSON_FIELDS else row[key] for key in columns}
                for row in rows
            ]
        backup = {
            "format": SAVE_FORMAT,
            "schema_version": SAVE_VERSION,
            "exported_at": now,
            "snapshot": snapshot,
        }
        return {**backup, "sha256": sha256(encode(backup).encode()).hexdigest()}

    def export(self, now=None):
        with self._transaction() as db:
            return self._export(db, _timestamp(now))

    def export_ruling_log(self, now=None, fmt="json"):
        now = _timestamp(now)
        with self._transaction() as db:
            state = self._state(db)
            rulings.ensure_ruling_log(state)
        if fmt == "csv":
            return rulings.export_csv(state, now)
        if fmt != "json":
            raise ValueError("Export the ruling log as JSON or CSV.")
        return rulings.export_document(state, now)

    def _save_backup(self, db, now, *, before_restore=False):
        self.backup_dir.mkdir(mode=0o700, exist_ok=True)
        name = f"before-restore-{now[:10]}-{uuid4().hex}" if before_restore else f"daily-{now[:10]}"
        path = self.backup_dir / f"{name}.json"
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=self.backup_dir, delete=False) as output:
                temp_path = Path(output.name)
                output.write(encode(self._export(db, now)))
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp_path, path)
            temp_path = None
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        self._set_operation(db, "last_backup", now)
        self._set_operation(db, "last_backup_error", None)
        return path

    def _prune_backups(self):
        for prefix in ("daily", "before-restore"):
            paths = sorted(self.backup_dir.glob(f"{prefix}-*.json"), key=lambda path: path.stat().st_mtime_ns)
            for path in paths[:-BACKUP_RETENTION]:
                path.unlink(missing_ok=True)

    def _daily_backup(self, now):
        try:
            with self._transaction(write=True) as db:
                if not (self.backup_dir / f"daily-{now[:10]}.json").is_file():
                    self._save_backup(db, now)
                    self._prune_backups()
        except (OSError, sqlite3.Error):
            # The user action is already committed. It can be retried safely
            # using its original ID even if the separate snapshot failed.
            self._record_backup_error()

    def _record_backup_error(self):
        try:
            with self._transaction(write=True) as db:
                self._set_operation(db, "last_backup_error", "Could not complete local backup.")
        except sqlite3.Error:
            pass

    def restore(self, backup, now=None):
        now = _timestamp(now)
        snapshot = self._validate_backup(backup)
        with self._lock:
            try:
                with self._transaction(write=True) as db:
                    path = self._save_backup(db, now, before_restore=True)
                    self._write_state(db, snapshot["state"])
                    self._restore_ledgers(db, snapshot)
                    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("The restored database failed its integrity check.")
                    self._set_operation(db, "last_verified_restore", now)
            except OSError:
                self._record_backup_error()
                raise ValueError("Could not save a local backup before restoring.") from None
            try:
                self._prune_backups()
            except OSError:
                self._record_backup_error()
        return {
            "state": engine.view_state(snapshot["state"], now),
            "catalog": engine.catalog(snapshot["state"]),
            "result": {"status": "restored", "pre_restore_backup": path.name},
        }

    def _validate_backup(self, backup):
        if not isinstance(backup, dict) or set(backup) != {
            "format", "schema_version", "exported_at", "snapshot", "sha256",
        }:
            raise ValueError("Expected an Emberbound backup export.")
        if backup["format"] != SAVE_FORMAT or type(backup["schema_version"]) is not int or backup["schema_version"] != SAVE_VERSION:
            raise ValueError("Unsupported Emberbound backup version.")
        _timestamp(_require_text(backup["exported_at"], "Export timestamp"))
        body = {key: value for key, value in backup.items() if key != "sha256"}
        if backup["sha256"] != sha256(encode(body).encode()).hexdigest():
            raise ValueError("The backup checksum does not match its contents.")
        snapshot = body["snapshot"]
        if not isinstance(snapshot, dict) or set(snapshot) != {"state", *LEDGERS}:
            raise ValueError("The backup is missing required ledgers.")
        engine.validate_state(snapshot["state"])
        rulings.ensure_ruling_log(snapshot["state"])
        for table, columns in LEDGERS.items():
            rows = snapshot[table]
            if not isinstance(rows, list) or any(not isinstance(row, dict) or set(row) != set(columns) for row in rows):
                raise ValueError(f"The backup contains invalid {table} rows.")
        self._validate_rows(snapshot)
        return snapshot

    def _validate_rows(self, snapshot):
        for row in snapshot["commands"]:
            _require_text(row["id"], "Command ID")
            _timestamp(_require_text(row["applied_at"], "Command timestamp"))
            if not isinstance(row["payload"], dict) or not isinstance(row["result"], dict):
                raise ValueError("The backup contains an invalid command.")
            _require_text(row["payload"].get("type"), "Command type")
        for row in snapshot["reports"]:
            source = _require_text(row["source"], "Source")
            command = _report_command(row["envelope"], source, False)
            if command["source_id"] != row["source_id"] or command["revision"] != row["revision"]:
                raise ValueError("A backup report key does not match its envelope.")
            if type(row["revision"]) is not int or not isinstance(row["result"], dict):
                raise ValueError("The backup contains an invalid import report.")
            _timestamp(_require_text(row["received_at"], "Import timestamp"))
        for row in snapshot["imports"]:
            _require_text(row["source"], "Source")
            _cursor(row["cursor"])
            _timestamp(_require_text(row["last_attempt_at"], "Import attempt timestamp"))
            if row["last_success_at"] is not None:
                _timestamp(_require_text(row["last_success_at"], "Import success timestamp"))
            if row["last_error"] is not None:
                _require_text(row["last_error"], "Import error")
        # Validate SQL constraints before making a snapshot of the current save.
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            try:
                self._restore_ledgers(db, snapshot)
            except sqlite3.IntegrityError:
                raise ValueError("The backup contains conflicting ledger records.") from None

    def _restore_ledgers(self, db, snapshot):
        for table, columns in LEDGERS.items():
            db.execute(f"DELETE FROM {table}")
            db.executemany(
                f"INSERT INTO {table} VALUES ({', '.join('?' for _ in columns)})",
                (
                    tuple(encode(row[key]) if key in JSON_FIELDS else row[key] for key in columns)
                    for row in snapshot[table]
                ),
            )
