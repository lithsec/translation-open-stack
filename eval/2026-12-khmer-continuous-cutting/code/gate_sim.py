# The app's turn gate (lithos-translate LithosSpike/TurnRules.swift TurnGate + GateFloor.swift, build 67, floor cap
# and guard on) ported to Python, and the turn-ending variants under test, each a pure function of the 100 ms chunks'
# levels and the turn's length. Variant A is the app's `longTurns`; `--check SWIFT.json` compares A's pieces with the
# app's own compiled gate (the drive tool of PR #161's replay) and fails on any difference.
# Writes OUT/<lang>_<variant>.json in the drive tool's format: per clip the pieces (byte range a-b of the clip's PCM,
# start, speech_start, speech_end, close in s; why: quiet | max | pause (D's look-back cut)).
#   python3 -I gate_sim.py CLIPS_DIR LANG OUT_DIR [--check swift_A.json] VARIANT...
import json, os, sys
import numpy as np

F32 = np.float32
CH = 3200  # bytes per 100 ms chunk of 16 kHz PCM16


class Floor:
    """GateFloor (cap on): the noise floor, the loud test, the speech level and the held-open guard."""
    def __init__(self):
        self.floor, self.speech, self.recent = F32(0.01), F32(0), []

    def loud(self, rms, open_):
        rms = F32(rms)
        if not open_:
            self.floor = F32(self.floor * F32(0.95) + rms * F32(0.05))
            if self.speech > 0 and self.floor > self.speech / F32(5): self.floor = F32(self.speech / F32(5))
            self.recent = []
        else:
            self.recent.append(rms)
            if len(self.recent) > 50: self.recent.pop(0)
            if len(self.recent) == 50:
                s = sorted(self.recent); q, med = s[0], s[25]
                if q > F32(0.4) * med and F32(0.7) * q > self.floor:
                    self.floor, self.speech = F32(F32(0.7) * q), F32(0)
        loud = rms > max(F32(0.012), F32(self.floor * F32(2.5)))
        if self.speech == 0 and loud: self.speech = rms
        elif loud: self.speech = F32(self.speech + (rms - self.speech) * F32(0.1))
        else: self.speech = F32(self.speech * F32(0.999))
        return bool(loud)


def rules_end(chunks, quiet, end_q, long_after=None, long_q=None, min_speech=25, short_hold=15, steps=None):
    """TurnRules.ends: `steps` [(from_chunks, quiet_chunks), ...] generalises longAfterChunks to several steps."""
    need = end_q
    for at, q in (steps or ([(long_after, long_q)] if long_after else [])):
        if chunks >= at: need = q
    if quiet < need: return False
    if chunks - quiet < min_speech and quiet < max(need, short_hold): return False
    return True


# Each variant: ends(turn) -> None | "end" | ("cut", k); turn = dict(chunks, quiet, loud[], rms[]) of the open turn.
def V_rules(**kw):
    return lambda t: "end" if rules_end(t["chunks"], t["quiet"], **kw) else None

def V_D(t0, t1, dip=0.5, **kw):
    """B's rule until the turn reaches t1 chunks; then cut at the best pause in [t0, t1): the longest run of chunks
    either not loud or under `dip` x the turn's median loud level (then the lowest mean level, then the latest),
    after the first half of the run; no such chunk: cut at the window's end. The rest starts the next turn."""
    base = V_rules(**kw)
    def f(t):
        r = base(t)
        if r or t["chunks"] < t1: return r
        n = len(t["rms"]); w0, w1 = n - (t["chunks"] - t0), n   # the window, in the turn's chunk indices
        louds = [x for x, l in zip(t["rms"], t["loud"]) if l]
        bar = dip * float(np.median(louds)) if louds else 0
        isdip = [(not t["loud"][i]) or t["rms"][i] < bar for i in range(n)]
        runs, i = [], max(w0, 0)
        while i < w1:
            if isdip[i]:
                j = i
                while j < w1 and isdip[j]: j += 1
                runs.append((j - i, -float(np.mean(t["rms"][i:j])), i, j)); i = j
            else: i += 1
        if not runs: return ("cut", n)
        L, _, a, b = max(runs)
        return ("cut", a + (L + 1) // 2)
    return f

A_KW = dict(end_q=9, long_after=80, long_q=5)
VARIANTS = {
    "A": V_rules(**A_KW),                                                     # build 67 longTurns
    "B": V_rules(end_q=9, long_after=40, long_q=5),                           # 0.5 s past 4 s
    "C1": V_rules(end_q=9, steps=[(40, 6), (80, 4)]),                         # 0.9 / 0.6 from 4 s / 0.4 from 8 s
    "C2": V_rules(end_q=9, steps=[(30, 5), (60, 3)]),                         # 0.9 / 0.5 from 3 s / 0.3 from 6 s
    "C3": V_rules(end_q=9, steps=[(40, 5), (60, 4), (80, 3)]),                # 0.9 / 0.5 from 4 / 0.4 from 6 / 0.3 from 8 s
    "D6": V_D(40, 60, end_q=9, long_after=40, long_q=5),                      # B, and at 6 s cut at 4-6 s's best pause
    "D8": V_D(60, 80, end_q=9, long_after=40, long_q=5),                      # B, and at 8 s cut at 6-8 s's best pause
    "E": V_rules(end_q=4, min_speech=0),                                      # recognition pieces at 0.4 s
    "E3": V_rules(end_q=3, min_speech=0),                                     # recognition pieces at 0.3 s
}


def rms_chunks(pcm):
    n = len(pcm) // CH
    x = np.frombuffer(pcm[: n * CH], dtype="<i2").astype(np.float64).reshape(n, 1600) / 32768
    return np.sqrt((x ** 2).mean(axis=1)).astype(np.float32)


def run(pcm, ends, max_chunks=150):
    levels = rms_chunks(pcm)
    fl, pieces, dropped = Floor(), [], []
    is_open, preroll, quiet, s0 = False, 0, 0, 0     # s0: the utterance's first chunk (preroll included)
    turn_first = 0                                     # the chunk that opened it (turn length counts from here)
    loud_at = []                                       # per chunk of the utterance: loud?
    first_loud = last_loud = 0.0

    def emit(k, now, why):
        nonlocal s0, loud_at
        a, b = s0 * CH, k * CH
        lt = [s0 + i for i, l in enumerate(loud_at[: k - s0]) if l]
        p = {"a": a, "b": b, "start": s0 / 10, "close": (now + 1) / 10, "why": why,
             "speech_start": lt[0] / 10 if lt else s0 / 10, "speech_end": (lt[-1] + 1) / 10 if lt else k / 10}
        (pieces if b - a >= 3 * CH else dropped).append(p)

    for i, r in enumerate(levels):
        was = is_open
        loud = fl.loud(r, was)
        if loud:
            if not was:
                is_open = True; s0 = i - preroll; preroll = 0; turn_first = i
                loud_at = [False] * (i - s0)
            quiet = 0; loud_at.append(True)
        elif was:
            loud_at.append(False); quiet += 1
        else:
            preroll = min(3, preroll + 1)
        if is_open and (was and not loud):
            t = {"chunks": i - turn_first + 1, "quiet": quiet, "loud": loud_at[turn_first - s0:],
                 "rms": [float(x) for x in levels[turn_first: i + 1]]}
            d = ends(t)
            if d == "end":
                emit(i + 1, i, "quiet"); is_open = False; quiet = 0; loud_at = []; continue
            if isinstance(d, tuple):
                k = turn_first + d[1]
                emit(k, i, "pause")
                loud_at = loud_at[k - s0:]; s0 = turn_first = k
                quiet = 0
                for l in reversed(loud_at):
                    if l: break
                    quiet += 1
                if not any(loud_at): is_open = False; loud_at = []; quiet = 0
                continue
        elif is_open and loud and not was:
            pass
        elif is_open and loud:
            # D's window check also runs on loud chunks (a speaker who never pauses is cut at the window's end).
            t = {"chunks": i - turn_first + 1, "quiet": 0, "loud": loud_at[turn_first - s0:],
                 "rms": [float(x) for x in levels[turn_first: i + 1]]}
            d = ends(t)
            if isinstance(d, tuple):
                k = turn_first + d[1]
                emit(k, i, "pause")
                loud_at = loud_at[k - s0:]; s0 = turn_first = k; quiet = 0
                if not any(loud_at): is_open = False; loud_at = []
                continue
        if is_open and (i + 1 - s0) >= max_chunks:
            emit(i + 1, i, "max"); is_open = False; quiet = 0; loud_at = []
    return pieces, dropped


if __name__ == "__main__":
    clips_dir, lang, out = sys.argv[1:4]; rest = sys.argv[4:]
    check = None
    if rest and rest[0] == "--check": check = json.load(open(rest[1])); rest = rest[2:]
    meta = json.load(open(os.path.join(clips_dir, lang, "clips.json")))["clips"]
    os.makedirs(out, exist_ok=True)
    for v in rest:
        res = []
        for c in meta:
            pcm = open(os.path.join(clips_dir, lang, c["clip"] + ".raw"), "rb").read()
            ps, dr = run(pcm, VARIANTS[v])
            res.append({"clip": c["clip"], "pieces": ps, "dropped": dr})
        json.dump({"rules": v, "clips": res}, open(os.path.join(out, f"{lang}_{v}.json"), "w"))
        print(lang, v, sum(len(c["pieces"]) for c in res), "pieces", flush=True)
        if check and v == "A":
            bad = 0
            for mine, sw in zip(res, check["clips"]):
                a = [(p["a"], p["b"], p["why"]) for p in mine["pieces"]]
                b = [(p["a"], p["b"], p["why"]) for p in sw["pieces"]]
                if a != b: bad += 1; print("  differs:", mine["clip"], a[:4], b[:4])
            print("  A vs the app's compiled gate:", "identical" if not bad else f"{bad} clips differ")
            if bad: sys.exit(1)
