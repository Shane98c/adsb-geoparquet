#!/usr/bin/env bash
#
# stitch_range.sh FROM TO DIR — stitch every published day from FROM-1 to
# TO+1 with its neighbour across midnight (stitch.py), walking the range with
# at most two days on disk, and republish each day whose file changed: its
# stats are refreshed (meta.py --refresh) and publish_day.sh publishes it.
#
# Env: GH_TOKEN, GITHUB_REPOSITORY; for R2, R2_BUCKET, CLOUDFLARE_ACCOUNT_ID,
# R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FROM="$1"
TO="$2"
DIR="$3"
mkdir -p "$DIR"

next_day() { python3 -c "import datetime as d,sys; print(d.date.fromisoformat(sys.argv[1]) + d.timedelta(days=int(sys.argv[2])))" "$1" "$2"; }
sha() { python3 -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$1"; }

# 0: the day is published in full (complete.jq); 1: not; exits on API errors.
released() {
  local tag
  if ! tag=$("$HERE/gh_retry.sh" api "repos/$GITHUB_REPOSITORY/releases/tags/v$1" --jq "$(cat "$HERE/complete.jq")" 2>"$DIR/api.err"); then
    grep -q "HTTP 404" "$DIR/api.err" && return 1
    cat "$DIR/api.err" >&2
    exit 3
  fi
  [ "$tag" == "v$1" ]
}

declare -A before
fetch() {
  rm -rf "${DIR:?}/$1"
  "$HERE/gh_retry.sh" release download "v$1" --repo "$GITHUB_REPOSITORY" --pattern flights.parquet --pattern meta.json --dir "$DIR/$1" --clobber
  before[$1]=$(sha "$DIR/$1/flights.parquet")
}

publish() {
  local d="$1" f size
  if [ "$(sha "$DIR/$d/flights.parquet")" == "${before[$d]}" ]; then
    echo "$d unchanged"
  else
    python3 "$HERE/meta.py" "$DIR/$d" --refresh >/dev/null
    "$HERE/publish_day.sh" "$d" "$DIR/$d"
  fi
  rm -rf "${DIR:?}/$d"
}

prev=""
d=$(next_day "$FROM" -1)
last=$(next_day "$TO" 1)
while [[ ! "$d" > "$last" ]]; do
  if released "$d"; then
    fetch "$d"
    if [ -n "$prev" ]; then
      if [ "$(next_day "$prev" 1)" == "$d" ]; then
        out=$(python3 "$HERE/stitch.py" "$DIR/$prev/flights.parquet" "$DIR/$d/flights.parquet")
        echo "$prev → $d: $out"
      fi
      publish "$prev"
    fi
    prev="$d"
  else
    [ -n "$prev" ] && publish "$prev"
    prev=""
  fi
  d=$(next_day "$d" 1)
done
[ -n "$prev" ] && publish "$prev"
exit 0
