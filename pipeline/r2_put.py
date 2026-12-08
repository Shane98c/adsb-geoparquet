"""Upload FILE to r2://$R2_BUCKET/KEY through R2's S3-compatible API, signed
with AWS Signature Version 4, and check that the stored object's ETag (the
MD5 of a single-part upload) matches the file.

    python3 r2_put.py FILE KEY

Env: R2_BUCKET, CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY;
R2_ENDPOINT overrides https://$CLOUDFLARE_ACCOUNT_ID.r2.cloudflarestorage.com.
"""

import datetime
import hashlib
import hmac
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TYPES = {".parquet": "application/vnd.apache.parquet", ".json": "application/json"}


def signed_headers(method, url, payload_sha256, content_type, key_id, secret, now):
    """Headers for an S3 request signed with SigV4 (region auto, service s3)."""
    parts = urllib.parse.urlsplit(url)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    scope = f"{now:%Y%m%d}/auto/s3/aws4_request"
    headers = {
        "content-type": content_type,
        "host": parts.netloc,
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
    }
    names = sorted(headers)
    canonical = "\n".join([
        method,
        parts.path,
        "",
        "".join(f"{n}:{headers[n]}\n" for n in names),
        ";".join(names),
        payload_sha256,
    ])
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = ("AWS4" + secret).encode()
    for part in scope.split("/"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, SignedHeaders={';'.join(names)}, Signature={signature}"
    )
    return headers


def main():
    path, key = sys.argv[1], sys.argv[2]
    env = os.environ
    endpoint = env.get("R2_ENDPOINT") or f"https://{env['CLOUDFLARE_ACCOUNT_ID']}.r2.cloudflarestorage.com"
    # The key is sent percent-encoded, and that same encoded path is signed.
    url = f"{endpoint}/{env['R2_BUCKET']}/{urllib.parse.quote(key, safe='/~')}"
    body = open(path, "rb").read()
    content_type = TYPES.get(os.path.splitext(path)[1], "application/octet-stream")
    for attempt in range(6):
        headers = signed_headers("PUT", url, hashlib.sha256(body).hexdigest(), content_type,
                                 env["R2_ACCESS_KEY_ID"], env["R2_SECRET_ACCESS_KEY"],
                                 datetime.datetime.now(datetime.timezone.utc))
        del headers["host"]
        request = urllib.request.Request(url, data=body, method="PUT", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                etag = response.headers.get("ETag", "").strip('"')
            break
        except urllib.error.HTTPError as e:
            detail = " ".join(re.findall(r"<(?:Code|Message)>([^<]*)<", e.read().decode("utf-8", "replace")))
            if e.code < 500 and e.code != 429 or attempt == 5:
                sys.exit(f"R2 upload of {key} failed: HTTP {e.code} {detail}")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == 5:
                sys.exit(f"R2 upload of {key} failed: {e}")
        time.sleep(2 ** attempt * 5)
    md5 = hashlib.md5(body).hexdigest()
    if etag != md5:
        sys.exit(f"R2 upload of {key} doesn't match the file (ETag {etag or 'missing'}, MD5 {md5})")


if __name__ == "__main__":
    main()
