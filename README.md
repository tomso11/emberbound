<p align="center">
  <img src="web/assets/crest.svg" alt="Emberbound crest" width="128">
</p>

<h1 align="center">Emberbound</h1>

<p align="center">
  <strong>A solo, local-first life RPG.</strong><br>
  Log something meaningful, grow an ember spirit, and carry it into the autumn wilds of Mosswake.
</p>

<p align="center">
  <img src="web/assets/mosswake.webp" alt="Mosswake forest panorama at sunset" width="100%">
</p>

---

Emberbound turns real-world effort into fuel for a quiet, replayable fantasy expedition. Daily activities earn **Training XP** and **Supplies**, shape your hero's attributes, and unlock new stages of your ember spirit. The same six-node forest can be crossed through **combat**, **negotiation**, or **investigation**, with automatic seeded encounters and inspectable replays.

### Highlights

- **Daily activity capture** — Paste a full day of activities (one per line), preview category and effort tiers using local rules or an optional LLM classifier, edit anything, and save in one idempotent batch.
- **Commitments with stakes** — Add deadlines in natural language, confirm the exact timestamp, and resolve or postpone when due. Only explicitly confirmed misses add **Strain**.
- **Three paths through Mosswake** — Choose combat, diplomacy, or lore routes; camp to bank field rewards; protect one chosen **heirloom** against rout losses.
- **Local-first & self-hostable** — Runs out of the box on Python 3.11+ with zero dependencies and a local SQLite save, or deploys privately to Cloudflare Workers and D1.

---

## Inside the game

| Today & Daily Capture | Mosswake Expedition |
|---|---|
| ![Today screen](docs/readme/screen-today.webp) | ![Expedition screen](docs/readme/screen-expedition.webp) |

## World & visual identity

### Hero evolution

Your ember spirit grows across four visual stages as it levels up from real-world Training XP and expedition Growth XP.

<p align="center">
  <img src="docs/readme/hero-stages.webp" alt="Four evolution stages of the Emberbound hero" width="100%">
</p>

### Resources, creatures & hearth gear

<p align="center">
  <img src="web/assets/resources.webp" alt="Supplies, Training XP, and Strain icons" width="420">
</p>

| Inhabitants of Mosswake | Hearth Gear & Relics |
|---|---|
| ![Mosswake creatures](docs/readme/creatures.webp) | ![Emberbound gear](docs/readme/gear.webp) |

Open the interactive [Emberbound brand book](docs/BRANDBOOK.html) in any browser to explore the crest, palette, typography, icons, frames, and all four hero portrait stages without running a server. See [art notes](docs/ART.md) for source files, font licenses, and illustration prompts.

---

## Start a local game

Requires Python 3.11 or newer with SQLite and IANA time zone data. No package installation or external account is required on a typical macOS or Linux setup.

```sh
python3 -m emberbound.server
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765) in your browser and press `Ctrl+C` to stop the server. Use `--data-dir` to keep separate saves and `--port` to change the port. Run commands from the repository root.

This prototype contains one region (Mosswake). Try a disposable save before relying on it for daily history, and use **Chronicle** to export periodic private backups. The local server binds to IPv4 loopback and trusts local clients, so anyone with access to the local service can read or change the save.

## First trip

1. In **Today**, enter your daily activities, one per line. Preview them, adjust category and effort, then save the whole batch. Unmatched (`Other`) activities and rows without an effort tier earn no XP until reviewed. Use **Other activity review** to add a category or reassign a saved activity. **Chronicle** keeps a ruling log of what was proposed versus what you confirmed, and you can change category, effort, or status later — including marking a miss.
2. In **Hero** and **Hearth**, inspect attributes and gear. Choose an **heirloom** before departure — only carried gear other than the heirloom can be lost in a rout.
3. In **Expedition**, compare routes and depart. Each node costs one supply. Four starter supplies cover the trip to camp, and the default daily allowance is two nodes. Encounters resolve automatically with full replays.
4. **Camp** banks field rewards. Complete the six-node route to restore the beacon. Each additional 40 Training XP funds another node, and you can repeat the region.

Under **Commitments**, type a description such as *"Finish the proposal next Friday at 5 pm"* and choose **Interpret description**. Verify the resolved date and time and set the stake before saving. Emberbound prompts for unresolved commitments when their deadline arrives: choose **Completed**, **Not completed**, or **Postpone** (which preserves the deadline history).

Only explicitly confirmed misses add Strain. A game day ends at 4 a.m. New York time. Overdue unknowns pause travel, and a 72-hour grace window leads to reconciliation where you can resolve the outcome or close it as neutral. A correction can repair an invalid Strain rout.

## Activity classification

Local rules work offline without any API key. Add your own labeled examples under **Classification examples**, or save reviewed labels from any activity row so exact matches inform future local previews. Preview suggestions stay reviewable; saving records the proposal and your ruling in the save. Export that log from **Chronicle** as JSON or CSV when you want to evaluate or improve the classifier.

For LLM-assisted classification, configure provider keys in the server environment:

- **OpenRouter**: set `OPENROUTER_API_KEY` (optional `OPENROUTER_MODEL`, default `openrouter/free`)
- **TypeSafe Jev**: set `TYPESAFE_API_KEY` or `JEV_API_KEY` (optional `JEV_MODEL`, default `jev-latest`)

Up to eight saved examples are sent with the activity lines only after you confirm the destination in **Today**. Providers may charge for model usage.

## Local data and imports

SQLite stores the authoritative local save under `data/`. The first successful mutation each UTC day creates a snapshot, and restoring a backup also snapshots the previous state (retaining up to 14 snapshots of each kind).

Use **Chronicle** to import JSON, or place complete files in `data/inbox/` and run `python3 -m emberbound.inbox`. External writers should write to a temporary file and rename it to a unique `.json` file when complete. Processed files move to `processed/`; a nonzero exit indicates rejected files remain for review.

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

Reuse the same `source`, `source_id`, and `revision` for an idempotent retry, or increment `revision` for a correction. Transports can supply `expected_cursor` and `cursor` to `/api/import` (reconciling conflicts against `/api/health`). No remote mailbox, chat history, telemetry, or account is connected by default.

## Private Cloudflare hosting

Emberbound can also run as a private Cloudflare Worker backed by D1, with password or Cloudflare Access authentication and optimistic revision locking across devices. See [docs/HOSTING.md](docs/HOSTING.md) for staging, deployment, and backup transfer steps.

## Development

```sh
python3 -m unittest discover -s tests
python3 -m scripts.simulate --runs 2000
python3 cloud/smoke.py
```

- **`emberbound/engine.py`** — Game rules, activity XP, commitments, and seeded encounters
- **`emberbound/rulings.py`** — Append-only proposed-versus-ruled activity log and classifier export
- **`emberbound/storage.py`** & **`emberbound/cloud_save.py`** — Local SQLite and D1 versioned saves
- **`emberbound/server.py`** & **`emberbound/cloud_api.py`** — Local loopback HTTP server and Cloudflare Worker handler
- **`web/`** — Vanilla JavaScript UI and Mosswake art assets

See [docs/BALANCE.md](docs/BALANCE.md) for simulation methodology and [docs/FEATURE_REQUESTS.md](docs/FEATURE_REQUESTS.md) for feature specifications. Illustrations were generated with OpenAI image generation for this prototype.
