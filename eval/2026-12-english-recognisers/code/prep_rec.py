# The item set for one recogniser: #113's en→x items (its off-repo items.json: languages, ids, references) with what that
# recogniser heard from each sentence's English recording (#115's prep_heard.py, PR #115, for any heard file). Also the
# translator keys (#115's keys/<translator>.json: the same request keys, so the same translator per direction).
#   python3 -I prep_rec.py ITEMS113_DATA_JSON HEARD.json DATA_115 OUT_DIR   -> OUT_DIR/items.json, OUT_DIR/keys/ (off-repo)
import json, os, shutil, sys
SRC, HEARD, D115, OUT = sys.argv[1:5]
heard = {r["id"]: r["hyp"].strip() for r in json.load(open(HEARD))["rows"]}
items = [{"lang": it["lang"], "id": it["id"], "heard_en": heard[it["id"]], "ref_en": it["ref_en"], "ref_x": it["ref_x"]} for it in json.load(open(SRC))]
os.makedirs(os.path.join(OUT, "keys"), exist_ok=True); os.makedirs(os.path.join(OUT, "logs"), exist_ok=True)
json.dump(items, open(os.path.join(OUT, "items.json"), "w"), ensure_ascii=False, indent=0)
for t in ("terra", "sol62", "gemma"):
    shutil.copy(os.path.join(D115, "keys", f"{t}.json"), os.path.join(OUT, "keys", f"{t}.json"))
print(len(items), "items,", len({i["lang"] for i in items}), "languages,", sum(1 for i in items if not i["heard_en"]), "empty")
