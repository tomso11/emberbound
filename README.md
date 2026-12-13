# Emberbound

A solo, local-first life RPG. Log something meaningful, grow an ember spirit and send it into Mosswake. The same forest can be crossed through combat, negotiation or investigation.

![Emberbound concept art](web/assets/concept.png)

## Start a local game

Use Python 3.11 or newer with SQLite and IANA time zone data. No package installation or external account is required on a typical macOS or Linux installation.

```sh
python3 -m emberbound.server
```

Open [the game](http://127.0.0.1:8765) in your browser. Stop the server with Ctrl+C. Use `--data-dir` to keep separate saves and `--port` to change the port. Run commands from the repository root.

This prototype contains one region. Try a disposable save before relying on it for daily history. Use **Chronicle** to export the full save. Store it privately. The server binds to IPv4 loopback and trusts local clients. Anyone with access to the local service can read or change the save.

## First trip

1. In **Today**, enter a single activity such as “Read a chapter.” Review the suggested category and XP, then confirm. A selected template lets you classify unfamiliar wording. A partial or uncertain report may need review.
2. In **Hero** and **Hearth**, inspect attributes and gear. Choose an heirloom before departure. Only carried gear other than the heirloom can be lost in a rout.
3. In **Expedition**, compare routes and depart. Each node costs one supply. Four starter supplies cover the trip to camp. The default daily allowance is two nodes. Combat rolls resolve automatically. Open a replay to inspect them.
4. Camp banks field rewards. Complete the six-node route to restore the beacon. Each additional 40 Training XP funds another node. You can repeat the region.

Commitments are optional. Only explicitly confirmed misses add Strain. A game day ends at 4 a.m. New York time. Overdue unknowns pause travel. The 72-hour grace window leads to reconciliation, never an automatic miss. Resolve the missing outcome or close it as neutral. A correction can repair an invalid Strain rout.

## Local data and imports

SQLite stores the authoritative save under `data/`. The first successful mutation each UTC day creates a snapshot. Restore also saves the previous state. Up to 14 snapshots of each kind are retained. Backups on this machine cannot protect against loss of the device.

Use Chronicle to import JSON or place complete files in `data/inbox/` and run `python3 -m emberbound.inbox`. For external writers, write to a temporary filename and rename it to a unique .json file when complete. Successful files move to `processed/`. A nonzero exit indicates rejected files remain for review. Keep this folder private.

```json
{
  "source": "example",
  "reports": [{
    "schema_version": 1,
    "source_id": "reading-session-1",
    "revision": 1,
    "occurred_at": "2026-01-02T12:00:00Z",
    "text": "Read a chapter",
    "status": "completed",
    "template_id": "reading",
    "tier": "standard"
  }]
}
```

Reuse the same source, ID and revision for a retry. Increase the revision for a correction. A transport can supply `expected_cursor` and `cursor` to the import endpoint. A conflicting cursor requires reconciliation with the last recorded cursor in `/api/health`. No remote mailbox, chat history, telemetry or account is connected. No background process imports files when the app is closed.

## Development

```sh
python3 -m unittest discover -s tests
python3 -m scripts.simulate --runs 2000
```

The engine handles rules and seeded encounters, storage commits mutations and audit records, and the local HTTP service serves the game and JSON API. The browser uses vanilla JavaScript. Illustrations were generated with OpenAI image generation for this prototype. See [balance notes](docs/BALANCE.md) for simulation assumptions and limits.
