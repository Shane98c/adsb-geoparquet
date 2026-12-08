#!/usr/bin/env bash
#
# publish_day.sh DAY DIR — publish DIR/flights.parquet and DIR/meta.json as
# release vDAY: the release is created, or has its notes cleared, then the
# files go to R2 (when R2_BUCKET is set) and to the release, and once
# GitHub's digests for both files match the local ones the release notes
# record those digests. complete.jq counts a day as published only from that
# point, so an interrupted publish is redone on the next run.
#
# Env: GH_TOKEN, GITHUB_REPOSITORY; for R2, R2_BUCKET, CLOUDFLARE_API_TOKEN,
# CLOUDFLARE_ACCOUNT_ID, WRANGLER_VERSION.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DAY="$1"
DIR="$2"
TAG="v$DAY"
sha() { python3 -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$1"; }

# An existing release loses its completion record first, so a publish cut
# short anywhere below leaves the day to be redone.
if ! draft=$("$HERE/gh_retry.sh" api "repos/$GITHUB_REPOSITORY/releases/tags/$TAG" --jq .draft 2>"$DIR/api.err"); then
  grep -q "HTTP 404" "$DIR/api.err" || { cat "$DIR/api.err" >&2; exit 1; }
  "$HERE/gh_retry.sh" release create "$TAG" --repo "$GITHUB_REPOSITORY" --title "$DAY" --notes "Publishing…" --latest=false
else
  "$HERE/gh_retry.sh" release edit "$TAG" --repo "$GITHUB_REPOSITORY" --notes "Publishing…" --draft=false --latest=false
fi

if [ -n "${R2_BUCKET:-}" ]; then
  for f in flights.parquet meta.json; do
    npx -y "wrangler@$WRANGLER_VERSION" r2 object put "$R2_BUCKET/flights/date=$DAY/$f" --file "$DIR/$f" --remote >/dev/null
  done
fi

"$HERE/gh_retry.sh" release upload "$TAG" "$DIR/flights.parquet" "$DIR/meta.json" --repo "$GITHUB_REPOSITORY" --clobber

want_flights=$(sha "$DIR/flights.parquet")
want_meta=$(sha "$DIR/meta.json")
got=$("$HERE/gh_retry.sh" api "repos/$GITHUB_REPOSITORY/releases/tags/$TAG" \
  --jq '[.assets[] | select(.state == "uploaded" and (.name == "flights.parquet" or .name == "meta.json")) | "\(.name)=\(.digest)"] | sort | join(" ")')
[ "$got" = "flights.parquet=sha256:$want_flights meta.json=sha256:$want_meta" ] ||
  { echo "$TAG: uploaded files don't match ($got)" >&2; exit 1; }

notes="$(python3 "$HERE/notes.py" "$DIR/meta.json")

flights.parquet sha256: $want_flights
meta.json sha256: $want_meta"
"$HERE/gh_retry.sh" release edit "$TAG" --repo "$GITHUB_REPOSITORY" --notes "$notes" --latest=false
echo "$TAG published"
