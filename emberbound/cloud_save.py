"""Host the existing save rules using D1 as the authoritative versioned store."""

from base64 import b64decode, b64encode
from contextlib import asynccontextmanager, closing
import gzip
from io import BytesIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4
from zlib import error as CompressionError

from .storage import Conflict, Storage, _require_text

CHUNK_LENGTH = 120_000
MAX_COMPRESSED = 4 * 1024 * 1024
MAX_DATABASE = 32 * 1024 * 1024
MAX_BASE64 = ((MAX_COMPRESSED + 2) // 3) * 4
MAX_REVISION = 2**53 - 1


class CloudUnavailable(ValueError):
    """The authoritative save could not be reached or changed safely."""


def _unavailable():
    return CloudUnavailable("The hosted save is temporarily unavailable. Retry the request.")


def _revision(value):
    if type(value) is not int or not 0 <= value < MAX_REVISION:
        raise ValueError("Load the current save revision before making changes.")
    return value


class D1Save:
    """Store compressed SQLite snapshots as bounded text rows in D1."""

    def __init__(self, binding):
        self.binding = binding

    async def read(self):
        try:
            result = await self.binding.prepare(
                """
                SELECT version.revision, chunk.position, chunk.data
                FROM emberbound_save_version AS version
                LEFT JOIN emberbound_save_chunk AS chunk ON version.id = 1
                WHERE version.id = 1
                ORDER BY chunk.position
                """
            ).raw()
            rows = result if isinstance(result, list) else result.to_py()
            revision = rows[0][0]
            if rows == [[0, None, None]]:
                return 0, None
            if not 0 < revision <= MAX_REVISION or any(
                row_revision != revision or position != index or not isinstance(chunk, str)
                for index, (row_revision, position, chunk) in enumerate(rows)
            ):
                raise ValueError("Invalid hosted save chunks.")
            if sum(len(row[2]) for row in rows) > MAX_BASE64:
                raise ValueError("Hosted save chunks exceed the limit.")
            return revision, b64decode("".join(row[2] for row in rows), validate=True)
        except Exception:
            raise _unavailable() from None

    async def compare_and_swap(self, expected_revision, snapshot):
        if len(snapshot) > MAX_COMPRESSED:
            raise CloudUnavailable("This change exceeds the hosted save size limit. Your current save is still available.")
        encoded = b64encode(snapshot).decode("ascii")
        nonce = uuid4().hex
        try:
            prepare = self.binding.prepare
            statements = [
                prepare(
                    "UPDATE emberbound_save_version SET revision = revision + 1, nonce = ? "
                    "WHERE id = 1 AND revision = ?"
                ).bind(nonce, expected_revision),
                prepare(
                    "DELETE FROM emberbound_save_chunk "
                    "WHERE EXISTS (SELECT 1 FROM emberbound_save_version WHERE id = 1 AND nonce = ?)"
                ).bind(nonce),
            ]
            insert = prepare(
                "INSERT INTO emberbound_save_chunk (position, data) SELECT ?, ? "
                "WHERE EXISTS (SELECT 1 FROM emberbound_save_version WHERE id = 1 AND nonce = ?)"
            )
            statements.extend(
                insert.bind(position, encoded[start:start + CHUNK_LENGTH], nonce)
                for position, start in enumerate(range(0, len(encoded), CHUNK_LENGTH))
            )
            results = await self.binding.batch(statements)
            if not all(result["success"] if isinstance(result, dict) else result.success for result in results):
                raise ValueError("D1 save batch did not complete.")
            first = results[0]
            changes = first["meta"]["changes"] if isinstance(first, dict) else first.meta.changes
            return changes == 1
        except Exception:
            raise _unavailable() from None


class _RequestStorage(Storage):
    """Reuse local game transactions on a private, short-lived database."""

    def _daily_backup(self, _now):
        # D1 point-in-time history tracks the authoritative commits.
        pass

    def _save_backup(self, db, now, before_restore=False):
        # Storage.restore verifies the replacement after this hook. The earlier
        # D1 version remains recoverable through D1 Time Travel after the CAS.
        return Path("D1 Time Travel")

    def _prune_backups(self):
        pass

    def command_exists(self, command_id):
        command_id = _require_text(command_id, "Command ID")
        with self._transaction() as db:
            return db.execute("SELECT 1 FROM commands WHERE id = ?", (command_id,)).fetchone() is not None

    def snapshot(self):
        path = self.data_dir / "snapshot.sqlite3"
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(path)) as target:
            source.backup(target)
        if path.stat().st_size > MAX_DATABASE:
            raise CloudUnavailable("This change exceeds the hosted save size limit. Your current save is still available.")
        return gzip.compress(path.read_bytes(), compresslevel=1, mtime=0)

    @classmethod
    def from_snapshot(cls, directory, snapshot, now):
        if snapshot is not None:
            if len(snapshot) > MAX_COMPRESSED:
                raise _unavailable()
            try:
                with gzip.GzipFile(fileobj=BytesIO(snapshot)) as source:
                    raw = source.read(MAX_DATABASE + 1)
                if len(raw) > MAX_DATABASE or not raw.startswith(b"SQLite format 3\0"):
                    raise ValueError("Invalid SQLite snapshot.")
                path = directory / "emberbound.sqlite3"
                path.touch(mode=0o600)
                path.write_bytes(raw)
            except (ValueError, OSError, EOFError, CompressionError):
                raise _unavailable() from None
        return cls(directory, now)


class CloudSave:
    """Run a mutation against one revision and publish it atomically."""

    def __init__(self, db):
        self.db = db

    @asynccontextmanager
    async def _open(self, now):
        for _ in range(2):
            revision, snapshot = await self.db.read()
            with TemporaryDirectory(prefix="emberbound-") as path:
                storage = _RequestStorage.from_snapshot(Path(path), snapshot, now)
                if snapshot is None:
                    if not await self.db.compare_and_swap(revision, storage.snapshot()):
                        continue
                    revision += 1
                yield revision, storage
                return
        raise _unavailable()

    async def get_state(self, now=None):
        async with self._open(now) as (revision, storage):
            return {"revision": revision, **storage.get_state(now)}

    async def health(self, now=None):
        async with self._open(now) as (revision, storage):
            return {"revision": revision, **storage.health(now)}

    async def export(self, now=None):
        async with self._open(now) as (_, storage):
            return storage.export(now)

    async def export_ruling_log(self, now=None, fmt="json"):
        async with self._open(now) as (_, storage):
            return storage.export_ruling_log(now, fmt)

    async def _mutate(self, expected, now, apply, command_id=None):
        expected = _revision(expected)
        for _ in range(2):
            async with self._open(now) as (revision, storage):
                # Storage checks whether the original command payload matches
                # and returns its recorded result on replay.
                if command_id is not None and storage.command_exists(command_id):
                    return {"revision": revision, **apply(storage)}
                if revision != expected:
                    break
                response = apply(storage)
                if await self.db.compare_and_swap(revision, storage.snapshot()):
                    return {"revision": revision + 1, **response}
        raise Conflict("The save changed on another device. Refresh it before retrying.")

    async def command(self, payload, now=None):
        expected = payload.get("expected_revision")
        command = {key: value for key, value in payload.items() if key != "expected_revision"}
        return await self._mutate(expected, now, lambda storage: storage.command(command, now), command.get("command_id"))

    async def import_reports(self, payload, now=None):
        expected = payload.get("expected_revision")
        reports = {key: value for key, value in payload.items() if key != "expected_revision"}
        return await self._mutate(expected, now, lambda storage: storage.import_reports(reports, now))

    async def restore(self, backup, expected_revision, now=None):
        def restore_save(storage):
            response = storage.restore(backup, now)
            response["result"].pop("pre_restore_backup", None)
            return response

        return await self._mutate(expected_revision, now, restore_save)
