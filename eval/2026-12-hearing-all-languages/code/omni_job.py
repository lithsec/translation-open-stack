# Omnilingual ASR over FLEURS sentences, run as a Cloud Run job on one NVIDIA L4 (the omni-stt 7B image, which has
# omnilingual-asr, torch and google-cloud-storage). Each sentence is its own utterance, the language given (no
# language ID), as a phone's own direction asks /v1/hear with one language; batch_size 1, as production decodes.
#   env: BUCKET (a Cloud Storage bucket URL holding clips.tar and plan.json; CLIPS and PLAN name others), CARDS (comma list, e.g. omniASR_LLM_7B_bf16,omniASR_LLM_300M)
#   plan.json: [{"code": "lo", "omni": "lao_Laoo", "fleurs": "lo_la"}, ...]; clips.tar: <fleurs>/<file>.wav (16 kHz mono)
#   writes BUCKET/out/<card>_<code>.json: {"code", "card", "rows": [{"file", "hyp", "s"}]}
import json, os, tarfile, time
import torch
from google.cloud import storage
from omnilingual_asr.models.inference.pipeline import ASRInferencePipeline
b = os.environ["BUCKET"].split("://", 1)[-1].split("/", 1); bucket = storage.Client().bucket(b[0]); pre = b[1] if len(b) > 1 else ""
p = lambda n: f"{pre}/{n}" if pre else n
CLIPS, PLAN = os.environ.get("CLIPS", "clips.tar"), os.environ.get("PLAN", "plan.json")
bucket.blob(p(CLIPS)).download_to_filename("/tmp/clips.tar"); tarfile.open("/tmp/clips.tar").extractall("/tmp/clips")
plan = json.loads(bucket.blob(p(PLAN)).download_as_text())
for card in os.environ["CARDS"].split(","):
    t = time.time(); pipe = ASRInferencePipeline(model_card=card); print("loaded", card, round(time.time() - t, 1), "s", flush=True)
    for l in plan:
        name = p(f"out/{card}_{l['code']}.json")
        if bucket.blob(name).exists(): continue
        d = f"/tmp/clips/{l['fleurs']}"; rows = []
        files = sorted(f for f in os.listdir(d) if f.endswith(".wav"))
        for f in files:
            t = time.time()
            try: h, err = (pipe.transcribe([os.path.join(d, f)], lang=[l["omni"]], batch_size=1)[0] or "").strip(), None
            except Exception as e: h, err = "", str(e)[:200]  # noqa: BLE001
            rows.append({"file": f, "hyp": h, "s": round(time.time() - t, 2)} | ({"error": err} if err else {}))
        bucket.blob(name).upload_from_string(json.dumps({"code": l["code"], "card": card, "rows": rows}, ensure_ascii=False))
        print(card, l["code"], len(rows), sum(1 for r in rows if "error" in r), "errors", flush=True)
    del pipe; torch.cuda.empty_cache()
