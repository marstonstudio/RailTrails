# Where trail paths and trail news come from

`.scratch/manual_needed.json` lists trails no source could settle: look there before starting again on one.

| Need | Use |
|---|---|
| A path's exact line | OSM first, then the trail group's own map, a state map, TrailLink |
| Is it built? | The group's, town's or state's page, MassTrailTracker (MA) |
| True length | TrailLink, AllTrails, the group's page |
| Openings and construction | Newsletters, Streetsblog, grant lists, `tools/news.py` |

## OpenStreetMap

`tools/trails.py osm S W N E` lists paths and parking in a small box (about 0.015 to 0.03°). To check a trail by hand:
- Ask for ways by name **and** `highway=cycleway` **and** `railway~abandoned|disused`. Names alone miss a lot.
- Keep name filters loose: `Cheshire`, not `Cheshire Rail Trail South`; `Central Rail|Central Mass` also catches "Massachusetts Central Rail Trail". Bridges are often `footway` or `path`.
- Compare both ways at 30 to 40 m: our line not on OSM suggests stray or road path, OSM not on any line suggests a missing piece. Far more miles than declared usually means two trails holding the same corridor, repeated pieces, or road drawn as trail.
- Overpass often returns 502. Space large requests about 18 s apart and wait 60 s before trying again. Other servers are in `trail-reviews.md`.

## Trail groups' own sites

Often better than any state map, since the people who built the trail keep them.

- **Mass Central Rail Trail**: town pages on masscentralrailtrail.org (`/waltham`, `/rutland`…) embed a RideWithGPS route inside a frame from `filesusr.com`. Take the route `id` and open `ridewithgps.com/routes/<id>.json`: `track_points` holds `{x: lng, y: lat}`. Two towns may share a route, or one of our entries may need two. A town with no route is usually undeveloped, but check MassTrailTracker.
- **The whole Mass Central route** is `53812869`, roads included. Its turn cues name each street or path, so they can sort road from trail (`Trail|Path|Linear Park|Greenway|Connector|Busway|Wayside|Landing Park` means trail). Change the type only on a cue that says "onto X": plain "Continue" cues carry no name, and treating them as a change marked long stretches of `n49` and `n100` wrongly as road. If a long "road" stretch is known to be trail, check it against OSM.
- Printed maps with a built/on-road/under-construction key are a good cross-check (Wachusett Greenways).

## State maps

Public ArcGIS `FeatureServer` addresses, open to `fetch()` with no sign-in.

- **Massachusetts**: masstrailtracker.com tracks build status and is often first with a new opening. The lines sit inside the page: from `.maplibregl-map`, follow its `__reactFiber$…` property upward until a hook holds an object with `.getSource`, then read `map.getSource('segments_source')._data`. Only `paved`, `stoneDust` and `onRoad` are built; `unimproved`, `design`, `proposed` and `construction` are not. Segments have no names, so match by place. Thin for older trails.
- **Vermont**: `services1.arcgis.com/NXmBVyW5TaiCXqFs/.../VT_State_Rail_Lines_and_Trails/FeatureServer/0` (from railtrails.vermont.gov/map). Query `?where=LineName='LVRT'&outFields=LineName&outSR=4326&f=geojson`, with `RailTrail='Y'` to leave out active rail. Codes: `LVRT` (`n57`), `DHRT` (`n52`), `MVRT` (`n60`), `BBRT` (Beebe Spur).
- **New Hampshire**: `nhgeodata.unh.edu/hosting/rest/services/Hosted/CSD_RecreationResources/FeatureServer/2`. Query `trailname='<EXACT NAME>'` (upper case) or by box. Names differ from ours: `ROCKINGHAM RECREATIONAL RAIL TRAIL` is `n23`, `ROCKINGHAM RECREATIONAL TRAIL, FREMONT BRANCH` is `n17`. Missing: Northern, Fort Hill, Cotton Valley, Potanipo, Salem, NH Seacoast, Concord–Lake Sunapee.

## TrailLink

Often one clean line where OSM has many pieces (`n05`: 2 against 31). It refuses automated requests, so use a browser signed in to it, and load each trail's page only once. Its map data isn't ours to publish, which is one more reason lines stay out of git.

1. Open `https://www.traillink.com/trail-maps/<slug>/`.
2. Replace `google.maps.Polyline` and its `prototype.setPath` with versions that record what they are given, then call the page's own `window.initMap()` again. That makes no new request.
3. Take the points out as a file (`Blob` and `<a download>`), since results returned from the page are cut short. In Chrome, "Ask where to save each file" must be off.
4. Parking markers are in `window.trailPkgMarkers`. Look up each one's address for a real name.

**One download per site.** Chrome silently drops the second automatic download from the same site in a session, and reloading doesn't help. For small amounts, return the text in pieces of about 900 characters. For a large one, use a tab on a different site. Posting from a public page to `localhost` is blocked.

AllTrails pages state an end-to-end length, a cheap way to spot a missing stretch: `n49` added up to 7 mi against 10, and the gap was the Connecticut River bridge.

## News and leads

Everything saved is in `sources/`, one folder per source, listed in `sources/README.md`. `trails.py sources "regex"` searches all of it. These say what to look into; they never supply a line.

- **Weekly check**: Saturday 6am, task `streetsblog-rail-trail-check`. It runs `tools/news.py` over the sites in `tools/news-sources.json` and writes to the digests in `sources/streetsblog/` and `sources/trail-news/`.
- **Craig Della Penna's "Rail Trail News"**: `sources/penna/newsletter-YYYYMMDD.pdf`, named by send date. Use plain `pdftotext`: `-layout` mixes the columns. Links are only in `pdfinfo -url file.pdf`, as tracking redirects: `curl -w '%{redirect_url}'` shows the target and counts as a click. Skip the unsubscribe and preferences links. Compare the full text before calling an issue new, since one was sent twice. Its headline figures can be the top of a report's range: quote the report.
- **MassTrails grants**: `sources/masstrails-grants/`, one `.xlsx` per year from mass.gov/guides/masstrails-grants; columns are in `INDEX.md`. A grant shows a project is funded, not built. A familiar name can be a different project: the Baker Avenue bridge in Concord is not the Bruce Freeman bridge.
- **mass.gov** refuses automated requests (403). Open it in the browser, or ask the user to save the file. Don't work around it.
- **Older findings** (to November 2026) are in `sources/penna/old-findings.md` and `sources/masstrails-grants/old-findings.md`. What was still open went to the watchlist.
