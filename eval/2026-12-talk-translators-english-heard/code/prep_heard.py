# The item set: #113's en→x items (same languages, ids and references; its off-repo items.json) with what Azure heard
# from each sentence's English recording. Every language using a sentence gets the same heard English (heard once).
#   python3 -I prep_heard.py ITEMS113_DATA_JSON HEARD.json OUT_DIR    -> OUT_DIR/items.json (with texts: stays off-repo)
import json, os, sys
SRC, HEARD, OUT = sys.argv[1:4]
heard = {r["id"]: r["hyp"].strip() for r in json.load(open(HEARD))["rows"]}
items = [{"lang": it["lang"], "id": it["id"], "heard_en": heard[it["id"]], "ref_en": it["ref_en"], "ref_x": it["ref_x"]} for it in json.load(open(SRC))]
json.dump(items, open(os.path.join(OUT, "items.json"), "w"), ensure_ascii=False, indent=0)
print(len(items), "items,", len({i["lang"] for i in items}), "languages,", sum(1 for i in items if not i["heard_en"]), "empty")
