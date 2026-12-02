# Talk's Standard English recogniser on the FLEURS English recordings, once per sentence: Azure fast transcription (the
# per-utterance API Talk's /v1/hear uses), locale en-US, three requests at a time at most (evals share production's
# limits). The request is ../2026-12-hearing-all-languages/code/hear_azure.py's call(), unchanged.
#   AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=eastus python3 -I hear_en.py AUDIO_DIR OUT.json
# Writes OUT.json {"locale", "rows": [{id, file, hyp, s, audio_ms} | {id, file, hyp: "", error}]} (transcripts: off-repo).
import concurrent.futures as cf, json, os, sys, time, urllib.request, uuid
KEY, REGION = os.environ["AZURE_SPEECH_KEY"].strip(), os.environ["AZURE_SPEECH_REGION"].strip()
AUDIO, OUT = sys.argv[1:3]
URL = f"https://{REGION}.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe?api-version=2024-11-15"
LOCALE = "en-US"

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

sset = json.load(open(os.path.join(AUDIO, "set.json")))
with cf.ThreadPoolExecutor(3) as ex:
    rows = list(ex.map(lambda s: {"id": int(s["id"]), "file": s["file"], **call(os.path.join(AUDIO, s["file"]), LOCALE)}, sset))
json.dump({"locale": LOCALE, "rows": rows}, open(OUT, "w"), ensure_ascii=False, indent=1)
print(len(rows), "sentences,", sum(1 for r in rows if r.get("error")), "errors,", sum(1 for r in rows if not r["hyp"].strip()), "empty")
