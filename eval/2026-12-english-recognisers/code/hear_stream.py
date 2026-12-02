# The FLEURS English recordings of #115 (449 sentences), heard by a streaming recogniser, one stream per sentence (a
# Talk turn), the audio sent at real time in 100 ms chunks of 16 kHz PCM16 (FLEURS float32 scaled as is, no gain),
# three streams at a time at most (evals share production's limits; CONC lowers it).
#   SYSTEM=mai         MAI-Transcribe-2-Streaming, Speech SDK 1.52.0 (speech_config.model "mai-transcribe-2-streaming"),
#                      pinned to en-US as Talk pins MAI to the speaker (../../2026-12-hearing-all-languages hear_mai.py's
#                      call, PR #107, with real-time pacing). After the last chunk the stream is closed; finals joined.
#   SYSTEM=soniox      Soniox stt-rt-v6 with the start message Talk's app sends (lithos-translate-app main,
#                      LithosSpike/SonioxStreamHub.swift: language identification and speaker labels on, endpoint
#                      detection, max_endpoint_delay_ms 1500, no translation (an English speaker's own transcript),
#                      NO language hints), as lithos-server's relay passes it on.
#   SYSTEM=sonioxhint  the same plus language_hints ["en"] (what the owner asked for; production sends no hint).
#                      Soniox: after the audio, 1 s of silence and the end of audio (../../2026-11-talk-soniox/soniox_s2s.py);
#                      the hypothesis is every final original token joined, <end>/<fin> dropped.
# Timing per sentence: `after_audio_s` = from the last audio chunk sent to the last final text received (what a
# listener waits after the speaker stops), `done_s` = to the end of the stream (Soniox `finished`, SDK session stopped).
#   AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=eastus2 SYSTEM=mai python -I hear_stream.py AUDIO_DIR OUT.json
#   SONIOX_API_KEY=... SYSTEM=soniox|sonioxhint python -I hear_stream.py AUDIO_DIR OUT.json
# Writes OUT.json {system, locale, rows: [{id, file, hyp, after_audio_s, done_s, audio_ms[, langs][, error]}]} (off-repo).
import asyncio, concurrent.futures as cf, json, os, sys, threading, time
import numpy as np, soundfile as sf

SYSTEM = os.environ["SYSTEM"]
CONC = min(3, int(os.environ.get("CONC", "3")))
AUDIO, OUT = sys.argv[1:3]
CHUNK = 3200  # 100 ms


def pcm_of(path):
    x, sr = sf.read(path, dtype="float32")
    assert sr == 16000 and x.ndim == 1, path
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def hear_mai(pcm):
    import azure.cognitiveservices.speech as speechsdk
    key, region = os.environ["AZURE_SPEECH_KEY"].strip(), os.environ["AZURE_SPEECH_REGION"].strip()
    for attempt in range(4):
        cfg = speechsdk.SpeechConfig(subscription=key, region=region)
        cfg.model = "mai-transcribe-2-streaming"
        cfg.speech_recognition_language = "en-US"
        push = speechsdk.audio.PushAudioInputStream()
        rec = speechsdk.SpeechRecognizer(speech_config=cfg, audio_config=speechsdk.audio.AudioConfig(stream=push))
        finals, err, done, last = [], [], threading.Event(), [None]

        def recognized(e):
            if e.result.reason == speechsdk.ResultReason.RecognizedSpeech and e.result.text:
                finals.append(e.result.text); last[0] = time.time()

        def canceled(e):
            d = e.cancellation_details
            if d.reason == speechsdk.CancellationReason.Error: err.append(f"{d.code}: {d.error_details}"[:300])
            done.set()
        rec.recognized.connect(recognized); rec.canceled.connect(canceled); rec.session_stopped.connect(lambda e: done.set())
        rec.start_continuous_recognition()
        t0 = time.time()
        for off in range(0, len(pcm), CHUNK):
            push.write(pcm[off:off + CHUNK])
            time.sleep(max(0, t0 + (off + CHUNK) / 32000 - time.time()))
        t_end = time.time(); push.close(); done.wait(120); t_done = time.time(); rec.stop_continuous_recognition()
        if not err:
            return {"hyp": " ".join(finals), "after_audio_s": round((last[0] or t_end) - t_end, 3),
                    "done_s": round(t_done - t_end, 3), "audio_ms": len(pcm) // 32}
        time.sleep(2 ** attempt)
    return {"hyp": "", "error": err[0]}


async def soniox_one(pcm):
    import websockets
    start = {"model": "stt-rt-v6", "audio_format": "pcm_s16le", "sample_rate": 16000, "num_channels": 1,
             "enable_language_identification": True, "enable_speaker_diarization": True,
             "enable_endpoint_detection": True, "max_endpoint_delay_ms": 1500}
    if SYSTEM == "sonioxhint":
        start["language_hints"] = ["en"]
    text, langs, t_end, last = [], {}, [None], [None]
    async with websockets.connect("wss://stt-rt.soniox.com/transcribe-websocket", max_size=1 << 22, open_timeout=30,
                                  additional_headers={"Authorization": f"Bearer {os.environ['SONIOX_API_KEY'].strip()}"}) as ws:
        await ws.send(json.dumps(start))

        async def send():
            t0 = time.time()
            for off in range(0, len(pcm), CHUNK):
                await ws.send(pcm[off:off + CHUNK])
                await asyncio.sleep(max(0, t0 + (off + CHUNK) / 32000 - time.time()))
            t_end[0] = time.time()
            await ws.send(b"\0" * 32000)
            await ws.send("")
        sender = asyncio.create_task(send())
        try:
            async for raw in ws:
                m = json.loads(raw)
                if m.get("error_code") or m.get("error_message"):
                    raise RuntimeError(f"{m.get('error_code')}: {str(m.get('error_message'))[:200]}")
                for k in m.get("tokens") or []:
                    t = k.get("text", "")
                    if not k.get("is_final") or not t or t in ("<end>", "<fin>") or k.get("translation_status") == "translation":
                        continue
                    text.append(t); last[0] = time.time()
                    if t.strip():
                        langs[k.get("language") or "?"] = langs.get(k.get("language") or "?", 0) + 1
                if m.get("finished"):
                    break
        finally:
            sender.cancel()
    t_done = time.time()
    te = t_end[0] or t_done
    return {"hyp": "".join(text).strip(), "langs": langs, "after_audio_s": round((last[0] or te) - te, 3),
            "done_s": round(t_done - te, 3), "audio_ms": len(pcm) // 32}


def hear_soniox(pcm):
    err = ""
    for a in range(4):
        try:
            return asyncio.run(asyncio.wait_for(soniox_one(pcm), 180))
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {str(e)[:200]}"
        time.sleep(3 * (a + 1))
    return {"hyp": "", "error": err}


hear = hear_mai if SYSTEM == "mai" else hear_soniox
sset = json.load(open(os.path.join(AUDIO, "set.json")))
if os.environ.get("ONLY"):
    sset = sset[:int(os.environ["ONLY"])]
n = [0]
def row(s):
    r = {"id": int(s["id"]), "file": s["file"], **hear(pcm_of(os.path.join(AUDIO, s["file"])))}
    n[0] += 1
    if n[0] % 50 == 0: print(n[0], "heard", flush=True)
    return r
with cf.ThreadPoolExecutor(CONC) as ex:
    rows = list(ex.map(row, sset))
json.dump({"system": SYSTEM, "locale": "en-US" if SYSTEM == "mai" else ("hint en" if SYSTEM == "sonioxhint" else "no hint"),
           "rows": rows}, open(OUT, "w"), ensure_ascii=False, indent=1)
print(len(rows), "sentences,", sum(1 for r in rows if r.get("error")), "errors,", sum(1 for r in rows if not r["hyp"].strip()), "empty", flush=True)
