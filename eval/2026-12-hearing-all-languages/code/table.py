# The README's tables from results.json: every language on its production hearer, then the second pass.
import json, sys
L = {l["code"]: l for l in json.load(open(sys.argv[1]))["languages"]}; R = json.load(open(sys.argv[2]))
H = lambda c: {"omni-7b": "omni7b"}.get(L[c]["hear"]["standard"], L[c]["hear"]["standard"])
NAME = {"azure": "Azure", "mai": "MAI", "omni7b": "Omnilingual 7B", "omni300m": "Omnilingual 300M", "azurert": "Azure live",
        "scribe": "Scribe v2", "gemini": "Gemini Transcribe", "transcribe": "Transcribe", "live7b": "Omnilingual 7B, live service", "chirp3": "Chirp 3"}
rows = sorted(((R[c].get(H(c), {}).get("cer"), c) for c in R if c in L), key=lambda t: -(t[0] if t[0] is not None else 99))
print("| Language | Heard by (Pair, Standard) | Characters wrong | Sentences |\n|---|---|---:|---:|")
for v, c in rows:
    h = H(c); r = R[c].get(h)
    if r: print(f"| {L[c]['name']} | {NAME.get(h, h)} | {'**%.1f%%**' % v if v >= 10 else '%.1f%%' % v} | {r['sentences']} |")
    elif c == "yue": print(f"| {L[c]['name']} | test routes only (Azure: {R[c]['azure']['cer']:.1f}%) | n/a | |")
    else: print(f"| {L[c]['name']} | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |")
cols = ["azure", "azurert", "mai", "transcribe", "omni7b", "live7b", "omni300m", "scribe", "gemini", "chirp3"]
print("\n| Language | " + " | ".join(NAME[c] for c in cols) + " |\n|---|" + "---:|" * len(cols))
for v, c in rows:
    if len(R[c]) < 3: continue
    best = min(x["cer"] for x in R[c].values())
    cell = lambda s: "" if s not in R[c] else ("**%.1f**" % R[c][s]["cer"] if R[c][s]["cer"] == best else "%.1f" % R[c][s]["cer"])
    print(f"| {L[c]['name']} | " + " | ".join(cell(s) for s in cols) + " |")
# Chirp 3, one sentence per sync request, against the best other recogniser measured; on Chirp's own sentences too
# where the common set is smaller (another recogniser skipped some).
print("\n| Language | Chirp 3 | Best other measured | Chirp 3, all its sentences |\n|---|---:|---|---:|")
for v, c in rows:
    if "chirp3" not in R[c]: continue
    ch = R[c]["chirp3"]; o = min(((x["cer"], s) for s, x in R[c].items() if s != "chirp3"), default=None)
    own = "%.1f (n=%d)" % (ch["cer_own"], ch["sentences_own"]) if "cer_own" in ch else "same set (n=%d)" % ch["sentences"]
    print(f"| {L[c]['name']} | {ch['cer']:.1f} | {NAME.get(o[1], o[1])} {o[0]:.1f} | {own} |")
