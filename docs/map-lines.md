# Map lines: storage, sending to the NAS, and drawing them correctly

Where to get a trail's path is in `trail-sources.md`. How past problems happened is at the end of `trail-history.md`.

## Files

Each trail's line is `data/trail-geometry/<id>.json`:

```js
{ version: 6, segments: [[[lat,lng],...],...], roadSegments: [[[lat,lng],...],...] }
```

- `segments` is trail, in separate pieces. Never join them into one list: that draws straight lines between unrelated pieces.
- `roadSegments` (optional) is the on-road part, drawn light blue as its own layer.
- The files live only in each machine's data folder, on the NAS's `/data` volume, and survive redeploys. They are never in git or the Docker image. `trail-geometry-seed/`, if it is still there, is an unused leftover: don't bring it back.
- On page load `loadTrailGeometryCache()` fetches every line at once. **The app never fetches trail lines from OSM by itself.** A trail with no line shows as a dot until someone adds one. The one exception is the ride-import picker, which looks up a candidate trail that has no line.

## Sending a line

`sh tools/deploy.sh "ids"` does this for approved changes: it backs up the NAS, sends the lines and compares both sides. By hand, `POST` the JSON to `/api/trail-geometry/<id>` on both `http://localhost:3000` and `http://ugreen.local:3000`. Keep a before and after copy in `.scratch/`.

**Ride imports never replace a line** (fixed 2026-12-24): the app skips trails that have one and posts with `?ifAbsent=1`, which the server refuses (409) if a file exists. Deliberate updates leave that off.

## When the Mac and the NAS differ

Lines are sent to each side separately, so they can drift apart with no error. `python3 -I tools/trails.py nas` compares full content; the only harmless difference is `n06`'s extra `source` field. If anything else differs, stop and agree with the user which side is right. If the NAS can't be reached, say so first.

**More points or pieces does not mean better.** To judge:
- Compare each side's miles with the declared `miles`.
- Count how many of each side's points lie within ~30 m of the other. A side with many that don't is carrying extra or wrong path.
- Match each side against the dated copies in `.scratch/`.
- Look at file times: many files with the same minute means a bulk overwrite. On the NAS: `ssh yam@ugreen.local 'stat -c "%n %Y" /volume1/docker/rail-trail-tracker/data/trail-geometry/*.json'`; on the Mac: `stat -f "%N %m"`.
- Sometimes each side has a part the other lacks, and the answer is a merge (`n110`).

## Versions, and trails that show as a dot

- `TRAIL_GEOM_LOGIC_VERSION` in `index.html` is 6. Lines with any other `version` are ignored and show as a dot, just like a trail with no line.
- Raise it only when the matching rules change, or a trail's `osmNames` or point changes in a way that could match a different path. Then every line, hand-made ones included, must be checked, stamped with the new number and sent to both sides.
- For a dot, first look at the file: if it has real pieces under an old version, stamp and send it again. No new research needed.

## Drawing a line by hand

Most lines are made by hand, because names in OSM are often missing or shared.

- **Many named paths, one trail** (`n112` Nickerson): ask OSM for the exact ways and send them together. Say in the description if coverage is partial.
- **Consistent OSM name that differs from ours** (`n113` Correllus): add it to `osmNames`.
- **Several short trails joined into one ride** (`n115`): measure between their end points to see which really meet, and use street routes for the gaps, as `roadSegments`. Don't add `osmNames`: a match on one part could overwrite the whole. Leave a trail that stands on its own as its own entry (`n65`).
- **Street routes** come from OSRM, free with no key: `router.project-osrm.org/route/v1/foot/{lon1},{lat1};{lon2},{lat2}?overview=full&geometries=geojson`.
- **`highway=proposed`** paths are not built. `n111` was drawn from them only on request.
- **If there is a ride, check against it**: count the line's points within 20 m of the track. `n109` was first drawn on campground roads, 700 m from where the user rode. The real paths were unnamed `highway=cycleway` ways.
- **Neighbours**: a stray piece may belong to the trail next door. Compare it with that trail's line before deleting it.
- **A tagged path is not proof it is built**, and a name match may be a different trail. `n100` once ran 3 mi too far on ways named "Assabet River Rail Trail". Check each way's name, then the group's own status page.
- Adding up OSM pieces runs high where they overlap: treat the total as a rough range, or use `trails.py`, which counts repeats once.
- Compare before and after with `trails.py review` instead of reading coordinates.

## OSM lookups inside the app

Used only by the ride-import picker (`fetchTrailPolylineDirect()`):
- A timeout (12 s, `OVERPASS_TIMEOUT_MS`), a 429 or any server error counts as temporary and is never held against a trail. Only a clean answer with no match counts as "not found".
- After 3 of those (`MAX_AUTO_RETRIES`), kept in `trail-fetch-failures.json`, the app stops trying. Clear the trail's entry there after fixing its name.
- `ignored-trails.json` leaves trails out altogether. There is no button for it: `POST /api/ignored-trails`.
