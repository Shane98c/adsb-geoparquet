#!/usr/bin/env bash
#
# build_day.sh DAY OUT — build OUT/DAY/flights.parquet and OUT/DAY/meta.json
# from adsb.lol's globe_history release for DAY (YYYY-MM-DD). The archive
# streams straight through; only the flights table touches disk.
#
# Exit codes: 0 built; 10 adsb.lol has no release for DAY; 3 GitHub could not
# be reached reliably (retry later); anything else, a failed build.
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

[[ "$DAY" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "bad day $DAY" >&2; exit 1; }

# GET a GitHub API path into $OUT/release.json. Returns 0 found, 1 not found.
# Waits out rate limits for up to an hour, and exits 3 when GitHub keeps
# failing, so a transient error never reads as "no release".
api() {
  local code failures=0 waited=0 pause remaining reset after
  while true; do
    code=$(curl -sS -D "$OUT/headers" -o "$OUT/release.json" -w '%{http_code}' ${GH_TOKEN:+-H "Authorization: Bearer $GH_TOKEN"} \
      -H "Accept: application/vnd.github+json" "https://api.github.com/$1" || echo 000)
    case "$code" in
      200) return 0 ;;
      404) return 1 ;;
      403 | 429)
        if grep -qi "rate limit" "$OUT/release.json" && [ "$waited" -lt 3600 ]; then
          remaining=$(tr -d '\r' <"$OUT/headers" | awk -F': ' 'tolower($1)=="x-ratelimit-remaining"{print $2}')
          reset=$(tr -d '\r' <"$OUT/headers" | awk -F': ' 'tolower($1)=="x-ratelimit-reset"{print $2}')
          after=$(tr -d '\r' <"$OUT/headers" | awk -F': ' 'tolower($1)=="retry-after"{print $2}')
          pause=$((60 + RANDOM % 30))
          if [ -n "$after" ]; then pause=$((after + RANDOM % 30));
          elif [ "$remaining" = 0 ] && [ -n "$reset" ]; then pause=$((reset - $(date +%s) + 5 + RANDOM % 30)); fi
          [ "$pause" -ge 10 ] || pause=10
          echo "GitHub rate limit; waiting ${pause}s" >&2
          sleep "$pause"
          waited=$((waited + pause))
          continue
        fi ;;
    esac
    failures=$((failures + 1))
    [ "$failures" -lt 5 ] || break
    sleep $((failures * 15))
  done
  echo "GitHub API failed ($code) for $1" >&2
  exit 3
}

if [ ! -s "$REF/airports.csv" ]; then
  curl -fsSL --retry 5 -o "$REF/airports.csv" https://davidmegginson.github.io/ourairports-data/airports.csv
  curl -fsSL --retry 5 -o "$REF/airlines.csv" https://raw.githubusercontent.com/vradarserver/standing-data/main/airlines/schema-01/airlines.csv
  curl -fsSL --retry 5 -o "$REF/routes.csv" https://vrs-standing-data.adsb.lol/routes.csv
fi

# The day's release, best first. The prod and staging instances each see the
# whole network; `*tmp` names stand in for them on a few days (2025-05-28 to
# 2025-06-10). An MLAT-only release is all there is for some days
# (2026-05-06): it is built, and meta.json marks it partial. A day's release
# can sit in the next year's repo.
release=""
for instance in prod-0 prod-0tmp staging-0 staging-0tmp test-0 mlatonly-0; do
  tag="v${DAY//-/.}-planes-readsb-$instance"
  for repo_year in "${DAY:0:4}" $((${DAY:0:4} + 1)); do
    if api "repos/adsblol/globe_history_$repo_year/releases/tags/$tag"; then
      release="$tag"
      repo="adsblol/globe_history_$repo_year"
      break 2
    fi
  done
done
[ -n "$release" ] || { echo "no release for $DAY" >&2; exit 10; }

"$PYTHON" -c '
import json, re, sys
assets = json.load(open(sys.argv[2]))["assets"]
parts = sorted((a for a in assets if re.search(r"\.tar(\.[a-z]{2})?$", a["name"])), key=lambda a: a["name"])
if not parts:
    sys.exit("release has no tar parts")
json.dump([{"name": a["name"], "size": a["size"], "url": a["browser_download_url"]} for a in parts], open(sys.argv[1], "w"), indent=1)
' "$OUT/parts.json" "$OUT/release.json"
rm -f "$OUT/release.json" "$OUT/headers"

start=$(date +%s)
"$PYTHON" -c 'import json,sys; [print(p["url"]) for p in json.load(open(sys.argv[1]))]' "$OUT/parts.json" |
  while read -r url; do
    local_part="${ARCHIVE_DIR:-}/${url##*/}"
    if [ -n "${ARCHIVE_DIR:-}" ] && [ -s "$local_part" ]; then cat "$local_part"; else curl -fsSL --retry 5 --retry-delay 10 "$url"; fi || exit 1
  done |
  "$PYTHON" -I "$HERE/index_day.py" --day "$DAY" --parts "$OUT/parts.json" --ref "$REF" >"$OUT/flights.ndjson" 2>"$OUT/index.log" ||
  { tail -30 "$OUT/index.log" >&2; exit 1; }
tail -1 "$OUT/index.log"

"$DUCKDB" -c "SET VARIABLE src = '$OUT/flights.ndjson'; SET VARIABLE dst = '$OUT/flights.parquet'; SET VARIABLE release = '$release';" \
  -c ".read $HERE/to_parquet.sql"
rm "$OUT/flights.ndjson"

commit=$(git -C "$HERE" rev-parse HEAD 2>/dev/null || echo unknown)
"$PYTHON" "$HERE/meta.py" "$OUT" --day "$DAY" --repo "$repo" --release "$release" --ref "$REF" \
  --commit "$commit" --seconds "$(($(date +%s) - start))" --duckdb "$DUCKDB"
echo "$DAY: $(du -h "$OUT/flights.parquet" | cut -f1) in $(($(date +%s) - start)) s"
