#!/usr/bin/env bash
#
# build_day.sh DAY OUT — build OUT/DAY/flights.parquet and OUT/DAY/meta.json
# from adsb.lol's globe_history release for DAY (YYYY-MM-DD). The archive
# streams straight through; only the flights table touches disk.
#
# Env: GH_TOKEN (optional; raises GitHub's API rate limit), REF (reference
# tables folder; fetched when missing), ARCHIVE_DIR (read archive parts
# already downloaded there instead), PYTHON, DUCKDB.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DAY="$1"
OUT="$2/$DAY"
REF="${REF:-$2/ref}"
PYTHON="${PYTHON:-python3}"
DUCKDB="${DUCKDB:-duckdb}"
mkdir -p "$OUT" "$REF"

api() {
  curl -fsSL ${GH_TOKEN:+-H "Authorization: Bearer $GH_TOKEN"} -H "Accept: application/vnd.github+json" "https://api.github.com/$1"
}

if [ ! -s "$REF/airports.csv" ]; then
  curl -fsSL -o "$REF/airports.csv" https://davidmegginson.github.io/ourairports-data/airports.csv
  curl -fsSL -o "$REF/airlines.csv" https://raw.githubusercontent.com/vradarserver/standing-data/main/airlines/schema-01/airlines.csv
  curl -fsSL -o "$REF/routes.csv" https://vrs-standing-data.adsb.lol/routes.csv
fi

# The day's release: prod-0 where it exists, else staging-0 or test-0; a
# day's release can sit in the next year's repo.
release=""
for instance in prod-0 staging-0 test-0; do
  tag="v${DAY//-/.}-planes-readsb-$instance"
  for repo_year in "${DAY:0:4}" $((${DAY:0:4} + 1)); do
    if json=$(api "repos/adsblol/globe_history_$repo_year/releases/tags/$tag" 2>/dev/null); then
      release="$tag"
      repo="adsblol/globe_history_$repo_year"
      break 2
    fi
  done
done
[ -n "$release" ] || { echo "no release for $DAY" >&2; exit 2; }

"$PYTHON" -c '
import json, re, sys
assets = json.load(sys.stdin)["assets"]
parts = sorted((a for a in assets if re.search(r"\.tar(\.[a-z]{2})?$", a["name"])), key=lambda a: a["name"])
json.dump([{"name": a["name"], "size": a["size"], "url": a["browser_download_url"]} for a in parts], open(sys.argv[1], "w"), indent=1)
' "$OUT/parts.json" <<<"$json"

start=$(date +%s)
"$PYTHON" -c 'import json,sys; [print(p["url"]) for p in json.load(open(sys.argv[1]))]' "$OUT/parts.json" |
  while read -r url; do
    local_part="${ARCHIVE_DIR:-}/${url##*/}"
    if [ -n "${ARCHIVE_DIR:-}" ] && [ -s "$local_part" ]; then cat "$local_part"; else curl -fsSL --retry 5 --retry-delay 10 "$url"; fi
  done |
  "$PYTHON" -I "$HERE/index_day.py" --day "$DAY" --parts "$OUT/parts.json" --ref "$REF" >"$OUT/flights.ndjson" 2>"$OUT/index.log"
tail -1 "$OUT/index.log"

"$DUCKDB" -c "SET VARIABLE src = '$OUT/flights.ndjson'; SET VARIABLE dst = '$OUT/flights.parquet'; SET VARIABLE release = '$release';" \
  -c ".read $HERE/to_parquet.sql"
rm "$OUT/flights.ndjson"

"$PYTHON" "$HERE/check_day.py" "$OUT/flights.parquet" --duckdb "$DUCKDB" >"$OUT/stats.json"
"$PYTHON" -c '
import json, sys, time
out, day, repo, release, seconds = sys.argv[1:6]
json.dump({
  "date": day,
  "source": {"repo": repo, "release": release, "parts": json.load(open(f"{out}/parts.json"))},
  "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
  "build_seconds": int(seconds),
  "stats": json.load(open(f"{out}/stats.json")),
}, open(f"{out}/meta.json", "w"), indent=1)
' "$OUT" "$DAY" "$repo" "$release" "$(($(date +%s) - start))"
rm "$OUT/stats.json"
echo "$DAY: $(du -h "$OUT/flights.parquet" | cut -f1) in $(($(date +%s) - start)) s"
