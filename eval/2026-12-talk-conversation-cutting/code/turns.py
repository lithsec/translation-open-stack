# Shared by judge.py and analyze.py: each stream's replayed units grouped into the speaker's turns (manifest.json),
# by the stream-clock time of a unit's first word.
import json, os, re

ARMS_ORDER = ["sentence", "boundary", "breath", "clause", "room"]


def load(work):
    man = json.load(open(os.path.join(work, "audio", "manifest.json")))
    out = []  # (conversation, src, tgt, turns[], arms{arm: replay})
    for c in man["conversations"]:
        x = c["pair"][1]
        for src in c["pair"]:
            tgt = x if src == "en" else "en"
            name = c["files"][src][:-4]
            arms = {}
            for arm in ARMS_ORDER:
                p = os.path.join(work, "rep", f"{name}__{arm}.json")
                if os.path.exists(p):
                    arms[arm] = json.load(open(p))
            turns = [t for t in c["turns"] if t["lang"] == src]
            out.append((c["id"], src, tgt, turns, arms))
    return out


def by_turn(turns, units):
    """Units into turns: a unit belongs to the last turn that started before its first word ended."""
    starts = [t["sentences"][0]["start"] * 1000 for t in turns]
    groups = [[] for _ in turns]
    for u in units:
        t0 = (u["ends"][0] if u.get("ends") else u["at"])
        k = max([i for i, s in enumerate(starts) if s <= t0 + 300] or [0])
        groups[k].append(u)
    return groups


def joined(units, tgt):
    unspaced = tgt in ("ja", "zh", "yue", "th", "km", "lo", "my")
    out = ""
    for u in units:
        t = (u.get("text") or "").strip()
        if not t:
            continue
        if not out:
            out = t
        elif unspaced or re.match(r"^[,.;:!?…)\]}»”’、。，]", t):
            out += t
        else:
            out += " " + t
    return out
