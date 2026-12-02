# What each variant sends to the translator, and when its text is ready to send (the simulated clock: a piece's
# text arrives at its close plus its measured Chirp round trip, in order).
#  - A, B, C*, D*: each heard piece is a unit.
#  - E: the 0.4 s pieces' text is held until it ends a sentence (Khmer khan ។ or ៕, or ? !), until the held audio
#    reaches HOLD_S (6 s), or until the speaker pauses as long as A's turn end (0.9 s of quiet: the piece closed
#    0.4 s after its speech, and the next hasn't opened 0.5 s later), or the clip ends; then the joined text is one unit.
#  - E2: E's groups, their pieces' audio joined and heard again (WORK/heard/<lang>_E2.json, from groups/<lang>_E2.json
#    written here first); the unit is ready at the flush plus that request's round trip.
# Also counts how often Chirp writes a khan, and how often a khan-ending piece really ends a sentence.
#   python3 -I units.py CLIPS_DIR WORK LANG VARIANT...      (E2 needs E heard first; run once to write the groups)
import json, os, sys
clips_dir, work, lang = sys.argv[1:4]
HOLD_S, PAUSE_S = 6.0, 0.5
ENDS = ("។", "៕", "?", "!", "？", "！")
meta = {c["clip"]: c for c in json.load(open(os.path.join(clips_dir, lang, "clips.json")))["clips"]}
os.makedirs(os.path.join(work, "units"), exist_ok=True); os.makedirs(os.path.join(work, "groups"), exist_ok=True)

def heard_times(ps):
    t, out = 0.0, []
    for p in ps: t = max(t, p["close"] + p.get("rtt", 0)); out.append(t)
    return out

def e_groups(d):
    """Per clip: [(piece indices, flush time)]."""
    res = {}
    for c in d["clips"]:
        ps = c["pieces"]; ht = heard_times(ps); gs, cur, held = [], [], 0.0
        for i, p in enumerate(ps):
            cur.append(i); held += (p["b"] - p["a"]) / 32000
            text = " ".join(ps[j].get("hyp", "") for j in cur).strip()
            nxt = ps[i + 1]["speech_start"] if i + 1 < len(ps) else None
            when = None
            if text.endswith(ENDS) or held >= HOLD_S or nxt is None: when = ht[i]
            elif nxt > p["close"] + PAUSE_S: when = max(ht[i], p["close"] + PAUSE_S)
            if when is not None: gs.append((cur, when)); cur, held = [], 0.0
        res[c["clip"]] = gs
    return res

stats = {}
for v in sys.argv[4:]:
    base = "E" if v == "E2" else v
    d = json.load(open(os.path.join(work, "heard", f"{lang}_{base}.json")))
    out = {"rules": v, "clips": []}
    if base != "E":
        for c in d["clips"]:
            ps = c["pieces"]; ht = heard_times(ps)
            out["clips"].append({"clip": c["clip"], "pieces": [{"hyp": p.get("hyp", ""), "ranges": [[p["a"], p["b"]]],
                                 "ready": ht[i], "close": p["close"]} for i, p in enumerate(ps)]})
    else:
        G = e_groups(d)
        if v == "E2":
            hp = os.path.join(work, "heard", f"{lang}_E2.json")
            if not os.path.exists(hp):
                g2 = {"rules": "E2", "clips": [{"clip": c["clip"], "pieces": [{"ranges": [[c["pieces"][j]["a"], c["pieces"][j]["b"]] for j in idx], "flush": w}
                       for idx, w in G[c["clip"]]]} for c in d["clips"]]}
                json.dump(g2, open(os.path.join(work, "groups", f"{lang}_E2.json"), "w"))
                print(lang, "E2: groups written; hear them (hear_chirp.py ... E2), then run units.py again"); continue
            h2 = {c["clip"]: c["pieces"] for c in json.load(open(hp))["clips"]}
        for c in d["clips"]:
            ps = c["pieces"]; units = []
            for k, (idx, w) in enumerate(G[c["clip"]]):
                u = {"ranges": [[ps[j]["a"], ps[j]["b"]] for j in idx], "close": ps[idx[-1]]["close"], "flush": w, "n_pieces": len(idx)}
                if v == "E":
                    u.update(hyp=" ".join(ps[j].get("hyp", "") for j in idx).strip(), ready=w)
                else:
                    r = h2[c["clip"]][k]; assert r["ranges"] == u["ranges"]
                    u.update(hyp=r.get("hyp", ""), ready=w + r.get("rtt", 0), rehear_rtt=r.get("rtt", 0))
                units.append(u)
            for k in range(1, len(units)): units[k]["ready"] = max(units[k]["ready"], units[k - 1]["ready"])
            out["clips"].append({"clip": c["clip"], "pieces": units})
        # How often Chirp writes a sentence end, and whether a khan-ending piece ends a real sentence.
        n = endk = anyk = true_end = 0
        for c in d["clips"]:
            sents = meta[c["clip"]]["sentences"]
            for p in c["pieces"]:
                h = p.get("hyp", "").strip()
                if not h: continue
                n += 1; anyk += ("។" in h or "៕" in h)
                if h.endswith(ENDS):
                    endk += 1
                    true_end += any(abs(p["speech_end"] - s["speech_end_ms"] / 1000) <= 0.5 for s in sents)
        heardA = os.path.join(work, "heard", f"{lang}_A.json")
        khanA = sum(p.get("hyp", "").count("។") + p.get("hyp", "").count("៕") for c in json.load(open(heardA))["clips"] for p in c["pieces"]) if os.path.exists(heardA) else None
        groups = [len(idx) for g in G.values() for idx, _ in g]
        stats[v] = {"pieces_with_text": n, "piece_ends_with_mark": endk, "piece_has_khan": anyk,
                    "mark_ending_piece_at_real_sentence_end": true_end, "khan_in_A_text": khanA,
                    "sentences": sum(len(m["sentences"]) for m in meta.values()), "groups": len(groups),
                    "pieces_per_group_mean": round(sum(groups) / len(groups), 2)}
        print(lang, v, stats[v])
    json.dump(out, open(os.path.join(work, "units", f"{lang}_{v}.json"), "w"), ensure_ascii=False)
    print(lang, v, sum(len(c["pieces"]) for c in out["clips"]), "units", flush=True)
if stats: json.dump(stats, open(os.path.join(work, f"khan_{lang}.json"), "w"), indent=1)
