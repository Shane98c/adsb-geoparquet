"""Release tags on stdin → manifest.json on stdout: every released day, oldest
first, with the URLs of its files on GitHub and, when MIRROR_URL is set, on
the public R2 mirror."""

import json
import os
import re
import sys

repo = sys.argv[1]
mirror = os.environ.get("MIRROR_URL", "").rstrip("/")
days = sorted({t[1:] for t in sys.stdin.read().split() if re.fullmatch(r"v\d{4}-\d{2}-\d{2}", t)})


def entry(d):
    e = {
        "date": d,
        "flights": f"https://github.com/{repo}/releases/download/v{d}/flights.parquet",
        "meta": f"https://github.com/{repo}/releases/download/v{d}/meta.json",
    }
    if mirror:
        e["mirror"] = {
            "flights": f"{mirror}/flights/date={d}/flights.parquet",
            "meta": f"{mirror}/flights/date={d}/meta.json",
        }
    return e


json.dump({"days": [entry(d) for d in days]}, sys.stdout, indent=1)
