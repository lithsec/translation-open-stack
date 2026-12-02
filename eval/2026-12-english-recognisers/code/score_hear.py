# English hearing per recogniser, scored exactly as #115's score_en.py (eval/2026-12-talk-translators-english-heard,
# PR #115): CER with cer.py (NFC, lower case, spaces and punctuation removed), WER (NFC, lower case, punctuation and
# symbols removed, split on spaces), against the FLEURS English transcript (`raw`), pooled over the 449 unique sentences,
# over the 6,929 direction-sentences and per language. Plus, per recogniser against Azure, the paired per-sentence WER
# difference (95% CI: 2,000 bootstrap resamples of sentences, pooled errors / pooled words), how many sentences each
# hears better or worse, timing and cost per hour of audio.
#   python3 -I score_hear.py AUDIO_DIR/set.json ITEMS113_JSON OUT.json azure=HEARD.json mai=HEARD.json ...
# Azure's file is #115's heard_en.json (rows with `s` = request to response); the streaming ones are hear_stream.py's.
import json, os, random, statistics, sys, unicodedata
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import norm, lev
SET, ITEMS, OUT = sys.argv[1:4]
SYS = dict(a.split("=", 1) for a in sys.argv[4:])
# $ per hour of audio (lithos-server src/prices.ts, main 766c1d1: mai $0.54, soniox-rt $0.12 per hour of stream time;
# Azure fast transcription $0.36, the Azure retail price #107 used).
PRICE = {"azure": 0.36, "mai": 0.54, "soniox": 0.12, "sonioxhint": 0.12}
NAME = {"azure": "Azure fast transcription, en-US", "mai": "MAI-Transcribe-2-Streaming, en-US",
        "soniox": "Soniox stt-rt-v6, Talk's start message (no language hint)", "sonioxhint": "Soniox stt-rt-v6, language hint en"}
ref = {int(s["id"]): s["raw"] for s in json.load(open(SET))}
items = json.load(open(ITEMS))
uses = [i for v in items.values() for i in v["ids"]]

def words(s):
    s = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in unicodedata.normalize("NFC", s).lower())
    return s.split()

def q(xs, p):
    xs = sorted(xs); return round(xs[min(len(xs) - 1, int(p * len(xs)))], 2)

out = {"recognisers": {}}
per_all = {}
for name, path in SYS.items():
    hyp = {r["id"]: r for r in json.load(open(path))["rows"]}
    assert set(hyp) == set(ref), name
    per = {i: (lev(norm(ref[i]), norm(hyp[i]["hyp"])), len(norm(ref[i])), lev(words(ref[i]), words(hyp[i]["hyp"])), len(words(ref[i]))) for i in ref}
    per_all[name] = per
    def pool(ids):
        ce = sum(per[i][0] for i in ids); cn = sum(per[i][1] for i in ids); we = sum(per[i][2] for i in ids); wn = sum(per[i][3] for i in ids)
        return {"sentences": len(ids), "cer": round(100 * ce / cn, 2), "wer": round(100 * we / wn, 2), "exact": sum(1 for i in ids if per[i][2] == 0)}
    rows = list(hyp.values())
    audio_h = sum(r.get("audio_ms") or 0 for r in rows) / 3.6e6
    if name == "azure":
        timing = {"measure": "request (whole recording uploaded) to response, s", "median": q([r["s"] for r in rows if "s" in r], .5),
                  "p90": q([r["s"] for r in rows if "s" in r], .9)}
    else:
        a = [r["after_audio_s"] for r in rows if "after_audio_s" in r]; d = [r["done_s"] for r in rows if "done_s" in r]
        timing = {"measure": "streamed at real time; last final text, and end of stream, after the last audio chunk, s "
                             "(negative: final before the recording's trailing silence ended)",
                  "last_final_median": q(a, .5), "last_final_p90": q(a, .9), "stream_end_median": q(d, .5), "stream_end_p90": q(d, .9)}
    langs = {}
    for r in rows:
        for k, v in (r.get("langs") or {}).items():
            langs[k] = langs.get(k, 0) + v
    out["recognisers"][name] = {
        "recogniser": NAME.get(name, name), "unique": pool(sorted(ref)), "direction_sentences": pool(uses),
        "errors": sum(1 for r in rows if r.get("error")), "empty": sum(1 for r in rows if not r["hyp"].strip()),
        "audio_seconds": round(audio_h * 3600, 1), "usd_per_audio_hour": PRICE.get(name), "usd_this_run": round(audio_h * PRICE.get(name, 0), 3),
        "timing": timing, **({"soniox_token_languages": langs} if langs else {}),
        "by_language": {l: pool(v["ids"]) for l, v in items.items()},
        "by_sentence": {str(i): {"cer": round(100 * per[i][0] / max(per[i][1], 1), 1), "wer": round(100 * per[i][2] / max(per[i][3], 1), 1)} for i in sorted(ref)}}

if "azure" in per_all:
    A = per_all["azure"]; ids = sorted(ref)
    for name, per in per_all.items():
        if name == "azure":
            continue
        rnd = random.Random(f"wer|{name}"); diffs = []
        for _ in range(2000):
            s = [ids[rnd.randrange(len(ids))] for _ in ids]
            wn = sum(per[i][3] for i in s)
            diffs.append(100 * (sum(per[i][2] for i in s) - sum(A[i][2] for i in s)) / wn)
        diffs.sort()
        out["recognisers"][name]["vs_azure"] = {
            "wer_diff": round(out["recognisers"][name]["unique"]["wer"] - out["recognisers"]["azure"]["unique"]["wer"], 2),
            "wer_diff_ci95": [round(diffs[50], 2), round(diffs[1949], 2)],
            "sentences_fewer_word_errors": sum(1 for i in ids if per[i][2] < A[i][2]),
            "sentences_more_word_errors": sum(1 for i in ids if per[i][2] > A[i][2]),
            "sentences_same": sum(1 for i in ids if per[i][2] == A[i][2])}
json.dump(out, open(OUT, "w"), indent=1)
for n, r in out["recognisers"].items():
    print(n, r["unique"], r["errors"], "errors", r["empty"], "empty", r["timing"], r.get("vs_azure"))
