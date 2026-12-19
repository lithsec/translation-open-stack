# CER (and WER where words are spaced) of every recogniser's transcripts against the FLEURS raw transcript.
# Normalisation: ../../2026-12-hearing-all-languages/code/cer.py (NFC, lower case, no spaces, punctuation, symbols or
# format characters). WER: the same per word (punctuation and symbols dropped, split on spaces). Pooled per language.
#   python3 -I score_asr.py DATA_DIR      (DATA/asr/<sys>_<lang>.json, DATA/refs/<lang>.json = fetch.py's set.json)
# Writes DATA/asr_results.json and prints a table.
import glob, json, os, sys, unicodedata
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "2026-12-hearing-all-languages", "code"))
from cer import cer, lev, norm  # noqa: E402
D = sys.argv[1]
NOSPACE = {"zh", "ja", "km", "lo", "th", "my"}

def words(s):
    s = unicodedata.normalize("NFC", s).lower()
    s = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in s if unicodedata.category(c) != "Cf")
    return s.split()

def wer(pairs):
    e = n = 0
    for r, h in pairs:
        r, h = words(r), words(h); e += lev(r, h); n += len(r)
    return 100 * e / max(n, 1)

res = {}
for f in sorted(glob.glob(os.path.join(D, "asr", "*.json"))):
    sysname, lang = os.path.basename(f)[:-5].rsplit("_", 1)
    refs = {r["file"]: r["raw"] for r in json.load(open(os.path.join(D, "refs", f"{lang}.json")))}
    rows = json.load(open(f))
    pairs = [(refs[r["file"]], r["text"]) for r in rows]
    res.setdefault(lang, {})[sysname] = {"n": len(pairs), "cer": round(cer(pairs), 2),
                                        "wer": None if lang in NOSPACE else round(wer(pairs), 2),
                                        "empty": sum(1 for _, h in pairs if not norm(h)),
                                        "s_per_clip": round(sum(r["s"] for r in rows) / len(rows), 3)}
json.dump(res, open(os.path.join(D, "asr_results.json"), "w"), indent=1)
systems = sorted({s for v in res.values() for s in v})
print("lang  " + "  ".join(f"{s:>16}" for s in systems))
for lang in sorted(res):
    cells = []
    for s in systems:
        x = res[lang].get(s)
        cells.append(f"{'':>16}" if not x else f"{x['cer']:6.1f}" + (f" /{x['wer']:5.1f}" if x["wer"] is not None else "       ") + f" ({x['n']:2d})")
    print(f"{lang:5} " + "  ".join(cells))
