# Khmer Transcribe timing. MODE=burst: Talk's way (talktranscribe.ts): after the turn, open a stream, send the whole
# turn in 200 ms chunks as fast as the socket takes them, end, wait for the final. Clock starts before the connect.
# MODE=live: Pair-style live streaming at real speed (100 ms chunks), 1.5 s silence tail; first partial and final
# after the audio ends.  Usage: AWS_PROFILE=lithos-evals python tx.py burst|live DATA OUT.json [N]
import asyncio, json, sys, time
from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler

MODE, D, OUT = sys.argv[1:4]
N = int(sys.argv[4]) if len(sys.argv) > 4 else 999
S = json.load(open(f"{D}/set.json"))[:N]


async def one(pcm):
    t0 = time.monotonic()
    client = TranscribeStreamingClient(region="us-east-2")
    stream = await client.start_stream_transcription(language_code="km-KH", media_sample_rate_hz=16000, media_encoding="pcm")
    connected = time.monotonic() - t0
    finals, final_at, st = [], [], {"first_partial": None, "end": None, "start": None}

    class H(TranscriptResultStreamHandler):
        async def handle_transcript_event(self, ev):
            for r in ev.transcript.results:
                if not r.alternatives:
                    continue
                now = time.monotonic()
                if st["first_partial"] is None and r.alternatives[0].transcript.strip():
                    st["first_partial"] = now
                if not r.is_partial:
                    finals.append(r.alternatives[0].transcript); final_at.append(now)

    async def send():
        st["start"] = time.monotonic()
        if MODE == "burst":
            for i in range(0, len(pcm), 6400):
                await stream.input_stream.send_audio_event(audio_chunk=pcm[i:i + 6400])
            st["end"] = time.monotonic()
        else:
            for i in range(0, len(pcm), 3200):
                await stream.input_stream.send_audio_event(audio_chunk=pcm[i:i + 3200]); await asyncio.sleep(0.1)
            st["end"] = time.monotonic()
            for _ in range(15):
                await stream.input_stream.send_audio_event(audio_chunk=b"\0" * 3200); await asyncio.sleep(0.1)
        await stream.input_stream.end_stream()

    await asyncio.gather(send(), H(stream.output_stream).handle_events())
    last = final_at[-1] if final_at else None
    return {
        "hyp": " ".join(finals).strip(),
        "connect_s": round(connected, 2),
        # burst: what Talk waits after the turn (connect + send + final). live: final after the audio ended.
        "wait_s": round((last - t0) if MODE == "burst" else (last - st["end"]), 2) if last else None,
        "first_partial_s": round(st["first_partial"] - st["start"], 2) if st["first_partial"] else None,
    }


rows = []
for s in S:
    pcm = open(f"{D}/km/{s['km_file'].replace('.wav', '.raw')}", "rb").read()
    try:
        r = asyncio.run(one(pcm))
    except Exception as e:  # noqa: BLE001
        r = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    r |= {"file": s["km_file"], "audio_s": round(len(pcm) / 32000, 2)}
    rows.append(r)
    print(MODE, len(rows), r.get("wait_s"), r.get("first_partial_s"), r.get("error", ""), flush=True)
json.dump(rows, open(OUT, "w"), ensure_ascii=False, indent=1)
