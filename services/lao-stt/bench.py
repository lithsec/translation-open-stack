#!/usr/bin/env python3
"""Replay a clip to lao-stt in real time and time what comes back.

    LAO_TOKEN=... python3 bench.py URL CLIP.16k.raw OUT.json [--from S] [--secs S] [--streams N] [--drop-at S]
                                 [--spacing S] [--stagger S] [--info] [--text]

CLIP: 16 kHz mono PCM16 (the README's runs used FLEURS Lao test clips joined with 1 s of silence: public audio).
Each stream sends 100 ms chunks at real time from second --from (streams after the first start further in, so they
don't hear the same audio). --drop-at closes the socket at that second and reconnects at once, replaying the audio
since the last final (as Live Translation's krama.ts does), to check nothing is lost. --spacing (default 37) is how
far into the clip each next stream starts; --stagger opens the streams that many seconds apart (default 0: all
together). --info polls the service's /info every 2 s (live streams, the batch engine's passes, CPU seconds, GPU
utilisation and memory) and adds their summary (krama-stt's bench.py). --text keeps the finals' text too, for
scoring CER (use it on public audio only: FLEURS).

Writes, per stream: connect-to-hello time, and for every message its arrival (s since the stream's first sample was
sent) with its times. No text is written (without --text): only lengths. The summary:
  first_text_s   per utterance, the first committed text's arrival minus the utterance's speech onset (its start_ms
                 plus the endpointer's 100 ms pre-roll): how long after someone starts talking words appear
  committed_lag_s  arrival minus the end of the committed tokens' audio
  final_lag_s    arrival minus the utterance's end (includes the 0.5 s pause that ends it)
"""
import asyncio
import json
import os
import sys
import time

PRE_ROLL_S = 0.1


def load(path, start_s, secs):
    b = open(path, "rb").read()
    return b[int(start_s * 32000) & ~1:int((start_s + secs) * 32000) & ~1]


async def stream(url, token, pcm, drop_at=None, keep_text=False):
    import websockets
    rec = {"msgs": [], "hello_s": [], "reconnects": 0}
    chunk = 3200  # 100 ms
    t0 = None
    sent = 0
    last_final_end = 0.0
    state = {"ws": None}

    async def connect():
        t = time.time()
        ws = await websockets.connect(url, additional_headers={"Authorization": f"Bearer {token}"},
                                      max_size=1 << 20, open_timeout=120, ping_interval=None)
        hello = json.loads(await ws.recv())
        assert hello["type"] == "hello", hello
        rec["hello_s"].append(round(time.time() - t, 3))
        state["ws"] = ws
        return ws

    async def reader(ws, base):
        nonlocal last_final_end
        try:
            async for m in ws:
                m = json.loads(m)
                now = time.time() - t0
                if m.get("type") in ("committed", "partial", "final"):
                    e = {"type": m["type"], "at": round(now, 3), "utt": f"{base}:{m.get('utt')}",
                         "start_ms": m["start_ms"] + base, "end_ms": m["end_ms"] + base, "len": len(m.get("text", ""))}
                    if "heard_ms" in m:
                        e["heard_ms"] = m["heard_ms"] + base
                    if m.get("reason"):
                        e["reason"] = m["reason"]
                    if keep_text and m["type"] in ("committed", "final"):
                        e["text"] = m.get("text", "")
                    rec["msgs"].append(e)
                    if m["type"] == "final":
                        last_final_end = max(last_final_end, e["end_ms"])
        except Exception as e:
            rec.setdefault("reader_errors", []).append(type(e).__name__)
        if ws.close_code not in (None, 1000):
            rec.setdefault("closes", []).append(ws.close_code)

    try:
        ws = await connect()
    except Exception as e:   # refused (4429 or a full Cloud Run instance) or cold past the timeout
        rec["error"] = f"connect: {type(e).__name__}: {str(e)[:120]}"
        rec["audio_s"] = 0
        return rec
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
            ws = await connect()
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


def info_summary(rows, t_start, t_end):
    """Mean GPU utilisation and memory, CPU cores used and the batch engine's passes, over the run's /info samples."""
    rows = [r for r in rows if t_start <= r["at"] <= t_end]
    if len(rows) < 2:
        return {}
    a, b = rows[0], rows[-1]
    out = {"samples": len(rows), "live_max": max(r.get("live", 0) for r in rows)}
    ua, ub = a.get("usage", {}), b.get("usage", {})
    if ub.get("t") and ua.get("t") and ub["t"] > ua["t"]:
        out["cpu_cores"] = round((ub["cpu_s"] - ua["cpu_s"]) / (ub["t"] - ua["t"]), 2)
    g = [r["usage"]["gpu_util"] for r in rows if "gpu_util" in r.get("usage", {})]
    if g:
        out["gpu_util_mean"] = round(sum(g) / len(g), 1)
        out["gpu_util_max"] = max(g)
        out["gpu_mem_mb_max"] = max(r["usage"]["gpu_mem_mb"] for r in rows if "gpu_mem_mb" in r.get("usage", {}))
    ea, eb = a.get("engine", {}).get("stats"), b.get("engine", {}).get("stats")
    if ea and eb and eb["passes"] > ea["passes"]:
        n = eb["passes"] - ea["passes"]
        out["passes_per_s"] = round(n / (ub["t"] - ua["t"]), 1)
        out["mean_batch"] = round((eb["steps"] - ea["steps"]) / n, 2)
        out["mean_pass_ms"] = round((eb["enc_s"] + eb["greedy_s"] - ea["enc_s"] - ea["greedy_s"]) / n * 1000, 1)
        out["mean_greedy_ms"] = round((eb["greedy_s"] - ea["greedy_s"]) / n * 1000, 1)
        out["max_batch_seen"] = eb.get("max_batch_seen")
    return out


async def poll_info(url, rows, stop):
    import urllib.request
    base = url.replace("wss://", "https://").replace("ws://", "http://").split("/listen")[0]
    loop = asyncio.get_running_loop()
    while not stop.is_set():
        try:
            body = await loop.run_in_executor(None, lambda: urllib.request.urlopen(base + "/info", timeout=5).read())
            r = json.loads(body)
            r["at"] = time.time()
            rows.append(r)
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), 2)
        except asyncio.TimeoutError:
            pass


def summary(recs):
    first = []
    for r in recs:
        seen = set()
        for m in r["msgs"]:
            if m["type"] == "committed" and m["utt"] not in seen:
                seen.add(m["utt"])
                first.append(m["at"] - (m["start_ms"] / 1000))   # committed start_ms: the first token's frame
    onset = []
    for r in recs:
        starts = {}
        for m in r["msgs"]:
            if m["type"] in ("partial", "final") and m["utt"] not in starts:
                starts[m["utt"]] = m["start_ms"] / 1000 + PRE_ROLL_S
        seen = set()
        for m in r["msgs"]:
            if m["type"] == "committed" and m["utt"] not in seen and m["utt"] in starts:
                seen.add(m["utt"])
                onset.append(m["at"] - starts[m["utt"]])
    part = [m["at"] - m["end_ms"] / 1000 for r in recs for m in r["msgs"] if m["type"] == "committed"]
    fin = [m["at"] - m["end_ms"] / 1000 for r in recs for m in r["msgs"] if m["type"] == "final"]
    return {"streams": len(recs), "hello_s": [h for r in recs for h in r["hello_s"]],
            "errors": [r["error"] for r in recs if "error" in r] + [c for r in recs for c in r.get("closes", [])],
            "first_text_s": {"p50": q(onset, .5), "p90": q(onset, .9), "n": len(onset)},
            "first_token_lag_s": {"p50": q(first, .5), "p90": q(first, .9)},
            "committed_lag_s": {"p50": q(part, .5), "p90": q(part, .9), "n": len(part)},
            "final_lag_s": {"p50": q(fin, .5), "p90": q(fin, .9), "n": len(fin)},
            "finals_by_reason": {k: sum(1 for r in recs for m in r["msgs"] if m.get("reason") == k)
                                 for k in ("pause", "cap", "flush")}}


async def main():
    url, clip, out = sys.argv[1:4]
    args = sys.argv[4:]
    opt = lambda k, d: float(args[args.index(k) + 1]) if k in args else d
    start, secs, n, drop = opt("--from", 0), opt("--secs", 120), int(opt("--streams", 1)), opt("--drop-at", None)
    spacing, stagger = opt("--spacing", 37), opt("--stagger", 0)
    token = os.environ.get("LAO_TOKEN", "")
    pcms = [load(clip, start + i * spacing, secs) for i in range(n)]
    rows, stop = [], asyncio.Event()
    poller = asyncio.ensure_future(poll_info(url, rows, stop)) if "--info" in args else None

    async def later(i, p):
        await asyncio.sleep(i * stagger)
        return await stream(url, token, p, drop if i == 0 else None, "--text" in args)

    t_start = time.time()
    recs = await asyncio.gather(*[later(i, p) for i, p in enumerate(pcms)])
    t_end = time.time()
    stop.set()
    if poller:
        await poller
    res = {"summary": summary(recs), "streams": recs}
    if poller:
        res["summary"]["info"] = info_summary(rows, t_start + n * stagger + 5, t_end - 5)
        res["info_rows"] = rows
    json.dump(res, open(out, "w"))
    print(json.dumps(res["summary"]))


if __name__ == "__main__":
    asyncio.run(main())
