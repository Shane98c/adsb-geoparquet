"""A day's meta.json → its release notes."""

import json
import sys

m = json.load(open(sys.argv[1]))
s = m["stats"]
print(
    f"{s['flights']:,} flights by {s['aircraft']:,} aircraft on {m['date']} (UTC), "
    f"from adsb.lol release {m['source']['release']}. Data: ODbL 1.0, adsb.lol contributors."
)
