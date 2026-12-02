# Chirp 3 (Speech-to-Text v2 sync Recognize, model chirp_3, location us, the language given) on each variant's
# pieces (gate_sim.py output), standing in for Omnilingual 7B as in PR #161's replay; three requests at a time.
# A piece is a list of byte ranges of its clip's PCM (one range for a gate piece; several, joined, for E2's
# re-hearing), cached by clip and ranges, so a piece two variants share is heard once.
#   GCP_PROJECT=... GCP_TOKEN=... python3 -I hear_chirp.py CLIPS_DIR WORK LANG VARIANT...
# (reads WORK/gate/<lang>_<v>.json, or WORK/groups/<lang>_<v>.json for re-heard groups; writes WORK/heard/<lang>_<v>.json)
import base64, concurrent.futures as cf, io, json, os, sys, threading, time, urllib.error, urllib.request, wave
LOCALE = {"km": "km-KH", "lo": "lo-LA", "ht": "ht-HT"}
PROJ = os.environ["GCP_PROJECT"]
URL = f"https://us-speech.googleapis.com/v2/projects/{PROJ}/locations/us/recognizers/_:recognize"

def wav(pcm):
    b = io.BytesIO()
    with wave.open(b, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm)
    return b.getvalue()

def chirp(audio, locale):
    body = {"config": {"autoDecodingConfig": {}, "languageCodes": [locale], "model": "chirp_3"},
            "content": base64.b64encode(audio).decode()}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"content-type": "application/json",
        "authorization": f"Bearer {os.environ['GCP_TOKEN'].strip()}", "x-goog-user-project": PROJ})
    r = json.load(urllib.request.urlopen(req, timeout=120))
    return " ".join(x["alternatives"][0].get("transcript", "") for x in r.get("results", []) if x.get("alternatives"))

def one(pcm, locale):
    err = ""
    for a in range(5):
        t = time.time()
        try: return {"hyp": chirp(wav(pcm), locale).strip(), "rtt": round(time.time() - t, 3)}
        except urllib.error.HTTPError as e: err = f"{e.code} {e.read()[:200]!r}"
        except Exception as e: err = str(e)[:200]
        time.sleep(3 * (a + 1))
    return {"hyp": "", "error": err}

clips_dir, work, lang = sys.argv[1:4]
cache_path = os.path.join(work, f"chirp_cache_{lang}.json")
cache = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
lock = threading.Lock(); ex = cf.ThreadPoolExecutor(3); secs = 0.0
os.makedirs(os.path.join(work, "heard"), exist_ok=True)
for v in sys.argv[4:]:
    src = os.path.join(work, "groups" if os.path.exists(os.path.join(work, "groups", f"{lang}_{v}.json")) else "gate", f"{lang}_{v}.json")
    d = json.load(open(src)); jobs = []
    for c in d["clips"]:
        pcm = open(os.path.join(clips_dir, lang, c["clip"] + ".raw"), "rb").read()
        for p in c["pieces"]:
            ranges = p.get("ranges") or [[p["a"], p["b"]]]
            key = c["clip"] + ":" + ",".join(f"{a}-{b}" for a, b in ranges)
            if key in cache and not cache[key].get("error"): p.update(cache[key]); continue
            audio = b"".join(pcm[a:b] for a, b in ranges); secs += len(audio) / 32000
            jobs.append((p, key, ex.submit(one, audio, LOCALE[lang])))
    for p, key, f in jobs:
        r = f.result(); p.update(r)
        with lock: cache[key] = r
    json.dump(cache, open(cache_path, "w"), ensure_ascii=False)
    json.dump(d, open(os.path.join(work, "heard", f"{lang}_{v}.json"), "w"), ensure_ascii=False)
    errs = [p.get("error") for p, _, _ in jobs if p.get("error")]
    print(lang, v, len(jobs), "new requests", len(errs), "errors", errs[:1], f"billed audio so far {secs/60:.1f} min", flush=True)
