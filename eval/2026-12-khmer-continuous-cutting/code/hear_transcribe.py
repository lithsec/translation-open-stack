# Haitian Creole has no Chirp 3 locale, so its pieces are heard by Amazon Transcribe streaming (ht-HT, us-east-2, the
# eval profile; 5.2% characters wrong on its sentences in ../2026-12-hearing-all-languages, the stand-in for
# Omnilingual 7B there). One stream per piece, its audio sent in 100 ms chunks at 8x real time (a finished turn,
# all of it already recorded); rtt = from the last chunk sent to the last final. Three streams at a time; cached
# by clip and range as hear_chirp.py.
#   AWS_PROFILE=lithos-evals python3 -I hear_transcribe.py CLIPS_DIR WORK LANG VARIANT...
import asyncio, json, os, sys, time
from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler
LOCALE = {"ht": "ht-HT", "km": "km-KH"}
CH = 3200

async def one(pcm, locale):
    client = TranscribeStreamingClient(region="us-east-2")
    stream = await client.start_stream_transcription(language_code=locale, media_sample_rate_hz=16000, media_encoding="pcm")
    finals, sent = [], [0.0]
    class H(TranscriptResultStreamHandler):
        async def handle_transcript_event(self, ev):
            for r in ev.transcript.results:
                if r.alternatives and not r.is_partial: finals.append((r.alternatives[0].transcript, time.monotonic()))
    async def send():
        for i in range(0, len(pcm), CH):
            await stream.input_stream.send_audio_event(audio_chunk=pcm[i:i + CH]); await asyncio.sleep(0.0125)
        sent[0] = time.monotonic(); await stream.input_stream.end_stream()
    await asyncio.gather(send(), H(stream.output_stream).handle_events())
    end = max([t for _, t in finals] + [sent[0]])
    return {"hyp": " ".join(t for t, _ in finals).strip(), "rtt": round(end - sent[0], 3)}

async def main():
    clips_dir, work, lang = sys.argv[1:4]
    cache_path = os.path.join(work, f"transcribe_cache_{lang}.json")
    cache = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
    sem = asyncio.Semaphore(3); secs = 0.0
    os.makedirs(os.path.join(work, "heard"), exist_ok=True)
    async def job(p, key, audio):
        async with sem:
            for a in range(4):
                try: r = await one(audio, LOCALE[lang]); break
                except Exception as e: r = {"hyp": "", "error": str(e)[:200]}; await asyncio.sleep(3 * (a + 1))
        p.update(r); cache[key] = r
    for v in sys.argv[4:]:
        d = json.load(open(os.path.join(work, "gate", f"{lang}_{v}.json"))); jobs = []
        for c in d["clips"]:
            pcm = open(os.path.join(clips_dir, lang, c["clip"] + ".raw"), "rb").read()
            for p in c["pieces"]:
                key = f"{c['clip']}:{p['a']}-{p['b']}"
                if key in cache and not cache[key].get("error"): p.update(cache[key]); continue
                secs += (p["b"] - p["a"]) / 32000; jobs.append(job(p, key, pcm[p["a"]:p["b"]]))
        await asyncio.gather(*jobs)
        json.dump(cache, open(cache_path, "w"), ensure_ascii=False)
        json.dump(d, open(os.path.join(work, "heard", f"{lang}_{v}.json"), "w"), ensure_ascii=False)
        errs = [p.get("error") for c in d["clips"] for p in c["pieces"] if p.get("error")]
        print(lang, v, len(jobs), "new streams", len(errs), "errors", errs[:1], f"billed audio so far {secs/60:.1f} min", flush=True)

asyncio.run(main())
