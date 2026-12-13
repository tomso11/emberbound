"""Import a local drop folder of report batches. No network connection required."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

from .server import BODY_LIMITS, _strict_object, _reject_constant, _finite_float
from .storage import Storage


def ingest(store, folder):
    """Archive only committed batches. A restart safely retries an interrupted move."""
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    archive = folder / "processed"
    archive.mkdir(mode=0o700, exist_ok=True)
    counts = dict(files=0, rejected=0, accepted=0, duplicate=0, pending=0, stale=0)
    for path in sorted(folder.glob("*.json")):
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError("Expected a regular report file.")
            with path.open("rb") as stream:
                content = stream.read(BODY_LIMITS["/api/import"] + 1)
            if len(content) > BODY_LIMITS["/api/import"]:
                raise ValueError("Report file too large.")
            payload = json.loads(content.decode("utf-8"), object_pairs_hook=_strict_object,
                                 parse_constant=_reject_constant, parse_float=_finite_float)
            if isinstance(payload, list):
                payload = {"reports": payload}
            result = store.import_reports(payload)["result"]
            for key in ("accepted", "duplicate", "pending", "stale"):
                counts[key] += result[key]
            path.rename(archive / (uuid4().hex + ".json"))
            counts["files"] += 1
        except (ValueError, OSError, RecursionError):
            # Leave failed input in place. Do not print report text or filenames.
            counts["rejected"] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--inbox", type=Path)
    args = parser.parse_args()
    counts = ingest(Storage(args.data_dir), args.inbox or args.data_dir / "inbox")
    print(json.dumps(counts, sort_keys=True))
    return int(bool(counts["rejected"]))


if __name__ == "__main__":
    raise SystemExit(main())
