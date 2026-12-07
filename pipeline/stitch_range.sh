#!/usr/bin/env bash
#
# stitch_range.sh FROM TO DIR — download the released days FROM-1 … TO+1,
# stitch each neighbouring pair across midnight (stitch.py), and upload the
# files that changed back to their releases (and to R2 when R2_BUCKET is set).
#
# Env: GH_TOKEN, GITHUB_REPOSITORY; for R2, R2_BUCKET, CLOUDFLARE_API_TOKEN,
# CLOUDFLARE_ACCOUNT_ID, WRANGLER_VERSION.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FROM="$1"
TO="$2"
DIR="$3"
day() { python3 -c "import datetime as d,sys; print(d.date.fromisoformat(sys.argv[1]) + d.timedelta(days=int(sys.argv[2])))" "$1" "$2"; }

days=()
d=$(day "$FROM" -1)
last=$(day "$TO" 1)
while [[ "$d" < "$last" || "$d" == "$last" ]]; do
  if gh release download "v$d" --repo "$GITHUB_REPOSITORY" --pattern flights.parquet --dir "$DIR/$d" --clobber 2>/dev/null; then
    days+=("$d")
  fi
  d=$(day "$d" 1)
done

for ((i = 0; i + 1 < ${#days[@]}; i++)); do
  a="${days[$i]}"
  b="${days[$((i + 1))]}"
  [ "$(day "$a" 1)" == "$b" ] || continue
  echo "$a → $b: $(python3 "$HERE/stitch.py" "$DIR/$a/flights.parquet" "$DIR/$b/flights.parquet")"
done

for d in "${days[@]}"; do
  gh release upload "v$d" "$DIR/$d/flights.parquet" --repo "$GITHUB_REPOSITORY" --clobber
  if [ -n "${R2_BUCKET:-}" ]; then
    npx -y "wrangler@$WRANGLER_VERSION" r2 object put "$R2_BUCKET/flights/date=$d/flights.parquet" --file "$DIR/$d/flights.parquet" --remote
  fi
done
