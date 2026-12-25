# Deployment, HTTPS and the development Mac

Moved word for word from CLAUDE.md on 2026-12-25, so "above" and "below" may point to another file in `docs/`. If this file and CLAUDE.md disagree, CLAUDE.md wins.

## Docker / deployment workflow

**Normal deploy**: commit to `main` → GitHub Actions builds multi-platform image → pushes to Docker Hub. NAS pulls manually:

```bash
docker pull marstonstudio/rail-trail-tracker:latest
docker compose -f /volume1/docker/rail-trail-tracker/docker-compose.yaml up -d
docker image prune -f
```

The actual compose file on the NAS lives at `/volume1/docker/rail-trail-tracker/docker-compose.yaml` (not the repo root) — it's a copy of `docker-compose.nas.yml`, kept in sync manually. Data volume is `/volume1/docker/rail-trail-tracker/data:/data`. The NAS copy also starts with `name: bike` (the UGOS UI project name; the repo file lacks it — keep that line when copying, or pass `-p bike`). Env var is `RIDES_FILE` (not `DATA_FILE`); healthcheck hits `/api/rides` (not `/api/trails`).

**Container-name-conflict gotcha**: `docker compose up -d` can fail with `Conflict. The container name "/rail-trail-tracker" is already in use` even right after a successful `docker pull` — this happens when the running container isn't tracked as belonging to this compose project (e.g. it was started manually at some point). Fix: `docker stop rail-trail-tracker && docker rm rail-trail-tracker` first, then `docker compose up -d` recreates it cleanly. Safe — ride/trail data lives on the separate bind-mounted `/data` volume, not in the container itself.

**Image pruning**: `docker image prune -f` runs as the last step of every deploy (see above) — every redeploy orphans the previous image digest once the `latest` tag moves, and those dangling layers otherwise just accumulate (found 11 dangling images / 2.4GB reclaimable the first time this was checked). A standalone always-on `docker-prune` container (weekly loop against the Docker socket) and a host crontab were both considered and rejected as more infrastructure than this needs — the crontab route also turned out to be blocked anyway, since the NAS's `crontab` binary is missing its setuid bit and there's no sudo access to fix that. Piggybacking on the deploy step needs nothing extra running in the background.

**Deploy sequence in use (2026-11)**, run when the user asks to deploy or has approved a trail change: `git push` → watch the Actions run (`gh run watch`) → back up NAS data (`ssh yam@ugreen.local 'tar -C /volume1/docker/rail-trail-tracker -cf - data' | tar -xf - -C .scratch/nas-backup-YYYYMMDD`) → `ssh yam@ugreen.local 'docker pull marstonstudio/rail-trail-tracker:latest && cd /volume1/docker/rail-trail-tracker && docker compose up -d'` → wait for `/api/rides` 200 → `POST` any new/changed geometry files → compare both `/api/trail-geometry` responses for full equality → `docker image prune -f` → confirm one `rail-trail-tracker` container, `(healthy)`. A new trail needs **both** the code deploy (the entry) and the geometry POST. `docker image prune` removes dangling images for the whole shared NAS, not only this app (34.8 GB reclaimed on 2026-11-27; the other containers were unaffected).

**Monitor Docker Hub** for build completion via API (don't use computer use for this):

```bash
curl -s "https://hub.docker.com/v2/repositories/marstonstudio/rail-trail-tracker/tags/?page_size=5" \
  | python3 -c "import sys,json; tags=json.load(sys.stdin)['results']; [print(t['name'], t['last_updated']) for t in tags]"
```

**Local dev**:
```bash
npm run dev        # node --watch server.js
# app at http://localhost:3000
# rides saved to /data/rides.json (set RIDES_FILE env var to override)
```

## HTTPS access via Tailscale (for iOS Geolocation)

The app is normally served over plain HTTP (`http://ugreen.local:3000`), which blocks browser APIs that require a secure origin — notably `navigator.geolocation.watchPosition`, needed for Ride Mode's live GPS (see below). Rather than reworking the deployment (S3/CloudFront + ACM cert, or a serverless rewrite), the NAS runs Tailscale to get a tailnet-scoped HTTPS URL with zero app/backend changes.

**Setup**: Tailscale runs in its own Docker container/project on the NAS (`tailscale`, separate from the app's `bike` project — not merged into the same compose file):

```yaml
services:
  tailscale:
    container_name: tailscale
    image: tailscale/tailscale:latest
    hostname: ugreen-nas
    restart: unless-stopped
    environment:
      - TS_AUTHKEY=<your auth key>
      - TS_STATE_DIR=/var/lib/tailscale
      - TS_USERSPACE=false
    volumes:
      - ./tailscale-state:/var/lib/tailscale
    devices:
      - /dev/net/tun:/dev/net/tun
    cap_add:
      - net_admin
      - net_raw
```

No `TS_ROUTES` needed — this only needs to reach one app on the NAS's own LAN IP, not advertise/route the whole subnet.

Once the container is up and authenticated, proxy the app's port to an HTTPS tailnet URL:

```bash
docker exec tailscale tailscale serve --bg http://<nas-lan-ip>:3000
```

This publishes `https://ugreen-nas.<tailnet-name>.ts.net/` — reachable from any device signed into the same tailnet (including over cellular, not just LAN), with a Tailscale-issued Let's Encrypt cert auto-provisioned. The tailnet's admin console must have **HTTPS Certificates** enabled (Network → DNS → HTTPS Certificates) for cert issuance to work at all — check there first if certs fail outright.

**Known snag**: `tailscale cert <hostname>` can fail with `500 Internal Server Error: SetDNS "_acme-challenge...` even when HTTPS Certificates is already enabled tailnet-wide — this was stuck control-plane registration state on the container, not a settings issue. Fix: `docker restart tailscale`, wait ~30s for it to reconnect (`docker exec tailscale tailscale status` should show all devices), then retry `docker exec tailscale tailscale cert <hostname>`.

The app itself needs no changes for this — Tailscale/HTTPS is purely a network-layer proxy in front of the existing plain-HTTP Express server.

## Dev machine setup & local tooling (moved to a new Mac, 2026-11)

The project was moved from `/Users/jmarston/Claude/Projects/RailTrails` to `/Users/jon/Claude/RailTrails` (new Mac, new username). Everything not in git travels with the folder (`.env`, `data/`, `.scratch/`, `sources/penna/`, `sources/masstrails-grants/`, gitignored `.claude/` files) — see `claude-archive/README.md` (local-only, never committed) for the full restart guide.
- **Memory is keyed by absolute path**: `~/.claude/projects/-Users-jon-Claude-RailTrails/memory/`. After a move, copy the memory files there and rewrite old absolute paths; also rewrite the old home path inside `.claude/settings.local.json` permission rules.
- **Toolchain** (Homebrew): `node`, `ffmpeg`, `uv`, `poppler` (`pdftotext`). Run `npm install` once. Dev server needs the CARTO key: `set -a; source .env; set +a; npm run dev` — plain `npm run dev` does not read `.env`.
- **Python**: `.venv/` is Python **3.15** with `fitparse` and `openpyxl`. `faster-whisper` can't install on 3.15 (its PyAV dependency has no wheel and fails to build, needs pkg-config) — a separate `.venv-whisper/` on Python **3.11** (`uv venv --python 3.11`) holds it for transcribing Ride Mode voice notes. Both venvs are excluded via `.git/info/exclude`. Revisit when PyAV ships a 3.15 wheel.
- **macOS Local Network privacy**: a Python binary must be individually allowed (System Settings → Privacy & Security → Local Network) before it can reach LAN hosts like `ugreen.local`; without it, `urllib` gets `No route to host` while `curl` works fine. After granting, `.venv/bin/python` worked; the system Homebrew `python3` still didn't. Using `curl` for NAS calls avoids the issue.
- **SSH**: GitHub remote is SSH (`git@github.com:marstonstudio/RailTrails.git` — the repo was renamed from `rail-trail-tracker` on 2026-11-20 so the desktop app labels the project like the folder; the Docker Hub image, container name and NAS paths are still `rail-trail-tracker`, hard-coded and unaffected; `github.com`'s host key must be in `~/.ssh/known_hosts`). NAS: `ssh yam@ugreen.local` (also a `ugreen` alias by IP). `scp` is broken on this NAS — use `ssh ... 'tar -cf - ...' | tar -xf -`.
- **Reviewing ambiguous geometry one trail at a time**: a throwaway Leaflet page in `.scratch/review/` (`index.html` + a generated `data.js` embedding both versions) served by a temporary `.claude/launch.json` entry running `python3 -m http.server <port> --directory .scratch/review`, with each side in a different colour (thick underneath / thin on top so one-sided stretches show), per-trail Keep-local / Keep-NAS buttons and a "toggle merged" layer. Revert the `launch.json` entry afterwards (`.claude/launch.json` *is* tracked). Describe each trail's difference in words first (segments, points, miles, where each side is unique), then discuss before deciding.

## Docker Hub notification hook

- A `PostToolUse` hook (registered in `.claude/settings.json`, script in `.claude/hooks/watch-dockerhub.sh` — both gitignored local machine config, not checked in) polls Docker Hub for ~5 min after a real `git push` and notifies when the new image is live, so there's no need to manually check build status. The script itself reads the Bash command from the hook's stdin JSON and exits instantly unless it is a genuine `git push` (not `--dry-run`, not text merely mentioning it); the earlier `if: Bash(git push *)` filter in settings.json wasn't stopping it from running after *every* Bash call, which produced a stale "hasn't updated yet" warning after each command. Use plain `git push` — `git -C <dir> push` isn't recognized
