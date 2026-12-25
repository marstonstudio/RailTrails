#!/bin/sh
# Deploys the pushed commit to the NAS and sends trail lines, with checks before and after.
#   sh tools/deploy.sh --dry-run "n126 n127"   checks only, changes nothing
#   sh tools/deploy.sh "n126 n127"             after commit + push; ids = lines to send ("" for none)
# Needs the user's approval: standing for approved trail changes, asked each time for app changes.
cd "$(dirname "$0")/.." || exit 1
dry=; [ "$1" = --dry-run ] && { dry=1; shift; }
ids=$1; nas=yam@ugreen.local; url=http://ugreen.local:3000; dir=/volume1/docker/rail-trail-tracker
tmp=$(mktemp -d) || exit 1; trap 'rm -rf "$tmp"' EXIT
stop() { echo "STOP: $1"; exit 1; }

[ -z "$(git status --porcelain)" ] || stop "uncommitted changes"
git fetch -q origin && [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || stop "HEAD is not what is on origin/main"
for id in $ids; do [ -f "data/trail-geometry/$id.json" ] || stop "no local line for $id"; done
python3 -I tools/test_trails.py >"$tmp/tests" 2>&1 || { cat "$tmp/tests"; stop "tool tests failed"; }
python3 -I tools/trails.py check || stop "trail check found new problems"
# shellcheck disable=SC2086
python3 -I tools/trails.py nas --allow $ids || stop "NAS differs from this Mac: agree which side is right first"
[ -n "$dry" ] && { echo "dry run ok: nothing changed"; exit 0; }

sha=$(git rev-parse --short=7 HEAD); keep=.scratch/nas-backup-$(date +%Y%m%d-%H%M%S); mkdir -p "$keep"
( ssh $nas "tar -C $dir --exclude='._*' -cf - data" | tar -xf - -C "$keep"
  ssh $nas "cd $dir && find data -type f ! -name '._*' -printf '%p\t%s\n'" | sort >"$tmp/nas"
  ( cd "$keep" && find data -type f ! -name '._*' -exec stat -f '%N%t%z' {} + | sort ) >"$tmp/kept" ) &
( for i in 1 2 3 4 5 6; do run=$(gh run list --commit "$(git rev-parse HEAD)" -L1 --json databaseId -q '.[0].databaseId'); [ -n "$run" ] && break; sleep 5; done
  [ -n "$run" ] && gh run watch "$run" --exit-status >/dev/null 2>&1; echo $? >"$tmp/build" ) &
wait
[ -s "$tmp/nas" ] && diff "$tmp/nas" "$tmp/kept" || stop "backup differs from the NAS"
echo "backup ok: $(wc -l <"$tmp/kept") files in $keep"
[ "$(cat "$tmp/build")" = 0 ] || stop "build failed or not found"
curl -sf $url/api/rides >"$tmp/rides" || stop "cannot read rides before deploying"

ssh $nas "docker pull -q marstonstudio/rail-trail-tracker:latest && cd $dir && docker compose up -d 2>&1 | tail -2" || stop "update failed on the NAS"
live=; for i in $(seq 40); do curl -s -m 5 $url/ | grep -q "$sha" && { live=1; break; }; sleep 2; done
[ -n "$live" ] || stop "new version $sha is not live"
echo "live: $sha"; bad=
for id in $ids; do
  curl -sf -X POST -H 'Content-Type: application/json' --data-binary "@data/trail-geometry/$id.json" "$url/api/trail-geometry/$id" >/dev/null && echo "sent $id" || { echo "FAILED to send $id"; bad=1; }
done
python3 -I tools/trails.py nas || bad=1
curl -sf $url/api/rides | cmp -s - "$tmp/rides" && echo "rides unchanged" || { echo "RIDES CHANGED: compare with $keep"; bad=1; }
for i in $(seq 20); do up=$(ssh $nas 'docker ps --filter name=rail-trail-tracker --format "{{.Names}} {{.Status}}"'); case "$up" in *"(healthy)"*) break;; esac; sleep 3; done
echo "$up"; case "$up" in *"(healthy)"*) ;; *) bad=1;; esac
[ -z "$bad" ] && echo "deployed and verified" || stop "deployed, but a check above failed"
