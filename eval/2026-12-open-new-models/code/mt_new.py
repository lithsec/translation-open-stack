# The candidates, under vLLM offline, greedy, one sentence per prompt, no context:
#   index  IndexTeam/Index-Translate-9B: the card's unconstrained prompt (Chinese language names), thinking off
#   plamo  pfnet/plamo-3-translate-31b-FP8: the card's chat template (PFML3) with source_lang and target_lang
#   python -I mt_new.py ITEMS.json OUT_DIR index|plamo     (run with /workspace/vllm-new's python)
# Appends OUT_DIR/calls/<sys>.jsonl as mt_stack.py. PLaMo has no Lao, Romanian or Haitian: those directions are left out.
import json, os, sys, time
from vllm import LLM, SamplingParams
ITEMS, OUT, SYS = sys.argv[1], sys.argv[2], sys.argv[3]
REPO = {"index": ("IndexTeam/Index-Translate-9B", None), "plamo": ("pfnet/plamo-3-translate-31b-FP8", None)}[SYS]
ZH = {"en": "英语", "es": "西班牙语", "zh": "中文", "ja": "日语", "ko": "韩语", "vi": "越南语", "ar": "阿拉伯语",
      "fa": "波斯语", "hi": "印地语", "ur": "乌尔都语", "bn": "孟加拉语", "sw": "斯瓦希里语", "km": "高棉语",
      "lo": "老挝语", "ro": "罗马尼亚语", "tl": "他加禄语",
      "fr": "法语", "pt": "葡萄牙语", "ht": "海地克里奥尔语"}
PLAMO_NO = {"lo", "ro", "ht"}


def main():
    data = json.load(open(ITEMS))
    jobs = []
    for it in data["items"]:
        if SYS == "plamo" and it["lang"] in PLAMO_NO:
            continue
        jobs.append((f"{it['lang']}|x-en|{it['id']}", it["ref_x"], it["lang"], "en"))
        jobs.append((f"{it['lang']}|en-x|{it['id']}", it["ref_en"], "en", it["lang"]))

    llm = LLM(model=REPO[0], revision=REPO[1], trust_remote_code=True, max_model_len=4096, max_num_seqs=256,
              gpu_memory_utilization=float(os.environ.get("VLLM_UTIL", "0.85")))
    tok = llm.get_tokenizer()
    ids = []
    for key, text, src, tgt in jobs:
        if SYS == "index":
            p = f"请将以下{ZH[src]}文本翻译为{ZH[tgt]}，直接输出翻译结果，不要进行任何解释。\n\n{text}"
            ids.append(tok.apply_chat_template([{"role": "user", "content": p}], add_generation_prompt=True,
                                               tokenize=True, enable_thinking=False))
        else:
            ids.append(tok.apply_chat_template([{"role": "user", "content": text}], source_lang=src, target_lang=tgt,
                                               add_generation_prompt=True, tokenize=True))
    ids = [list(x["input_ids"]) if isinstance(x, dict) or hasattr(x, "keys") else list(x) for x in ids]
    sp = SamplingParams(temperature=0, max_tokens=512, stop=["<|plamo:tag|>", "<|plamo:bos|>"] if SYS == "plamo" else None)
    print(SYS, len(jobs), "prompts; first:", tok.decode(ids[0])[:400], flush=True)
    t = time.time()
    outs = llm.generate([{"prompt_token_ids": x} for x in ids], sp)
    s = (time.time() - t) / max(1, len(jobs))
    os.makedirs(os.path.join(OUT, "calls"), exist_ok=True)
    with open(os.path.join(OUT, "calls", f"{SYS}.jsonl"), "w") as f:
        for (key, *_), o in zip(jobs, outs):
            txt = o.outputs[0].text
            if "</think>" in txt:
                txt = txt.split("</think>", 1)[1]
            f.write(json.dumps({"translator": SYS, "key": key, "text": txt.strip(), "s": round(s, 4)}, ensure_ascii=False) + "\n")
    print("done", SYS, "%.1f s" % (time.time() - t))


if __name__ == "__main__":   # vLLM spawns its engine process, which re-imports this file
    main()
