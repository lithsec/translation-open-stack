# Stage 2: every survivor runs sentences 31-100 (Gemma on Bedrock, sol on Foundry; terra and gpt-6.2-sol on
# OpenRouter). OpenRouter shares its account with production, so its work is ordered (owner, 2026-12-01): if the
# balance guard (or_guard.py) stops it, what is left is what can't change today's routing.
#   P1 terra where Talk routes terra today (protected: its published tier rests on 100 sentences);
#   P2 terra where it could change the routing: the route can end on sol, i.e. Gemma is not sure to pass the rule
#      (dropped, or its stage-1 lower bounds miss it);
#   P3 gpt-6.2-sol where it could change the routing: the route can end on sol and terra is not sure to pass;
#   P4 the other surviving terra / gpt-6.2-sol directions (they can only tighten a tier).
# "Sure to pass" on stage 1: lo(cand - sol) >= 0, or lo(cand - sol) >= -5 and lo(cand) >= 80.
#   python3 -I plan2.py DATA_DIR EVAL_DIR      writes DATA/keys/stage2-*.json and EVAL/stage2-plan.json (ids only)
import json, os, sys
DATA, EVAL = sys.argv[1], sys.argv[2]
picks = json.load(open(os.path.join(DATA, "picks.json")))
cands = json.load(open(os.path.join(DATA, "cands-final.json")))
s1 = json.load(open(os.path.join(EVAL, "stage1.json")))["directions"]

def sure(b):
    lo_d, lo_a = b["diff_ci95"][0], b["ci95"][0]
    return lo_d >= 0 or (lo_d >= -5 and lo_a >= 80)

plan, keys = {}, {k: [] for k in ("gemma", "sol", "P1-terra", "P2-terra", "P3-sol62", "P4-terra", "P4-sol62")}
for dk, surv in cands.items():
    lang, d = dk.split("|")
    rest = [f"{dk}|{i}" for i in picks[lang]["ids"][30:]]
    by = s1[dk]["by"]
    can_end_on_sol = "gemma" not in surv or not sure(by["gemma"])
    terra_sure = "terra" in surv and sure(by["terra"])
    row = {"survivors": surv, "can_end_on_sol": can_end_on_sol, "terra_sure": terra_sure, "groups": []}
    for t in surv:
        if t in ("gemma", "sol"):
            g = t
        elif t == "terra":
            g = "P1-terra" if by["terra"]["protected"] else ("P2-terra" if can_end_on_sol else "P4-terra")
        else:
            g = "P3-sol62" if can_end_on_sol and not terra_sure else "P4-sol62"
        keys[g] += rest
        row["groups"].append(g)
    plan[dk] = row
os.makedirs(os.path.join(DATA, "keys"), exist_ok=True)
for g, ks in keys.items():
    json.dump(ks, open(os.path.join(DATA, "keys", f"stage2-{g}.json"), "w"))
json.dump(plan, open(os.path.join(EVAL, "stage2-plan.json"), "w"), indent=0)
print({g: len(ks) for g, ks in keys.items()})
