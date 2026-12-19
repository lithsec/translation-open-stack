# Nemotron 3.5 Transcribe 30B-A4B (BF16) in-process with Transformers, as the model card's Transformers example:
# processor.apply_transcription_request(<wav>), greedy, the default transcription request. One clip per call.
#   /workspace/venv_nemo/bin/python -I asr_nemotron.py CLIPS_DIR OUT_DIR lang,lang,...
# Writes OUT_DIR/asr/nemotron_<lang>.json as asr_stack.py. NEM_WRITTEN=1: the card's "Readable text" prompt plus its
# "Write numbers in their standard written form." sentence (FLEURS writes digits), as nemotronw_<lang>.json.
import json, os, sys, time
import torch
from transformers import AutoModelForMultimodalLM, AutoProcessor
CLIPS, OUT, LANGS = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
MID = "nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B"
WRITTEN = os.environ.get("NEM_WRITTEN") == "1"
PROMPT = ("Audio transcription. Language: as spoken. Wording: omit fillers and accidental repetitions; keep the remaining "
          "spoken wording unchanged. Formatting: punctuation and capitalization. Write numbers in their standard written "
          "form. Output: transcript only.") if WRITTEN else None
NAME = "nemotronw" if WRITTEN else "nemotron"
proc = AutoProcessor.from_pretrained(MID)
model = AutoModelForMultimodalLM.from_pretrained(MID, device_map="cuda", dtype=torch.bfloat16)
os.makedirs(os.path.join(OUT, "asr"), exist_ok=True)
for lang in LANGS:
    rows = json.load(open(os.path.join(CLIPS, lang, "set.json")))
    out = []
    for r in rows:
        path = os.path.join(CLIPS, lang, r["file"])
        t = time.time()
        try:
            inp = proc.apply_transcription_request(path, prompt=PROMPT).to(model.device)
            with torch.inference_mode():
                o = model.generate(**inp, max_new_tokens=400, do_sample=False)
            text = proc.decode(o[0, inp.input_ids.shape[1]:], skip_special_tokens=True).strip()
        except Exception as ex:
            print("ERR", lang, r["file"], repr(ex)[:300], flush=True)
            text = ""
        out.append({"file": r["file"], "id": r["id"], "text": text, "s": round(time.time() - t, 3)})
    json.dump(out, open(os.path.join(OUT, "asr", f"{NAME}_{lang}.json"), "w"), ensure_ascii=False, indent=0)
    print(NAME, lang, len(out), "%.2f s/clip" % (sum(x["s"] for x in out) / len(out)), out[0]["text"][:80], flush=True)
