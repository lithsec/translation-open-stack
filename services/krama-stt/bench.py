#!/usr/bin/env python3
"""Replay a clip to krama-stt in real time and time what comes back.

    KRAMA_TOKEN=... python3 bench.py URL CLIP.24.raw OUT.json [--from S] [--secs S] [--streams N] [--drop-at S]

CLIP: 24 kHz mono PCM16 (resampled here to 16 kHz). Each stream sends 100 ms
chunks at real time from second --from (streams after the first start further
in, so they don't hear the same audio). --drop-at closes the socket at that
second and reconnects at once, replaying the audio since the last final (as
Live Translation's krama.ts does), to check nothing is lost.

Writes, per stream: connect-to-hello time, and for every message its arrival
(s since the stream's first sample was sent) with its times. No text is
written: only lengths. Nothing here is committed with audio.
"""
import asyncio
import json
import os
import sys
import time

import numpy as np


def load(path, start_s, secs):
    x = np.frombuffer(open(path, "rb").read(), dtype="<i2").astype(np.float32)
    x = x[int(start_s * 24000):int((start_s + secs) * 24000)]
    try:
        import soxr
        return np.clip(soxr.resample(x, 24000, 16000), -32768, 32767).astype("<i2").tobytes()
    except ImportError:
        pass
    # No soxr: 2 of every 3 samples after a light low-pass (enough for a timing bench).
    k = np.array([0.25, 0.5, 0.25], np.float32)
    y = np.convolve(x, k, mode="same")
    n = len(y) // 3 * 3
    y = y[:n].reshape(-1, 3)
    out = np.empty((y.shape[0], 2), np.float32)
    out[:, 0] = y[:, 0]
    out[:, 1] = (y[:, 1] + y[:, 2]) / 2
    return np.clip(out.reshape(-1), -32768, 32767).astype("<i2").tobytes()


async def stream(url, token, pcm, drop_at=None):
    import websockets
    rec = {"msgs": [], "hello_s": [], "reconnects": 0}
    chunk = 3200  # 100 ms
    t0 = None
    sent = 0
    last_final_end = 0.0
    state = {"ws": None, "base": 0.0}

    async def connect(base_ms):
        t = time.time()
        ws = await websockets.connect(url, additional_headers={"Authorization": f"Bearer {token}"},
                                      max_size=1 << 20, open_timeout=120, ping_interval=None)
        hello = json.loads(await ws.recv())
        assert hello["type"] == "hello", hello
        rec["hello_s"].append(round(time.time() - t, 3))
        state["ws"], state["base"] = ws, base_ms
        return ws

    async def reader(ws, base):
        nonlocal last_final_end
        try:
            async for m in ws:
                m = json.loads(m)
                now = time.time() - t0
                if m.get("type") in ("committed", "partial", "final"):
                    e = {"type": m["type"], "at": round(now, 3), "utt": m.get("utt"),
                         "start_ms": m["start_ms"] + base, "end_ms": m["end_ms"] + base, "len": len(m.get("text", ""))}
                    if "heard_ms" in m:
                        e["heard_ms"] = m["heard_ms"] + base
                    if m.get("reason"):
                        e["reason"] = m["reason"]
                    rec["msgs"].append(e)
                    if m["type"] == "final":
                        last_final_end = max(last_final_end, e["end_ms"])
        except Exception:
            pass

    ws = await connect(0.0)
    t0 = time.time()
    readers = [asyncio.ensure_future(reader(ws, 0.0))]
    dropped = False
    while sent < len(pcm):
        due = t0 + (sent / 32000)
        await asyncio.sleep(max(0, due - time.time()))
        if drop_at is not None and not dropped and sent / 32000 >= drop_at:
            dropped = True
            await state["ws"].close()
            rec["reconnects"] += 1
            rec["dropped_at_s"] = round(sent / 32000, 3)
            rec["replayed_from_s"] = round(last_final_end / 1000, 3)
            ws = await connect(last_final_end)
            readers.append(asyncio.ensure_future(reader(ws, last_final_end)))
            a = int(last_final_end * 32) & ~1
            await ws.send(pcm[a:sent])
        try:
            await state["ws"].send(pcm[sent:sent + chunk])
        except Exception:
            break
        sent += chunk
    await state["ws"].send(json.dumps({"type": "end"}))
    await asyncio.wait(readers, timeout=30)
    rec["audio_s"] = round(len(pcm) / 32000, 1)
    return rec


def q(xs, p):
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(p * len(s)))], 3) if s else None


def summary(recs):
    part = [m["at"] - m["end_ms"] / 1000 for r in recs for m in r["msgs"] if m["type"] == "committed"]
    edge = [m["at"] - m["heard_ms"] / 1000 for r in recs for m in r["msgs"] if m["type"] == "partial"]
    fin = [m["at"] - m["end_ms"] / 1000 for r in recs for m in r["msgs"] if m["type"] == "final"]
    return {"streams": len(recs), "hello_s": [h for r in recs for h in r["hello_s"]],
            "committed_lag_s": {"p50": q(part, .5), "p90": q(part, .9), "n": len(part)},
            "partial_after_tick_s": {"p50": q(edge, .5), "p90": q(edge, .9), "n": len(edge)},
            "final_lag_s": {"p50": q(fin, .5), "p90": q(fin, .9), "n": len(fin)}}


async def main():
    url, clip, out = sys.argv[1:4]
    args = sys.argv[4:]
    opt = lambda k, d: float(args[args.index(k) + 1]) if k in args else d
    start, secs, n, drop = opt("--from", 0), opt("--secs", 120), int(opt("--streams", 1)), opt("--drop-at", None)
    token = os.environ["KRAMA_TOKEN"]
    pcms = [load(clip, start + i * 37, secs) for i in range(n)]
    recs = await asyncio.gather(*[stream(url, token, p, drop if i == 0 else None) for i, p in enumerate(pcms)])
    res = {"summary": summary(recs), "streams": recs}
    json.dump(res, open(out, "w"))
    print(json.dumps(res["summary"]))


if __name__ == "__main__":
    asyncio.run(main())
