# Azure fast transcription (the per-utterance API Talk's /v1/hear uses, $0.36/h), pinned to the language's locale, one
# FLEURS sentence per request, three requests at a time at most (evals share production's limits).
#   AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=eastus python3 -I hear_azure.py languages.json DATA OUT [code...]
import concurrent.futures as cf, json, os, sys, time, urllib.request, uuid
KEY, REGION = os.environ["AZURE_SPEECH_KEY"].strip(), os.environ["AZURE_SPEECH_REGION"].strip()
LANGS, DATA, OUT = sys.argv[1:4]
ONLY = set(sys.argv[4:])
URL = f"https://{REGION}.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe?api-version=2024-11-15"

def call(path, locale):
    b = uuid.uuid4().hex
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"definition\"\r\nContent-Type: application/json\r\n\r\n"
            + json.dumps({"locales": [locale]}) + f"\r\n--{b}\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"a.wav\"\r\n"
            "Content-Type: audio/wav\r\n\r\n").encode() + open(path, "rb").read() + f"\r\n--{b}--\r\n".encode()
    for attempt in range(5):
        t = time.time()
        req = urllib.request.Request(URL, body, {"Ocp-Apim-Subscription-Key": KEY, "Content-Type": f"multipart/form-data; boundary={b}"})
        try:
            j = json.load(urllib.request.urlopen(req, timeout=60))
            return {"hyp": " ".join(p["text"] for p in j.get("combinedPhrases", [])), "s": round(time.time() - t, 2),
                    "audio_ms": j.get("durationMilliseconds")}
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500: time.sleep(2 ** attempt); continue
            return {"hyp": "", "error": f"http_{e.code} {e.read()[:200]!r}"}
        except Exception as e:  # noqa: BLE001
            time.sleep(2 ** attempt); err = str(e)[:200]
    return {"hyp": "", "error": "gave up"}

os.makedirs(OUT, exist_ok=True)
ex = cf.ThreadPoolExecutor(3)
for l in json.load(open(LANGS))["languages"]:
    if (ONLY and l["code"] not in ONLY) or not l["azure"]: continue
    out = os.path.join(OUT, f"azure_{l['code']}.json")
    if os.path.exists(out): continue
    sset = json.load(open(os.path.join(DATA, l["fleurs"], "set.json")))
    rows = list(ex.map(lambda s: {"file": s["file"], **call(os.path.join(DATA, l["fleurs"], s["file"]), l["azure"])}, sset))
    json.dump({"code": l["code"], "locale": l["azure"], "rows": rows}, open(out, "w"), ensure_ascii=False, indent=1)
    print(l["code"], l["azure"], len(rows), sum(1 for r in rows if r.get("error")), "errors", flush=True)
