# Amazon Transcribe streaming (us-east-2, the eval key's profile), pinned to the language's locale. Each FLEURS sentence
# is one stream, its audio sent in 200 ms chunks as fast as the socket takes them (Talk's per-turn way,
# talktranscribe.ts), the finals joined. Three streams at a time.
#   [LANGS=languages_extra.json] AWS_PROFILE=lithos-evals python -I hear_transcribe.py DATA OUT code=locale...   (e.g. ne=ne-NP)
import asyncio, json, os, sys, time
import numpy as np, soundfile as sf
from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler
LANGS = os.environ.get("LANGS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "languages.json")
DATA, OUT = sys.argv[1:3]; WANT = dict(a.split("=") for a in sys.argv[3:])
L = {l["code"]: l for l in json.load(open(LANGS))["languages"]}

async def one(pcm, locale):
    client = TranscribeStreamingClient(region="us-east-2")
    stream = await client.start_stream_transcription(language_code=locale, media_sample_rate_hz=16000, media_encoding="pcm")
    finals = []
    class H(TranscriptResultStreamHandler):
        async def handle_transcript_event(self, ev):
            for r in ev.transcript.results:
                if r.alternatives and not r.is_partial: finals.append(r.alternatives[0].transcript)
    async def send():
        for i in range(0, len(pcm), 6400): await stream.input_stream.send_audio_event(audio_chunk=pcm[i:i + 6400])
        await stream.input_stream.end_stream()
    await asyncio.gather(send(), H(stream.output_stream).handle_events())
    return " ".join(finals).strip()

async def lang(code, locale):
    out = os.path.join(OUT, f"transcribe_{code}.json")
    if os.path.exists(out): return
    l = L[code]; sset = json.load(open(os.path.join(DATA, l["fleurs"], "set.json"))); sem = asyncio.Semaphore(3)
    async def row(s):
        x, sr = sf.read(os.path.join(DATA, l["fleurs"], s["file"]), dtype="float32")
        pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
        async with sem:
            for a in range(4):
                t = time.time()
                try: return {"file": s["file"], "hyp": await one(pcm, locale), "s": round(time.time() - t, 2), "audio_ms": len(pcm) // 32}
                except Exception as e: err = f"{type(e).__name__}: {str(e)[:160]}"  # noqa: BLE001
                if "not supported" in err.lower() or "BadRequest" in err: break
                await asyncio.sleep(2 * (a + 1))
            return {"file": s["file"], "hyp": "", "error": err}
    rows = await asyncio.gather(*(row(s) for s in sset))
    json.dump({"code": code, "locale": locale, "system": "transcribe", "rows": rows}, open(out, "w"), ensure_ascii=False, indent=1)
    print(code, locale, len(rows), sum(1 for r in rows if r.get("error")), "errors", [r["error"] for r in rows if r.get("error")][:1], flush=True)

for c, loc in WANT.items(): asyncio.run(lang(c, loc))
