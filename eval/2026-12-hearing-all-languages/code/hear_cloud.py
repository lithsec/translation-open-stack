# The second pass's cloud recognisers, one FLEURS sentence per request, the language given, three requests at a time:
#   scribe  ElevenLabs Scribe v2 through OpenRouter (zero retention, ElevenLabs only, as Talk sends it: talkscribe.ts)
#   gemini  Gemini 3.5 Transcribe (Interactions API, v1beta, eval key; Standard only: Private never uses Gemini)
#   [CONCURRENCY=1] OPENROUTER_API_KEY=... | GEMINI_API_KEY=... python3 -I hear_cloud.py scribe|gemini languages.json DATA OUT code...
import base64, concurrent.futures as cf, io, json, os, sys, time, urllib.request, uuid, wave
import numpy as np, soundfile as sf
SYSTEM, LANGS, DATA, OUT = sys.argv[1:5]; ONLY = sys.argv[5:]
PROVIDER = {"zdr": True, "data_collection": "deny", "only": ["elevenlabs"], "allow_fallbacks": False}

def wav(path):
    x, sr = sf.read(path, dtype="float32"); assert sr == 16000 and x.ndim == 1
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes(); b = io.BytesIO()
    with wave.open(b, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm)
    return b.getvalue()

def scribe(audio, l):
    bd = uuid.uuid4().hex; parts = []
    for k, v in (("model", "elevenlabs/scribe-v2"), ("language", l["code"].split("-")[0]), ("provider", json.dumps(PROVIDER))):
        parts.append(f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + audio + b"\r\n--" + bd.encode() + b"--\r\n")
    req = urllib.request.Request("https://openrouter.ai/api/v1/audio/transcriptions", b"".join(parts),
        {"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY'].strip()}", "Content-Type": f"multipart/form-data; boundary={bd}"})
    j = json.load(urllib.request.urlopen(req, timeout=90)); return j.get("text", ""), (j.get("usage") or {}).get("cost")

def gemini(audio, l):
    body = {"model": "gemini-3.5-transcribe", "input": [{"type": "audio", "data": base64.b64encode(audio).decode(), "mime_type": "audio/wav"}],
            "generation_config": {"transcription_config": {"language_codes": [l["azure"] or l["code"]]}}}
    req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/interactions", json.dumps(body).encode(),
                                 {"content-type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"].strip()})
    r = json.load(urllib.request.urlopen(req, timeout=120))
    if isinstance(r.get("output_text"), str): return r["output_text"], None
    return "".join(c["text"] for st in r.get("steps", []) or [] if st.get("type") == "model_output"
                   for c in st.get("content", []) if c.get("type") == "text"), None

def one(s, l):
    audio = wav(os.path.join(DATA, l["fleurs"], s["file"])); err = ""
    for a in range(4):
        t = time.time()
        try:
            h, cost = (scribe if SYSTEM == "scribe" else gemini)(audio, l)
            return {"file": s["file"], "hyp": h.strip(), "s": round(time.time() - t, 2)} | ({"cost": cost} if cost is not None else {})
        except urllib.error.HTTPError as e: err = f"{e.code} {e.read()[:200]!r}"
        except Exception as e: err = str(e)[:200]  # noqa: BLE001
        time.sleep(3 * (a + 1))
    return {"file": s["file"], "hyp": "", "error": err}

ex = cf.ThreadPoolExecutor(int(os.environ.get("CONCURRENCY", "3")))  # 1 when another eval shares the key
for l in json.load(open(LANGS))["languages"]:
    if l["code"] not in ONLY: continue
    out = os.path.join(OUT, f"{SYSTEM}_{l['code']}.json")
    if os.path.exists(out): continue
    sset = json.load(open(os.path.join(DATA, l["fleurs"], "set.json")))
    rows = list(ex.map(lambda s: one(s, l), sset))
    json.dump({"code": l["code"], "system": SYSTEM, "rows": rows}, open(out, "w"), ensure_ascii=False, indent=1)
    print(SYSTEM, l["code"], len(rows), sum(1 for r in rows if r.get("error")), "errors", [r["error"] for r in rows if r.get("error")][:1], flush=True)
