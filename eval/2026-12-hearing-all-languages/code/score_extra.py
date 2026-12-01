# Characters wrong for the languages FLEURS doesn't have (languages_extra.json), per language and recogniser: on the
# sentences every recogniser of that language answered (the common set) and on each recogniser's own answered set.
# Then the routing rule's picks: Standard = the best of all; Private = the best without Gemini (Transcribe only while
# the AWS AI opt-out is verified); Omnilingual 7B is picked only when 3+ points better than the best alternative.
# Chirp 3 is counted at Private here; "Private without Chirp 3" is the pick if it stays Standard only (README, Chirp 3).
# Reads full runs (with "hyp", as the hear_*.py scripts write them) or stripped ones (edit counts only, runs_extra/).
#   python3 -I score_extra.py languages_extra.json DATA RUNS results_extra.json [STRIP_TO]
# With STRIP_TO, also writes each run there with the transcripts replaced by character and edit counts.
import glob, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import lev, norm
LANGS, DATA, RUNS, OUT = sys.argv[1:5]; STRIP = sys.argv[5] if len(sys.argv) > 5 else None
L = {l["code"]: l for l in json.load(open(LANGS))["languages"] if l.get("data")}
NAME = {"azure": "Azure", "azurert": "Azure live", "mai": "MAI", "transcribe": "Transcribe", "omni7b": "Omnilingual 7B",
        "scribe": "Scribe v2", "gemini": "Gemini Transcribe", "chirp3": "Chirp 3"}
PRIVATE = {"azure", "azurert", "mai", "transcribe", "omni7b", "scribe", "chirp3"}  # never Gemini
OMNI_MARGIN = 3.0

def counted(d, ref):
    out = []
    for r in d["rows"]:
        if "hyp" in r:
            rn, hn = norm(ref[r["file"]]), norm(r["hyp"])
            r = {"file": r["file"], "ref_chars": len(rn), "edits": lev(rn, hn), "hyp_chars": len(hn),
                 "digits": bool(re.search(r"[0-9]", ref[r["file"]] + r["hyp"]))} | \
                {k: r[k] for k in ("s", "error", "cost") if k in r}
        out.append(r)
    return out

runs = {}
for p in sorted(glob.glob(os.path.join(RUNS, "*.json"))):
    system, code = os.path.basename(p)[:-5].split("_", 1)
    if code not in L: continue
    d = json.load(open(p)); l = L[code]
    full = any("hyp" in r for r in d["rows"])  # stripped runs (runs_extra/) need no DATA
    ref = {s["file"]: s["raw"] for s in json.load(open(os.path.join(DATA, l["data"], "set.json")))} if full else {}
    d["rows"] = counted(d, ref); runs[(code, system)] = d
    if STRIP:
        os.makedirs(STRIP, exist_ok=True)
        json.dump(d, open(os.path.join(STRIP, os.path.basename(p)), "w"), ensure_ascii=False, indent=0)

rate = lambda rows: round(100 * sum(r["edits"] for r in rows) / max(1, sum(r["ref_chars"] for r in rows)), 1)
common = {}
for (code, _), d in runs.items():
    ok = {r["file"] for r in d["rows"] if not r.get("error")}
    common[code] = common.get(code, ok) & ok
# These sets' references spell numbers out; a recogniser writing "70" for them is right but scores as wrong. So also:
# the common sentences where neither the reference nor any recogniser's text has a digit.
nodigit = {code: set(common[code]) for code in common}
for (code, _), d in runs.items():
    nodigit[code] -= {r["file"] for r in d["rows"] if r.get("digits")}
res = {}
for (code, system), d in sorted(runs.items()):
    own = [r for r in d["rows"] if not r.get("error")]; ok = [r for r in own if r["file"] in common[code]]
    nd = [r for r in ok if r["file"] in nodigit[code]]
    res.setdefault(code, {})[system] = {"cer": rate(ok), "sentences": len(ok), "cer_own": rate(own), "sentences_own": len(own),
        "cer_no_digits": rate(nd), "sentences_no_digits": len(nd),
        "errors": sum(1 for r in d["rows"] if r.get("error")), "empty": sum(1 for r in ok if r["hyp_chars"] == 0),
        "locale": d.get("locale")}

def pick(by, allowed):
    c = {s: v["cer"] for s, v in by.items() if s in allowed}
    if not c: return None, None
    alt = {s: v for s, v in c.items() if s != "omni7b"}
    if "omni7b" in c and (not alt or c["omni7b"] <= min(alt.values()) - OMNI_MARGIN): return "omni7b", c["omni7b"]
    if not alt: return None, None
    s = min(alt, key=alt.get); return s, alt[s]

for code, by in res.items():
    by["_picks"] = {"standard": pick(by, set(NAME)), "private": pick(by, PRIVATE),
                    "private_no_chirp3": pick(by, PRIVATE - {"chirp3"})}
json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1, sort_keys=True)

cols = ["azure", "azurert", "mai", "transcribe", "omni7b", "scribe", "gemini", "chirp3"]
print("| Set | Sentences | " + " | ".join(NAME[c] for c in cols) + " | Standard | Private | Private without Chirp 3 |\n|---|---:|" + "---:|" * len(cols) + "---|---|---|")
for code, l in L.items():
    by = res.get(code)
    if not by: continue
    sys_ = [s for s in by if not s.startswith("_")]
    best = min(by[s]["cer"] for s in sys_)
    cell = lambda s: "" if s not in by else ("**%.1f**" % by[s]["cer"] if by[s]["cer"] == best else "%.1f" % by[s]["cer"])
    pk = lambda t: "%s %.1f" % (NAME[by["_picks"][t][0]], by["_picks"][t][1]) if by["_picks"][t][0] else "none"
    n = by[sys_[0]]["sentences"]
    print(f"| {l['name']}{' (stand-in)' if 'PROVISIONAL' in l.get('dataset', '') else ''} | {n} | " +
          " | ".join(cell(s) for s in cols) + f" | {pk('standard')} | {pk('private')} | {pk('private_no_chirp3') if 'chirp3' in by else 'same'} |")
for key, title in (("cer_own", "sentences_own"), ("cer_no_digits", "sentences_no_digits")):
    print("\n| Set (%s) | " % key + " | ".join(NAME[c] for c in cols) + " |\n|---|" + "---:|" * len(cols))
    for code, l in L.items():
        by = res.get(code)
        if not by: continue
        print(f"| {l['name']} | " + " | ".join("" if s not in by else "%.1f (%d)" % (by[s][key], by[s][title]) for s in cols) + " |")
