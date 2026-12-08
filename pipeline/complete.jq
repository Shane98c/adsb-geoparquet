# A release whose day is published in full: not a draft, both files uploaded
# and non-empty, and both files' digests recorded in its notes by
# publish_day.sh, which writes them only after checking the upload.
select(.draft | not)
| ([.assets[] | select(.state == "uploaded" and .size > 0) | {(.name): ((.digest // "") | sub("^sha256:"; ""))}] | add // {}) as $d
| select(($d["flights.parquet"] // "") != "" and ($d["meta.json"] // "") != "")
| select((.body // "") | contains("flights.parquet sha256: " + $d["flights.parquet"]) and contains("meta.json sha256: " + $d["meta.json"]))
| .tag_name
