# Two-person conversations from FLEURS (test split, CC-BY 4.0), one per person's microphone, as Talk hears them
# hands-free or in Pair: each person's stream is their own turns, with silence while the other person talks.
#
# Per English pair (en <-> es, fr, de, ko, vi, ar): CONV conversations. In each, the two people alternate; each has
# TURNS turns of 1-3 sentences and one longer monologue turn of 4 sentences, in a seeded random order. Sentences are
# FLEURS utterances (read Wikipedia sentences, ~9.6 s on average), trimmed of their silence (40 dB under the clip's
# peak, 80 ms kept) and levelled as a phone's mic would (speech RMS 0.05), one speaker gender per person. Pauses: between a turn's sentences 0.4-1.0 s, or 0.15-0.35 s
# (a run-on speaker) for 30% of them; between turns 0.6-1.4 s of the other person's silence plus their speech time.
#   python -I build_conversations.py FLEURS_DATA OUT [CONV]
# Writes OUT/<pair>_c<k>_<lang>.wav (16 kHz PCM16 mono) and OUT/manifest.json (turns, sentence spans in each
# stream, the FLEURS ids and texts). No audio or text from it is committed: only ids and scores.
import json, os, random, sys
import numpy as np, soundfile as sf

DATA, OUT = sys.argv[1:3]
CONV = int(sys.argv[3]) if len(sys.argv) > 3 else 2
FLEURS = {"en": "en_us", "es": "es_419", "fr": "fr_fr", "de": "de_de", "ko": "ko_kr", "vi": "vi_vn", "ar": "ar_eg"}
PAIRS = ["es", "fr", "de", "ko", "vi", "ar"]
TURNS = [1, 2, 3, 1, 2]
MONO = 4
SR = 16000
os.makedirs(OUT, exist_ok=True)


def trimmed(path):
    x, sr = sf.read(path, dtype="float32")
    assert sr == SR and x.ndim == 1
    frame = 160
    n = len(x) // frame
    rms = np.sqrt(np.mean(x[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms / (rms.max() + 1e-12))
    on = np.where(db > -40)[0]
    a, b = max(0, on[0] - 8), min(n, on[-1] + 9)
    y = x[a * frame: b * frame]
    # A phone's mic is levelled (AGC): every utterance at the same speech level, RMS 0.05 over its loud frames
    # (FLEURS' English clips are recorded ~30 dB quieter than the others), peaks kept under 0.95.
    loud = rms[a:b][db[a:b] > -30]
    gain = 0.05 / max(float(np.sqrt(np.mean(loud ** 2))), 1e-6)
    gain = min(gain, 0.95 / max(float(np.abs(y).max()), 1e-6))
    return y * gain


manifest = {"source": "FLEURS test (google/fleurs, CC-BY 4.0)", "conversations": []}
for x in PAIRS:
    used = {"en": set(), x: set()}
    for k in range(CONV):
        rng = random.Random(f"{x}-{k}")
        langs = ["en", x] if k % 2 == 0 else [x, "en"]  # who speaks first alternates
        plan = {}
        for who, lang in enumerate(langs):
            sizes = TURNS[:]
            rng.shuffle(sizes)
            sizes.insert(rng.randrange(1, len(sizes)), MONO)
            gender = rng.choice(["MALE", "FEMALE"])
            rows = json.load(open(os.path.join(DATA, FLEURS[lang], "set.json")))
            pool = [r for r in rows if r["id"] not in used[lang] and r["gender"] == gender]
            if len(pool) < sum(sizes):
                pool = [r for r in rows if r["id"] not in used[lang]]
            pick = rng.sample(pool, sum(sizes))
            used[lang] |= {r["id"] for r in pick}
            plan[lang] = (sizes, pick)
        # Interleave the turns: A1 B1 A2 B2 ...
        order = []
        for t in range(len(TURNS) + 1):
            for lang in langs:
                sizes, pick = plan[lang]
                start = sum(sizes[:t])
                order.append((lang, pick[start: start + sizes[t]], sizes[t] == MONO))
        streams = {lang: [] for lang in langs}
        clock = 0.0
        turns = []
        for ti, (lang, sents, mono) in enumerate(order):
            other = langs[1] if lang == langs[0] else langs[0]
            gap = rng.uniform(0.6, 1.4) if ti else 0.5
            clock += gap
            spans = []
            for si, s in enumerate(sents):
                if si:
                    clock += rng.uniform(0.15, 0.35) if rng.random() < 0.3 else rng.uniform(0.4, 1.0)
                audio = trimmed(os.path.join(DATA, FLEURS[lang], s["file"]))
                spans.append({"id": s["id"], "file": s["file"], "start": round(clock, 3), "end": round(clock + len(audio) / SR, 3), "text": s["raw"]})
                streams[lang].append((clock, audio))
                clock += len(audio) / SR
            turns.append({"turn": ti, "lang": lang, "to": other, "monologue": mono, "sentences": spans})
        total = clock + 3.0
        files = {}
        for lang in langs:
            buf = np.zeros(int(total * SR), dtype=np.float32)
            for at, audio in streams[lang]:
                i = int(round(at * SR))
                buf[i: i + len(audio)] += audio
            name = f"en-{x}_c{k}_{lang}.wav"
            sf.write(os.path.join(OUT, name), np.clip(buf, -1, 1), SR, subtype="PCM_16")
            files[lang] = name
        manifest["conversations"].append({"id": f"en-{x}_c{k}", "pair": ["en", x], "files": files, "seconds": round(total, 1), "turns": turns})
        print(f"en-{x}_c{k}: {len(turns)} turns, {sum(len(t['sentences']) for t in turns)} sentences, {total:.0f} s")
json.dump(manifest, open(os.path.join(OUT, "manifest.json"), "w"), ensure_ascii=False, indent=1)
