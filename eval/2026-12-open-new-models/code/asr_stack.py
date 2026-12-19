# The stack's recognisers on FLEURS clips (fetch.py's sets), each whole clip one call, through server/engines:
#   whisper     faster-whisper large-v3 at languages.toml's revision, float16 (as run.sh starts it)
#   omni        Omnilingual 300M ([models.omnilingual]); omni7b the large card ([models.omnilingual_large])
#   krama       services/krama-stt through engines/live_stt.py (KRAMA_URL, LIVE_STT_TOKEN)
#   fclao       services/lao-stt (FastConformer Lao) through engines/live_stt.py (FCLAO_URL, LIVE_STT_TOKEN)
#   STACK=/workspace/tos python3 -I asr_stack.py CLIPS_DIR OUT_DIR SYS lang,lang,...
# CLIPS_DIR/<lang>/set.json + wavs. Writes OUT_DIR/asr/<SYS>_<lang>.json: [{"file", "id", "text", "s"}].
import json, os, sys, time
import numpy as np
import soundfile as sf  # FLEURS wavs are 32-bit float (format 3), which the wave module can't read
CLIPS, OUT, SYS, LANGS = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split(",")
STACK = os.environ["STACK"]
sys.path.insert(0, os.path.join(STACK, "server"))
import stack_config  # noqa: E402
from engines.base import Context  # noqa: E402

table, _ = stack_config.load()
models = stack_config.load_models()[0]
for l in LANGS:
    if SYS == "omni7b":
        table[l]["omni"] = "large"
    if SYS in ("krama", "fclao"):
        table[l][SYS] = True
opts = dict(asr_model=models["whisper"]["model"], asr_multi_model=models["whisper"]["model"],
            asr_revision=models["whisper"].get("revision"), asr_multi_revision=models["whisper"].get("revision"),
            xeng=True, omni=SYS.startswith("omni"), omni_large=SYS == "omni7b")
ctx = Context(device="cuda", models=models, table=table, tables=stack_config.tables(table), langs=["en", *LANGS],
              srcs=LANGS, options=opts)
if SYS == "whisper":
    from engines.whisper import Whisper as E
elif SYS.startswith("omni"):
    from engines.omnilingual import Omnilingual as E
elif SYS == "krama":
    from engines.live_stt import Krama as E
else:
    from engines.live_stt import FcLao as E
e = E(ctx)
e.load()
if hasattr(e, "wait_ready"):
    e.wait_ready()
os.makedirs(os.path.join(OUT, "asr"), exist_ok=True)
for lang in LANGS:
    rows = json.load(open(os.path.join(CLIPS, lang, "set.json")))
    out = []
    for r in rows:
        pcm, rate = sf.read(os.path.join(CLIPS, lang, r["file"]), dtype="float32")
        assert rate == 16000 and pcm.ndim == 1, (r["file"], rate, pcm.shape)
        t = time.time()
        try:
            text = e.transcribe(pcm, lang)
        except Exception as ex:
            print("ERR", lang, r["file"], ex, flush=True)
            text = ""
        out.append({"file": r["file"], "id": r["id"], "text": text or "", "s": round(time.time() - t, 3)})
    json.dump(out, open(os.path.join(OUT, "asr", f"{SYS}_{lang}.json"), "w"), ensure_ascii=False, indent=0)
    print(SYS, lang, len(out), "%.2f s/clip" % (sum(x["s"] for x in out) / len(out)), flush=True)
