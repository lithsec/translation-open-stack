"""Compare the commit policies of simultaneous rooms on one recording: how soon the voice comes, how far behind it
gets when the clips are played one after another, how much voice there is, and the texts side by side.

    python tools/stream_bench.py run --audio talk.wav --policy sentence --policy alignatt --langs es,fr --out work/
    python tools/stream_bench.py compare work/sentence.json work/alignatt.json --text

`run` plays the recording (a 24 kHz mono WAV, or raw 16-bit samples) into a room of its own at the speed of speech,
once for each policy, and writes what every language received and when. `compare` prints the numbers; the first file is
the one the others are compared with. The files hold the texts: keep them where the recording may be.

  first voice   seconds from the start of the recording to the first clip
  waits         how long a clip waits for the ones before it to be over: median, longest, and the last clip's
  ends          seconds from the end of the recording to the end of the last clip
  voice/speech  seconds of voice for each second of the recording
  sooner        the voice's mean time of playing, against the first file's: seconds the listener is nearer to the speaker
  pieces        texts sent, their median length in words, and how many have fewer than 4
  faster        (with --catch-up) the share of the voice that was said faster, how much faster on average, and the most
  tight         (with --tighten) the texts for which a shorter wording was asked
"""
import argparse
import asyncio
import json
import os
import pathlib
import statistics
import time
import uuid
import wave
from urllib.parse import urlencode

RATE = 24000
FRAME = RATE // 10 * 2          # 100 ms of 16-bit samples


def samples(path, start, seconds):
    if str(path).endswith(".wav"):
        with wave.open(str(path)) as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
                raise SystemExit(f"{path}: 24 kHz mono 16-bit, please")
            data = w.readframes(w.getnframes())
    else:
        data = pathlib.Path(path).read_bytes()
    a = int(start * RATE) * 2
    return data[a:a + int(seconds * RATE) * 2] if seconds else data[a:]


async def play(url, token, audio, policy, langs, src, after, more=None):
    """One room: {"seconds", "policy", "heard": [[t, text]], "langs": {lang: {"texts": [[t, text, tight]],
    "clips": [[t, seconds, speed]]}}}. `more`: parameters of the room."""
    import websockets
    room = "bench-" + uuid.uuid4().hex[:12]
    headers = {"Authorization": f"Bearer {token}"} if token else None
    out = {"policy": policy, "seconds": len(audio) / 2 / RATE, "heard": [],
           "langs": {lang: {"texts": [], "clips": []} for lang in langs}}
    socks, t0, last = {}, None, time.perf_counter()

    async def hear(lang, ws):
        nonlocal last
        speed = 1.0
        async for m in ws:
            now = time.perf_counter()
            t = round(now - t0, 3) if t0 else 0.0
            if isinstance(m, bytes):
                out["langs"][lang]["clips"].append([t, len(m) / 2 / RATE, speed])
            else:
                m = json.loads(m)
                if m["type"] == "error":
                    raise SystemExit(f"{lang}: {m['detail']}")
                if m["type"] == "transcript":
                    out["langs"][lang]["texts"].append([t, m["delta"], bool(m.get("tight"))])
                elif m["type"] == "pace":
                    speed = m["speed"]
                elif m["type"] == "inputTranscript" and lang == langs[0]:
                    out["heard"].append([t, m["text"]])
                else:
                    continue
            last = now

    for lang in langs:          # the first is the room's microphone
        q = urlencode({"lang": lang, "src": src, "room": room, "stream": 1, "policy": policy, **(more or {})})
        socks[lang] = await websockets.connect(f"{url}/translate?{q}", additional_headers=headers, max_size=None)
        hello = json.loads(await socks[lang].recv())
        if hello["type"] != "hello":
            raise SystemExit(f"{lang}: {hello}")
    ears = [asyncio.create_task(hear(lang, ws)) for lang, ws in socks.items()]
    mic, t0, i = socks[langs[0]], time.perf_counter(), 0
    end = None
    while end is None or time.perf_counter() < max(end, last) + after:       # silence until nothing more comes
        frame = audio[i * FRAME:(i + 1) * FRAME]
        if not frame and end is None:
            end = time.perf_counter()
        await mic.send(frame.ljust(FRAME, b"\0"))
        i += 1
        await asyncio.sleep(max(0, t0 + i * 0.1 - time.perf_counter()))
        for ear in ears:
            if ear.done():
                ear.result()
                raise SystemExit("the server closed a connection")
    for ear in ears:
        ear.cancel()
    for ws in socks.values():
        await ws.close()
    return out


def playout(clips):
    """[(start, wait, seconds)] when each clip starts as soon as it is there and the one before it is over."""
    free, out = 0.0, []
    for t, s, *_ in clips:
        start = max(t, free)
        out.append((start, start - t, s))
        free = start + s
    return out


def measure(seconds, lang):
    played = playout(lang["clips"])
    words = [len(text.split()) for _, text, *_ in lang["texts"]]
    if not played:
        return None
    voice = sum(s for _, _, s in played)
    waits = [w for _, w, _ in played]
    return {"first": played[0][0], "wait_median": statistics.median(waits), "wait_max": max(waits),
            "wait_last": waits[-1], "ends": played[-1][0] + played[-1][2] - seconds, "ratio": voice / seconds,
            "mean": sum((start + s / 2) * s for start, _, s in played) / voice,
            "pieces": len(words), "words": statistics.median(words or [0]), "short": sum(w < 4 for w in words),
            "all_words": sum(words), **faster(lang)}


def faster(lang):
    sped = [(s, speed[0]) for _, s, *speed in lang["clips"] if speed and speed[0] > 1]
    voice, of = sum(s for s, _ in sped), sum(c[1] for c in lang["clips"])
    return {"sped": voice / of if of else 0, "speed": sum(s * v for s, v in sped) / voice if voice else 1,
            "speed_max": max([v for _, v in sped], default=1), "tight": sum(bool(x[2:] and x[2]) for x in lang["texts"])}


def compare(runs, text=False):
    lines = []
    for lang in runs[0]["langs"]:
        lines.append(f"\n{lang}        first voice   waits median/longest/last   ends   voice/speech   sooner   "
                     "pieces (median words, under 4)   words")
        base = None
        for run in runs:
            m = measure(run["seconds"], run["langs"][lang])
            if m is None:
                lines.append(f"  {run['policy']:<9} no voice")
                continue
            base = base if base is not None else m["mean"]
            lines.append(f"  {run['policy']:<9} {m['first']:>6.1f} s   {m['wait_median']:>6.1f} /{m['wait_max']:>5.1f} /"
                         f"{m['wait_last']:>5.1f} s   {m['ends']:>5.1f} s   {m['ratio']:>6.2f}   {base - m['mean']:>+9.1f} s   "
                         f"{m['pieces']:>4} ({m['words']:g}, {m['short']})   {m['all_words']}"
                         + (f"   {m['sped']:.0%} faster, by {m['speed'] - 1:.0%} (most {m['speed_max'] - 1:.0%})"
                            if m["sped"] else "") + (f"   {m['tight']} tight" if m["tight"] else ""))
        if text:
            for run in runs:
                lines.append(f"\n  --- {lang}, {run['policy']}: when sent, when heard, and the text")
                # a text and its clips come together: the clip heard is the first that arrives from just before it on
                played = list(zip(run["langs"][lang]["clips"], playout(run["langs"][lang]["clips"])))
                for t, said, *tight in run["langs"][lang]["texts"]:
                    at = next((p[0] for (arrived, *_), p in played if arrived >= t - 0.05), None)
                    lines.append(f"  {t:7.1f} {'' if at is None else format(at, '.1f'):>7}  {said.strip()}{' (tight)' if any(tight) else ''}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    r = sub.add_parser("run")
    r.add_argument("--url", default="ws://127.0.0.1:8790")
    r.add_argument("--audio", required=True)
    r.add_argument("--start", type=float, default=0)
    r.add_argument("--seconds", type=float, default=0, help="0: to the end")
    r.add_argument("--policy", action="append", required=True)
    r.add_argument("--name", help="of the file written, when it is not the policy")
    r.add_argument("--langs", default="es,fr")
    r.add_argument("--catch-up", nargs="?", const="1", default="0", choices=["0", "1", "early"])
    r.add_argument("--tighten", action="store_true")
    r.add_argument("--src", default="en")
    r.add_argument("--after", type=float, default=15, help="seconds without news that end a run")
    r.add_argument("--out", required=True)
    c = sub.add_parser("compare")
    c.add_argument("runs", nargs="+")
    c.add_argument("--text", action="store_true")
    a = ap.parse_args()
    if a.do == "compare":
        runs = []
        for f in a.runs:
            runs.append({**json.loads(pathlib.Path(f).read_text()), "policy": pathlib.Path(f).stem})
        print(compare(runs, a.text))
        return
    audio = samples(a.audio, a.start, a.seconds)
    pathlib.Path(a.out).mkdir(parents=True, exist_ok=True)
    for policy in a.policy:
        run = asyncio.run(play(a.url.rstrip("/"), os.environ.get("STACK_TOKEN", ""), audio, policy, a.langs.split(","),
                               a.src, a.after, {"catch_up": a.catch_up, "tighten": int(a.tighten)}))
        f = pathlib.Path(a.out) / f"{a.name or policy}.json"
        f.write_text(json.dumps(run, ensure_ascii=False))
        print(f"wrote {f}")


if __name__ == "__main__":
    main()
