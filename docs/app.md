# How the app works

Moved word for word from CLAUDE.md on 2026-12-25, so "above" and "below" may point to another file in `docs/`. If this file and CLAUDE.md disagree, CLAUDE.md wins.

## What this is

A single-page web app for tracking bicycle rides on rail trails. Users import Garmin `.fit` files, which get matched to a curated list of nearby trails by matching OSM way names near the GPS track. Rides are persisted server-side in a JSON file. The app is self-hosted on a NAS (a UGREEN unit at `ugreen.local` running Debian under UGOS — not a Synology, despite older notes) via Docker.

## Stack

- **Backend**: Node.js / Express (`server.js`) — serves the SPA and a small REST API
- **Frontend**: Vanilla JS + Leaflet maps, all in `public/index.html` (single file, no build step)
- **Persistence**: `rides.json` mounted from NAS at `/data/rides.json`
- **Container**: Docker, multi-platform (`linux/amd64` + `linux/arm64`)
- **CI/CD**: GitHub Actions → Docker Hub (`marstonstudio/rail-trail-tracker`)
- **Deployment**: NAS pulls `:latest` and runs via `docker-compose.nas.yml`

## Key files

```
server.js                          Express server + build metadata stamping
public/index.html                  Entire frontend (HTML + CSS + JS, ~4700 lines)
public/manifest.json               PWA manifest (name, icons, theme colors, standalone display)
public/sw.js                       Service worker — app-shell/API caching + offline map-tile downloads
public/icons/                      Generated app icons (192/512/maskable/apple-touch)
Dockerfile                         Multi-platform build, ENV-based build metadata
.github/workflows/docker-publish.yml   CI: build → push to Docker Hub on main
docker-compose.nas.yml             NAS deployment config
publish.sh                         Local manual publish helper (rarely used)
```

## Build metadata / version badge

The app shows a build badge in the header (hover to see SHA + date).

**How it works** — two-step approach to avoid Docker BuildKit GHA cache bugs:
1. `Dockerfile` bakes `BUILD_SHA` and `BUILD_DATE` as `ENV` vars (from `ARG`, passed by CI)
2. `server.js` reads `process.env.BUILD_SHA / BUILD_DATE` at startup and replaces `__BUILD_SHA__` / `__BUILD_DATE__` placeholders in `index.html` in memory — the stamped HTML is cached and served from the catch-all route

**Why not `RUN sed` in Dockerfile**: Docker BuildKit's GHA layer cache (`cache-from: type=gha`) reuses cached `RUN` layers even when build args change, so `sed` silently no-ops. The ENV → Node.js approach is immune to this.

In local dev, `BUILD_SHA` is empty, so the badge shows "Local dev build" — that is correct and expected.

## GPS / FIT file matching

When a `.fit` file is imported:
1. The browser parses GPS coords from the FIT binary
2. An Overpass API query fetches OSM way geometries near the ride's bounding box (timeout: 12 s)
3. Each OSM way's name is checked against every `NEARBY_TRAILS` entry via `namesMatch()` — an **exact**, case/whitespace-insensitive match against the trail's declared `name` or one of its curated `osmNames` aliases. No fuzzy/partial scoring.
4. Among entries whose declared point is within 20mi of the way (`fetchPolylinesNearTrack`) or that are being searched for directly (`fetchTrailPolylineDirectAttempt`), an exact-name match wins; ties between multiple trail entries sharing the identical real OSM name (e.g. several "Mass Central RT — ..." segments) go to whichever is geographically closest to the way's own geometry

Matching used to be fuzzy (keyword-overlap scoring, ~50% threshold) and this caused real contamination: a way named "River Trail" in Carlisle (14mi away) scored 0.5 against "Assabet River Rail Trail" on the single shared word "River" and got merged in; the same happened with "Northern Avenue" in Boston's Seaport vs. "Northern Strand Community Trail" on "Northern". No fuzzy threshold is safe against this — short trail names routinely share one distinctive word with an unrelated real street/path somewhere in a multi-mile search radius. `nameMatchScore()`/`NAME_STOP` were removed entirely; matching is exact-only now (`namesMatch()`). A trail whose real OSM name differs from its declared name needs an explicit, manually-verified `osmNames` alias (see below) — there is no automatic partial-credit fallback, so an unmatched trail surfaces as `not-found` (or, during a ride import, as a "discovered" suggestion) rather than silently grabbing the closest-sounding way.

**`osmNames` aliases** — some trails have OSM ways with names that don't match the display name. Add aliases to the `osmNames` array on the trail entry:

```js
// Island Line Trail's OSM ways are named differently
osmNames: ['Island Line Trail', 'Island Line Rail Trail', 'Burlington Greenway', 'Colchester Causeway']
```

The matching loop checks `[t.name, ...(t.osmNames || [])]` for each trail.

**Distance tiebreak** — several same-family trails (e.g. the "Mass Central RT — ..." segments) routinely tie on name-match score, because the real OSM way is often just the generic trail name with no segment-specific qualifier. When candidates tie on score, the closer one (by `haversineMi` from the way's geometry centroid to the candidate's declared `lat/lng`) wins, instead of silently keeping whichever trail happened to appear first in `NEARBY_TRAILS`. Without this, one segment's geometry can get misattributed to a neighboring segment.

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/rides` | Returns all rides as JSON array, plus an `X-Rides-Version` header. An unreadable file is a 500, never `[]` |
| `POST` | `/api/rides` | Saves entire rides array (body: JSON array). With `X-Rides-Version`, returns 409 if the file has changed since that version |
| `DELETE` | `/api/rides` | Resets rides to empty array (backed up first) |
| `POST` | `/api/fits/:key` | Stores a raw FIT file binary under `<data-dir>/fits/<key>.fit` (see FIT storage below) |
| `GET` | `/api/fits/:key` | Retrieves a previously stored FIT file |
| `GET` | `/api/trail-geometry` | Bulk-loads all cached trail line geometry as `{ [trailId]: segments }` (see Trail geometry cache below) |
| `POST` | `/api/trail-geometry/:id` | Caches one trail's fetched line geometry under `<data-dir>/trail-geometry/<id>.json` |
| `GET` | `/api/ride-notes` | Voice-note metadata array |
| `PUT` / `DELETE` | `/api/ride-notes/:id` | Add/replace or remove one note (the server enforces the 10-note cap and removes audio) |
| `POST` / `GET` | `/api/ride-notes-audio/:key` | One note's raw audio |
| `GET` | `/api/ignored-trails` | Returns the array of trail ids the user has marked "ignored" (excluded from the fetch queue forever) |
| `POST` | `/api/ignored-trails` | Saves the full ignored-ids array (body: JSON array), mirrors the `rides.json` full-overwrite pattern |
| `GET` | `/api/trail-fetch-failures` | Returns `{ [trailId]: { count, lastFailedAt } }` — persisted not-found retry counts (see "Not-found retry cap" below) |
| `POST` | `/api/trail-fetch-failures` | Saves the full failure-counts object (body: JSON object), full overwrite |
| `GET` | `*` | Catch-all → serves `index.html` (see dev-vs-prod note below) |

**Overwrite protection (2026-12-24)**: rides, notes and trail geometry are written to a temp file and renamed. Every overwrite of `rides.json` first copies it to `<data-dir>/backups/` (newest 30 kept) — restore by copying one back. In the page, all ride changes go through `commitRides(apply)`, which re-applies the change to a fresh copy on a 409 and leaves the form open if saving fails; never POST the `trails` array directly.

**Dev vs. prod HTML serving**: the catch-all reads `index.html` fresh from disk on every request when `BUILD_SHA` is unset (local dev) — so editing `public/index.html` is picked up immediately, no server restart needed. In production (`BUILD_SHA` set by CI), it serves the in-memory build-stamped cache instead. `express.static` is mounted with `{ index: false }` so it never intercepts `/` before the catch-all runs (this was a real bug once — `express.static` was silently serving the raw, unstamped `index.html` for every request).

## FIT file storage & rescanning

Every FIT import uploads a copy of the raw file server-side (fire-and-forget, won't block the import UI if it fails), keyed by `hashString(fitFingerprint)` — a small non-cryptographic hash of the ride's date/miles/start/end fingerprint. The ride record stores this as `fitFile`.

Rides with a stored `fitFile` show a 🔄 **Rescan** button in My Rides. This re-downloads the original FIT, re-parses it, and re-runs the Overpass trail-matching (`findAllNearbyMatches`) — useful after `NEARBY_TRAILS` gains new entries or the matching logic improves, to pick up a better match on old rides. Rides imported before this feature shipped have no `fitFile` and won't show the button.

## Progressive Web App (installable + offline maps)

The app is installable on both desktop (Chrome/Edge "Install app") and iOS Safari ("Add to Home Screen") and works offline, including for map tiles on trails you've explicitly downloaded. Requires HTTPS (see Tailscale section above) — install/offline features won't activate over plain `http://ugreen.local:3000`.

**`public/manifest.json`**: `name`/`short_name` are **"Bike Ride"** — deliberately different from the page `<title>` and header text, which both stay "Rail Trail Tracker". `name`/`short_name` (plus the separate `apple-mobile-web-app-title` meta tag in `index.html`, which is what iOS Safari's "Add to Home Screen" actually reads) control only the installed-app label shown under the Home Screen icon / in the app switcher — changing them doesn't touch the in-app UI at all, and iOS won't apply a rename to an already-installed icon (see below). Theme color `#5d9732` matches the icon's green. `display: standalone`, and three icons in `public/icons/` (`icon-192.png`, `icon-512.png`, `icon-maskable-512.png` for Android's adaptive-icon safe zone, plus `apple-touch-icon.png` for iOS).

**Icon artwork**: traced directly from `~/Downloads/RTC_logo.png` (a rolling-hills-with-a-rail-trail-path mark, green `#5d9732`/white, transparent background) — composited onto a **black** background (chosen over the initial white version for more contrast/pop) at each required size/padding via a one-off Pillow script (not checked in; the source PNG stays local, not part of the repo). Personal/private-use app, not published or distributed, so tracing an existing organization's logo this closely was an explicit, deliberate choice — revisit if this app is ever shared more broadly. The logo is composited with a small rightward `x_shift_frac` nudge (settled on `0.009`, after overshooting first at `0.045` then `0.018` — both "too much" per feedback) to correct a visual off-center read caused by the artwork's asymmetric twin-peak silhouette (sharper/taller peak on the right than the left) — centering purely on the bounding box looks left-heavy to the eye even though it's numerically centered.

**Installed icon/name don't live-update**: iOS (and generally Android) snapshot the Home Screen icon and label at the moment of "Add to Home Screen" and never re-check the manifest afterward — changing `manifest.json` or the icon files has zero effect on an already-installed icon. The only fix is deleting the Home Screen icon and re-adding it. This is unlike the app's actual content/code, which *does* auto-update on next load via the service worker's network-first navigation strategy (see below) — no reinstall needed for ordinary code/feature changes, only for icon/name changes.

**`public/sw.js`**: a single service worker handling three concerns, each with its own cache:
1. **App shell** (`shell-v{N}` cache) — the SPA itself, Leaflet's CDN JS/CSS, icons, manifest. Navigation requests (the HTML page) are network-first-with-cache-fallback so a normal reload always gets the latest deploy; everything else is cache-first. `SW_VERSION` in `sw.js` is the cache-busting key — bump it whenever the shell asset list changes (the `activate` handler deletes any cache not matching current names).
2. **API responses** (`api-v{N}` cache) — `/api/rides`, `/api/trail-geometry`, `/api/ignored-trails`, `/api/trail-fetch-failures`, `/api/ride-notes` are network-first with cache fallback, so offline still shows your real (if slightly stale) ride list and trail data instead of nothing. Every other `/api/` path (FIT files, note audio) bypasses the worker; `/api/ride-notes` was once caught by the cache-first branch and went stale.
3. **Map tiles** (`map-tiles` cache, no version suffix — deliberately never cleared on redeploy, since re-downloading a trail's tiles every time the app ships would defeat the point) — stale-while-revalidate for any tile you've simply viewed, plus bulk on-demand caching via `postMessage({type:'CACHE_TILES', urls, requestId})` for the explicit "Save Offline" feature below. Progress is reported back to the page via `postMessage({type:'TILE_PROGRESS', requestId, done, total})`.

**Offline trail downloads**: every Nearby card and map popup — including a ridden trail's own popup (`buildRiddenPopup()`, one button per linked trail for a multi-trail ride) — has a "⬇️ Save Offline" button (`downloadTrailForOffline(id)` in `index.html`) that becomes "✅ Offline" once done, persisted in `localStorage` (`OFFLINE_IDS_KEY`) so the state survives reloads. Tiles are computed **along the actual route**, not the trail's bounding-box rectangle — `computeTrailTileUrls()` follows the trail's cached trail and on-road lines, filling in gaps between distant points (falling back to just the declared `lat/lng` if no geometry is cached yet) and collects the tile ± a buffer at zoom levels 13–17 (`OFFLINE_ZOOMS`; 1 tile, or 2 at zoom 17, `RIDE_START_ZOOM`, where Ride Mode opens), so a long diagonal trail doesn't pull in a huge irrelevant rectangle of unrelated map. Tile URLs are generated with the same `{s}` subdomain-assignment formula Leaflet itself uses (`(x+y) % 4` into `'abcd'`) and the same `@2x` suffix on high-resolution screens (`L.Browser.retina`), so the cached URL is byte-identical to what Leaflet will actually request later — this is what makes the stale-while-revalidate cache hit work offline instead of silently re-fetching. A trail is marked "✅ Offline" only if every tile was saved; otherwise the button says how many are missing, and a retry fetches only those. Before 2026-12-24 downloads lacked `@2x` and zoom 17, so they were useless on an iPhone; the `-v2` storage key makes those trails show as not downloaded. When offline, the worker falls back to the other resolution before giving up on a tile.

**What's NOT covered**: live GPS position while riding still needs a network fetch for any *new* map area outside what was pre-downloaded (panning off the cached route). FIT import and the ride-matching Overpass lookup also require a connection — those aren't cached, since they're one-shot online operations rather than standing app data.

**Multiple trails, real measured sizes**: downloads are independent and additive — each trail's tiles just accumulate in the one `map-tiles` cache (`offlineDownloadedTrailIds`, a `Set`, tracks which trails are done; Cache Storage itself dedupes any tile URL two adjacent/overlapping trails happen to share). On a high-resolution screen: Whitney Spur measured 228 tiles / 2.0 MB; at that ~9 KB per tile, Ammonoosuc (1,584 tiles) is ~14 MB and the longest, Lamoille Valley (6,465 tiles), ~58 MB.

**Clearing the cache**: a small "💾 N trails offline · X MB" status row sits below the sidebar tabs (visible on both My Rides and Nearby), with a "Clear" button (`clearOfflineMaps()`) that does `caches.delete('map-tiles')` and empties `offlineDownloadedTrailIds`. Deliberately all-or-nothing, not per-trail — since tiles aren't tagged by which trail(s) requested them, removing "just one trail's" tiles could silently break a different downloaded trail that happens to share some of the same tiles. Re-downloading afterward is cheap enough (a few MB, seconds) that this tradeoff was an explicit choice over building tile-ownership tracking.

## Ride Mode (full-screen live-GPS view)

A "🚴 Ride Mode" header button (`enterRideMode()` in `index.html`) switches to a full-screen view meant to be glanced at while actually riding, phone mounted on the bike — distinct from the normal browse/log-rides UI.

**What it does**: hides the header and sidebar via a `body.ride-mode` CSS class (`.main`/`.map-wrap` expand to fill the viewport), starts `navigator.geolocation.watchPosition()` with `enableHighAccuracy:true`, and renders the live fix as a blue dot (`L.circleMarker`) plus a translucent accuracy-radius circle on the *same* Leaflet map instance already showing trail lines/ridden rides — not a second map — so all existing trail rendering just works underneath it for free. The speed/GPS-accuracy readout that used to sit bottom-left was dropped as not useful enough to justify the space; that spot now holds the voice-note record button (see below).

**Voice notes (flagging a map issue mid-ride)**: a 🎙️ button (bottom-left, same 56×56 circle as the exit button and compass) lets a rider record up to `RIDE_NOTE_MAX_SEC` (60s) of audio on the spot — "the trail actually continues past here," "this bridge is out," etc. — without stopping to type. `toggleRideNoteRecording()` captures the GPS fix and timestamp at record-start via `MediaRecorder`, auto-stopping at the cap or on a second tap; `pickRideNoteMimeType()` feature-detects the format since iOS Safari's `MediaRecorder` doesn't support `audio/webm` at all. Capped at 10 by the server (`RIDE_NOTES_MAX`), which drops the oldest note and its audio, so the list never grows unbounded across rides the rider forgets to review. A "🎙️ Notes (N)" button on the main header (hidden when the list is empty) opens a review modal (`openRideNotesModal()`) listing notes newest-first with playback, the nearest existing `NEARBY_TRAILS` entry + distance to its line for context, an Apple Maps link, and delete. Storage mirrors the FIT-file pattern: `GET /api/ride-notes` for the metadata array, `PUT/DELETE /api/ride-notes/:id` for single notes (never a full overwrite, so a phone with an old list can't erase newer notes), `POST/GET /api/ride-notes-audio/:key` for the raw audio blobs (`data/ride-notes-audio/<uuid>`, no extension — the client already knows each note's `mimeType` from its own metadata entry and wraps the fetched bytes in a `Blob` of that type itself, so the server doesn't need to track content-type). A new note is stored on the phone first (IndexedDB `ride-notes`, `pendingNotes`) and uploaded when there is a connection: right away, on `online`, on returning to the app, or at next launch. Like everything else under `data/`, these live only on each environment's own bind-mounted volume — never committed to git.

**Using a ride's own voice notes + FIT track to fix trail geometry**: this is the actual payoff for the notes feature — a rider marks exactly where a trail's mapped boundary is wrong *while standing at the real spot*, with GPS attached, instead of trying to describe it accurately after the fact. Workflow (first used 2026-08-16 to fix `n98`/`n99`, the Weston-Wayland/Waltham MCRT boundary): pull the note(s) via `GET /api/ride-notes` + `GET /api/ride-notes-audio/:id` from wherever the ride actually happened (local dev if ridden against `localhost`, the NAS if ridden against the deployed app — check both, don't assume), transcribe (a local `faster-whisper` install worked cleanly on Python 3.11 in a fresh venv; Python 3.14 failed to build several audio-ML packages from source, and a native macOS `Speech`-framework CLI hit an unresolvable TCC/Info.plist crash even inside a proper ad-hoc-signed `.app` bundle — not worth chasing further once `faster-whisper` was working), and cross-reference against the same ride's FIT file (`fitparse`, as used elsewhere in this workflow) for the actual ridden path. A note's *recorded* content isn't always what matters — the rider may say something in the moment ("this just ends here") that a later, considered decision overrides in the follow-up chat message; when the user says to disregard a note's audio content, use only its GPS/timestamp as a location marker, and trust the chat instructions for what that marker means. Concretely for this fix: one note marked where the real (unmapped) trail surface ended west of `n98`'s old boundary — the FIT track between `n98`'s old west end and that note, filtered by timestamp, *is* the missing trail geometry, more authoritative than any inferred/routed line; beyond the note, the rider's own description plus a fresh OSRM foot-route to `n100`'s actual trail start supplied the further on-road stretch (the FIT track doesn't cover it — the rider turned around at the note). A second note marked a new `n98`/`n99` boundary partway along what was previously mapped as `n99` territory — moving that portion from one entry to the other was a matter of relocating whole segments between the two JSON files and cutting `n99`'s existing `roadSegments` at the point nearest the note (verified by confirming both entries' nearest-point distance to the note converge to ~0, i.e. they now share that exact vertex), not re-deriving new geometry from scratch.

**Follow behavior**: first fix does `map.setView(latlng, 17)` (zoomed in); every fix after that uses `map.panTo(latlng)` — deliberately *not* `setView` — so the map re-centers on the rider's position without ever overriding a zoom level the rider manually chose (e.g. zooming out to see more of the trail ahead). Leaflet's own zoom controls remain visible and usable throughout — `enterRideMode()` calls `map.zoomControl.setPosition('bottomright')` so they sit in the same corner as the exit button (`exitRideMode()` restores `'topleft'`, the normal-view position), rather than the default top-left clashing with the full-screen layout.

**Keeping the screen on**: requests a Screen Wake Lock (`navigator.wakeLock.request('screen')`) on entry, releases it on exit, and re-requests it on `visibilitychange` since browsers auto-release the lock when a tab is backgrounded (e.g. phone briefly locks, user unlocks again mid-ride). Wrapped in try/catch — degrades silently on browsers/contexts without support or where the user hasn't granted it, rather than blocking the rest of Ride Mode.

**Exiting**: an "✕" button (top-right, `env(safe-area-inset-*)`-aware for notches in landscape) or the Escape key calls `exitRideMode()`, which clears the geolocation watch, removes the GPS marker/circle, releases the wake lock, and restores normal layout. `onRidePosition()` starts with an `if (!rideModeActive) return;` guard — `clearWatch()` only stops *future* callbacks, so a fix already in flight at the moment of exit can still land afterward, and without the guard it would resurrect the GPS marker, re-pan the map, and re-apply the heading rotation right after exit had just reset everything (this was a real bug: the exit button/compass would correctly disappear, but the map itself snapped back into its rotated ride-mode state a moment later).

**Fullscreen/landscape lock — best-effort only**: `tryEnterImmersiveMode()` attempts `requestFullscreen()` and `screen.orientation.lock('landscape')`, both wrapped in try/catch since **iOS Safari supports neither** (no arbitrary-element Fullscreen API, no Orientation Lock API) — on iPhone, Ride Mode's "full screen" is purely the CSS overlay filling the viewport, and landscape orientation is left entirely up to the rider's physical phone mounting, not software-enforced. This is the same reason installing the app as a PWA (see above) matters for iPhone use — a standalone-launched PWA already has no Safari chrome to hide, making Ride Mode's own fullscreen attempt largely moot there but the CSS overlay still applies on top of it.

**Orientation-lock compensation (software workaround for the missing native lock)**: on a real device, iOS can briefly report a portrait orientation mid-ride even though the phone stays mounted the same way, flipping Ride Mode's whole layout for a few minutes before flipping back — since there's no native lock to stop this, `applyOrientationCompensation()` counter-rotates instead. The rider always mounts the phone with the notch/camera cutout on the physical left, which on iOS is the standard `'landscape-primary'` orientation (`ORIENTATION_TYPE_ANGLE` maps the four `screen.orientation.type` values to a fixed 0/90/180/270 scheme) — `RIDE_TARGET_ANGLE` targets that fixed orientation directly rather than capturing "whatever the phone happened to be in when Ride Mode started," since that only works if the rider is already correctly mounted at that exact instant. A `screen.orientation` `change` listener (falling back to the older `window.orientationchange` event if unsupported) re-applies compensation whenever the OS-reported orientation drifts from the target — including immediately on entry, if Ride Mode happens to start while already mis-oriented. The compensation rotates `.map-wrap` itself — not just the map — as one rigid block, so the exit button, compass, and status readout all counter-rotate together with it and stay in the same position relative to each other; a quarter-turn (90°/270°) drift also swaps `.map-wrap`'s width/height before rotating, the same landscape↔portrait dimension swap `applyRideMapRotationLayout()` uses for the heading-up frame. Since `.map-wrap`'s box just changed, `applyRideMapRotationLayout()` and `updateRideHeadingRotation()` are both re-invoked at the end of `applyOrientationCompensation()` to keep the heading-up frame (nested inside `.map-wrap`) sized and rotated correctly against the new (compensated) box. `resetOrientationCompensation()` clears all of this back to the plain CSS-class-driven layout on exit, same pattern as `resetRideMapLayout()`.

**Heading-up rotation**: Ride Mode always rotates the map so the rider's direction of travel points to the top of the screen — matches a phone mounted sideways on the bike (notch-left landscape). `onRideHeadingSample()` uses `pos.coords.heading` when available, falling back to the bearing between consecutive fixes (`bearingDeg()`, only once they're >3m apart, to avoid GPS-noise jitter) when stationary/unsupported, then low-pass-smooths it (`angleDelta()`) so the rotation eases rather than snaps. `updateRideHeadingRotation()` applies `rotate(${-heading}deg)` to both `#ride-map-frame` and the compass needle.

**`#map` is never resized, repositioned, or rotated directly** — Leaflet manages that element's box internally, and early versions of this feature mutated `#map`'s own inline size/position/transform on every Ride Mode enter/exit. That fought with Leaflet's internal size cache and iOS Safari's reflow timing badly enough to cause real, repeated bugs: the map staying visibly rotated after exit, or rendering as a small fragment of tiles in one corner with the rest of the screen blank (Leaflet's internal `_size` desynced from the DOM's actual current size). The fix was structural, not another timing patch: `#map` sits inside a dedicated wrapper, `#ride-map-frame` (plain, Leaflet-unaware div), and `#map` itself always simply fills that wrapper at a stable 100%/100%. Since Leaflet has no native rotation, `applyRideMapRotationLayout()` enlarges `#ride-map-frame` (not `#map`) via JS to cover the viewport's diagonal, centered with negative margins, so a rotated corner never exposes blank space — `resetRideMapLayout()` restores the frame's normal 100%-fill layout on exit. Leaflet's `.leaflet-control-container` (zoom buttons) is reparented from `#map` onto the outer `.map-wrap` once at map init specifically so it doesn't get dragged along with the frame's rotation. Both `applyRideMapRotationLayout()` and `resetRideMapLayout()` still defer a follow-up `map.invalidateSize()` across one or two `requestAnimationFrame` calls after the synchronous one — a same-tick call reads the container's `offsetWidth`/`Height`, which on iOS Safari can run before the browser has actually reflowed a just-changed size, so the deferred re-checks are a safety margin on top of the frame/`#map` separation, not a substitute for it.

A 🧭 compass badge (top-left, `#ride-compass`) shows a needle that rotates the same amount as the frame (it points at true north, a fixed direction on the map) plus a live cardinal-direction label (N/NE/E/etc).

**Exit/re-entry debounce**: the exit button and the header's own "🚴 Ride" button both sit in the top-right corner. A duplicate/bounced touch event landing at that same screen coordinate right as the header reappears (observed on a real iOS device) would hit the newly-revealed Ride button and instantly re-enter Ride Mode, making exit look like it silently did nothing. `enterRideMode()` ignores a call that follows an `exitRideMode()` call within 600ms (`lastRideModeExitAt`); a deliberate re-tap well after that window still works normally.

**Self-healing GPS updates**: `onRidePosition()` wraps its whole body in try/catch — `watchPosition` keeps firing regardless of what a single callback does (only `clearWatch()` stops it), but before this an uncaught exception partway through (e.g. a malformed fix, or any transient Leaflet/DOM error) would silently skip `renderRideStatus()` and everything after it *on every future fix too*, since nothing resets whatever put it in that state — this would look exactly like "the map just stopped updating" with no visible error. A nested try/catch specifically around the GPS marker/circle creation also tears down and nulls out both layers on failure, so a half-created pair (marker made, circle failed) can't keep throwing on every subsequent fix — the next fix just recreates both cleanly.

**`map.on('moveend', ...)` (the "On Map" Nearby filter's live re-filter, see above) checks `rideModeActive` and bails immediately if true.** Ride Mode's own `panTo()`/`setView()` calls fire `moveend` on every GPS fix — without this guard, a rider who had the Nearby tab open before starting a ride (the default landing tab on iOS) would get a full 113-trail bounds-filter-plus-proximity-resort re-render on *every single fix for the entire ride*, since `panel-nearby` can still carry its `active` class from before Ride Mode started even though the sidebar itself is hidden. This was a real, previously-unnoticed source of accumulating per-fix work over a long ride — a plausible explanation for Ride Mode behavior (like the heading-up rotation) degrading over the course of a long ride even though the underlying per-fix logic was otherwise fine.

**Not covered / left for later**: no route-deviation warning, no auto-start/stop tied to actual movement.

## Data migration

On startup, `server.js` auto-migrates `trails.json` → `rides.json` if the old file exists and the new one doesn't (one-time migration, safe to leave in place).

