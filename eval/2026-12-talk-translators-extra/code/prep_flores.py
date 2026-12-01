# The item set from FLORES-200 devtest (CC BY-SA 4.0; https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz):
# the first N sentences by id (line number, 1-based) for each language, with the English. Text only: the x→en source
# is the FLORES x text itself (no hearing). Writes OUT/items.json (texts: stays off-repo) and OUT/picks.json (ids).
#   python3 -I prep_flores.py FLORES_DEVTEST_DIR OUT [N]
import json, os, sys
SRC, OUT = sys.argv[1], sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else 100
# Talk code -> FLORES-200 code. Akan: Talk's "ak" is Akan (Twi) and the hearing eval used Twi speech, so twi_Latn
# (aka_Latn is also in FLORES-200). Portuguese (Portugal): FLORES-200 has only por_Latn, which is Brazilian.
LANGS = {"ht": ("Haitian Creole", "hat_Latn"), "ak": ("Akan (Twi)", "twi_Latn"), "eu": ("Basque", "eus_Latn"),
         "rw": ("Kinyarwanda", "kin_Latn"), "su": ("Sundanese", "sun_Latn"), "si": ("Sinhala", "sin_Sinh"),
         "pt-PT": ("Portuguese (Portugal), graded against FLORES' Brazilian Portuguese", "por_Latn")}
read = lambda c: open(os.path.join(SRC, f"{c}.devtest"), encoding="utf-8").read().split("\n")
en = read("eng_Latn")
items, picks = [], {}
for code, (name, fl) in LANGS.items():
    x = read(fl)
    ids = list(range(1, N + 1))
    picks[code] = {"name": name, "flores": fl, "recogniser": None, "ids": ids}
    for i in ids:
        items.append({"lang": code, "id": i, "heard": x[i - 1].strip(), "ref_x": x[i - 1].strip(), "ref_en": en[i - 1].strip()})
os.makedirs(OUT, exist_ok=True)
json.dump(items, open(os.path.join(OUT, "items.json"), "w"), ensure_ascii=False, indent=0)
json.dump(picks, open(os.path.join(OUT, "picks.json"), "w"), ensure_ascii=False, indent=1)
print(len(picks), "languages,", len(items), "items")
