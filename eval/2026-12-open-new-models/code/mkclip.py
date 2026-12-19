# One clip per language from the first 10 FLEURS clips (fetch.py's set), 1.5 s of silence between sentences and
# 1 s at each end; writes OUT/<lang>.wav (16 kHz PCM16) and OUT/<lang>.txt.json (the sentences' FLEURS text).
#   python3 -I mkclip.py CLIPS OUT lang ...
import json, os, sys, wave
import numpy as np
import soundfile as sf  # FLEURS wavs are 32-bit float
CLIPS, OUT, LANGS = sys.argv[1], sys.argv[2], sys.argv[3:]
gap = np.zeros(int(1.5 * 16000), np.int16); edge = np.zeros(16000, np.int16)
for lang in LANGS:
    rows = json.load(open(os.path.join(CLIPS, lang, "set.json")))[:10]
    parts = [edge]
    for r in rows:
        x, rate = sf.read(os.path.join(CLIPS, lang, r["file"]), dtype="float32")
        assert rate == 16000 and x.ndim == 1
        parts += [(np.clip(x, -1, 1) * 32767).astype(np.int16), gap]
    parts[-1] = edge
    with wave.open(os.path.join(OUT, f"{lang}.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(np.concatenate(parts).tobytes())
    json.dump([r["raw"] for r in rows], open(os.path.join(OUT, f"{lang}.txt.json"), "w"), ensure_ascii=False)
    print(lang, sum(len(p) for p in parts) / 16000, "s")
