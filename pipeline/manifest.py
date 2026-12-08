"""Release tags on stdin → manifest.json on stdout: every released day, oldest
first, with the URL of its flights.parquet."""

import json
import re
import sys

repo = sys.argv[1]
days = sorted({t[1:] for t in sys.stdin.read().split() if re.fullmatch(r"v\d{4}-\d{2}-\d{2}", t)})
json.dump(
    {
        "days": [
            {"date": d, "flights": f"https://github.com/{repo}/releases/download/v{d}/flights.parquet", "meta": f"https://github.com/{repo}/releases/download/v{d}/meta.json"}
            for d in days
        ]
    },
    sys.stdout,
    indent=1,
)
