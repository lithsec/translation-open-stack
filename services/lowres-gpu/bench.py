#!/usr/bin/env python3
"""Replay Haitian Creole, Khmer and Lao to lowres-gpu together, in real time, have Fatiman speak at the same time,
and time what comes back.

    STT_TOKEN=... [STT_SIGNING_KEY=...] python3 bench.py URL OUT.json --ht HT.16.raw --ht-streams N
        [--htc-streams C] --km KM.24.raw --km-streams M [--lo LO.24.raw --lo-streams L] [--tts-streams T]
        [--tts-sentences S.json] [--secs 120] [--ht-spacing 50] [--km-spacing 100] [--lo-spacing 100]
        [--ht-texts TEXTS.json] [--htc-texts TEXTS.json] [--tts-wav DIR]

URL: the service (https://...). HT: 16 kHz mono PCM16; KM: 24 kHz mono PCM16 (krama-stt's bench.py resamples it).
Each stream sends 100 ms chunks at real time; stream i starts i * spacing seconds into its clip, so streams don't
hear the same audio. All streams open together.

  ht   /listen?langs=ht&transcribe=ht (omni-stt's protocol, as Live Translation opens it), with STT_TOKEN (no
       claim: the service's default variant, stock). Finals only (omni-stt sends a piece's text when the piece
       ends): lag = arrival minus the piece's end in the audio.
  htc  the same, church-trained: a token signed here with STT_SIGNING_KEY carrying "omni": "church" (lowres.py).
       Its streams start after the ht streams' in the clip (offset by N * spacing), so no two hear the same audio.
  km   /listen?lang=km&rate=16000 (krama-stt's protocol): krama-stt's bench.py stream(), committed and final lags
       as that bench defines them.
  lo   /listen?lang=lo&rate=16000, the same protocol and bench (stock Lao: no claim).
  tts  /speak (Fatiman): each socket speaks the made-up Kreyol sentences of --tts-sentences in turn, voices female6 and
       man2 alternating, until --secs is up; per sentence first audio, total time and audio length (RTF = time /
       audio). --tts-wav DIR keeps stream 0's audio (made-up text only) to compare with another run.

/info is polled every 2 s: GPU utilisation and memory, the container's memory, each engine's CPU, krama's
batches. Writes no text and no audio, only lengths and times, unless --ht-texts names a local file for a hearing
check (analyze-ready: {"log": {"o_ht": [inputTranscript messages with t in ms on the clip's clock]}}). Church
audio and text never leave the machine this runs on.
"""
import asyncio
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("krama_bench", os.path.join(HERE, "..", "krama-stt", "bench.py"))
kb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kb)
q = kb.q


def load16(path, start_s, secs):
    """secs of 16 kHz PCM16 from start_s, wrapping past the clip's end (a short clip still feeds many streams)."""
    b = open(path, "rb").read()
    n = int(secs * 32000) & ~1
    span = max(2, len(b) - n) & ~1
    a = (int(start_s * 32000) & ~1) % span
    return b[a:a + n]


async def ht_stream(url, token, pcm, keep_text=False):
    import websockets
    rec = {"msgs": [], "hello_s": []}
    t = time.time()
    try:
        ws = await websockets.connect(url, additional_headers={"Authorization": f"Bearer {token}"},
                                      max_size=1 << 20, open_timeout=120, ping_interval=None)
        hello = json.loads(await ws.recv())
        assert hello.get("type") == "hello", hello
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"connect: {type(e).__name__}: {str(e)[:120]}"
        rec["audio_s"] = 0
        return rec
    rec["hello_s"].append(round(time.time() - t, 3))
    t0 = time.time()

    async def reader():
        try:
            async for m in ws:
                m = json.loads(m)
                now = time.time() - t0
                if m.get("type") == "inputTranscript":
                    e = {"type": "final", "at": round(now, 3), "start_ms": m["start_ms"], "end_ms": m["end_ms"],
                         "len": len(m.get("text", "")), "lang": m.get("lang")}
                    if keep_text:
                        e["text"] = m.get("text", "")
                    rec["msgs"].append(e)
                elif m.get("type") == "flushed":
                    break
                elif m.get("type") == "error":
                    rec.setdefault("server_errors", []).append(str(m.get("detail"))[:80])
        except Exception as e:  # noqa: BLE001
            rec.setdefault("reader_errors", []).append(type(e).__name__)
        if ws.close_code not in (None, 1000):
            rec.setdefault("closes", []).append(ws.close_code)

    rd = asyncio.ensure_future(reader())
    sent, chunk = 0, 3200
    while sent < len(pcm):
        await asyncio.sleep(max(0, t0 + sent / 32000 - time.time()))
        try:
            await ws.send(pcm[sent:sent + chunk])
        except Exception:  # noqa: BLE001
            rec.setdefault("closes", []).append(ws.close_code)
            break
        sent += chunk
    try:
        await ws.send(json.dumps({"type": "flush"}))
    except Exception:  # noqa: BLE001
        pass
    await asyncio.wait([rd], timeout=30)
    await ws.close()
    rec["audio_s"] = round(len(pcm) / 32000, 1)
    return rec


def ht_summary(recs):
    fin = [m["at"] - m["end_ms"] / 1000 for r in recs for m in r["msgs"]]
    return {"streams": len(recs), "hello_s": [h for r in recs for h in r["hello_s"]],
            "errors": [r["error"] for r in recs if "error" in r] + [c for r in recs for c in r.get("closes", [])]
            + [e for r in recs for e in r.get("server_errors", [])],
            "final_lag_s": {"p50": q(fin, .5), "p90": q(fin, .9), "n": len(fin)}}


async def tts_stream(url, token, sentences, secs, k, wav_dir=None):
    import websockets
    voice = ("female6", "man2")[k % 2]
    rec = {"voice": voice, "rows": [], "hello_s": None}
    t = time.time()
    try:
        ws = await websockets.connect(url, additional_headers={"Authorization": f"Bearer {token}"}, max_size=None,
                                      open_timeout=120, ping_interval=None)
        hello = json.loads(await ws.recv())
        assert hello.get("type") == "hello", hello
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"connect: {type(e).__name__}: {str(e)[:120]}"
        return rec
    rec["hello_s"] = round(time.time() - t, 3)
    rate = hello["rate"]
    t_end = time.time() + secs
    i = 0
    try:
        while time.time() < t_end:
            s = sentences[(i + k) % len(sentences)]
            t = time.time()
            first, pcm = None, bytearray()
            await ws.send(json.dumps({"type": "speak", "text": s, "voice": voice, "id": str(i)}))
            while True:
                m = await ws.recv()
                if isinstance(m, bytes):
                    first = first if first is not None else time.time() - t
                    pcm += m
                    continue
                j = json.loads(m)
                if j["type"] == "error":
                    rec.setdefault("server_errors", []).append(str(j.get("detail"))[:80])
                if j["type"] == "done":
                    break
            total, dur = time.time() - t, len(pcm) / 2 / rate
            rec["rows"].append({"si": (i + k) % len(sentences), "chars": len(s), "first_s": round(first or 0, 3),
                                "total_s": round(total, 3), "audio_s": round(dur, 3),
                                "rtf": round(total / dur, 3) if dur else None})
            if wav_dir and k < 2 and i < len(sentences):
                import wave
                os.makedirs(wav_dir, exist_ok=True)
                with wave.open(os.path.join(wav_dir, f"{voice}-s{(i + k) % len(sentences)}.wav"), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(bytes(pcm))
            i += 1
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    await ws.close()
    return rec


def tts_summary(recs):
    rows = [r for rec in recs for r in rec["rows"]]
    first = [r["first_s"] for r in rows]
    per = [sum(r["total_s"] for r in rec["rows"]) / max(1e-9, sum(r["audio_s"] for r in rec["rows"]))
           for rec in recs if rec["rows"]]
    return {"streams": len(recs), "sentences": len(rows), "hello_s": [r["hello_s"] for r in recs],
            "errors": [r["error"] for r in recs if "error" in r] + [e for r in recs for e in r.get("server_errors", [])],
            "first_audio_s": {"p50": q(first, .5), "p90": q(first, .9), "max": max(first) if first else None},
            "rtf": {"overall": round(sum(r["total_s"] for r in rows) / max(1e-9, sum(r["audio_s"] for r in rows)), 3)
                    if rows else None, "worst_stream": round(max(per), 3) if per else None,
                    "worst_sentence": max((r["rtf"] for r in rows if r["rtf"]), default=None)}}


def info_summary(rows, t_start, t_end):
    rows = [r for r in rows if t_start <= r["at"] <= t_end and "lowres" in r]
    if len(rows) < 2:
        return {}
    a, b = rows[0]["lowres"], rows[-1]["lowres"]
    ua, ub = a["usage"], b["usage"]
    dt = ub["t"] - ua["t"]
    out = {"samples": len(rows), "live_max": {n: max(r["lowres"]["live"].get(n, 0) for r in rows) for n in b["live"]}}
    if dt > 0:
        out["cpu_cores"] = {n: round((ub["engines"][n]["cpu_s"] - ua["engines"][n]["cpu_s"]) / dt, 2)
                            for n in ub["engines"]}
        out["cpu_cores"]["all"] = round((ub["cpu_s"] - ua["cpu_s"]) / dt, 2)
    g = [r["lowres"]["usage"]["gpu_util"] for r in rows if "gpu_util" in r["lowres"]["usage"]]
    if g:
        out["gpu_util_mean"] = round(sum(g) / len(g), 1)
        out["gpu_util_max"] = max(g)
        out["gpu_mem_mb_max"] = max(r["lowres"]["usage"].get("gpu_mem_mb", 0) for r in rows)
    out["mem_mb_max"] = max(r["lowres"]["usage"].get("mem_mb", 0) for r in rows)
    out["rss_mb_max"] = {n: max(r["lowres"]["usage"]["engines"][n]["rss_mb"] for r in rows) for n in ub["engines"]}
    fa = a["info"].get("fatiman", {}).get("engine") or {}
    fz = b["info"].get("fatiman", {}).get("engine") or {}
    if fz.get("steps", 0) > fa.get("steps", 0):
        n = fz["steps"] - fa["steps"]
        out["fatiman"] = {"mean_rows": round((fz["rows"] - fa["rows"]) / n, 2), "step_ms": fz.get("step_ms")}
    ka = a["info"].get("krama", {}).get("engine", {}).get("stats")
    kz = b["info"].get("krama", {}).get("engine", {}).get("stats")
    if ka and kz and kz["passes"] > ka["passes"]:
        n = kz["passes"] - ka["passes"]
        out["krama"] = {"mean_batch": round((kz["decodes"] - ka["decodes"]) / n, 2),
                        "mean_pass_ms": round((kz["gpu_s"] - ka["gpu_s"]) / n * 1000, 1),
                        "max_batch_seen": kz.get("max_batch_seen")}
    return out


async def poll_info(base, token, rows, stop):
    import urllib.request
    loop = asyncio.get_running_loop()
    req = lambda: urllib.request.urlopen(urllib.request.Request(base + "/info", headers={"Authorization": f"Bearer {token}"}),
                                         timeout=5).read()
    while not stop.is_set():
        try:
            r = json.loads(await loop.run_in_executor(None, req))
            r["at"] = time.time()
            rows.append(r)
        except Exception:  # noqa: BLE001
            pass
        try:
            await asyncio.wait_for(stop.wait(), 2)
        except asyncio.TimeoutError:
            pass


async def main():
    url, out = sys.argv[1].rstrip("/"), sys.argv[2]
    args = sys.argv[3:]
    opt = lambda k, d: args[args.index(k) + 1] if k in args else d
    secs = float(opt("--secs", 120))
    nh, nk, nc = int(opt("--ht-streams", 0)), int(opt("--km-streams", 0)), int(opt("--htc-streams", 0))
    nl, nt = int(opt("--lo-streams", 0)), int(opt("--tts-streams", 0))
    ls, lfrom = float(opt("--lo-spacing", 100)), float(opt("--lo-from", 0))
    sentences = json.load(open(opt("--tts-sentences", os.path.join(HERE, "..", "fatiman-tts", "sentences.json"))))
    hs, ks = float(opt("--ht-spacing", 50)), float(opt("--km-spacing", 100))
    hfrom, kfrom = float(opt("--ht-from", 0)), float(opt("--km-from", 0))
    texts, ctexts = opt("--ht-texts", None), opt("--htc-texts", None)
    token = os.environ["STT_TOKEN"]
    ctoken = None
    if nc:
        sys.path.insert(0, os.path.join(HERE, "..", "..", "server"))
        import stack_auth
        ctoken = stack_auth.sign(os.environ["STT_SIGNING_KEY"], "bench:lowres-gpu", 3600, aud="omni-stt",
                                 extra={"omni": "church"})
    base = url.replace("wss://", "https://").replace("ws://", "http://")
    ws_base = base.replace("https://", "wss://").replace("http://", "ws://")
    ht_pcm = [load16(opt("--ht", ""), hfrom + i * hs, secs) for i in range(nh)]
    cfrom = float(opt("--htc-from", hfrom + nh * hs))
    htc_pcm = [load16(opt("--ht", ""), cfrom + i * hs, secs) for i in range(nc)]
    km_pcm = [kb.load(opt("--km", ""), kfrom + i * ks, secs) for i in range(nk)]
    lo_pcm = [kb.load(opt("--lo", ""), lfrom + i * ls, secs) for i in range(nl)]
    rows, stop = [], asyncio.Event()
    poller = asyncio.ensure_future(poll_info(base, token, rows, stop))
    t_start = time.time()
    tasks = [ht_stream(f"{ws_base}/listen?langs=ht&transcribe=ht", token, p, keep_text=bool(texts)) for p in ht_pcm]
    tasks += [ht_stream(f"{ws_base}/listen?langs=ht&transcribe=ht", ctoken, p, keep_text=bool(ctexts))
              for p in htc_pcm]
    tasks += [kb.stream(f"{ws_base}/listen?lang=km&rate=16000", token, p) for p in km_pcm]
    tasks += [kb.stream(f"{ws_base}/listen?lang=lo&rate=16000", token, p) for p in lo_pcm]
    tasks += [tts_stream(f"{ws_base}/speak", token, sentences, secs, k, opt("--tts-wav", None)) for k in range(nt)]
    recs = await asyncio.gather(*tasks)
    t_end = time.time()
    stop.set()
    await poller
    ht, htc, km = recs[:nh], recs[nh:nh + nc], recs[nh + nc:nh + nc + nk]
    lo, tts = recs[nh + nc + nk:nh + nc + nk + nl], recs[nh + nc + nk + nl:]
    strip = lambda rs: [{k: v for k, v in r.items() if k != "msgs"}
                        | {"msgs": [{k: v for k, v in m.items() if k != "text"} for m in r["msgs"]]} for r in rs]
    res = {"summary": {"ht": ht_summary(ht) if nh else None, "htc": ht_summary(htc) if nc else None,
                       "km": kb.summary(km) if nk else None, "lo": kb.summary(lo) if nl else None,
                       "tts": tts_summary(tts) if nt else None, "info": info_summary(rows, t_start + 5, t_end - 5)},
           "ht": strip(ht), "htc": strip(htc),
           "km": km, "lo": lo, "tts": tts, "info_rows": [{"at": r["at"], "lowres": {k: v for k, v in r["lowres"].items() if k != "info"}
                                    | {"krama_stats": r["lowres"]["info"].get("krama", {}).get("engine", {}).get("stats")}}
                                   for r in rows if "lowres" in r]}
    json.dump(res, open(out, "w"))
    for path, rs, start in ((texts, ht, hfrom), (ctexts, htc, cfrom)):
        if path and rs:
            log = [{"type": "inputTranscript", "text": m["text"], "start_ms": m["start_ms"] + start * 1000,
                    "end_ms": m["end_ms"] + start * 1000, "t": round(m["at"] * 1000 + start * 1000),
                    "lang": m.get("lang")} for m in rs[0]["msgs"]]
            json.dump({"log": {"o_ht": log}}, open(path, "w"), ensure_ascii=False)
    print(json.dumps(res["summary"]))


if __name__ == "__main__":
    asyncio.run(main())
