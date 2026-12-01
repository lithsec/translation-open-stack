# Google Chirp 3 (Speech-to-Text v2, model chirp_3), one-shot: one FLEURS sentence per sync Recognize request, the
# language given, three requests at a time, as a turn-by-turn hearer would send a finished turn. Records the seconds
# from sending the request to having the response. Standard only: a Google AI service, so never Private.
#   GCP_PROJECT=... GCP_TOKEN=$(gcloud auth print-access-token) python3 -I hear_chirp.py languages.json DATA OUT code...
# Chirp 3's locales (the v2 supported-languages list, 2026-12): in "us" and "eu" alike; Hebrew is iw-IL there; Sindhi
# has no chirp_3 locale (chirp and chirp_2 only), so it isn't run.
import base64, concurrent.futures as cf, io, json, os, sys, time, urllib.request, wave
import numpy as np, soundfile as sf
LANGS, DATA, OUT = sys.argv[1:4]; ONLY = sys.argv[4:]
LOCALE = {"km": "km-KH", "lo": "lo-LA", "my": "my-MM", "he": "iw-IL", "mn": "mn-MN", "yue": "yue-Hant-HK",
          "eu": "eu-ES", "pt-PT": "pt-PT", "sq": "sq-AL", "zh-Hant": "cmn-Hant-TW"}  # languages_extra.json
LOCATION = os.environ.get("CHIRP_LOCATION", "us")
PROJ = os.environ["GCP_PROJECT"]
# The recognizer path, "_" being the implicit recognizer; assembled from its parts.
RECOGNIZER = "/".join(["projects", PROJ, "locations", LOCATION, "recognizers", "_"])
URL = f"https://{LOCATION}-speech.googleapis.com/v2/{RECOGNIZER}:recognize"

def wav(path):
    x, sr = sf.read(path, dtype="float32"); assert sr == 16000 and x.ndim == 1
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes(); b = io.BytesIO()
    with wave.open(b, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm)
    return b.getvalue()

def chirp(audio, locale):
    body = {"config": {"autoDecodingConfig": {}, "languageCodes": [locale], "model": "chirp_3"},
            "content": base64.b64encode(audio).decode()}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"content-type": "application/json",
        "authorization": f"Bearer {os.environ['GCP_TOKEN'].strip()}", "x-goog-user-project": PROJ})
    r = json.load(urllib.request.urlopen(req, timeout=90))
    return " ".join(x["alternatives"][0].get("transcript", "") for x in r.get("results", []) if x.get("alternatives"))

def one(s, l):
    audio = wav(os.path.join(DATA, l["fleurs"], s["file"])); err = ""
    for a in range(4):
        t = time.time()
        try:
            h = chirp(audio, LOCALE[l["code"]])
            return {"file": s["file"], "hyp": h.strip(), "s": round(time.time() - t, 2)}
        except urllib.error.HTTPError as e: err = f"{e.code} {e.read()[:200]!r}"
        except Exception as e: err = str(e)[:200]  # noqa: BLE001
        time.sleep(3 * (a + 1))
    return {"file": s["file"], "hyp": "", "error": err}

ex = cf.ThreadPoolExecutor(3)
for l in json.load(open(LANGS))["languages"]:
    if l["code"] not in ONLY or l["code"] not in LOCALE: continue
    out = os.path.join(OUT, f"chirp3_{l['code']}.json")
    if os.path.exists(out): continue
    sset = json.load(open(os.path.join(DATA, l["fleurs"], "set.json")))[: int(os.environ.get("N", "999"))]
    rows = list(ex.map(lambda s: one(s, l), sset))
    json.dump({"code": l["code"], "system": "chirp3", "locale": LOCALE[l["code"]], "location": LOCATION, "rows": rows},
              open(out, "w"), ensure_ascii=False, indent=1)
    print("chirp3", l["code"], len(rows), sum(1 for r in rows if r.get("error")), "errors",
          [r["error"] for r in rows if r.get("error")][:1], flush=True)
