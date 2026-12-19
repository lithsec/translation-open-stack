# Sentences for the translator round (Haitian: FLORES-200 devtest lines 1-25, CC BY-SA 4.0, FLEURS has none;
#   FLORES_DEVTEST=<dir with hat_Latn.devtest, eng_Latn.devtest>): per language, the first 25 FLEURS test ids (test.tsv order) that also have an
# English FLEURS text (en_us test/dev/train). FLEURS text, CC BY 4.0. Writes items.json:
#   {"langs": {code: name}, "items": [{"lang", "id", "ref_x", "ref_en"}]}
#   python3 -I items.py OUT_DIR
import csv, io, json, os, sys, urllib.request
HF = "https://huggingface.co/datasets/google/fleurs/resolve/main/data"
LANGS = {"es": ("es_419", "Spanish"), "fr": ("fr_fr", "French"), "pt": ("pt_br", "Portuguese (Brazil)"), "zh": ("cmn_hans_cn", "Chinese (Simplified)"), "ja": ("ja_jp", "Japanese"),
         "ko": ("ko_kr", "Korean"), "vi": ("vi_vn", "Vietnamese"), "ar": ("ar_eg", "Arabic"), "fa": ("fa_ir", "Persian"),
         "hi": ("hi_in", "Hindi"), "ur": ("ur_pk", "Urdu"), "bn": ("bn_in", "Bengali"), "sw": ("sw_ke", "Swahili"),
         "km": ("km_kh", "Khmer"), "lo": ("lo_la", "Lao"), "ro": ("ro_ro", "Romanian"), "tl": ("fil_ph", "Tagalog")}
N = 25

def rows(cfg, split):
    t = urllib.request.urlopen(f"{HF}/{cfg}/{split}.tsv", timeout=120).read().decode()
    out = []
    for r in csv.reader(io.StringIO(t), delimiter="\t", quoting=csv.QUOTE_NONE):
        out.append((r[0], r[2]))
    return out

en = {}
for s in ("test", "dev", "train"):
    for i, t in rows("en_us", s):
        en.setdefault(i, t)
items = []
for code, (cfg, _) in LANGS.items():
    seen = []
    for i, t in rows(cfg, "test"):
        if i in en and i not in {x[0] for x in seen}:
            seen.append((i, t))
        if len(seen) == N:
            break
    items += [{"lang": code, "id": int(i), "ref_x": t, "ref_en": en[i]} for i, t in seen]
    print(code, len(seen), flush=True)
fd = os.environ["FLORES_DEVTEST"]
ht = open(os.path.join(fd, "hat_Latn.devtest")).read().splitlines()[:N]
en_f = open(os.path.join(fd, "eng_Latn.devtest")).read().splitlines()[:N]
items += [{"lang": "ht", "id": 100000 + i + 1, "ref_x": h, "ref_en": e} for i, (h, e) in enumerate(zip(ht, en_f))]
print("ht", len(ht))
json.dump({"langs": {**{c: n for c, (_, n) in LANGS.items()}, "ht": "Haitian Creole"}, "items": items},
          open(os.path.join(sys.argv[1], "items.json"), "w"), ensure_ascii=False, indent=0)
