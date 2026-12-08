#!/usr/bin/env bash
#
# gh_retry.sh ARGS… — `gh ARGS…`, waiting out GitHub's API rate limits for up
# to an hour instead of failing: until the hourly limit resets, or with a
# growing, jittered pause for the secondary limits on bursts of writes. A
# server error (HTTP 5xx) is retried up to four times. Only the successful
# attempt's output reaches stdout.
#
# `gh release` reports a throttled lookup of a release as "release not found",
# and an upload to a release GitHub hasn't settled yet as an HTTP 404, so
# those errors are retried when the tag does exist.

set -uo pipefail

out=$(mktemp)
err=$(mktemp)
trap 'rm -f "$out" "$err"' EXIT

throttled() {
  grep -qiE "rate limit|HTTP 429" "$err" && return 0
  if [ "${1:-}" = release ] && [ -n "${3:-}" ] && grep -qiE "release not found|HTTP 404" "$err"; then
    gh api "repos/$GITHUB_REPOSITORY/releases/tags/$3" --silent 2>/dev/null && return 0
  fi
  return 1
}

waited=0
tries=0
server_errors=0
while true; do
  gh "$@" >"$out" 2>"$err"
  code=$?
  if [ "$code" = 0 ]; then
    cat "$out"
    exit 0
  fi
  if grep -qE "HTTP 5[0-9][0-9]" "$err" && [ "$server_errors" -lt 4 ]; then
    server_errors=$((server_errors + 1))
    echo "GitHub server error; retrying in $((server_errors * 15))s" >&2
    sleep $((server_errors * 15))
    continue
  fi
  if ! throttled "$@" || [ "$waited" -ge 3600 ]; then
    cat "$err" >&2
    exit "$code"
  fi
  tries=$((tries + 1))
  pause=$(( (60 << (tries < 4 ? tries - 1 : 3)) + RANDOM % 30 ))
  read -r remaining reset < <(gh api rate_limit --jq '.resources.core | "\(.remaining) \(.reset)"' 2>/dev/null || echo "1 0")
  if [ "$remaining" = 0 ]; then pause=$((reset - $(date +%s) + 5 + RANDOM % 30)); fi
  [ "$pause" -ge 60 ] || pause=60
  echo "GitHub rate limit; waiting ${pause}s" >&2
  sleep "$pause"
  waited=$((waited + pause))
done
