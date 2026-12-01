# Stuck-open guards for the turn gate's floor rule (c), simulated on gate_sim.py's clips and noises. Local signal
# processing only; no requests.
#
#   python3 -I gate_guard.py DATA OUT.json
#   python3 -I gate_guard.py --table OUT.json      (the README's tables)
#
# Rule (c) (gate_sim.py): while the gate is shut the floor moves 5% toward each chunk's RMS, capped at speech / 5,
# speech = the loud chunks' running level (the first loud chunk, then 10% toward each loud chunk, x0.999 a chunk
# otherwise). It never moves while the gate is open, so noise that is over the bar from the first chunk, or that steps
# up over it, holds the gate open. Guards (each on top of (c); the cap applies only while the gate is shut):
#   c        no guard
#   g1-2s    open for >= 2 s: floor = max(floor, the quietest chunk of the last 2 s); if that raised it, speech = 0
#   g1-3s    the same over 3 s
#   g2-002   an always-on noise estimate n (0.3 toward quieter chunks, 0.002 toward louder ones, from 0.01); the bar
#            uses max(floor, n); speech is measured only from chunks over 2.5 n
#   g2-005   the same, rising at 0.005
#   g3       open >= 5 s and no chunk of the last 3 s under 2 x floor: floor = the last 3 s's median, speech = 0
#   g4       open >= 3 s and the last 3 s flat (90th / 10th percentile chunk RMS under 2): floor = their median,
#            speech = 0 (speech rises and falls by syllable; steady noise doesn't)
#   g4-2s    the same over 2 s
#   g5-3s-50 open >= 3 s and even the quietest chunk of the last 3 s is over half their median (speech dips between
#            syllables; steady noise doesn't): floor = max(floor, that quietest chunk), speech = 0
#   g5-3s-40 the same at 40%;  g5-5s-40: over 5 s, at 40%;  g5-8s-40: over 8 s, at 40%
#   g5-5s-40-x07  g5-5s-40, but floor = max(floor, 0.7 x that quietest chunk); -x085: 0.85;
#   g5-5s-35-x085 over 5 s, at 35%, 0.85
# "current" (the app's rule today) is run for reference.
#
# Cases: gate_sim.py's (6 languages x 5 clips of high-SNR FLEURS speech at 0.05 and 0.12 RMS; pink, babble, step,
# swell at 40-6 dB), plus
#   (i)  loud from the first chunk: pink or babble at 0.04 or 0.06 RMS on every chunk, speech at 0.12 or 0.2 RMS
#        (no quiet lead; time to the gate's first shut on the noise alone is reported);
#   (ii) fast continuous speech: 2 clips a language of sentences with their inner pauses cut to 60 ms, joined with no
#        gap, 20-22 s of speech after a 1 s lead and before a 2 s tail, at 0.05 and 0.12 RMS, pink or babble at
#        30, 20 and 10 dB; reported: recall and how often the gate shut while the speech went on (a quiet close; and
#        RouteHearHub's 15 s cuts apart).
import json, os, sys
from multiprocessing import Pool
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gate_sim as G  # noqa: E402

GUARDS = ["current", "c", "g1-2s", "g1-3s", "g2-002", "g2-005", "g3", "g4", "g4-2s", "g5-3s-50", "g5-3s-40", "g5-5s-40", "g5-5s-40-x07", "g5-5s-40-x085", "g5-5s-35-x085", "g5-8s-40"]
HUBS = G.HUBS
CH = G.CH


def gate(r, guard, pre=3, end=6, pieces=True):
    """(sent per chunk, pieces, closes as (chunk, why)). Python floats; the app's arithmetic is Float32."""
    n = len(r); sent = np.zeros(n, bool)
    floor, speech, nz = 0.01, 0.0, 0.01
    rise = 0.002 if guard == "g2-002" else 0.005
    is_open, quiet, preroll, a, b, out, closes = False, 0, [], 0, 0, [], []
    win, opened_for = [], 0  # chunks since the gate opened (the last 8 s), and how many

    def finish(i, why):
        nonlocal is_open, quiet, a, b
        if not pieces or b - a >= 3:
            out.append((a, b)); sent[a:b] = True
        closes.append((i, why)); is_open, quiet = False, 0; a = b = 0

    for i, x in enumerate(r):
        if guard.startswith("g2"):
            nz += (x - nz) * (0.3 if x < nz else rise)
        if not is_open:
            floor = floor * 0.95 + x * 0.05
            if guard != "current" and speech > 0 and floor > speech / 5: floor = speech / 5
        else:
            win.append(x)
            if len(win) > 80: win.pop(0)
            if guard in ("g1-2s", "g1-3s"):
                w = 20 if guard == "g1-2s" else 30
                if len(win) >= w and opened_for >= w:
                    m = min(win[-w:])
                    if m > floor: floor = m; speech = 0.0
            elif guard == "g3":
                if opened_for >= 50 and min(win[-30:]) >= 2 * floor:
                    floor = sorted(win[-30:])[15]; speech = 0.0
            elif guard in ("g4", "g4-2s"):
                w = 30 if guard == "g4" else 20
                if opened_for >= w and len(win) >= w:
                    q = sorted(win[-w:]); p10, p90, med = q[w // 10], q[w - 1 - w // 10], q[w // 2]
                    if p90 < 2 * p10 and med > floor:
                        floor = med; speech = 0.0
            elif guard.startswith("g5"):
                w = 80 if guard == "g5-8s-40" else 50 if guard.startswith("g5-5s") else 30
                k = 0.5 if guard == "g5-3s-50" else 0.35 if guard.startswith("g5-5s-35") else 0.4
                scale = 0.7 if guard.endswith("x07") else 0.85 if guard.endswith("x085") else 1.0
                if opened_for >= w:
                    q = sorted(win[-w:])
                    if q[0] > k * q[w // 2] and scale * q[0] > floor:
                        floor = scale * q[0]; speech = 0.0
        bar_floor = max(floor, nz) if guard.startswith("g2") else floor
        loud = x > max(0.012, bar_floor * 2.5)
        if guard != "current":
            measured = loud and (not guard.startswith("g2") or x > 2.5 * nz)
            speech = (x if speech == 0 else speech + (x - speech) * 0.1) if measured else speech * 0.999
        if loud:
            if not is_open:
                is_open = True; opened_for = 0; win = []
                a = preroll[0] if preroll else i; preroll = []
            quiet = 0; b = i + 1
        elif is_open:
            b = i + 1; quiet += 1
            if quiet >= end: finish(i, "quiet")
        else:
            preroll.append(i)
            if len(preroll) > pre: preroll.pop(0)
        if is_open:
            opened_for += 1
            if pieces and b - a >= 150: finish(i, "cap")
    if is_open: finish(n, "end")
    return sent, out, closes


def tracks(r16):
    return G.chunk_rms(r16).astype(float).tolist()


def first_shut(closes, m):
    """Seconds until the gate first shut on noise alone (the clip's length if never)."""
    return next((c / 10 for c, why in closes if why != "end"), m / 10)


W = {}


def init(data):
    speech, _ = G.build_speech(data)
    W["pool"] = G.babble_pool(data)
    W["main"] = W["i"] = [(G.clip_tracks(c), None) for cfg in G.LANGS for c in speech[cfg]]
    W["ii"] = continuous(speech)


def job(args):
    """One (case, level, kind, snr) over all its clips: per (hub, guard) totals."""
    case, level, kind, snr = args
    clips, pool = W[case], W["pool"]
    acc = {}
    for ci, (clean_unit, sp) in enumerate(clips):
        rng = np.random.default_rng([2026, ci, int(snr * 10), G.KINDS.index(kind) if kind in G.KINDS else 9, int(level * 100)])
        clean = clean_unit * level
        if case == "i":
            noise = (G.pink(len(clean), rng) if kind == "pink" else G.babble(len(clean), pool, rng)) * snr  # snr = noise RMS
        else:
            noise, _ = G.noise_track(kind, len(clean), snr, level, pool, rng)
        r = tracks(G.to16(clean + noise)); rn = tracks(G.to16(noise)); rc = np.array(tracks(G.to16(clean)))
        m = len(r); active = rc > 0.1 * level
        for hub, hp in HUBS.items():
            for g in GUARDS:
                sent, pcs, closes = gate(r, g, **hp)
                sent_n, pcs_n, closes_n = gate(rn, g, **hp)
                a = acc.setdefault(f"{hub}/{g}", dict(active=0, sent=0, pieces=0, npieces=0, nsent=0, s=0, lockouts=0,
                                                       lockout_s=0.0, mid_quiet=0, mid_cap=0, clips=0, shut=[]))
                a["active"] += int(active.sum()); a["sent"] += int((active & sent).sum()); a["pieces"] += len(pcs)
                a["npieces"] += len(pcs_n); a["nsent"] += int(sent_n.sum()); a["s"] += m; a["clips"] += 1
                lo = G.lockouts(sent, active); a["lockouts"] += len(lo); a["lockout_s"] += sum(k for k, _ in lo) / 10
                if sp:  # (ii): closes while the speech went on
                    s0, s1 = sp
                    a["mid_quiet"] += sum(1 for c, why in closes if why == "quiet" and s0 <= c < s1 - 1)
                    a["mid_cap"] += sum(1 for c, why in closes if why == "cap" and s0 <= c < s1 - 1)
                if case == "i": a["shut"].append(first_shut(closes_n, m))
    rows = []
    for key, a in acc.items():
        hub, g = key.split("/")
        row = {"case": case, "level": level, "kind": kind, "snr": snr, "hub": hub, "guard": g,
               "recall": round(a["sent"] / a["active"], 4), "pieces_per_min": round(a["pieces"] / a["s"] * 600, 2),
               "noise_only_pieces_per_min": round(a["npieces"] / a["s"] * 600, 2),
               "noise_only_sent_share": round(a["nsent"] / a["s"], 4), "lockouts": a["lockouts"],
               "lockout_active_s": round(a["lockout_s"], 1)}
        if case == "ii": row |= {"mid_speech_quiet_closes": a["mid_quiet"], "mid_speech_15s_cuts": a["mid_cap"], "clips": a["clips"]}
        if case == "i": row["noise_only_first_shut_s_p50_max"] = [round(float(np.median(a["shut"])), 1), round(float(max(a["shut"])), 1)]
        rows.append(row)
    return rows


def continuous(speech):
    """(ii): per language 2 clips of sentences with inner pauses cut to 60 ms, joined with no gap, 20-22 s of speech."""
    out = []
    for cfg in G.LANGS:
        sents = [y for clip in speech[cfg] for y, _ in clip]
        k = 0
        for _ in range(2):
            parts, t = [], 0
            while t < 20 * G.RATE:
                y = sents[k % len(sents)]; k += 1
                nf = len(y) // 320; f = np.sqrt((y[: nf * 320].reshape(nf, 320) ** 2).mean(1))
                keep, run = [], 0
                for j in range(nf):
                    run = run + 1 if f[j] < 0.1 else 0
                    if run <= 3: keep.append(y[j * 320:(j + 1) * 320])
                z = np.concatenate(keep); parts.append(z); t += len(z)
            s = np.concatenate(parts)[: 22 * G.RATE]
            lead, tail = G.RATE, 2 * G.RATE
            out.append((np.concatenate([np.zeros(lead), s, np.zeros(tail)]), (lead // CH, (lead + len(s)) // CH)))
    return out


def main():
    data, out_path = sys.argv[1:3]
    jobs = [("main", lv, k, s) for lv in G.LEVELS for k in G.KINDS for s in G.SNRS]
    jobs += [("i", lv, k, nr) for lv in (0.12, 0.2) for k in ("pink", "babble") for nr in (0.04, 0.06)]
    jobs += [("ii", lv, k, s) for lv in G.LEVELS for k in ("pink", "babble") for s in (30, 20, 10)]
    with Pool(min(10, os.cpu_count() or 2), initializer=init, initargs=(data,)) as p:
        rows = [r for rs in p.imap(job, jobs) for r in rs]
    with open(out_path, "w") as f:
        f.write('{\n "rows": [\n' + ",\n".join("  " + json.dumps(r, separators=(",", ":")) for r in rows) + "\n ]\n}\n")


COLS = [("main", 0.05, "pink", 15), ("main", 0.05, "pink", 10), ("main", 0.05, "pink", 6), ("main", 0.05, "babble", 10),
        ("main", 0.12, "pink", 10), ("main", 0.12, "pink", 6), ("main", 0.12, "babble", 10), ("main", 0.05, "step", 8),
        ("i", 0.12, "pink", 0.06), ("i", 0.12, "babble", 0.06)]


def table(path):
    """The README's tables: per hub, recall / share of the noise alone sent, and (ii)."""
    R = json.load(open(path))["rows"]
    get = lambda case, lv, k, s, hub, g: next(r for r in R if (r["case"], r["level"], r["kind"], r["snr"], r["hub"], r["guard"]) == (case, lv, k, s, hub, g))
    head = ["0.05 pink 15 dB", "0.05 pink 10 dB", "0.05 pink 6 dB", "0.05 babble 10 dB", "0.12 pink 10 dB", "0.12 pink 6 dB",
            "0.12 babble 10 dB", "0.05 step 8 dB", "(i) pink 0.06", "(i) babble 0.06"]
    for hub in HUBS:
        print(f"**{hub}** (recall / share of the noise alone sent; (i): speech at 0.12 RMS, noise at 0.06 RMS from the first chunk)\n")
        print("| Guard | " + " | ".join(head) + " | (i) first shut on noise alone, p50 |")
        print("|---|" + "---:|" * (len(head) + 1))
        for g in GUARDS:
            cells = [get(*c, hub, g) for c in COLS]
            print(f"| {g} | " + " | ".join(f"{100 * r['recall']:.1f}% / {100 * r['noise_only_sent_share']:.0f}%" for r in cells)
                  + f" | {cells[-2]['noise_only_first_shut_s_p50_max'][0]} s |")
        print()
    print("**(ii) fast continuous speech** (12 clips of 20-22 s; recall / times the gate shut while the speech went on, "
          "quiet closes; RouteHearHub)\n")
    cases = [(lv, k, s) for lv in G.LEVELS for k in ("pink", "babble") for s in (30, 20, 10)]
    print("| Guard | " + " | ".join(f"{lv} {k} {s} dB" for lv, k, s in cases) + " |")
    print("|---|" + "---:|" * len(cases))
    for hub in HUBS:
        for g in GUARDS:
            if hub != "route" and g not in ("c", "g5-5s-40-x07"): continue
            print(f"| {g}{'' if hub == 'route' else f' ({hub})'} | " + " | ".join(
                f"{100 * r['recall']:.1f}% / {r['mid_speech_quiet_closes']}" for r in (get("ii", lv, k, s, hub, g) for lv, k, s in cases)) + " |")
    print()


if __name__ == "__main__":
    if sys.argv[1] == "--table": table(sys.argv[2])
    else: main()
