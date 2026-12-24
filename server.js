const express = require('express');
const crypto  = require('crypto');
const fs      = require('fs');
const path    = require('path');

const app        = express();
const PORT       = process.env.PORT       || 3000;
const RIDES_FILE = process.env.RIDES_FILE || '/data/rides.json';
const FITS_DIR   = path.join(path.dirname(RIDES_FILE), 'fits');
// Trail geometry lives only here — a writable directory on the same bind-mounted
// /data volume as rides.json, so it persists across redeploys. Deliberately never
// committed to git (see CLAUDE.md "Trail geometry cache") — OSM data is fine to
// redistribute, but TrailLink's isn't, so nothing actually gets checked in;
// instead every environment (local dev, the NAS) is seeded directly via POST.
const TRAIL_GEOM_DIR = path.join(path.dirname(RIDES_FILE), 'trail-geometry');
const IGNORED_TRAILS_FILE = path.join(path.dirname(RIDES_FILE), 'ignored-trails.json');
const FETCH_FAILURES_FILE = path.join(path.dirname(RIDES_FILE), 'trail-fetch-failures.json');
const RIDE_NOTES_FILE = path.join(path.dirname(RIDES_FILE), 'ride-notes.json');
const RIDE_NOTES_AUDIO_DIR = path.join(path.dirname(RIDES_FILE), 'ride-notes-audio');
const BACKUPS_DIR = path.join(path.dirname(RIDES_FILE), 'backups');
const RIDES_BACKUPS_KEPT = 30;
const RIDE_NOTES_MAX = 10;
const SAFE_KEY   = /^[a-zA-Z0-9_-]{1,80}$/;

// ── Build metadata stamped into HTML at startup ───────────────────────────────
// ENV vars BUILD_SHA / BUILD_DATE are baked into the Docker image by CI.
// We replace the placeholders once at startup and serve the cached result.
const BUILD_SHA  = process.env.BUILD_SHA  || '';
const BUILD_DATE = process.env.BUILD_DATE || '';
// CARTO_API_KEY is a runtime secret (a real, personal, quota-tracked key), set
// via docker-compose's environment/.env substitution on each host — never a
// CI-baked build ARG like BUILD_SHA/DATE above, and never committed to git.
// It isn't domain/referrer-locked (confirmed against CARTO's own basemaps
// signup docs), so the same key works unmodified across every origin this app
// is reached by — localhost, ugreen.local, a bare LAN IP, and the Tailscale
// HTTPS hostname all just work with no per-origin config.
const CARTO_API_KEY = process.env.CARTO_API_KEY || '';
const INDEX_PATH = path.join(__dirname, 'public', 'index.html');
let INDEX_HTML = null;
try {
  INDEX_HTML = fs.readFileSync(INDEX_PATH, 'utf8')
    .replace('content="__BUILD_SHA__"',  `content="${BUILD_SHA}"`)
    .replace('content="__BUILD_DATE__"', `content="${BUILD_DATE}"`)
    .replace(/__CARTO_API_KEY__/g, CARTO_API_KEY);
  console.log(`Build: sha=${BUILD_SHA || '(dev)'} date=${BUILD_DATE || '(dev)'}`);
  if (!CARTO_API_KEY) console.warn('CARTO_API_KEY not set — map tiles will show a "needs API key" watermark.');
} catch (e) { console.warn('Could not read index.html:', e.message); }

app.use(express.json({ limit: '20mb' }));
app.use(express.static(path.join(__dirname, 'public'), { index: false }));

// ── Startup: migrate old trails.json → rides.json if needed ──────────────────
(function migrate() {
  const OLD = path.join(path.dirname(RIDES_FILE), 'trails.json');
  if (fs.existsSync(OLD) && !fs.existsSync(RIDES_FILE)) {
    try {
      fs.copyFileSync(OLD, RIDES_FILE);
      console.log(`Migrated ${OLD} → ${RIDES_FILE}`);
    } catch (e) {
      console.warn('Migration failed:', e.message);
    }
  }
})();

function ensureDir(file) {
  const dir = path.dirname(file);
  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
}

// Write to a temp file and rename it into place, so a crash or full disk
// mid-write can't leave a half-written (unparseable) file behind.
function writeFileAtomic(file, contents) {
  ensureDir(file);
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, contents);
  fs.renameSync(tmp, file);
}

// Identifies the exact contents of rides.json. Clients send back the version
// they loaded when saving, so a stale or failed load can't overwrite newer rides.
function ridesVersion() {
  if (!fs.existsSync(RIDES_FILE)) return 'none';
  return crypto.createHash('sha1').update(fs.readFileSync(RIDES_FILE)).digest('hex');
}

// Copy rides.json aside before every overwrite, keeping the newest few.
function backupRides() {
  if (!fs.existsSync(RIDES_FILE)) return;
  fs.mkdirSync(BACKUPS_DIR, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  fs.copyFileSync(RIDES_FILE, path.join(BACKUPS_DIR, `rides-${stamp}.json`));
  const old = fs.readdirSync(BACKUPS_DIR).filter(f => /^rides-.*\.json$/.test(f)).sort().slice(0, -RIDES_BACKUPS_KEPT);
  for (const f of old) fs.unlinkSync(path.join(BACKUPS_DIR, f));
}

// ── GET /api/rides ────────────────────────────────────────────────────────────
// An unreadable file is an error, never an empty list — a client that believed
// "no rides" would replace the whole file on its next save.
app.get('/api/rides', (req, res) => {
  try {
    const version = ridesVersion();
    const data = version === 'none' ? [] : JSON.parse(fs.readFileSync(RIDES_FILE, 'utf8'));
    if (!Array.isArray(data)) throw new Error('not an array');
    res.set('X-Rides-Version', version).json(data);
  } catch (e) {
    console.error('Could not read rides file:', e.message);
    res.status(500).json({ error: 'Rides file is unreadable' });
  }
});

// ── POST /api/rides ───────────────────────────────────────────────────────────
// 409 when the client's X-Rides-Version isn't the current one. Requests without
// the header (curl, an old open tab) are still accepted; the backup covers those.
app.post('/api/rides', (req, res) => {
  const rides = req.body;
  if (!Array.isArray(rides)) return res.status(400).json({ error: 'Expected array' });
  const claimed = req.get('X-Rides-Version');
  if (claimed !== undefined && claimed !== ridesVersion()) return res.status(409).json({ error: 'Rides changed since they were loaded' });
  backupRides();
  writeFileAtomic(RIDES_FILE, JSON.stringify(rides, null, 2));
  res.set('X-Rides-Version', ridesVersion()).json({ ok: true, count: rides.length });
});

// ── DELETE /api/rides — reset all rides ───────────────────────────────────────
app.delete('/api/rides', (req, res) => {
  backupRides();
  writeFileAtomic(RIDES_FILE, JSON.stringify([], null, 2));
  res.set('X-Rides-Version', ridesVersion()).json({ ok: true });
});

// ── POST /api/fits/:key — store the raw FIT binary for later rescanning ──────
app.post('/api/fits/:key', express.raw({ type: () => true, limit: '20mb' }), (req, res) => {
  const key = req.params.key;
  if (!SAFE_KEY.test(key)) return res.status(400).json({ error: 'Invalid key' });
  if (!Buffer.isBuffer(req.body) || !req.body.length) return res.status(400).json({ error: 'Empty body' });
  if (!fs.existsSync(FITS_DIR)) fs.mkdirSync(FITS_DIR, { recursive: true });
  fs.writeFileSync(path.join(FITS_DIR, `${key}.fit`), req.body);
  res.json({ ok: true });
});

// ── GET /api/fits/:key — retrieve a previously stored FIT file ───────────────
app.get('/api/fits/:key', (req, res) => {
  const key = req.params.key;
  if (!SAFE_KEY.test(key)) return res.status(400).json({ error: 'Invalid key' });
  const filePath = path.join(FITS_DIR, `${key}.fit`);
  if (!fs.existsSync(filePath)) return res.status(404).json({ error: 'Not found' });
  res.type('application/octet-stream').send(fs.readFileSync(filePath));
});

// ── GET /api/trail-geometry — bulk-load all cached trail geometry in one shot ─
// { [trailId]: segments } so the client can hydrate its map cache with a
// single request at startup instead of one Overpass fetch per trail.
app.get('/api/trail-geometry', (req, res) => {
  const out = {};
  if (!fs.existsSync(TRAIL_GEOM_DIR)) return res.json(out);
  for (const file of fs.readdirSync(TRAIL_GEOM_DIR)) {
    if (!file.endsWith('.json')) continue;
    const id = file.slice(0, -5);
    if (!SAFE_KEY.test(id)) continue;
    try {
      out[id] = JSON.parse(fs.readFileSync(path.join(TRAIL_GEOM_DIR, file), 'utf8'));
    } catch { /* skip corrupt file */ }
  }
  res.json(out);
});

// ── POST /api/trail-geometry/:id — cache one trail's fetched line geometry ───
// Body: { version: N, segments: [[[lat,lng],...],...] } — stored opaquely;
// the client owns interpreting/invalidating by version, this just persists
// whatever shape it's given (including legacy plain-array bodies, for
// backward compatibility with anything cached before versioning existed).
// `?ifAbsent=1` (always sent by the app itself) refuses to replace an existing
// file: a ride import once overwrote 16 curated trails with raw OSM fragments.
// Deliberate updates are POSTed without it.
app.post('/api/trail-geometry/:id', (req, res) => {
  const id = req.params.id;
  if (!SAFE_KEY.test(id)) return res.status(400).json({ error: 'Invalid id' });
  const isLegacyArray = Array.isArray(req.body);
  const isVersioned = req.body && typeof req.body === 'object' && Array.isArray(req.body.segments);
  if (!isLegacyArray && !isVersioned) return res.status(400).json({ error: 'Expected {version, segments} or a legacy array of segments' });
  const file = path.join(TRAIL_GEOM_DIR, `${id}.json`);
  if (req.query.ifAbsent && fs.existsSync(file)) return res.status(409).json({ error: 'Geometry already exists' });
  writeFileAtomic(file, JSON.stringify(req.body));
  res.json({ ok: true });
});

// ── GET /api/ignored-trails — list of trail ids excluded from the fetch queue ─
app.get('/api/ignored-trails', (req, res) => {
  if (!fs.existsSync(IGNORED_TRAILS_FILE)) return res.json([]);
  try {
    const data = JSON.parse(fs.readFileSync(IGNORED_TRAILS_FILE, 'utf8'));
    res.json(Array.isArray(data) ? data : []);
  } catch { res.json([]); }
});

// ── POST /api/ignored-trails — save the full ignored-ids array ───────────────
app.post('/api/ignored-trails', (req, res) => {
  const ids = req.body;
  if (!Array.isArray(ids)) return res.status(400).json({ error: 'Expected array' });
  ensureDir(IGNORED_TRAILS_FILE);
  fs.writeFileSync(IGNORED_TRAILS_FILE, JSON.stringify(ids, null, 2));
  res.json({ ok: true, count: ids.length });
});

// ── GET /api/trail-fetch-failures — persisted not-found retry counts ─────────
// { [trailId]: { count, lastFailedAt } } — lets the background queue stop
// automatically re-hammering a trail that has genuinely failed repeatedly
// across sessions, instead of retrying it forever on every page load.
app.get('/api/trail-fetch-failures', (req, res) => {
  if (!fs.existsSync(FETCH_FAILURES_FILE)) return res.json({});
  try {
    const data = JSON.parse(fs.readFileSync(FETCH_FAILURES_FILE, 'utf8'));
    res.json(data && typeof data === 'object' ? data : {});
  } catch { res.json({}); }
});

// ── POST /api/trail-fetch-failures — save the full failure-counts object ─────
app.post('/api/trail-fetch-failures', (req, res) => {
  const data = req.body;
  if (!data || typeof data !== 'object' || Array.isArray(data)) return res.status(400).json({ error: 'Expected an object' });
  ensureDir(FETCH_FAILURES_FILE);
  fs.writeFileSync(FETCH_FAILURES_FILE, JSON.stringify(data, null, 2));
  res.json({ ok: true });
});

// ── GET /api/ride-notes — list of Ride Mode trail-issue voice notes ──────────
// { id, lat, lng, timestamp, durationSec, mimeType } — the raw audio itself
// lives separately under RIDE_NOTES_AUDIO_DIR, fetched on demand for playback.
function readRideNotes() {
  if (!fs.existsSync(RIDE_NOTES_FILE)) return [];
  const data = JSON.parse(fs.readFileSync(RIDE_NOTES_FILE, 'utf8'));
  if (!Array.isArray(data)) throw new Error('ride-notes.json is not an array');
  return data;
}
function removeNoteAudio(key) {
  if (!SAFE_KEY.test(String(key))) return;
  const filePath = path.join(RIDE_NOTES_AUDIO_DIR, String(key));
  if (fs.existsSync(filePath)) fs.unlinkSync(filePath);
}

app.get('/api/ride-notes', (req, res) => {
  try { res.json(readRideNotes()); }
  catch (e) { res.status(500).json({ error: 'Notes file is unreadable' }); }
});

// ── PUT /api/ride-notes/:id — add (or replace) one note ──────────────────────
// One note at a time rather than the whole list, so a phone holding an old
// copy of the list can't erase newer notes. The oldest roll off past the cap.
app.put('/api/ride-notes/:id', (req, res) => {
  const id = req.params.id;
  const note = req.body;
  if (!SAFE_KEY.test(id)) return res.status(400).json({ error: 'Invalid id' });
  if (!note || note.id !== id || typeof note.timestamp !== 'string') return res.status(400).json({ error: 'Expected a note' });
  try {
    const notes = readRideNotes().filter(n => n.id !== id);
    notes.push(note);
    notes.sort((a, b) => a.timestamp.localeCompare(b.timestamp));
    const dropped = notes.splice(0, Math.max(0, notes.length - RIDE_NOTES_MAX));
    writeFileAtomic(RIDE_NOTES_FILE, JSON.stringify(notes, null, 2));
    dropped.forEach(n => removeNoteAudio(n.id));
    res.json(notes);
  } catch (e) { res.status(500).json({ error: e.message }); }
});

// ── DELETE /api/ride-notes/:id — remove one note and its audio ───────────────
app.delete('/api/ride-notes/:id', (req, res) => {
  const id = req.params.id;
  if (!SAFE_KEY.test(id)) return res.status(400).json({ error: 'Invalid id' });
  try {
    writeFileAtomic(RIDE_NOTES_FILE, JSON.stringify(readRideNotes().filter(n => n.id !== id), null, 2));
    removeNoteAudio(id);
    res.json({ ok: true });
  } catch (e) { res.status(500).json({ error: e.message }); }
});

// ── POST /api/ride-notes-audio/:key — store one note's raw audio recording ───
app.post('/api/ride-notes-audio/:key', express.raw({ type: () => true, limit: '20mb' }), (req, res) => {
  const key = req.params.key;
  if (!SAFE_KEY.test(key)) return res.status(400).json({ error: 'Invalid key' });
  if (!Buffer.isBuffer(req.body) || !req.body.length) return res.status(400).json({ error: 'Empty body' });
  if (!fs.existsSync(RIDE_NOTES_AUDIO_DIR)) fs.mkdirSync(RIDE_NOTES_AUDIO_DIR, { recursive: true });
  fs.writeFileSync(path.join(RIDE_NOTES_AUDIO_DIR, key), req.body);
  res.json({ ok: true });
});

// ── GET /api/ride-notes-audio/:key — retrieve one note's raw audio recording ─
// Served as opaque bytes — the client already knows the note's mimeType from
// its /api/ride-notes metadata entry and wraps the response in a Blob of that
// type itself, so this endpoint doesn't need to track content-type per file.
app.get('/api/ride-notes-audio/:key', (req, res) => {
  const key = req.params.key;
  if (!SAFE_KEY.test(key)) return res.status(400).json({ error: 'Invalid key' });
  const filePath = path.join(RIDE_NOTES_AUDIO_DIR, key);
  if (!fs.existsSync(filePath)) return res.status(404).json({ error: 'Not found' });
  res.type('application/octet-stream').send(fs.readFileSync(filePath));
});

// ── Catch-all → SPA (serve build-stamped HTML) ───────────────────────────────
app.get('*', (req, res) => {
  // In dev (no BUILD_SHA), read fresh from disk each request so HTML edits are
  // picked up without a server restart — but still stamp CARTO_API_KEY (a
  // runtime env var, not a CI build artifact like BUILD_SHA/DATE) so local
  // dev tiles work too instead of literally requesting key=__CARTO_API_KEY__.
  if (!BUILD_SHA) {
    try {
      const html = fs.readFileSync(INDEX_PATH, 'utf8').replace(/__CARTO_API_KEY__/g, CARTO_API_KEY);
      return res.type('html').send(html);
    } catch (e) { return res.sendFile(INDEX_PATH); }
  }
  if (INDEX_HTML) return res.type('html').send(INDEX_HTML);
  res.sendFile(INDEX_PATH);
});

app.listen(PORT, () => {
  console.log(`Rail Trail Tracker running on http://localhost:${PORT}`);
  console.log(`Rides file: ${RIDES_FILE}`);
});
