# The test set: Live Translation's private domain test (outside this repository), Lao and Khmer only: 28 passages of
# formal speech from one organisation (20 from prepared talks, 6 set questions, 2 set texts), each both ways with
# English. Every item has the organisation's own published translation as its reference. That text is copyrighted:
# items.json never enters git; only scores are committed.
#   python3 -I items.py LT_ITEMS.json OUT.json
import json, sys
src, out = sys.argv[1], sys.argv[2]
items = [x for x in json.load(open(src)) if x["lang"] in ("lo", "km")]
for x in items:
    assert x["ref"], x["id"]
json.dump({"langs": {"lo": "Lao", "km": "Khmer"}, "items": items}, open(out, "w"), ensure_ascii=False, indent=0)
print(len(items), "items")
