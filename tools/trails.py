#!/usr/bin/env python3
"""Trail data tools. Read-only: nothing here changes trail data, the app or the NAS.

  python3 -I tools/trails.py check [ids...]          test every trail (or some) for known kinds of mistake
  python3 -I tools/trails.py nas [--allow ids...]    compare local trail lines with the NAS
  python3 -I tools/trails.py sources "regex"         search every saved newsletter, digest and grant list
  python3 -I tools/trails.py osm S W N E             list mapped paths and parking in a small box
  python3 -I tools/trails.py review ID [new.json]    build a before/after map page in .scratch/review/ID
  python3 -I tools/trails.py untracked DIR [--fetch] find mapped paths that no trail covers
  python3 -I tools/trails.py missing DIR             find mapped pieces of our own trails that our lines lack
  python3 -I tools/trails.py due [YYYY-MM-DD]        list watchlist rows to recheck and decisions still waiting
  python3 -I tools/trails.py notes ID [ID...]        everything the notes say about one trail (or a place name)
"""
import argparse, collections, datetime, glob, json, math, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GEOM = os.path.join(ROOT, 'data', 'trail-geometry')
HOME = (42.4604, -71.3489)   # Concord, the origin for distMi
NAS = 'http://ugreen.local:3000'
UA = {'User-Agent': 'trail-check/1.0'}

# Limits, in miles. Each one comes from a mistake we actually made.
MAX_JUMP = 0.7         # straight line between two points; straight railbeds reach 0.69
SHARP_JUMP = (0.15, 35)  # a shorter straight line that turns sharply at an end is suspicious too
MAX_PARKING = 0.4      # lot to trail
MAX_POINT = 0.5        # declared lat/lng to trail
MAX_DIST_ERR = 1       # declared distMi against the real distance
LEN_ERR = (0.10, 0.4)  # declared miles: off by more than 10% and more than 0.4 mi
TOUCH = 0.006          # closer than this (~10 m) counts as the same path
MAX_OVERLAP = 0.2      # two trails drawing the same path


def dist(a, b):
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 3958.8 * math.hypot(x, math.radians(b[0] - a[0]))


def length(seg):
    return sum(dist(a, b) for a, b in zip(seg, seg[1:]))


def fill(seg, step=0.01):
    """Points along a segment, no more than `step` miles apart."""
    out = [tuple(seg[0])] if seg else []
    for a, b in zip(seg, seg[1:]):
        n = max(1, math.ceil(dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return out


def turn(a, b, c):
    """Change of direction at b, in degrees."""
    way = lambda p, q: math.degrees(math.atan2((q[1] - p[1]) * math.cos(math.radians(p[0])), q[0] - p[0]))
    return abs((way(b, c) - way(a, b) + 180) % 360 - 180)


def jumps(seg):
    out = []
    for k, (a, b) in enumerate(zip(seg, seg[1:])):
        d = dist(a, b)
        if d > SHARP_JUMP[0]:
            bend = max(turn(seg[k - 1], a, b) if k else 0, turn(a, b, seg[k + 2]) if k + 2 < len(seg) else 0)
            if d > MAX_JUMP or bend >= SHARP_JUMP[1]:
                out.append((d, a))
    return out


class Near:
    """Finds the distance from a point to a set of points, quickly for short distances."""
    CELL = 0.0005

    def __init__(self, pts):
        self.pts, self.grid = pts, collections.defaultdict(list)
        for p in pts:
            self.grid[self.key(p)].append(p)

    def key(self, p):
        return int(p[0] // self.CELL), int(p[1] // self.CELL)

    def within(self, p, r=TOUCH):
        i, j = self.key(p)
        return any(dist(p, q) <= r for a in (-1, 0, 1) for b in (-1, 0, 1) for q in self.grid.get((i + a, j + b), ()))

    def dist(self, p):
        return min((dist(p, q) for q in self.pts), default=float('inf'))


def load_entries(path=None):
    """NEARBY_TRAILS and the line version, read by running the array through node."""
    with open(path or os.path.join(ROOT, 'public', 'index.html'), encoding='utf-8') as f:
        src = f.read()
    start = src.index('const NEARBY_TRAILS = [') + len('const NEARBY_TRAILS = ')
    array = src[start:src.index('\n];', start) + 2]
    js = 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>console.log(JSON.stringify(require("vm").runInNewContext("("+s+")"))))'
    out = subprocess.run(['node', '-e', js], input=array, capture_output=True, text=True, check=True).stdout
    return json.loads(out), int(re.search(r'TRAIL_GEOM_LOGIC_VERSION\s*=\s*(\d+)', src)[1])


def load_geometry(folder=GEOM):
    return {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob(os.path.join(folder, '*.json'))}


def unique_miles(segs):
    """Miles of distinct path: a stretch drawn twice counts once."""
    seen, total = collections.defaultdict(list), 0.0
    for seg in segs:
        f, mine = fill(seg), []
        for a, b in zip(f, f[1:]):
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            i, j = int(m[0] // .0005), int(m[1] // .0005)
            if not any(dist(m, q) <= TOUCH for x in (-1, 0, 1) for y in (-1, 0, 1) for q in seen.get((i + x, j + y), ())):
                total += dist(a, b)
            mine.append(((i, j), m))
        for k, m in mine:
            seen[k].append(m)
    return total


def check(entries, geometry, version, only=()):
    """All problems found, as (trail id, kind of problem, detail)."""
    out = []
    add = lambda i, kind, text: out.append((i, kind, text))
    ids = [e['id'] for e in entries]
    for i, n in collections.Counter(ids).items():
        if n > 1:
            add(i, 'duplicate-id', f'used by {n} entries')
    for i in set(geometry) - set(ids):
        add(i, 'orphan-line', 'has a line but no entry in the app')
    lines = {}
    for e in entries:
        i, g = e['id'], geometry.get(e['id'])
        for k in ('name', 'state', 'miles', 'distMi', 'surface', 'lat', 'lng', 'url', 'desc'):
            if e.get(k) in (None, ''):
                add(i, 'missing-field', k)
        if not e.get('parking'):
            add(i, 'no-parking', 'no parking listed')
        if not isinstance(g, dict) or not g.get('segments'):
            add(i, 'no-line', 'no line to draw')
            continue
        if g.get('version') != version:
            add(i, 'old-version', f"line is version {g.get('version')}, app needs {version}: it will show as a dot")
        segs, roads = g['segments'], g.get('roadSegments') or []
        for s in segs + roads:
            if len(s) < 2:
                add(i, 'bad-line', 'a piece has fewer than 2 points')
            for d, a in jumps(s):
                add(i, 'jump', f'{d:.2f} mi straight line at {a[0]:.4f},{a[1]:.4f}')
        lines[i] = Near([p for s in segs for p in fill(s)])
        both = Near(lines[i].pts + [p for s in roads for p in fill(s)])
        real = unique_miles(segs)
        off = real - e['miles']
        if abs(off) > LEN_ERR[1] and abs(off) > LEN_ERR[0] * e['miles']:
            add(i, 'length', f"says {e['miles']} mi, line is {real:.1f} mi")
        d = lines[i].dist((e['lat'], e['lng']))
        if d > MAX_POINT:
            add(i, 'point', f'map point is {d:.1f} mi off the line')
        d = dist(HOME, (e['lat'], e['lng']))
        if abs(d - e['distMi']) > MAX_DIST_ERR:
            add(i, 'distance', f"says {e['distMi']} mi from Concord, really {d:.0f}")
        for p in e.get('parking') or []:
            d = both.dist((p['lat'], p['lng']))
            if d > MAX_PARKING:
                add(i, 'parking', f"{p['name']} is {d:.2f} mi from the trail")
    owner = collections.defaultdict(set)
    for i, n in lines.items():
        for c in n.grid:
            owner[c].add(i)
    pairs = set()
    for (x, y), here in owner.items():
        near = set().union(*(owner.get((x + a, y + b), set()) for a in (-1, 0, 1) for b in (-1, 0, 1)))
        pairs |= {tuple(sorted((a, b))) for a in here for b in near if a != b}
    for a, b in sorted(pairs):
        m = sum(lines[b].within(p) for p in lines[a].pts) * 0.01
        if m > MAX_OVERLAP:
            add(a, 'overlap', f'about {m:.1f} mi is also drawn by {b}')
    return [p for p in out if not only or p[0] in only]


def cmd_check(a):
    entries, version = load_entries()
    found = check(entries, load_geometry(), version, a.ids)
    known = json.load(open(os.path.join(ROOT, 'tools', 'known-exceptions.json')))
    line = lambda p: f'{p[0]} {p[1]}: {p[2]}'
    new = [p for p in found if line(p) not in known]
    for p in new:
        print('PROBLEM', line(p))
    if a.all:
        for p in found:
            if line(p) in known:
                print(f'known   {line(p)}  ({known[line(p)]})')
    if not a.ids:
        for k in sorted(set(known) - set(map(line, found))):
            print(f'note    settled or changed, update known-exceptions.json: {k}')
    todo = sum(known.get(line(p), '').startswith('OPEN') for p in found)
    print(f'{len(entries)} trails checked: {len(new)} new problems, {todo} open items to review, {len(found) - len(new) - todo} accepted')
    return 1 if new else 0


def cmd_nas(a):
    # curl, not urllib: macOS blocks unapproved Python binaries from the local network
    r = subprocess.run(['curl', '-sf', '-m', '30', NAS + '/api/trail-geometry'], capture_output=True)
    if r.returncode:
        print('NAS not reachable: nothing compared')
        return 2
    nas, local = json.loads(r.stdout), load_geometry()
    diff = sorted(k for k in set(nas) | set(local) if nas.get(k) != local.get(k))
    bad = []
    for k in diff:
        n, l = nas.get(k), local.get(k)
        strip = lambda g: {x: y for x, y in g.items() if x != 'source'} if g else g
        why = 'only on this Mac' if n is None else 'only on the NAS' if l is None else 'same line, extra source note' if strip(n) == strip(l) else 'different'
        ok = why.startswith('same') or k in a.allow
        print(('ok      ' if ok else 'DIFFERS ') + f'{k}: {why}')
        if not ok:
            bad.append(k)
    print(f'NAS {len(nas)} lines, local {len(local)}, {len(bad)} unexpected differences')
    return 1 if bad else 0


def source_text(path):
    """Text of one saved source, kept in .scratch/source-text until the file changes."""
    keep = os.path.join(ROOT, '.scratch', 'source-text', os.path.relpath(path, ROOT).replace('/', '_') + '.txt')
    if os.path.exists(keep) and os.path.getmtime(keep) >= os.path.getmtime(path):
        return open(keep, encoding='utf-8').read()
    ext = path.rsplit('.', 1)[-1].lower()
    if ext == 'pdf':   # plain, not -layout: -layout mixes the columns and hides phrases
        text = subprocess.run(['pdftotext', path, '-'], capture_output=True, text=True, errors='ignore', check=True).stdout
    elif ext == 'xlsx':
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        text = '\n'.join(' | '.join(str(c) for c in row if c is not None) for ws in book for row in ws.iter_rows(values_only=True))
    else:
        text = open(path, encoding='utf-8', errors='ignore').read()
    os.makedirs(os.path.dirname(keep), exist_ok=True)
    open(keep, 'w', encoding='utf-8').write(text)
    return text


def cmd_sources(a):
    files = [f for f in glob.glob(os.path.join(ROOT, 'sources', '**', '*'), recursive=True) if re.search(r'\.(pdf|xlsx|md|txt|html?|eml)$', f, re.I)]
    files += glob.glob(os.path.join(ROOT, 'docs', '*.md'))
    hits, failed = 0, []
    for f in sorted(files):
        try:
            text = re.sub(r'\s+', ' ', source_text(f))
        except Exception as e:
            failed.append(f'{os.path.relpath(f, ROOT)} ({type(e).__name__})')
            continue
        last = -10**9
        for m in re.finditer(a.regex, text, re.I):
            if m.start() - last < 300:
                continue
            last, hits = m.start(), hits + 1
            print(f'- {os.path.relpath(f, ROOT)}: …{text[max(0, m.start() - 150):m.end() + 250]}…')
    print(f'{hits} passages in {len(files) - len(failed)} files')
    for f in failed:
        print('NOT SEARCHED', f)
    return 1 if failed else 0


def cmd_osm(a):
    url = f'https://api.openstreetmap.org/api/0.6/map.json?bbox={a.w},{a.s},{a.e},{a.n}'
    try:
        data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60))['elements']
    except urllib.error.HTTPError as e:
        print(f'OpenStreetMap answered {e.code}' + (': box too big, split it' if e.code == 400 else ''))
        return 1
    if a.save:
        json.dump(data, open(a.save, 'w'))
    node = {e['id']: (e['lat'], e['lon']) for e in data if e['type'] == 'node'}
    ways = [(e['id'], e.get('tags', {}), [node[n] for n in e['nodes'] if n in node]) for e in data if e['type'] == 'way']
    paths = [w for w in ways if w[1].get('highway') in ('cycleway', 'path', 'proposed', 'construction') or w[1].get('railway') in ('abandoned', 'disused') or w[1].get('bicycle') == 'designated']
    for i, t, s in sorted(paths, key=lambda w: -length(w[2])):
        if length(s) > .03:
            print(f"{length(s):5.2f} mi  way {i}  {t.get('name', '(no name)')}  {t.get('highway') or 'railway=' + t.get('railway', '')}  surface={t.get('surface', '?')}  access={t.get('access', '-')}  {s[0][0]:.4f},{s[0][1]:.4f} > {s[-1][0]:.4f},{s[-1][1]:.4f}")
    for i, t, s in ways:
        if t.get('amenity') == 'parking' and s:
            print(f"parking  {sum(p[0] for p in s) / len(s):.5f},{sum(p[1] for p in s) / len(s):.5f}  {t.get('name', '(no name)')}  access={t.get('access', '?')}  fee={t.get('fee', '?')}")
    return 0


def cmd_review(a):
    entries, _ = load_entries()
    geo = load_geometry()
    e = next((x for x in entries if x['id'] == a.id), {'name': a.id})
    now = geo.get(a.id) or {}
    new = json.load(open(a.new)) if a.new else None
    show = new or now
    pts = [p for s in show.get('segments', []) + show.get('roadSegments', []) + now.get('segments', []) for p in s]
    if not pts:
        print('no line to show')
        return 1
    box = [[min(p[0] for p in pts), min(p[1] for p in pts)], [max(p[0] for p in pts), max(p[1] for p in pts)]]
    inside = lambda p: box[0][0] - .02 < p[0] < box[1][0] + .02 and box[0][1] - .02 < p[1] < box[1][1] + .02
    near = {k: g['segments'] for k, g in geo.items() if k != a.id and any(inside(p) for s in g.get('segments', []) for p in s)}
    names = {x['id']: x['name'] for x in entries}
    env = os.path.join(ROOT, '.env')
    key = re.search(r'^CARTO_API_KEY=[\'"]?([^\s\'"]*)', open(env).read(), re.M) if os.path.exists(env) else None
    data = {'title': f"{e['name']} ({a.id})", 'now': now.get('segments', []), 'nowRoad': now.get('roadSegments', []),
            'new': new and new.get('segments', []), 'newRoad': new and new.get('roadSegments', []), 'box': box,
            'near': [[f'{names.get(k, k)} ({k})', s] for k, s in sorted(near.items())],
            'parking': [[p['name'], p['lat'], p['lng']] for p in e.get('parking', [])], 'key': key[1] if key else ''}
    out = os.path.join(ROOT, '.scratch', 'review', a.id)
    os.makedirs(out, exist_ok=True)
    page = open(os.path.join(ROOT, 'tools', 'review-map.html'), encoding='utf-8').read()
    open(os.path.join(out, 'index.html'), 'w', encoding='utf-8').write(page.replace('__DATA__', json.dumps(data).replace('</', '<\\/')))
    print(f"now {sum(map(length, data['now'])):.2f} mi" + (f", proposed {sum(map(length, data['new'])):.2f} mi" if new else ''))
    print(f'start the "trail-review" server and open http://localhost:3401/{a.id}/')
    return 0


def fetch_scan(folder):
    """Download mapped bike paths within ~100 mi in 16 areas, one at a time to be polite."""
    os.makedirs(folder, exist_ok=True)
    south, west, dlat, dlng = 41.0, -73.35, .73, 1.0
    for k in range(16):
        out = os.path.join(folder, f't{k + 1}.json')
        if os.path.exists(out):
            continue
        s, w = south + (k // 4) * dlat, west + (k % 4) * dlng
        b = f'({s:.3f},{w:.3f},{s + dlat:.3f},{w + dlng:.3f})'
        q = (f'[out:json][timeout:120];(way[highway=cycleway]{b};way[highway=path][bicycle~"designated|yes"]{b};'
             f'way[highway~"path|track|footway"][railway=abandoned]{b};way[highway~"path|track|footway"][name~"Rail.?Trail|Greenway|Bike",i]{b};);out tags geom;')
        for attempt in range(4):
            try:
                req = urllib.request.Request('https://overpass-api.de/api/interpreter', urllib.parse.urlencode({'data': q}).encode(), UA)
                body = json.load(urllib.request.urlopen(req, timeout=150))
                if 'remark' in body:
                    raise ValueError(body['remark'])
                json.dump(body, open(out, 'w'))
                print(f'area {k + 1}/16: {len(body["elements"])} paths', flush=True)
                break
            except Exception as e:
                print(f'area {k + 1}/16 failed ({e}), waiting', flush=True)
                time.sleep(60)
        time.sleep(18)
    missing = [k + 1 for k in range(16) if not os.path.exists(os.path.join(folder, f't{k + 1}.json'))]
    if missing:
        print('INCOMPLETE, areas missing:', missing)
    return not missing


def cmd_untracked(a):
    if a.fetch and not fetch_scan(a.dir):
        return 1
    files = glob.glob(os.path.join(a.dir, 't*.json'))
    if not files:
        print('no downloaded areas in', a.dir)
        return 1
    ways = {e['id']: (e.get('tags', {}), [(p['lat'], p['lon']) for p in e['geometry']]) for f in files for e in json.load(open(f))['elements'] if e.get('geometry')}
    ours = Near([p for g in load_geometry().values() for s in g['segments'] + (g.get('roadSegments') or []) for p in fill(s, .02)])
    keep = {}
    for i, (t, s) in ways.items():
        if len(s) < 2 or t.get('access') in ('private', 'no') or t.get('bicycle') == 'no' or t.get('footway') in ('sidewalk', 'crossing') or t.get('construction'):
            continue
        f = fill(s, .03)
        if dist(HOME, s[len(s) // 2]) <= a.radius and sum(ours.within(p, .03) for p in f) / len(f) < .5:
            keep[i] = (t, s, length(s))
    parent = {i: i for i in keep}
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    grid = {}
    for i, (t, s, l) in keep.items():
        for p in s:
            c = int(p[0] // .0006), int(p[1] // .0006)
            for x in (-1, 0, 1):
                for y in (-1, 0, 1):
                    j = grid.get((c[0] + x, c[1] + y))
                    if j is not None:
                        parent[find(i)] = find(j)
            grid.setdefault(c, i)
    groups = collections.defaultdict(list)
    for i in keep:
        groups[find(i)].append(i)
    rows = []
    for g in groups.values():
        total = sum(keep[i][2] for i in g)
        if total >= a.min:
            names, surf = collections.Counter(), collections.Counter()
            for i in g:
                names[keep[i][0].get('name', '(no name)')] += keep[i][2]
                surf[keep[i][0].get('surface', '?')] += keep[i][2]
            mid = keep[max(g, key=lambda i: keep[i][2])][1]
            rows.append((total, dist(HOME, mid[0]), mid[0], names.most_common(3), surf.most_common(2)))
    for total, d, p, names, surf in sorted(rows, reverse=True):
        print(f"{total:5.1f} mi, {d:3.0f} mi away, {p[0]:.3f},{p[1]:.3f}  " + '; '.join(f'{n} {m:.1f}' for n, m in names) + '  [' + ', '.join(f'{n} {m:.1f}' for n, m in surf) + ']')
    print(f'{len(rows)} groups of {a.min}+ mi from {len(ways)} mapped paths. A mapped path is not proof it is built or suits a hybrid bike.')
    return 0


def scan_ways(folder):
    ways = {}
    for f in glob.glob(os.path.join(folder, 't*.json')):
        with open(f) as fh:
            for e in json.load(fh)['elements']:
                if e['type'] == 'way' and e.get('geometry'):
                    ways[e['id']] = (e.get('tags', {}), [(p['lat'], p['lon']) for p in e['geometry'] if p])
    return ways


def missing(entries, geometry, ways, skip=()):
    """Mapped pieces that share a trail's name, or carry on from the end of its line, but that no line covers."""
    ours = Near([p for g in geometry.values() for s in g['segments'] + (g.get('roadSegments') or []) for p in fill(s)])
    names = {n.lower(): e['id'] for e in entries for n in [e['name']] + (e.get('osmNames') or [])}
    ends = [(s[k], i) for i, g in geometry.items() for s in g['segments'] for k in (0, -1)]
    out = []
    for w, (t, s) in ways.items():
        if str(w) in skip or len(s) < 2 or length(s) < .1 or t.get('access') in ('private', 'no') or t.get('bicycle') == 'no' or t.get('footway') in ('sidewalk', 'crossing'):
            continue
        pts = fill(s, .02)
        gap = length(s) * sum(not ours.within(p, .02) for p in pts) / len(pts)
        if gap < .1:
            continue
        i = names.get(t.get('name', '').lower())
        if not i and t.get('highway') == 'cycleway' and t.get('surface') not in ('dirt', 'ground'):
            i = next((i for p, i in ends if min(abs(p[0] - q[0]) for q in (s[0], s[-1])) < .0006 and min(dist(p, s[0]), dist(p, s[-1])) < .015), None)
        if i:
            out.append((i, gap, w, t, s))
    return out


def cmd_missing(a):
    ways = scan_ways(a.dir)
    if not ways:
        print('no downloaded areas in', a.dir, '(run untracked DIR --fetch first)')
        return 1
    with open(os.path.join(ROOT, 'tools', 'left-out.json')) as f:
        skip = json.load(f)
    entries = load_entries()[0]
    found = collections.defaultdict(list)
    for m in missing(entries, load_geometry(), ways, skip):
        found[m[0]].append(m)
    names = {e['id']: e['name'] for e in entries}
    for i, rows in sorted(found.items(), key=lambda x: -sum(m[1] for m in x[1])):
        print(f'{i} {names.get(i)}: {sum(m[1] for m in rows):.1f} mi')
        for _, gap, w, t, s in sorted(rows, key=lambda m: -m[1]):
            print(f"    {gap:.2f} mi  way {w}  {t.get('name', '(no name)')}  {t.get('highway')}  surface={t.get('surface', '?')}  {s[0][0]:.4f},{s[0][1]:.4f} > {s[-1][0]:.4f},{s[-1][1]:.4f}")
    print(f'{len(found)} trails. Mapped is not proof of built: check the trail group. Put pieces left out on purpose in tools/left-out.json')
    return 0


HARD = {'asphalt', 'paved', 'concrete', 'concrete:plates', 'chipseal', 'paving_stones', 'wood', 'metal'}


def surface_doubts(entries, geometry, ways):
    """Trails whose surface label disagrees with the mapped surface: (id, label, paved share, unpaved share, unknown share)."""
    cell = collections.defaultdict(list)
    for t, s in ways.values():
        if t.get('surface'):
            for p in fill(s):
                cell[int(p[0] * 1000), int(p[1] * 1000)].append((p, t['surface'] in HARD))
    out = []
    for e in entries:
        got = collections.Counter()
        for p in (p for s in geometry.get(e['id'], {}).get('segments', []) for p in fill(s, .03)):
            a, b = int(p[0] * 1000), int(p[1] * 1000)
            near = [(dist(p, q), hard) for i in (-1, 0, 1) for j in (-1, 0, 1) for q, hard in cell.get((a + i, b + j), ())]
            best = min(near, default=(9, None))
            got[best[1] if best[0] < .012 else None] += 1
        n, label = sum(got.values()), e.get('surface', '')
        if n and (('paved' not in label.lower() and got[True] / n > .25) or (label == 'Paved' and got[False] / n > .2)):
            out.append((e['id'], label, got[True] / n, got[False] / n, got[None] / n))
    return out


def cmd_surface(a):
    ways = scan_ways(a.dir)
    if not ways:
        print('no downloaded areas in', a.dir, '(run untracked DIR --fetch first)')
        return 1
    entries = load_entries()[0]
    names = {e['id']: e['name'] for e in entries}
    rows = surface_doubts(entries, load_geometry(), ways)
    for i, label, hard, soft, unknown in rows:
        print(f'{i} {names[i]}: says {label}; mapped {hard:.0%} paved, {soft:.0%} unpaved, {unknown:.0%} not recorded')
    print(f'{len(rows)} doubtful labels. OSM can be out of date: check a guide or the trail group before changing one')
    return 0


def watch_rows(text):
    """(date, trail, what) for each row of the Open questions table, and the rows waiting for a decision."""
    def table(title):
        part = text.split(f'## {title}\n', 1)[1].split('\n## ', 1)[0]
        return [[c.strip() for c in x.strip().strip('|').split(' | ')] for x in part.split('\n') if x.startswith('| ')][1:]
    return [tuple(r[:3]) for r in table('Open questions')], table('Waiting for a decision')


def due_rows(rows, today):
    bad = [r for r in rows if r[0] != 'on hold' and not re.fullmatch(r'20\d\d-[01]\d-[0-3]\d', r[0])]
    return sorted(r for r in rows if r not in bad and r[0] != 'on hold' and r[0] <= today), bad


def cmd_due(a):
    with open(os.path.join(ROOT, 'docs', 'watchlist.md'), encoding='utf-8') as f:
        rows, waiting = watch_rows(f.read())
    due, bad = due_rows(rows, a.today or str(datetime.date.today()))
    for r in waiting:
        print('WAITING ', '  '.join(r))
    for r in due:
        print('DUE     ', '  '.join(r))
    for r in bad:
        print('NO DATE ', '  '.join(r))
    later = sorted(r[0] for r in rows if r not in due and r not in bad and r[0] != 'on hold')
    print(f"{len(rows)} open questions: {len(due)} due, next on {later[0] if later else 'none'}. {len(waiting)} waiting for a decision")
    return 1 if bad else 0


def mentions(text, key):
    """True if `text` names the trail id, also inside a range like `n98`–`n105`, or contains the place name."""
    if not re.fullmatch(r'n\d+', key):
        return key.lower() in text.lower()
    n = int(key[1:])
    ranges = re.findall(r'\bn(\d+)`?\s*[–-]\s*`?n(\d+)\b', text)
    return bool(re.search(rf'\b{key}\b', text)) or any(int(a) <= n <= int(b) for a, b in ranges)


def notes_for(text, key):
    """(rows and lines about the trail, in full; labels of table rows that only mention it in passing)."""
    full, passing = [], []
    for line in text.split('\n'):
        if not mentions(line, key):
            continue
        cells = [c.strip() for c in line.strip().strip('|').split(' | ')]
        about = cells[1] if len(cells) > 1 and re.match(r'20\d\d-|on hold', cells[0]) else cells[0]   # the watchlist puts a date first
        if not line.startswith('| '):
            full.append(line.strip().removeprefix('- '))
        elif mentions(about, key):
            full.append(' | '.join(cells))
        else:
            passing.append(about[:90])
    return full, passing


def cmd_notes(a):
    entries, _ = load_entries()
    geometry, by_id, code = load_geometry(), {e['id']: e for e in entries}, 0
    with open(os.path.join(ROOT, 'tools', 'known-exceptions.json'), encoding='utf-8') as f:
        exceptions = json.dumps(json.load(f), indent=0, ensure_ascii=False).split('\n')
    for key in a.ids:
        e, found = by_id.get(key), False
        print(f'=== {key}')
        if e:
            found, g = True, geometry.get(key, {})
            print(f"APP  {e['name']} ({e['state']}) {e['miles']} mi, {e['surface']}, {e['distMi']} mi away, {e['lat']},{e['lng']}")
            print(f"     {e['desc']}\n     {e['url']}   osmNames: {', '.join(e.get('osmNames', [])) or 'none'}")
            for lot in e.get('parking', []):
                print(f"     P {lot['name']} {lot['lat']},{lot['lng']}")
            print(f"LINE {unique_miles(g.get('segments', [])):.1f} mi in {len(g.get('segments', []))} pieces, {unique_miles(g.get('roadSegments') or []):.1f} mi on road" if g else 'LINE none')
        for name in ['CLAUDE.md'] + sorted(glob.glob('docs/*.md', root_dir=ROOT)):
            with open(os.path.join(ROOT, name), encoding='utf-8') as f:
                full, passing = notes_for(f.read(), key)
            if full or passing:
                found = True
                print(f'\n{name}')
                for x in full:
                    long = len(x) > 700 and 'trail-history' not in name
                    print(f"- {x[:400]}… (long: read it in the file)" if long else f'- {x}')
                if passing:
                    print(f"  also mentioned under: {'; '.join(passing)}")
        for x in exceptions:
            if mentions(x, key):
                print(f'\nknown-exceptions.json: {x.rstrip(",")}')
        if not found:
            print('nothing found')
            code = 1
    return code


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(required=True)
    def cmd(name, fn):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        return s
    s = cmd('check', cmd_check); s.add_argument('ids', nargs='*'); s.add_argument('--all', action='store_true', help='also list known exceptions')
    s = cmd('nas', cmd_nas); s.add_argument('--allow', nargs='*', default=[], help='ids expected to differ')
    s = cmd('sources', cmd_sources); s.add_argument('regex')
    s = cmd('osm', cmd_osm)
    for k in 'swne':
        s.add_argument(k, type=float)
    s.add_argument('--save')
    s = cmd('review', cmd_review); s.add_argument('id'); s.add_argument('new', nargs='?')
    s = cmd('untracked', cmd_untracked); s.add_argument('dir'); s.add_argument('--fetch', action='store_true')
    s.add_argument('--min', type=float, default=2.5); s.add_argument('--radius', type=float, default=100)
    s = cmd('missing', cmd_missing); s.add_argument('dir')
    s = cmd('surface', cmd_surface); s.add_argument('dir')
    s = cmd('due', cmd_due); s.add_argument('today', nargs='?')
    s = cmd('notes', cmd_notes); s.add_argument('ids', nargs='+')
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == '__main__':
    sys.exit(main())
