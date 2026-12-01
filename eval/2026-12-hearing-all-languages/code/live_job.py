# Omnilingual as a call hears it: the omni-stt service's own code (the 7B image, the 7B service's endpointing:
# ENDPOINT_MS 700, MAX_UTTERANCE_S 15, MIN_SPEECH_MS 400), run inside a Cloud Run job on one L4, each FLEURS
# sentence streamed to /listen?langs=<code> at real speed (100 ms PCM16 chunks), then {"type":"flush"}; the
# service's inputTranscripts joined. Nepali and Burmese aren't in the service's OMNI_CODES, so this job adds them
# (npi_Deva, mya_Mymr) before it starts. Four sentences at a time (the service takes six connections).
#   env: BUCKET (a Cloud Storage bucket URL holding CLIPS and PLAN), CLIPS, PLAN
#   writes BUCKET/out/live7b_<code>.json: {"code", "rows": [{"file", "hyp", "pieces", "after_flush_s"}]}
import asyncio, json, os, secrets, sys, tarfile, time, urllib.request
os.environ.update({"STT_TOKEN": secrets.token_hex(16), "STT_SERVE": "listen", "STT_MAX_CONNECTIONS": "6",
                   "ENDPOINT_MS": "700", "MAX_UTTERANCE_S": "15", "MIN_SPEECH_MS": "400", "STT_BATCH_MAX": "8",
                   "STT_BATCH_WAIT_MS": "10", "OMNI_MMAP": "1", "OMNI_CARD": "omniASR_LLM_7B_bf16", "STT_PARALLEL_LOAD": "1"})
sys.path.insert(0, "/opt/stt"); os.chdir("/opt/stt")
import numpy as np, soundfile as sf, websockets
from google.cloud import storage
import server
server.OMNI_CODES.update({"ne": "npi_Deva", "my": "mya_Mymr"})
b = os.environ["BUCKET"].split("://", 1)[-1].split("/", 1); bucket = storage.Client().bucket(b[0])
bucket.blob(os.environ["CLIPS"]).download_to_filename("/tmp/clips.tar"); tarfile.open("/tmp/clips.tar").extractall("/tmp/clips")
plan = json.loads(bucket.blob(os.environ["PLAN"]).download_as_text())

async def hear(code, path):
    x, sr = sf.read(path, dtype="float32"); pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    texts = []
    async with websockets.connect(f"ws://127.0.0.1:8080/listen?langs={code}", max_size=None,
                                  additional_headers={"Authorization": f"Bearer {os.environ['STT_TOKEN']}"}) as ws:
        async def recv():
            async for m in ws:
                j = json.loads(m)
                if j.get("type") == "inputTranscript" and j.get("text", "").strip(): texts.append(j["text"].strip())
                if j.get("type") == "flushed": return time.monotonic()
                if j.get("type") == "error": raise RuntimeError(j.get("detail"))
        r = asyncio.create_task(recv())
        t = time.monotonic()
        for i in range(0, len(pcm), 3200):
            await ws.send(pcm[i:i + 3200]); t += 0.1; await asyncio.sleep(max(0, t - time.monotonic()))
        sent = time.monotonic(); await ws.send(json.dumps({"type": "flush"}))
        done = await asyncio.wait_for(r, 120)
    return {"hyp": " ".join(texts), "pieces": len(texts), "after_flush_s": round(done - sent, 2)}

async def run():
    srv = asyncio.create_task(server.main())
    while True:  # the port opens only once the models are loaded and warm
        try:
            if (await asyncio.to_thread(urllib.request.urlopen, "http://127.0.0.1:8080/health", None, 5)).status == 200: break
        except Exception:  # noqa: BLE001
            if srv.done(): srv.result()
            await asyncio.sleep(5)
    print("server up", flush=True)
    sem = asyncio.Semaphore(4)
    for l in plan:
        d = f"/tmp/clips/{l['fleurs']}"; files = sorted(f for f in os.listdir(d) if f.endswith(".wav") and not f.startswith("._"))
        async def one(f):
            async with sem:
                try: return {"file": f, **await hear(l["code"], os.path.join(d, f))}
                except Exception as e: return {"file": f, "hyp": "", "error": f"{type(e).__name__}: {str(e)[:160]}"}  # noqa: BLE001
        rows = await asyncio.gather(*(one(f) for f in files))
        bucket.blob(f"out/live7b_{l['code']}.json").upload_from_string(json.dumps({"code": l["code"], "rows": rows}, ensure_ascii=False))
        print(l["code"], len(rows), sum(1 for r in rows if "error" in r), "errors", flush=True)
    srv.cancel()

asyncio.run(run())
