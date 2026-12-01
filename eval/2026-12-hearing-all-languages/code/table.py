# The README's tables from results.json: every language on its production hearer, then the second pass.
import json, sys
L = {l["code"]: l for l in json.load(open(sys.argv[1]))["languages"]}; R = json.load(open(sys.argv[2]))
H = lambda c: {"omni-7b": "omni7b"}.get(L[c]["hear"]["standard"], L[c]["hear"]["standard"])
NAME = {"azure": "Azure", "mai": "MAI", "omni7b": "Omnilingual 7B", "omni300m": "Omnilingual 300M", "azurert": "Azure live",
        "scribe": "Scribe v2", "gemini": "Gemini Transcribe", "transcribe": "Transcribe", "live7b": "Omnilingual 7B, live service"}
rows = sorted(((R[c].get(H(c), {}).get("cer"), c) for c in R if c in L), key=lambda t: -(t[0] if t[0] is not None else 99))
print("| Language | Heard by (Pair, Standard) | Characters wrong | Sentences |\n|---|---|---:|---:|")
for v, c in rows:
    h = H(c); r = R[c].get(h)
    if r: print(f"| {L[c]['name']} | {NAME.get(h, h)} | {'**%.1f%%**' % v if v >= 10 else '%.1f%%' % v} | {r['sentences']} |")
    elif c == "yue": print(f"| {L[c]['name']} | test routes only (Azure: {R[c]['azure']['cer']:.1f}%) | n/a | |")
    else: print(f"| {L[c]['name']} | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |")
cols = ["azure", "azurert", "mai", "transcribe", "omni7b", "live7b", "omni300m", "scribe", "gemini"]
print("\n| Language | " + " | ".join(NAME[c] for c in cols) + " |\n|---|" + "---:|" * len(cols))
for v, c in rows:
    if len(R[c]) < 3: continue
    best = min(x["cer"] for x in R[c].values())
    cell = lambda s: "" if s not in R[c] else ("**%.1f**" % R[c][s]["cer"] if R[c][s]["cer"] == best else "%.1f" % R[c][s]["cer"])
    print(f"| {L[c]['name']} | " + " | ".join(cell(s) for s in cols) + " |")
