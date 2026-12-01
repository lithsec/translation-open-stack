# MAI-Transcribe-2-Streaming (Speech SDK 1.52.0, speech_config.model; East US 2, $0.54/h), the recogniser Pair and Talk
# pin to a speaker of one of its languages, pinned to the language's locale. Each FLEURS sentence is one recognition,
# its audio pushed as fast as the SDK takes it (not at real time: this measures what it hears, not when), the finals
# joined. Three at a time at most.
#   AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=eastus2 python -I hear_mai.py languages.json DATA OUT [code...]
import concurrent.futures as cf, json, os, sys, threading, time
import numpy as np, soundfile as sf
import azure.cognitiveservices.speech as speechsdk
KEY, REGION = os.environ["AZURE_SPEECH_KEY"].strip(), os.environ["AZURE_SPEECH_REGION"].strip()
LANGS, DATA, OUT = sys.argv[1:4]
ONLY = set(sys.argv[4:])
SYSTEM = os.environ.get("SYSTEM", "mai")

def hear(path, locale):
    # FLEURS stores 16 kHz mono float32 WAV; scaled to PCM16 as is (no gain), as Azure's file API reads it.
    x, sr = sf.read(path, dtype="float32")
    assert sr == 16000 and x.ndim == 1, path
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    for attempt in range(4):
        cfg = speechsdk.SpeechConfig(subscription=KEY, region=REGION)
        if SYSTEM == "mai": cfg.model = "mai-transcribe-2-streaming"
        cfg.speech_recognition_language = locale
        push = speechsdk.audio.PushAudioInputStream()
        rec = speechsdk.SpeechRecognizer(speech_config=cfg, audio_config=speechsdk.audio.AudioConfig(stream=push))
        finals, err, done = [], [], threading.Event()
        rec.recognized.connect(lambda e: finals.append(e.result.text) if e.result.reason == speechsdk.ResultReason.RecognizedSpeech and e.result.text else None)
        def canceled(e):
            d = e.cancellation_details
            if d.reason == speechsdk.CancellationReason.Error: err.append(f"{d.code}: {d.error_details}"[:300])
            done.set()
        rec.canceled.connect(canceled); rec.session_stopped.connect(lambda e: done.set())
        t = time.time(); rec.start_continuous_recognition()
        for off in range(0, len(pcm), 32000): push.write(pcm[off:off + 32000])
        push.close(); done.wait(120); rec.stop_continuous_recognition()
        if not err: return {"hyp": " ".join(finals), "s": round(time.time() - t, 2), "audio_ms": len(pcm) // 32}
        time.sleep(2 ** attempt)
    return {"hyp": " ".join(finals), "error": err[0]}

os.makedirs(OUT, exist_ok=True)
ex = cf.ThreadPoolExecutor(3)
for l in json.load(open(LANGS))["languages"]:
    if ONLY and l["code"] not in ONLY: continue
    if not ONLY and l["hear"]["standard"] != "mai": continue
    out = os.path.join(OUT, f"{SYSTEM}_{l['code']}.json")
    if os.path.exists(out): continue
    sset = json.load(open(os.path.join(DATA, l["fleurs"], "set.json")))
    rows = list(ex.map(lambda s: {"file": s["file"], **hear(os.path.join(DATA, l["fleurs"], s["file"]), l["azure"])}, sset))
    json.dump({"code": l["code"], "locale": l["azure"], "system": SYSTEM, "rows": rows}, open(out, "w"), ensure_ascii=False, indent=1)
    print(l["code"], l["azure"], len(rows), sum(1 for r in rows if r.get("error")), "errors", flush=True)
