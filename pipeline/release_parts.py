"""The archive parts of an adsb.lol release, in order: one whole `.tar`, or a
`.tar.aa`, `.tar.ab`, … split. Some releases hold both (two uploads of the
day); the larger is taken, since the two can't be read as one stream.

    python3 release_parts.py release.json --bytes      # total size of the parts
    python3 release_parts.py release.json parts.json   # [{name, size, url}]
"""

import json
import re
import sys


def parts(assets):
    whole = [a for a in assets if re.search(r"\.tar$", a["name"])]
    split = sorted((a for a in assets if re.search(r"\.tar\.[a-z]{2}$", a["name"])), key=lambda a: a["name"])
    groups = [[max(whole, key=lambda a: a["size"])]] if whole else []
    if split:
        groups.append(split)
    return max(groups, key=lambda g: sum(a["size"] for a in g), default=[])


def main():
    chosen = parts(json.load(open(sys.argv[1])).get("assets", []))
    if sys.argv[2] == "--bytes":
        print(sum(a["size"] for a in chosen))
        return
    if not chosen:
        sys.exit("release has no tar parts")
    json.dump([{"name": a["name"], "size": a["size"], "url": a["browser_download_url"]} for a in chosen], open(sys.argv[2], "w"), indent=1)


if __name__ == "__main__":
    main()
