# Does the app's turn gate drop speech? Clean read speech, known noise added at known SNRs, the gate run on it, and
# what it sent compared with where the clean speech was. Local signal processing only; no requests.
#
#   python3 -I gate_sim.py DATA PIECES OUT.json
#     DATA:   the FLEURS sets fetch.py wrote (DATA/<cfg>/set.json and its WAVs)
#     PIECES: pieces_clips.py's output at LEVEL 0.05 (PIECES/<code>/clips.json, clipNN.raw), for the artifact check
#
# The gate (lithos-translate LithosSpike/RouteHearHub.swift gate()/finish(); the same floor rule is in AzureStreamHub
# .gate() and StandardTranslateSession's StandardHub.gate()): 100 ms chunks, RMS in Float32; while the gate is shut the
# floor moves 5% toward each chunk's RMS (it starts at 0.01); a chunk is loud above max(0.012, floor * 2.5); a loud
# chunk opens the gate with up to `pre` preroll chunks; `end` quiet chunks in a row close it. RouteHearHub (pre 3,
# end 6): a piece over 15 s is cut there, one under 0.3 s is dropped unheard. The two streaming hubs send what the gate
# lets through (AzureStreamHub pre 5, end 10; StandardHub pre 3, end 4) with no minimum or maximum. The gate's
# decisions depend only on each chunk's RMS, so it runs on the RMS sequence; check_port() confirms it cuts the same
# pieces as pieces_gate.py's line-for-line port on the earlier clips.
#
# Floor rules ("current" is the app's; the others are candidates, simulated only):
#   current  shut gate: floor += (rms - floor) * 0.05
#   a        the same, but only from chunks under 1.5 * floor
#   b        shut gate: falls fast toward quieter chunks (0.3), rises slowly toward louder ones (0.005)
#   c        current, then floor <= speech / 5, speech = the loud chunks' level (10% per loud chunk; else x0.999 a chunk)
#   b-always b, updated on every chunk, the gate open or shut (as the app's SpeechGate, NearVoiceGate and AudioIO's
#            room floor already track theirs)
#
# Speech: FLEURS recordings whose own SNR is at least 35 dB (median 20 ms frame level against the 10th percentile,
# measured below), 6 languages x 5 clips x 5 sentences in set order, trimmed of their silence as pieces_clips.py does,
# each sentence brought to LEVEL (its 75th-percentile 100 ms RMS: 0.05, AirPods in a logged call, and 0.12, the phone),
# joined by 0.6-1.5 s pauses after a 1 s lead. The pauses are digital silence before noise is added.
# Noise, scaled so LEVEL / noise RMS is the SNR: pink (stationary, 1/f); babble (6 other FLEURS speakers, continuous,
# summed); step (pink at 30 dB, plus a pink burst at the SNR from 3 s to 13 s, 50 ms ramps); swell (the same burst
# rising over 5 s from 3 s, so the floor can follow it up, then stopping at 13 s). Seeded (2026).
# NearVoiceGate (LithosSpike/SpeechGate.swift), ported on chunk RMS: a held chunk becomes uniform noise at
# min(floor, 0.01) (its RMS taken as that level * 1.7 / sqrt(3)), and the held chunks (up to 5) go out again, real,
# before the chunk that passes; its 20 ms fade-in is left out.
# Clean-speech activity: a 100 ms chunk of the clean track over 0.1 * LEVEL (-20 dB) is active, over 0.5 * LEVEL
# (-6 dB) strong. Recall: the share of active (strong) chunks inside what the gate sent.
import json, os, sys
import numpy as np, soundfile as sf

RATE, CH = 16000, 1600
F32 = np.float32
LANGS = ["km_kh", "mn_mn", "es_419", "fr_fr", "ne_np", "ar_eg"]
BABBLE = ["en_us", "de_de", "it_it", "ru_ru", "ja_jp", "pt_br", "nl_nl", "pl_pl"]
SNRS = [40, 30, 20, 15, 10, 8, 6]
LEVELS = [0.05, 0.12]
KINDS = ["pink", "babble", "step", "swell"]
HUBS = {"route": dict(pre=3, end=6, pieces=True), "azure": dict(pre=5, end=10, pieces=False),
        "standard": dict(pre=3, end=4, pieces=False)}
RULES = ["current", "a", "b", "c", "b-always"]
# Which rules each hub runs; "+near": NearVoiceGate (Talk at the table, Pair) in front of the hub.
RUNS = {"route": RULES, "azure": ["current", "b", "b-always"], "standard": ["current", "b"],
        "route+near": RULES, "azure+near": ["current", "b", "b-always"]}
MIN_SNR = 35.0


# --- audio ---------------------------------------------------------------------------------------------------------

def read(path):
    x, sr = sf.read(path, dtype="float32"); assert sr == RATE and x.ndim == 1
    return np.clip(x, -1, 1).astype(np.float64)

def own_snr(x):
    """A recording's own SNR (dB): the 75th-percentile 100 ms RMS against the 10th-percentile 20 ms frame RMS."""
    n = len(x) // 320; f = np.sqrt((x[: n * 320].reshape(n, 320) ** 2).mean(1))
    m = len(x) // CH; c = np.sqrt((x[: m * CH].reshape(m, CH) ** 2).mean(1))
    return float(20 * np.log10(np.percentile(c, 75) / max(np.percentile(f, 10), 1e-7)))

def trim(x):
    """As pieces_clips.trim (20 ms frames, loud over a tenth of the 90th percentile, 160 ms kept either side)."""
    n = len(x) // 320
    r = np.sqrt((x[: n * 320].reshape(n, 320) ** 2).mean(axis=1))
    loud = np.where(r > max(np.percentile(r, 90) * 0.1, 30 / 32768))[0]
    if not len(loud): return x
    lo, hi = max(0, loud[0] - 8), min(n, loud[-1] + 9)
    return x if (hi - lo) < 0.4 * n else x[lo * 320: hi * 320]

def p75(x):
    n = len(x) // CH
    return np.percentile(np.sqrt((x[: n * CH].reshape(n, CH) ** 2).mean(1)), 75)

def chunk_rms(pcm16):
    """The app's per-chunk RMS: Float32 samples / 32768, sqrt(sum / n), full chunks only."""
    n = len(pcm16) // CH
    x = pcm16[: n * CH].astype(F32).reshape(n, CH) / F32(32768)
    return np.sqrt((x * x).sum(axis=1, dtype=F32) / F32(CH)).astype(F32)

def to16(x):
    return np.clip(np.round(x * 32768), -32768, 32767).astype("<i2")

def pink(n, rng):
    w = rng.normal(0, 1, n); spec = np.fft.rfft(w); f = np.fft.rfftfreq(n, 1 / RATE)
    spec /= np.sqrt(np.maximum(f, 20.0)); y = np.fft.irfft(spec, n)
    return y / np.sqrt((y ** 2).mean())


# --- the gate ------------------------------------------------------------------------------------------------------

def gate(r, rule="current", pre=3, end=6, pieces=True):
    """Runs the gate over chunk RMS `r`. Returns (sent: bool per chunk, floor per chunk (after its update), the chunks
    that opened it,
    pieces as (first, last+1) chunk ranges; for a streaming hub each open-to-close run)."""
    n = len(r); sent = np.zeros(n, bool); floors = np.empty(n, F32)
    floor, speech = F32(0.01), F32(0)
    is_open, quiet, preroll, a, b, out, opens = False, 0, [], 0, 0, [], []
    k95, k05, lo_bar, k25 = F32(0.95), F32(0.05), F32(0.012), F32(2.5)

    def finish():
        nonlocal is_open, quiet, a, b
        if not pieces or b - a >= 3:  # RouteHearHub: under 0.3 s (minBytes) is dropped unheard
            out.append((a, b)); sent[a:b] = True
        is_open, quiet = False, 0; a = b = 0

    for i in range(n):
        x = r[i]
        if not is_open:
            if rule == "current" or rule == "c":
                floor = F32(floor * k95 + x * k05)
            elif rule == "a":
                if x < floor * F32(1.5): floor = F32(floor * k95 + x * k05)
            elif rule == "b":
                floor = F32(floor + (x - floor) * (F32(0.3) if x < floor else F32(0.005)))
        if rule == "b-always":
            floor = F32(floor + (x - floor) * (F32(0.3) if x < floor else F32(0.005)))
        if rule == "c" and speech > 0 and floor > speech / F32(5):
            floor = F32(speech / F32(5))
        floors[i] = floor
        loud = x > max(lo_bar, floor * k25)
        if rule == "c":
            speech = x if speech == 0 and loud else F32(speech + (x - speech) * F32(0.1)) if loud else F32(speech * F32(0.999))
        if loud:
            if not is_open:
                is_open = True; opens.append(i)
                a = preroll[0] if preroll else i; preroll = []
            quiet = 0; b = i + 1
        elif is_open:
            b = i + 1; quiet += 1
            if quiet >= end: finish()
        else:
            preroll.append(i)
            if len(preroll) > pre: preroll.pop(0)
        if pieces and is_open and b - a >= 150: finish()  # 15 s (maxBytes)
    if is_open: finish()
    return sent, floors, opens, out


def check_port(pieces_dir):
    """The RMS-sequence gate cuts exactly the pieces pieces_gate.py does (its line-for-line port), on the earlier clips."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import pieces_gate
    n = 0
    for code in ["km", "lo", "mn"]:
        meta = json.load(open(os.path.join(pieces_dir, code, "clips.json")))
        for c in meta["clips"][:6]:
            pcm = open(os.path.join(pieces_dir, code, c["clip"] + ".raw"), "rb").read()
            ref = [(p["a"] // 3200, p["b"] // 3200) for p in pieces_gate.pieces(pcm)]
            _, _, _, mine = gate(chunk_rms(np.frombuffer(pcm, "<i2")))
            assert ref == mine, (code, c["clip"], ref[:5], mine[:5])
            n += 1
    return n


def near(r):
    """NearVoiceGate on chunk RMS: (output RMS per chunk sent on, its source chunk, whether it is the real audio)."""
    floor, near_level, quiet, ring = 0.003, 0.02, 9, []
    o_r, o_src, o_real = [], [], []
    for i, x in enumerate(r.astype(float)):
        floor = x if x < floor else floor + (x - floor) * 0.005
        if x > max(floor * 3, 0.002) and x > near_level: near_level += (x - near_level) * 0.3
        else: near_level = max(near_level * 0.995, floor * 4, 0.004)
        if x >= max(near_level * 0.25, floor * 3, 0.002):
            for j in (ring if quiet > 8 else []) + [i]:
                o_r.append(r[j]); o_src.append(j); o_real.append(True)
            ring, quiet = [], 0
            continue
        quiet += 1
        if quiet <= 8:
            o_r.append(x); o_src.append(i); o_real.append(True)
            continue
        ring.append(i)
        if len(ring) > 5: ring.pop(0)
        o_r.append(min(floor, 0.01) * 1.7 / np.sqrt(3)); o_src.append(i); o_real.append(False)
    return np.array(o_r, F32), np.array(o_src), np.array(o_real)


def run(r, hub, rule):
    """The gate as `hub` hears `r`: (sent per source chunk, floor per source chunk, opening chunks (source), pieces)."""
    hp = HUBS[hub.split("+")[0]]
    if "+near" not in hub:
        return gate(r, rule, **hp)
    o, src, real = near(r)
    sent_o, fl_o, opens, pcs = gate(o, rule, **hp)
    sent = np.zeros(len(r), bool); sent[src[sent_o & real]] = True
    floors = np.zeros(len(r), F32); floors[src[::-1]] = fl_o[::-1]  # the floor at each chunk's first appearance
    return sent, floors, [int(src[k]) for k in opens], pcs


# --- clips ---------------------------------------------------------------------------------------------------------

def build_speech(data):
    """Per language: 5 clips of 5 high-SNR sentences, each as a list of (unit-level float speech, gap seconds)."""
    rnd = np.random.default_rng(2026); out, snrs = {}, {}
    for cfg in LANGS:
        sset = json.load(open(os.path.join(data, cfg, "set.json"))); good, all_snr = [], []
        for s in sset:
            x = read(os.path.join(data, cfg, s["file"])); v = own_snr(x); all_snr.append(v)
            if v >= MIN_SNR and len(x) / RATE <= 25 and len(good) < 25:
                y = trim(x); good.append(y / p75(y))
        snrs[cfg] = {"n": len(all_snr), "p10": round(float(np.percentile(all_snr, 10)), 1),
                     "p50": round(float(np.percentile(all_snr, 50)), 1), "at_least_35": int(sum(v >= MIN_SNR for v in all_snr))}
        assert len(good) == 25, (cfg, len(good))
        out[cfg] = [[(good[c * 5 + j], round(float(rnd.uniform(0.6, 1.5)), 2)) for j in range(5)] for c in range(5)]
    return out, snrs

def babble_pool(data):
    pool = []
    for cfg in BABBLE:
        sset = json.load(open(os.path.join(data, cfg, "set.json")))
        for s in sset[:12]:
            y = trim(read(os.path.join(data, cfg, s["file"]))); pool.append(y / np.sqrt((y ** 2).mean()))
    return pool

def babble(n, pool, rng, talkers=6):
    out = np.zeros(n)
    for _ in range(talkers):
        parts, t = [], 0
        while t < n + RATE:
            y = pool[rng.integers(len(pool))]; parts.append(y); t += len(y)
        y = np.concatenate(parts); off = rng.integers(RATE)
        out += y[off: off + n]
    return out / np.sqrt((out ** 2).mean())

def clip_tracks(sentences):
    """(clean float track at unit level, its length)."""
    parts = [np.zeros(RATE)]
    for y, gap in sentences:
        parts += [y, np.zeros(int(gap * RATE))]
    return np.concatenate(parts)

def noise_track(kind, n, snr, level, pool, rng):
    """Noise at `snr` against `level`, and its designed RMS per chunk (for attributing misses)."""
    nrms = level / 10 ** (snr / 20)
    m = n // CH; env = np.full(m, nrms)
    if kind == "pink":
        return pink(n, rng) * nrms, env
    if kind == "babble":
        return babble(n, pool, rng) * nrms, env
    base_rms = level / 10 ** (30 / 20)
    base = pink(n, rng) * base_rms
    burst = pink(n, rng) * nrms; g = np.zeros(n); a, b = 3 * RATE, min(13 * RATE, n); g[a:b] = 1
    up = int((5.0 if kind == "swell" else 0.05) * RATE); ramp = int(0.05 * RATE)
    g[a: a + up] = np.linspace(0, 1, up); g[b - ramp: b] = np.linspace(1, 0, ramp)
    env = np.full(m, base_rms); env[30:130] = np.sqrt(base_rms ** 2 + (nrms * g[30 * CH: 130 * CH: CH]) ** 2)
    return base + burst * g, env


# --- measures ------------------------------------------------------------------------------------------------------

def lockouts(sent, active):
    """Runs of chunks the gate didn't send holding over 1 s of clean-speech activity: (active chunks, run end)."""
    out, i, n = [], 0, len(sent)
    while i < n:
        if sent[i]: i += 1; continue
        j = i
        while j < n and not sent[j]: j += 1
        k = int(active[i:j].sum())
        if k > 10: out.append((k, j))
        i = j
    return out

def ema(r):
    """The floor a gate that never opened would have: noise alone, 5% a chunk, from 0.01."""
    f, out = F32(0.01), np.empty(len(r), F32)
    for i, x in enumerate(r):
        f = F32(f * F32(0.95) + x * F32(0.05)); out[i] = f
    return out


def main():
    data, pieces_dir, out_path = sys.argv[1:4]
    res = {"port_checked_clips": check_port(pieces_dir)}
    speech, snrs = build_speech(data)
    res["recording_snr"] = snrs
    pool = babble_pool(data)
    rows = []
    for level in LEVELS:
        for kind in KINDS:
            for snr in SNRS:
                acc = {}
                for li, cfg in enumerate(LANGS):
                    for ci, sentences in enumerate(speech[cfg]):
                        rng = np.random.default_rng([2026, li, ci, SNRS.index(snr), KINDS.index(kind)])
                        clean = clip_tracks(sentences) * level
                        noise, env = noise_track(kind, len(clean), snr, level, pool, rng)
                        r = chunk_rms(to16(clean + noise)); rn = chunk_rms(to16(noise)); rc = chunk_rms(to16(clean))
                        m = len(r); env = env[:m]
                        active, strong = rc > 0.1 * level, rc > 0.5 * level
                        nfloor = ema(rn)
                        for hub, rules in RUNS.items():
                            for rule in rules:
                                sent, floors, opens, pcs = run(r, hub, rule)
                                sent_n, _, _, pcs_n = run(rn, hub, rule)
                                a = acc.setdefault((hub, rule), {k: 0.0 for k in (
                                    "active", "active_sent", "strong", "strong_sent", "pieces", "noise_pieces",
                                    "noise_sent_s", "noise_s", "lockouts", "lockout_s", "miss_feedback", "miss_burst",
                                    "miss_noise", "after_burst", "after_burst_sent", "clip_s", "lost02")} | {"floor_ratio": [], "reopen": [], "lang": {}})
                                la = a["lang"].setdefault(cfg, [0, 0]); la[0] += int(active.sum()); la[1] += int((active & sent).sum())
                                a["lost02"] += ((r > 0.02) & active & ~sent).sum() / 10
                                miss = strong & ~sent
                                fb = miss & (floors > 1.5 * nfloor)
                                bu = miss & ~fb & (nfloor > 1.5 * env)
                                a["active"] += active.sum(); a["active_sent"] += (active & sent).sum()
                                a["strong"] += strong.sum(); a["strong_sent"] += (strong & sent).sum()
                                a["miss_feedback"] += fb.sum(); a["miss_burst"] += bu.sum(); a["miss_noise"] += (miss & ~fb & ~bu).sum()
                                a["pieces"] += len(pcs); a["noise_pieces"] += len(pcs_n)
                                a["noise_sent_s"] += sent_n.sum() / 10; a["noise_s"] += m / 10; a["clip_s"] += m / 10
                                lo = lockouts(sent, active)
                                a["lockouts"] += len(lo); a["lockout_s"] += sum(k for k, _ in lo) / 10
                                for k, j in lo:
                                    nxt = next((o for o in opens if o >= j), None)
                                    if nxt is not None: a["reopen"].append(float(r[nxt] / level))
                                if kind in ("step", "swell"):  # the 5 s after the burst ends
                                    w = np.zeros(m, bool); w[130:180] = True
                                    a["after_burst"] += (active & w).sum(); a["after_burst_sent"] += (active & w & sent).sum()
                                shut = active & ~sent
                                if shut.any(): a["floor_ratio"] += list((floors[shut] / nfloor[shut]).astype(float))
                for (hub, rule), a in acc.items():
                    fr = np.array(a.pop("floor_ratio")) if a["floor_ratio"] else np.array([1.0])
                    ro = a.pop("reopen"); near_hub = "+near" in hub
                    rows.append({
                        "level": level, "kind": kind, "snr": snr, "hub": hub, "rule": rule,
                        "recall": round(a["active_sent"] / a["active"], 4),
                        "recall_strong": round(a["strong_sent"] / a["strong"], 4),
                        "strong_missed_s": round(float(a["strong"] - a["strong_sent"]) / 10, 1),
                        "missed_by": None if near_hub else {"floor_raised_by_speech": round(a["miss_feedback"] / 10, 1),
                                      "floor_left_by_burst": round(a["miss_burst"] / 10, 1),
                                      "under_bar_at_noise_floor": round(a["miss_noise"] / 10, 1)},
                        "speech_over_0.02_lost_s_per_min": round(a["lost02"] / a["clip_s"] * 60, 2),
                        "recall_by_language": {k: round(v[1] / v[0], 4) for k, v in a["lang"].items()},
                        "lockouts": int(a["lockouts"]), "lockout_active_s": round(a["lockout_s"], 1),
                        "lockout_reopened_at_level_x": round(float(np.median(ro)), 2) if ro else None,
                        "floor_over_noise_only_floor_when_missed_p50_p90": None if near_hub else [round(float(np.percentile(fr, 50)), 2), round(float(np.percentile(fr, 90)), 2)],
                        "pieces_per_min": round(a["pieces"] / a["clip_s"] * 60, 2),
                        "noise_only_pieces_per_min": round(a["noise_pieces"] / a["noise_s"] * 60, 2),
                        "noise_only_sent_share": round(a["noise_sent_s"] / a["noise_s"], 4),
                        "after_burst_recall": round(a["after_burst_sent"] / a["after_burst"], 4) if a["after_burst"] else None,
                        "speech_s": round(float(a["active"]) / 10, 1),
                    })
                print(level, kind, snr, " ".join(f"{x['hub']}/{x['rule']}={x['recall']:.3f}" for x in rows[-len(acc):]), flush=True)
    res["rows"] = rows
    res["trajectory"] = trajectory(speech, pool)
    res["artifact"] = artifact(data, pieces_dir)
    with open(out_path, "w") as f:  # one row per line
        f.write("{\n" + ",\n".join((f' "{k}": [\n' + ",\n".join("  " + json.dumps(r, separators=(",", ":")) for r in v) + "\n ]")
                                    if k == "rows" else f' "{k}": ' + json.dumps(v, separators=(",", ":")) for k, v in res.items()) + "\n}\n")


def trajectory(speech, pool):
    """One Khmer clip at 0.05, pink at 10 dB: the floor (and the gate's state) every 0.5 s, current rule against b."""
    level, snr = 0.05, 10
    clean = clip_tracks(speech["km_kh"][0]) * level
    noise, _ = noise_track("pink", len(clean), snr, level, pool, np.random.default_rng([2026, 0, 0, SNRS.index(snr), 0]))
    r = chunk_rms(to16(clean + noise)); rc = chunk_rms(to16(clean))
    out = {"level": level, "snr": snr, "noise_rms": round(level / 10 ** (snr / 20), 4), "every_s": 0.5}
    for rule in ["current", "b"]:
        sent, floors, _, _ = gate(r, rule)
        out[rule] = {"floor": [round(float(f), 4) for f in floors[::5]], "sent": [int(s) for s in sent[::5]]}
    out["clean_active"] = [int(x) for x in (rc[::5] > 0.1 * level)]
    return out


def artifact(data, pieces_dir):
    """The earlier clips (pieces_clips.py, LEVEL 0.05): chunks over 0.02 RMS no piece carried, per sentence, by the
    sentence's own recording SNR; and the floor while they were missed."""
    out = {}
    for code, cfg in [("km", "km_kh"), ("lo", "lo_la"), ("mn", "mn_mn")]:
        meta = json.load(open(os.path.join(pieces_dir, code, "clips.json")))
        bins = {"under 15 dB": [0, 0.0, 0.0], "15-25 dB": [0, 0.0, 0.0], "25-35 dB": [0, 0.0, 0.0], "35 dB and over": [0, 0.0, 0.0]}
        total, floors = 0.0, []
        for c in meta["clips"]:
            pcm = np.frombuffer(open(os.path.join(pieces_dir, code, c["clip"] + ".raw"), "rb").read(), "<i2")
            r = chunk_rms(pcm); sent, fl, _, _ = gate(r)
            lost = (r > 0.02) & ~sent; total += lost.sum() / 10; floors += list(fl[lost].astype(float))
            for s in c["sentences"]:
                v = own_snr(read(os.path.join(data, cfg, s["file"])))
                key = "under 15 dB" if v < 15 else "15-25 dB" if v < 25 else "25-35 dB" if v < 35 else "35 dB and over"
                a, b = s["start_ms"] // 100, s["end_ms"] // 100
                bins[key][0] += 1; bins[key][1] += lost[a:b].sum() / 10; bins[key][2] += (b - a) / 10
        out[code] = {"lost_over_0.02_s": round(total, 1),
                     "floor_when_lost_p50": round(float(np.median(floors)), 4) if floors else None,
                     "by_recording_snr": {k: {"sentences": v[0], "lost_s": round(v[1], 1),
                                              "lost_s_per_min": round(v[1] / v[2] * 60, 2) if v[2] else None} for k, v in bins.items()}}
    return out


if __name__ == "__main__":
    main()
