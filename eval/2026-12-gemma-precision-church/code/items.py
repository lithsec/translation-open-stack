# The test set: Live Translation's church test (~/dev/eval-data/gemma-cheapest-20261216/items.json, audit
# ~/dev/audits/2026-12-16-gemma-cheapest), Lao and Khmer only: 20 passages of October 2026 General Conference talks,
# 6 temple-recommend interview questions and the 2 sacrament prayers, each both ways with English. Every item has the
# Church's own published text as its reference. That text is Intellectual Reserve's: items.json stays out of git
# (eval/.gitignore keeps it out); only scores are committed.
#   python3 -I items.py LT_ITEMS.json OUT.json
import json, sys
src, out = sys.argv[1], sys.argv[2]
items = [x for x in json.load(open(src)) if x["lang"] in ("lo", "km")]
for x in items:
    assert x["ref"], x["id"]
json.dump({"langs": {"lo": "Lao", "km": "Khmer"}, "items": items}, open(out, "w"), ensure_ascii=False, indent=0)
print(len(items), "items")
