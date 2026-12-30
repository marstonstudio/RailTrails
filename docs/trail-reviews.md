# Trail reviews: process and lessons

## Checklist for reviewing or adding a trail

1. **Compare first.** `python3 -I tools/trails.py nas` must show no unexpected differences. Otherwise agree with the user which side is right.
2. **Search every saved source** for the trail's name and its towns: give the `trail-source-search` helper the names and towns, or run `.venv/bin/python -I tools/trails.py sources "Name|Town"`.
3. **Built or planned?** Find the group, town or state page (`trail-page-reader` can read it; TrailLink refuses it, so use the browser). Funded, designed or proposed path goes on the watchlist, not the map.
4. **Surface.** Paved or gravel that suits a hybrid bike. Not ballast, loose sand, ATV or mountain-bike trail.
5. **Get every piece.** Look by area, not only by name (`tools/trails.py osm S W N E`): many built pieces are unnamed.
6. **Separate trail from road.** Streets and sidewalks go in `roadSegments`, and `miles` counts trail only.
7. **Check the neighbours.** Where trails meet, one of them owns each stretch.
8. **Parking and closures.** Pins sit on a real lot beside the trail; say when a lot is unnamed or unconfirmed.
9. **Show the user.** `tools/trails.py review ID proposed.json` builds the before/after map. Give a recommendation and change nothing until they decide.
10. **Apply.** Keep `before`/`after` copies in `.scratch/<name>-YYYYMMDD/`, run `npm run check`, look at it in the app, update its row in `docs/trail-history.md` and anything still open in `docs/watchlist.md`, commit, push, then `sh tools/deploy.sh "ids"`.
11. **Ask what it taught us.** A new kind of mistake gets a test in `tools/test_trails.py`, plus a check in `tools/trails.py` when a program can spot it. Only what a program can't check becomes a row below.

## The Haiku helpers

Tested 2026-12-30 on settled cases, with the answers written down first: all 3 known openings found in the saved sources, all 8 expected items found in one newsletter, 2 of 4 web pages read (TrailLink refused both of its pages), and all 22 quotes checked were exact. In a second try it gave a detail of Enfield, CT's plan to Marblehead, because the newsletter's two columns run together; its instructions now warn about that. So:

- A quote that would change the map or close a question is checked at its source first.
- An exact quote can still be tied to the wrong trail. Read the text around it, above all in newsletters.
- "Nothing found" is not proof. Look at the list of patterns searched, and run the search again if a name or town is missing.
- If a helper misses something, add it to the lessons below and fix its file in `.claude/agents/`.

## Lessons, and what guards against each

| What went wrong | Example | Guard |
|---|---|---|
| Listed length was the planned route | `n29` said 35 mi, 7 built | `check`: length |
| Same path drawn twice inside a trail | `n49` summed to 12.1, really 11.4 | `check` counts it once |
| Two trails drew the same path | `n39` repeated 0.47 mi of `n49` | `check`: overlap |
| Streets drawn as trail | `n22`, `n46` | Step 6; a program can't tell |
| Line crossed a river with no bridge | `n103` | Step 3; `check` only finds odd or very long straight lines |
| Unnamed pieces missed by a name search | `n39`, `n26`, `n114` | Step 5 |
| Mapped as a trail but not built | `n100` west of Hudson; `n63` north of Essex St, 1.6 mi | Step 3: read the group's own status or FAQ page, not just TrailLink |
| Parking geocoded to the wrong end of a road | 24 pins, 2026-12-24 | `check`: parking |
| Reused id overwrote another trail's line | `n120` | `check`: duplicate id; next id = highest + 1 |
| Mac and NAS drifted apart | 18 trails, 2026-11-20 | `nas`, and `deploy.sh` stops |
| Old line version showed as a dot | `n06` | `check`: old version |
| Download cut off the edge of a park | `n127` first came out 1.3 mi short | Compare the total with a guide's length |
| Saved news reported an opening that never reached the map | `n61` Natick, `n107` to Morrissey Blvd | Every opening gets an outcome; `trails.py missing` |
| Surface label was wrong | `n27` said Gravel, paved end to end | `trails.py surface` |
| A narrow news search missed an opening | `n15`, Dec 2024 | Step 2 searches everything |

Moved word for word from CLAUDE.md on 2026-12-25, so "above" and "below" may point to another file in `docs/`. If this file and CLAUDE.md disagree, CLAUDE.md wins.

## Processing lead sources and trail changes

The routine for a new newsletter, email or news item:
1. File it under `sources/<source>/`, extract the text and resolve its links.
2. Compare what it reports with the cached geometry: query OSM around the spot and flag ways more than ~40 m from every trail's line. A name match alone proves nothing.
3. Write findings to that source's `DIGEST.md`; give every opening an outcome: **on the map**, **needs a decision** (add it to that table in `watchlist.md`) or **not tracked** (say why). Unconfirmed items go under open questions with a next-check date.
4. Show the user any candidate piece on a map (existing line vs. new) with a recommendation. Change nothing until they say so.
5. Once the user approves a change, it goes to the NAS too, without asking again (standing instruction, 2026-12-24; app code changes still need a go-ahead): check NAS matches local, keep `before`/`after` copies in `.scratch/`, commit and deploy, POST to both, compare both again, look at it in the app.

**Before reviewing any single trail**, search *all* of `sources/` for its name and towns: the digests, every newsletter PDF (plain `pdftotext`, since `-layout` interleaves the columns and hides phrases) and the grant spreadsheets, not just the digests by trail id. On 2026-12-24 that search turned up the Dec 2024 Blackstone extension, which the map-only review had missed.

Judgement rules settled so far:
- Add only built, open path. Funded, designed or `highway=proposed` is watchlist material (exception: `n111`, on request).
- Where a real trail has opened, it replaces the on-road connector that stood in for it.
- A short side access path off a line that already runs through is left out.
- A newly opened rail-with-trail may not be in OSM yet; the adjacent `railway` way can stand in (`n123`), noted on the watchlist.
- The user's own ride or local knowledge outranks map sources.

**Overpass trouble**: on repeated 502/504, try `overpass.kumi.systems` or `overpass.private.coffee` and check the body starts with `{` (a 200 can be an error page); for a small area `api.openstreetmap.org/api/0.6/map?bbox=...` also works. `curl --retry 5 --retry-delay 60 --retry-all-errors` rides out short outages.

