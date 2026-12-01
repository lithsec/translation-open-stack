# Chirp 3 (v2 sync Recognize, chirp_3, the language given) on the pieces the app's gate cuts from each clip
# (pieces_gate.py), at the app's end-of-speech setting (6 quiet chunks, 0.6 s) and shorter ones. Each piece goes as
# the app would send it: the utterance's PCM (preroll, speech and the quiet tail) as one request. The clock is
# simulated exactly: a piece is sent when the gate closes it (its `close`, audio time) and its answer arrives `rtt`
# later, rtt being the measured request time; at most three requests run at once, and any queueing for a slot isn't
# counted. Transcripts go to OUT (off the repo); scoring is pieces_score.py.
#   GCP_PROJECT=... GCP_TOKEN=$(gcloud auth print-access-token) python3 -I pieces_chirp.py CLIPS OUT km=6,4,3 ...
import base64, concurrent.futures as cf, io, json, os, sys, time, urllib.request, wave
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pieces_gate import pieces  # noqa: E402
CLIPS, OUT = sys.argv[1:3]; WANT = {a.split("=")[0]: [int(q) for q in a.split("=")[1].split(",")] for a in sys.argv[3:]}
TAG = os.environ.get("TAG", "")  # e.g. "_L0.12" for clips built at another speech level (pieces_clips.py LEVEL)
LOCALE = {"km": "km-KH", "lo": "lo-LA", "mn": "mn-MN"}
LOCATION = os.environ.get("CHIRP_LOCATION", "us"); PROJ = os.environ["GCP_PROJECT"]
RECOGNIZER = "/".join(["projects", PROJ, "locations", LOCATION, "recognizers", "_"])
URL = f"https://{LOCATION}-speech.googleapis.com/v2/{RECOGNIZER}:recognize"

def wav(pcm):
    b = io.BytesIO()
    with wave.open(b, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm)
    return b.getvalue()

def chirp(audio, locale):
    body = {"config": {"autoDecodingConfig": {}, "languageCodes": [locale], "model": "chirp_3"},
            "content": base64.b64encode(audio).decode()}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"content-type": "application/json",
        "authorization": f"Bearer {os.environ['GCP_TOKEN'].strip()}", "x-goog-user-project": PROJ})
    r = json.load(urllib.request.urlopen(req, timeout=90))
    return " ".join(x["alternatives"][0].get("transcript", "") for x in r.get("results", []) if x.get("alternatives"))

def one(pcm, locale):
    err = ""
    for a in range(4):
        t = time.time()
        try: return {"hyp": chirp(wav(pcm), locale).strip(), "rtt": round(time.time() - t, 3), "tries": a + 1}
        except urllib.error.HTTPError as e: err = f"{e.code} {e.read()[:200]!r}"
        except Exception as e: err = str(e)[:200]  # noqa: BLE001
        time.sleep(3 * (a + 1))
    return {"hyp": "", "error": err}

ex = cf.ThreadPoolExecutor(3)
os.makedirs(OUT, exist_ok=True)
for code, qs in WANT.items():
    meta = json.load(open(os.path.join(CLIPS, code, "clips.json")))
    for q in qs:
        out = os.path.join(OUT, f"pieces_{code}_q{q}{TAG}.json")
        if os.path.exists(out): continue
        clips, jobs = [], []
        for c in meta["clips"]:
            pcm = open(os.path.join(CLIPS, code, c["clip"] + ".raw"), "rb").read(); dropped = []
            ps = pieces(pcm, q, dropped)
            clips.append({"clip": c["clip"], "pieces": ps, "dropped": dropped})
            jobs += [(p, ex.submit(one, pcm[p["a"]: p["b"]], LOCALE[code])) for p in ps]
        for p, f in jobs: p.update(f.result())
        json.dump({"code": code, "end_quiet": q, "tag": TAG, "locale": LOCALE[code], "location": LOCATION, "clips": clips},
                  open(out, "w"), ensure_ascii=False, indent=1)
        n = len(jobs); bad = [p["error"] for p, _ in jobs if p.get("error")]
        print(code, q, n, "pieces", len(bad), "errors", bad[:1], flush=True)
