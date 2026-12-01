# Scores the Chirp 3 pieces runs (pieces_chirp.py), Chirp 3 on whole sentences (hear_chirp.py's runs, the same
# sentences) and Transcribe streaming the whole clips (pieces_transcribe.py). Writes edit counts and timings only.
#   python3 -I pieces_score.py DATA CLIPS RUNS(off-repo: pieces/ and runs/) OUT.json
import glob, json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import lev, norm  # noqa: E402
DATA, CLIPS, RUNS, OUT = sys.argv[1:5]
CFG = {"km": "km_kh", "lo": "lo_la", "mn": "mn_mn"}
MID = 0.2  # Transcribe: a final ending within 0.2 s of a sentence's speech end covers it

def pct(xs):
    return {"p50": round(float(np.percentile(xs, 50)), 2), "p90": round(float(np.percentile(xs, 90)), 2), "n": len(xs)} if xs else None

def refs(code):
    return {s["file"]: s["raw"] for s in json.load(open(os.path.join(DATA, CFG[code], "set.json")))}

res = {}
for path in sorted(glob.glob(os.path.join(RUNS, "pieces", "pieces_*.json"))):
    d = json.load(open(path)); code, q = d["code"], d["end_quiet"]; ref = refs(code)
    meta = {c["clip"]: c for c in json.load(open(os.path.join(CLIPS, code, "clips.json")))["clips"]}
    edits = chars = n_pieces = n_sent = mid = runaway = errors = dropped = tail_lost = 0; unsent = speech = 0.0
    sent_wait, piece_wait, rtt, per_clip = [], [], [], []
    for c in d["clips"]:
        m = meta[c["clip"]]; ps = c["pieces"]; sents = m["sentences"]
        r = norm(" ".join(ref[s["file"]] for s in sents)); h = norm(" ".join(p.get("hyp", "") for p in ps))
        e = lev(r, h); edits += e; chars += len(r); per_clip.append({"clip": c["clip"], "ref_chars": len(r), "edits": e, "hyp_chars": len(h)})
        n_pieces += len(ps); n_sent += len(sents); dropped += len(c["dropped"])
        arrive, latest = [], 0.0
        for p in ps:
            errors += bool(p.get("error"))
            own = p["close"] + p.get("rtt", 0); latest = max(latest, own); arrive.append(latest)  # heard in order
            piece_wait.append(own - p["speech_end"]); rtt.append(p.get("rtt", 0))
            if len(p.get("hyp", "")) > 40 * (p["b"] - p["a"]) / 32000 + 60: runaway += 1
        for i, p in enumerate(ps[:-1]):  # cut mid-sentence: the next piece's speech starts inside the same sentence
            nxt = ps[i + 1]["speech_start"]
            if any(s["start_ms"] / 1000 <= p["speech_end"] and nxt < s["speech_end_ms"] / 1000 for s in sents
                   if p["speech_end"] <= s["end_ms"] / 1000): mid += 1
        for s in sents:  # the piece holding the sentence's speech end; none = its last words were never sent
            S, E = s["start_ms"] / 1000, s["speech_end_ms"] / 1000
            k = next((i for i, p in enumerate(ps) if p["a"] / 32000 < E <= p["b"] / 32000), None)
            if k is None: tail_lost += 1
            else: sent_wait.append(arrive[k] - E)
            span = max(E - S, 1e-9)  # how much of the sentence (start to speech end) no piece carried
            unsent += span - sum(max(0, min(E, p["b"] / 32000) - max(S, p["a"] / 32000)) for p in ps); speech += span
    res.setdefault(code, {})[f"chirp3_pieces_q{q}{d.get('tag', '')}"] = {
        "end_quiet_s": q / 10, "cer": round(100 * edits / chars, 1), "edits": edits, "ref_chars": chars,
        "sentences": n_sent, "clips": len(d["clips"]), "pieces": n_pieces, "pieces_per_sentence": round(n_pieces / n_sent, 2),
        "mid_sentence_cut_share": round(mid / max(n_pieces, 1), 2),
        "speech_not_sent_share": round(unsent / speech, 3), "sentences_end_not_sent": tail_lost, "dropped_under_0_3s": dropped, "runaway": runaway,
        "errors": errors, "sentence_end_to_text_s": pct(sent_wait), "piece_end_to_answer_s": pct(piece_wait),
        "request_s": pct(rtt), "audio_sent_s": round(sum((p["b"] - p["a"]) / 32000 for c in d["clips"] for p in c["pieces"]), 1),
        "billed_s": sum(int(np.ceil((p["b"] - p["a"]) / 32000)) for c in d["clips"] for p in c["pieces"]), "per_clip": per_clip}

for code in CFG:
    if not os.path.exists(os.path.join(CLIPS, code, "clips.json")): continue
    meta = json.load(open(os.path.join(CLIPS, code, "clips.json")))["clips"]; ref = refs(code)
    files = [s["file"] for c in meta for s in c["sentences"]]
    p = os.path.join(RUNS, "runs", f"chirp3_{code}.json")
    if os.path.exists(p):
        hyp = {r["file"]: r for r in json.load(open(p))["rows"]}
        e = sum(lev(norm(ref[f]), norm(hyp[f].get("hyp", ""))) for f in files); n = sum(len(norm(ref[f])) for f in files)
        res.setdefault(code, {})["chirp3_whole_sentence"] = {"cer": round(100 * e / n, 1), "edits": e, "ref_chars": n, "sentences": len(files),
                                              "errors": sum(1 for f in files if hyp[f].get("error"))}
    p = os.path.join(RUNS, "pieces", f"transcribe_{code}.json")
    if os.path.exists(p):
        d = json.load(open(p)); mm = {c["clip"]: c for c in meta}; edits = chars = 0; wait, per_clip = [], []
        for c in d["clips"]:
            sents = mm[c["clip"]]["sentences"]
            r = norm(" ".join(ref[s["file"]] for s in sents)); h = norm(" ".join(f["text"] for f in c["finals"]))
            e = lev(r, h); edits += e; chars += len(r); per_clip.append({"clip": c["clip"], "ref_chars": len(r), "edits": e, "hyp_chars": len(h)})
            for s in sents:
                E = s["speech_end_ms"] / 1000
                got = [f["arrived"] for f in c["finals"] if f["end"] >= E - MID]
                if got: wait.append(min(got) - E)
        res.setdefault(code, {})["transcribe_stream"] = {"locale": d["locale"], "cer": round(100 * edits / chars, 1), "edits": edits,
                                          "ref_chars": chars, "sentence_end_to_final_s": pct(wait), "errors": d.get("errors", 0),
                                          "per_clip": per_clip}
json.dump(res, open(OUT, "w"), indent=1, sort_keys=True)
for code, by in res.items():
    for k, v in by.items():
        if k.startswith("chirp3_pieces"):
            print(f"{code} {k:18} CER {v['cer']:5}  sent->text {v['sentence_end_to_text_s']['p50']}/{v['sentence_end_to_text_s']['p90']}"
                  f"  piece->ans {v['piece_end_to_answer_s']['p50']}/{v['piece_end_to_answer_s']['p90']}  req {v['request_s']['p50']}"
                  f"  pps {v['pieces_per_sentence']} unsent {v['speech_not_sent_share']} tail {v['sentences_end_not_sent']} mid {v['mid_sentence_cut_share']} drop {v['dropped_under_0_3s']} run {v['runaway']} err {v['errors']}")
        else:
            print(f"{code} {k:18} CER {v['cer']:5}", v.get("sentence_end_to_final_s", ""))
