# Each person's stream heard as Talk hears one direction with its own hub (hands-free Talk, Pair): Azure standard
# streaming (Lithos-Speech, eastus) or MAI-Transcribe-2-Streaming (Lithos-Speech-eus2) pinned to the speaker's locale,
# whichever the server's automatic plan names for the speaker (en, de: Azure; es, fr, ko, vi, ar: MAI). Talk's settings
# (AzureStreamHub): Time segmentation at the language's silence (en/es/de/ar 300 ms, fr 500, ko/vi 450), forced cut at
# 20 s, and Talk's mic gate: 100 ms chunks at real time, only speech sent (0.5 s pre-roll, 1 s hangover; a chunk is
# speech above max(0.012, 2.5 x the noise floor)). Every partial and final is kept with its arrival time (ms since the
# stream's first chunk, the stream clock) and its offset and duration (Azure's audio clock: only the chunks sent).
#   AZURE_KEY=... AZURE_MAI_KEY=... python -I capture.py AUDIO OUT [conversation...]
# Three streams at a time per resource.
import concurrent.futures as cf, json, os, sys, threading, time
import numpy as np, soundfile as sf
import azure.cognitiveservices.speech as speechsdk

AUDIO, OUT = sys.argv[1:3]
ONLY = set(sys.argv[3:])
LOCALE = {"en": "en-US", "es": "es-MX", "fr": "fr-FR", "de": "de-DE", "ko": "ko-KR", "vi": "vi-VN", "ar": "ar-SA"}
SILENCE = {"en": 300, "es": 300, "fr": 500, "de": 300, "ko": 450, "vi": 450, "ar": 300}
MAI = {"es", "fr", "ko", "vi", "ar"}
os.makedirs(OUT, exist_ok=True)


def gate(pcm16):
    """Talk's mic gate: which 100 ms chunks are sent (AzureStreamHub prerollChunks 5, hangoverChunks 10)."""
    x = pcm16.astype(np.float32) / 32768
    n = len(x) // 1600
    rms = np.sqrt(np.mean(x[: n * 1600].reshape(n, 1600) ** 2, axis=1))
    send = np.zeros(n, bool)
    floor, open_, quiet = 0.0, False, 0
    for k in range(n):
        if not open_:
            floor = floor * 0.95 + rms[k] * 0.05
        if rms[k] > max(0.012, floor * 2.5):
            if not open_:
                send[max(0, k - 5): k] = True
            open_, quiet = True, 0
        elif open_:
            quiet += 1
            if quiet > 10:
                open_, quiet = False, 0
        send[k] = send[k] or open_
    return send


def stream(name, lang):
    pcm = (sf.read(os.path.join(AUDIO, name), dtype="int16")[0])
    send = gate(pcm)
    mai = lang in MAI
    cfg = speechsdk.SpeechConfig(subscription=os.environ["AZURE_MAI_KEY" if mai else "AZURE_KEY"].strip(), region="eastus2" if mai else "eastus")
    if mai:
        cfg.model = "mai-transcribe-2-streaming"
    cfg.speech_recognition_language = LOCALE[lang]
    cfg.set_property(speechsdk.PropertyId.Speech_SegmentationStrategy, "Time")
    cfg.set_property(speechsdk.PropertyId.Speech_SegmentationSilenceTimeoutMs, str(SILENCE[lang]))
    cfg.set_property(speechsdk.PropertyId.Speech_SegmentationMaximumTimeMs, "20000")
    push = speechsdk.audio.PushAudioInputStream()
    rec = speechsdk.SpeechRecognizer(speech_config=cfg, audio_config=speechsdk.audio.AudioConfig(stream=push))
    events, err, done = [], [], threading.Event()
    t0 = [0.0]
    sent_ms = [0]

    def ev(partial):
        def f(e):
            r = e.result
            if partial or (r.reason == speechsdk.ResultReason.RecognizedSpeech and r.text):
                events.append({"at": round((time.time() - t0[0]) * 1000), "partial": partial, "text": r.text,
                               "offset": r.offset, "duration": r.duration, "sentMs": sent_ms[0]})
        return f

    def canceled(e):
        d = e.cancellation_details
        if d.reason == speechsdk.CancellationReason.Error:
            err.append(f"{d.code}: {d.error_details}"[:300])
        done.set()

    rec.recognizing.connect(ev(True))
    rec.recognized.connect(ev(False))
    rec.canceled.connect(canceled)
    rec.session_stopped.connect(lambda e: done.set())
    rec.start_continuous_recognition()
    # The stream clock's ms for each chunk sent: Azure's offsets count only these.
    sent_at = []
    t0[0] = time.time()
    for k in range(len(send)):
        wait = t0[0] + k * 0.1 - time.time()
        if wait > 0:
            time.sleep(wait)
        if err:
            break
        if send[k]:
            push.write(pcm[k * 1600:(k + 1) * 1600].tobytes())
            sent_at.append(k * 100)
            sent_ms[0] += 100
    time.sleep(3)
    push.close()
    done.wait(20)
    rec.stop_continuous_recognition()
    return {"name": name, "lang": lang, "recogniser": "mai" if mai else "azure", "silenceMs": SILENCE[lang],
            "sentAt": sent_at, "events": events, "error": err[0] if err else ""}


man = json.load(open(os.path.join(AUDIO, "manifest.json")))
jobs = [(c["files"][lang], lang) for c in man["conversations"] if not ONLY or c["id"] in ONLY for lang in c["pair"]]
jobs = [j for j in jobs if not os.path.exists(os.path.join(OUT, j[0].replace(".wav", ".json")))]
pools = {"mai": cf.ThreadPoolExecutor(3), "azure": cf.ThreadPoolExecutor(3)}


def run(job):
    for attempt in range(3):
        r = stream(*job)
        if not r["error"]:
            break
        print(job[0], "error", r["error"], flush=True)
        time.sleep(5)
    json.dump(r, open(os.path.join(OUT, job[0].replace(".wav", ".json")), "w"), ensure_ascii=False)
    fin = [e for e in r["events"] if not e["partial"]]
    print(f"{job[0]} {r['recogniser']}: {len(fin)} finals, {len(r['events']) - len(fin)} partials {r['error']}", flush=True)


futs = [pools["mai" if lang in MAI else "azure"].submit(run, (n, lang)) for n, lang in jobs]
for f in futs:
    f.result()
