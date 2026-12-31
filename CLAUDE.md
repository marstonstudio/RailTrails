# Rail Trail Tracker — Claude Code Context

Single-page web app for tracking bicycle rides on rail trails. Garmin `.fit` files are matched to a curated list of trails near Concord, MA. It runs in Docker on the user's NAS (`ugreen.local`, a UGREEN unit running Debian, not a Synology).

**Keep this file short: rules and pointers only.** Details, history and reasons go in `docs/`. When adding a rule here, look for one to merge or remove.

## Where things are

| Read this | Before |
|---|---|
| `docs/trail-reviews.md` | Reviewing, adding or changing a trail, or processing news. Has the checklist and past mistakes |
| `docs/watchlist.md` | The status of trails in general: what waits for the user's decision, open questions with dates |
| `docs/trail-history.md` | Changing a trail: what was decided, and why. Too long to read whole, so use `trails.py notes ID` |
| `docs/trail-entries.md` | Editing trail entries or parking, or how trails show in the app |
| `docs/map-lines.md` | Changing, sending or fixing a map line |
| `docs/trail-sources.md` | Getting a path or news from OSM, TrailLink, state maps, newsletters or grants |
| `docs/app.md` | Changing app code: ride import, API, offline maps, Ride Mode |
| `docs/operations.md` | Deploying, HTTPS/Tailscale, setting up a Mac |

- `server.js` — Express server and small REST API
- `public/index.html` — the whole frontend (vanilla JS + Leaflet, no build step), including the `NEARBY_TRAILS` list
- `public/sw.js`, `public/manifest.json`, `public/icons/` — installable app and offline maps
- `data/` (never in git) — rides, trail lines (`trail-geometry/<id>.json`), voice notes
- `sources/` (never in git) — saved newsletters, digests and grant lists, one folder per source
- `.scratch/` (never in git) — working files, before/after copies, NAS backups
- `tools/` — see below
- `.claude/agents/` — the two read-only Haiku helpers

## Tools

| Command | Does |
|---|---|
| `npm run check` | Tests the tools, then checks every trail for known kinds of mistake |
| `python3 -I tools/trails.py notes ID` | **Start here for one trail**: its entry, line, history and open questions. Also takes a place name |
| `python3 -I tools/trails.py nas` | Compares trail lines on this Mac and the NAS |
| `.venv/bin/python -I tools/trails.py sources "regex"` | Searches every saved source and `docs/` |
| `python3 -I tools/trails.py osm S W N E` | Lists mapped paths and parking in a small box |
| `python3 -I tools/trails.py review ID [proposed.json]` | Builds a before/after map page (start the `trail-review` server) |
| `python3 -I tools/trails.py untracked DIR --fetch` | Finds mapped paths no trail covers; run twice a year. A fresh download takes several minutes |
| `python3 -I tools/trails.py missing DIR` | Same download: finds pieces our own trails lack |
| `python3 -I tools/trails.py surface DIR` | Same download: finds surface labels OSM disagrees with |
| `python3 -I tools/trails.py due` | Lists decisions waiting and watchlist rows due |
| `python3 -I tools/news.py check` | Shows what is new on the trail news sites; `done` once it is written down |
| `sh tools/deploy.sh [--dry-run] "ids"` | Backs up the NAS, deploys the pushed commit, sends lines, verifies |

All but `deploy.sh` leave trail data, the app and the NAS alone. Accepted findings are in `tools/known-exceptions.json`, each with a reason; `OPEN` ones still need review. Never add an exception just to get past the check.

## Rules for trail data

- **Change nothing until the user decides.** Research, show a map with a recommendation, wait.
- **Compare the NAS and this Mac before editing any trail.** If they differ (other than `n06`'s extra `source` field), agree which side is right first. More points is not proof.
- **Approved trail changes** are committed, pushed and deployed right away (standing approval, 2026-12-24). **Other app changes need a go-ahead** for the NAS.
- Trail lines are never committed to git. A new trail needs both the code deploy (its entry) and its line sent to the NAS.
- In scope: car-free, paved or gravel, suits a hybrid bike. At least 2.5 mi for rail trails and 5 mi for other paths, with exceptions the user makes. No mountain-bike terrain.
- Only built, open path goes on the map (exception: `n111`, on request). Planned path goes on the watchlist.
- The user's rides and local knowledge outrank map sources. Bruce Freeman (`n01`) is confirmed accurate.
- `n101` Rutland–Holden is on hold: don't change it without asking.
- Never invent parking. Use real lots, and say when one is unconfirmed.
- New id = highest existing number + 1, never a retired one (`n19`). Confirm it has no line on either side.
- `miles` is off-road trail only. `lat`/`lng` is the middle of the line. `distMi` is straight-line miles from 42.4604,-71.3489.
- If a trail's matching rules change, `TRAIL_GEOM_LOGIC_VERSION` and every stored line's `version` must change together, or lines show as dots.
- Never replace an existing line from a ride import.

## Rules for the app

- Ride changes go through `commitRides()`; never POST the `trails` array directly.
- Trail names match exactly, never fuzzily. Different real-world names go in `osmNames`.
- Map colours: green = ridden, dark blue = trail, light blue = on road. Only those three.
- Never resize or rotate `#map` itself; use `#ride-map-frame`.
- `.env` holds the CARTO map key: never commit it.

## Working together

- Test at `localhost` before committing. The `local-check` server uses port 3300 with the map key loaded; `npm run dev` uses 3000.
- Hold commits until the user asks, except approved trail changes. Check these notes are current before each commit.
- The GitHub repository is public. No LAN address, tailnet name, personal emails or keys in it. `claude-archive/` stays private.
- Use plain `git push` (a hook watches for it), and check builds with `gh` or the Docker Hub API, not a browser.
- `ssh yam@ugreen.local` reaches the NAS; `scp` doesn't work there, so use `tar` over `ssh`. Never ask for the sudo password.
- **Use the Haiku helpers without asking** (standing approval, 2026-12-30): `trail-source-search` for saved sources, `trail-page-reader` for web pages. They only gather quotes. Trail decisions, map lines, edits and deploys stay with the main session, which reads the source itself before anything changes the map or closes a watchlist row.
- Be gentle with OpenStreetMap, Overpass and TrailLink: space requests out and don't retry in a loop.
