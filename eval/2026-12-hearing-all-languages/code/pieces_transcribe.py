# Amazon Transcribe streaming (us-east-2, the eval profile) on the whole multi-sentence clips, as Pair streams Khmer:
# one stream per clip, its audio sent at real speed in 100 ms chunks (the app's mic chunk), each chunk at the moment it
# would have been recorded. Records every final's audio end time and when it arrived on the clip's clock (seconds since
# the clip's first audio). Three clips at a time. Transcripts go to OUT (off the repo); scoring is pieces_score.py.
#   AWS_PROFILE=lithos-evals python3 -I pieces_transcribe.py CLIPS OUT km=km-KH ...
import asyncio, json, os, sys, time
from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler
CLIPS, OUT = sys.argv[1:3]; WANT = dict(a.split("=") for a in sys.argv[3:])
CHUNK = 3200

async def one(pcm, locale):
    client = TranscribeStreamingClient(region="us-east-2")
    stream = await client.start_stream_transcription(language_code=locale, media_sample_rate_hz=16000, media_encoding="pcm")
    finals, t0 = [], None
    class H(TranscriptResultStreamHandler):
        async def handle_transcript_event(self, ev):
            for r in ev.transcript.results:
                if r.alternatives and not r.is_partial:
                    finals.append({"text": r.alternatives[0].transcript, "start": r.start_time, "end": r.end_time,
                                   "arrived": round(time.monotonic() - t0, 3)})
    async def send():
        nonlocal t0
        t0 = time.monotonic()
        for k, i in enumerate(range(0, len(pcm), CHUNK)):
            await asyncio.sleep(max(0, t0 + (k + 1) * CHUNK / 32000 - time.monotonic()))  # the chunk ends then
            await stream.input_stream.send_audio_event(audio_chunk=pcm[i:i + CHUNK])
        await stream.input_stream.end_stream()
    await asyncio.gather(send(), H(stream.output_stream).handle_events())
    return finals

async def lang(code, locale):
    out = os.path.join(OUT, f"transcribe_{code}.json")
    if os.path.exists(out): return
    meta = json.load(open(os.path.join(CLIPS, code, "clips.json")))["clips"]; sem = asyncio.Semaphore(3)
    async def clip(c):
        pcm = open(os.path.join(CLIPS, code, c["clip"] + ".raw"), "rb").read(); err = ""
        async with sem:
            for a in range(3):
                try: return {"clip": c["clip"], "finals": await one(pcm, locale)}
                except Exception as e: err = f"{type(e).__name__}: {str(e)[:160]}"  # noqa: BLE001
                if "not supported" in err.lower() or "BadRequest" in err: break
                await asyncio.sleep(3 * (a + 1))
            return {"clip": c["clip"], "finals": [], "error": err}
    rows = await asyncio.gather(*(clip(c) for c in meta))
    errors = sum(1 for r in rows if r.get("error"))
    json.dump({"code": code, "locale": locale, "errors": errors, "clips": rows}, open(out, "w"), ensure_ascii=False, indent=1)
    print(code, locale, len(rows), "clips", errors, "errors", [r["error"] for r in rows if r.get("error")][:1], flush=True)

for c, loc in WANT.items(): asyncio.run(lang(c, loc))
