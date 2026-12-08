#!/usr/bin/env bash
#
# r2_put.sh FILE KEY — upload FILE to r2://$R2_BUCKET/KEY through R2's
# S3-compatible API, and check that the stored object's ETag (the MD5 of a
# single-part upload) matches the file.
#
# Env: R2_BUCKET, CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY.

set -euo pipefail

case "$1" in
  *.parquet) type=application/vnd.apache.parquet ;;
  *.json) type=application/json ;;
  *) type=application/octet-stream ;;
esac
url="https://$CLOUDFLARE_ACCOUNT_ID.r2.cloudflarestorage.com/$R2_BUCKET/$2"
md5=$(python3 -c "import hashlib,sys; print(hashlib.md5(open(sys.argv[1],'rb').read()).hexdigest())" "$1")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
code=$(curl -sS --retry 5 --aws-sigv4 "aws:amz:auto:s3" --user "$R2_ACCESS_KEY_ID:$R2_SECRET_ACCESS_KEY" \
  -H "Content-Type: $type" -T "$1" -D "$tmp/headers" -o "$tmp/body" -w '%{http_code}' "$url" || true)
if [ "$code" != 200 ]; then
  echo "R2 upload of $2 failed: HTTP ${code:-000} $(grep -so '<Code>[^<]*</Code>\|<Message>[^<]*</Message>' "$tmp/body" | tr '\n' ' ')" >&2
  exit 1
fi
etag=$(tr -d '\r' <"$tmp/headers" | awk -F': ' 'tolower($1)=="etag"{gsub(/"/, "", $2); print $2}')
[ "$etag" = "$md5" ] || { echo "R2 upload of $2 doesn't match the file (ETag ${etag:-missing}, MD5 $md5)" >&2; exit 1; }
