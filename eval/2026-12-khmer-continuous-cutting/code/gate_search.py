# Free search (no API calls) for the turn rule on continuous speech: a general gate that covers variants A-D
# (gate_sim.py's Floor, the app's level rules unchanged), scored against the clips' known sentence ends, searched
# with Optuna's multi-objective TPE on the tuning clips (even-numbered) and re-scored on the unseen clips (odd).
# The gate's parameters (chunks of 100 ms):
#   q0, and up to three steps (t_i, q_i): the quiet that ends a turn, q_i once the turn is t_i long (q never rises);
#   min_speech / short_hold: a turn holding less speech than min_speech ends only after short_hold of quiet;
#   max_len: the cut where the turn is (as the app's 15 s);
#   optional best-pause window: once the turn is w_end long, cut at the best pause in its last w_len chunks
#   (pick: the longest run of dips, or the deepest), a dip being a chunk not loud or under dip x the turn's median
#   loud level; no dip: cut at the window's end. The rest starts the next turn.
# Objectives: lag p90 (sentence speech end -> close of the piece holding it, s; lower) and mid-sentence cuts per
# sentence (lower; OBJ=share: the share of cuts that fall in a pause between two sentences, higher). Also: lag p50, mid-sentence cuts per sentence, sentence ends per
# piece, pieces per minute.
#   python3 -I gate_search.py CLIPS_DIR LANG TRIALS OUT.json
#   python3 -I gate_search.py --score CLIPS_DIR LANG 'PARAMS_JSON'     (one rule on every split)
#   python3 -I gate_search.py --export CLIPS_DIR LANG NAME 'PARAMS_JSON' GATE_DIR   (its pieces, for hearing)
import json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gate_sim import Floor, rms_chunks

A = {"q0": 9, "steps": [[80, 5]], "min_speech": 25, "short_hold": 15, "max_len": 150, "window": None}


def need_q(P, chunks):
    q = P["q0"]
    for t, s in P["steps"]:
        if chunks >= t: q = s
    return q


def best_pause(rms, loud, lo, hi, dip, pick):
    louds = [r for r, l in zip(rms, loud) if l]
    bar = dip * float(np.median(louds)) if louds else 0.0
    runs, i = [], lo
    while i < hi:
        if (not loud[i]) or rms[i] < bar:
            j = i
            while j < hi and ((not loud[j]) or rms[j] < bar): j += 1
            m = float(np.mean(rms[i:j]))
            runs.append(((j - i, -m, i) if pick == "longest" else (-m, j - i, i), i, j)); i = j
        else: i += 1
    if not runs: return hi
    _, a, b = max(runs)
    return a + (b - a + 1) // 2


def simulate(levels, P):
    """Pieces as (first chunk, end chunk, close chunk): the app's TurnGate with P's rules (gate_sim.run, inlined)."""
    fl = Floor(); out = []
    is_open = False; preroll = quiet = 0; s0 = tf = 0; loud_at = []
    W = P.get("window")
    for i, r in enumerate(levels):
        was = is_open; loud = fl.loud(r, was)
        if loud:
            if not was:
                is_open = True; s0 = i - preroll; preroll = 0; tf = i; loud_at = [False] * (i - s0)
            quiet = 0; loud_at.append(True)
        elif was:
            loud_at.append(False); quiet += 1
        else:
            preroll = min(3, preroll + 1)
        if is_open and was:
            chunks = i - tf + 1
            if not loud:
                q = need_q(P, chunks)
                if quiet >= q and not (chunks - quiet < P["min_speech"] and quiet < max(q, P["short_hold"])):
                    out.append((s0, i + 1, i + 1)); is_open = False; quiet = 0; loud_at = []; continue
            if W and chunks >= W["end"]:
                off = tf - s0; turn_loud = loud_at[off:]; turn_rms = levels[tf: i + 1]
                k = tf + best_pause(turn_rms, turn_loud, max(0, chunks - W["len"]), chunks, W["dip"], W["pick"])
                out.append((s0, k, i + 1))
                loud_at = loud_at[k - s0:]; s0 = tf = k; quiet = 0
                for l in reversed(loud_at):
                    if l: break
                    quiet += 1
                if not any(loud_at): is_open = False; loud_at = []; quiet = 0
                continue
        if is_open and (i + 1 - s0) >= P["max_len"]:
            out.append((s0, i + 1, i + 1)); is_open = False; quiet = 0; loud_at = []
    return [p for p in out if p[1] - p[0] >= 3]   # the app drops pieces under 0.3 s


def score(data, P):
    waits, cuts, at_end, ends_per, n, secs, sents = [], 0, 0, [], 0, 0.0, 0
    for levels, m in data:
        ps = simulate(levels, P); n += len(ps); secs += m["seconds"]; S = m["sentences"]; sents += len(S)
        for s in S:
            E = s["speech_end_ms"] / 1000
            k = next((p for p in ps if p[1] / 10 > E - 0.05), ps[-1] if ps else None)
            waits.append(k[2] / 10 - E if k else 99)
        for p in ps[:-1]:
            cuts += 1; c = p[1] / 10
            at_end += any(S[j]["speech_end_ms"] / 1000 - 0.05 <= c <= S[j + 1]["speech_start_ms"] / 1000 + 0.05 for j in range(len(S) - 1))
        for p in ps:
            ends_per.append(sum(1 for s in S if p[0] / 10 < s["speech_end_ms"] / 1000 - 0.05 <= p[1] / 10))
    held = [x for x in ends_per if x]
    return {"lag_p50": round(float(np.percentile(waits, 50)), 2), "lag_p90": round(float(np.percentile(waits, 90)), 2),
            "end_share": round(at_end / max(cuts, 1), 3), "mid_cuts_per_sentence": round((cuts - at_end) / sents, 2),
            "sentence_ends_per_piece": round(float(np.mean(held)), 2) if held else 0, "pieces_per_min": round(60 * n / secs, 1)}


def load(clips_dir, lang):
    meta = json.load(open(os.path.join(clips_dir, lang, "clips.json")))["clips"]
    data = [(list(map(float, rms_chunks(open(os.path.join(clips_dir, lang, c["clip"] + ".raw"), "rb").read()))), c) for c in meta]
    tune = [d for i, d in enumerate(data) if i % 2 == 0]; unseen = [d for i, d in enumerate(data) if i % 2 == 1]
    return tune, unseen, data


def params(trial):
    q0 = trial.suggest_int("q0", 4, 12); steps, t, q = [], 0, q0
    for k in range(3):
        if not trial.suggest_categorical(f"step{k}", [True, False]): break
        t = t + trial.suggest_int(f"t{k}", 10, 60); q = trial.suggest_int(f"q{k}", 2, q) if q > 2 else 2
        steps.append([t, q])
    ms = trial.suggest_int("min_speech", 0, 40)
    P = {"q0": q0, "steps": steps, "min_speech": ms, "short_hold": trial.suggest_int("short_hold", 4, 20),
         "max_len": trial.suggest_int("max_len", 50, 200), "window": None}
    if trial.suggest_categorical("use_window", [True, False]):
        wl = trial.suggest_int("w_len", 10, 40)
        P["window"] = {"end": trial.suggest_int("w_end", wl + 20, 150), "len": wl,
                       "pick": trial.suggest_categorical("pick", ["longest", "deepest"]), "dip": trial.suggest_float("dip", 0.2, 0.8)}
    return P


if __name__ == "__main__":
    if sys.argv[1] == "--export":   # --export CLIPS_DIR LANG NAME PARAMS_JSON OUT_DIR: pieces in gate_sim.py's format
        clips_dir, lang, name, P, odir = sys.argv[2], sys.argv[3], sys.argv[4], json.loads(sys.argv[5]), sys.argv[6]
        _, _, data = load(clips_dir, lang); res = []
        for lv, m in data:
            res.append({"clip": m["clip"], "pieces": [{"a": a * 3200, "b": b * 3200, "start": a / 10, "close": c / 10,
                        "speech_start": a / 10, "speech_end": b / 10, "why": "rule"} for a, b, c in simulate(lv, P)]})
        json.dump({"rules": name, "params": P, "clips": res}, open(os.path.join(odir, f"{lang}_{name}.json"), "w"))
        print(lang, name, sum(len(c["pieces"]) for c in res), "pieces"); sys.exit()
    if sys.argv[1] == "--score":
        tune, unseen, data = load(sys.argv[2], sys.argv[3]); P = json.loads(sys.argv[4])
        print(json.dumps({"tune": score(tune, P), "unseen": score(unseen, P), "all": score(data, P)})); sys.exit()
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    clips_dir, lang, trials, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    OBJ = os.environ.get("OBJ", "mid")   # the second objective: mid-sentence cuts per sentence (mid) or the end share
    tune, unseen, _ = load(clips_dir, lang)
    rows = []
    def objective(trial):
        P = params(trial); s = score(tune, P); trial.set_user_attr("P", P); trial.set_user_attr("s", s)
        return (s["lag_p90"], s["end_share"]) if OBJ == "share" else (s["lag_p90"], s["mid_cuts_per_sentence"])
    st = optuna.create_study(directions=["minimize", "maximize" if OBJ == "share" else "minimize"],
                             sampler=optuna.samplers.TPESampler(seed=2026, multivariate=True))
    st.optimize(objective, n_trials=trials)
    front, seen = [], set()
    for t in sorted(st.best_trials, key=lambda t: t.number):
        if tuple(t.values) in seen: continue   # one rule per point (ties are the same cutting)
        seen.add(tuple(t.values))
        P = t.user_attrs["P"]; front.append({"trial": t.number, "P": P, "tune": t.user_attrs["s"], "unseen": score(unseen, P)})
    front.sort(key=lambda r: r["tune"]["lag_p90"])
    ref = {"tune": score(tune, A), "unseen": score(unseen, A)}
    json.dump({"lang": lang, "trials": trials, "A": ref, "front": front}, open(out, "w"), indent=1)
    print(lang, "A", ref)
    for r in front: print(lang, r["trial"], "tune", r["tune"], "unseen", r["unseen"])
