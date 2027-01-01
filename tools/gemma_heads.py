"""Find the attention heads of Gemma 4 that read the source word a translated word comes from, for one pair, and write
them to server/alignatt_heads.json (the "alignatt" commit policy, server/alignatt.py).

    python tools/gemma_heads.py align --pair en-es --out work/en-es.json              # CPU, minutes
    python tools/gemma_heads.py score --pair en-es --words work/en-es.json --model <folder or id>      # a 96 GB GPU
    python tools/gemma_heads.py score ... --check-only --heads 31.5,33.17             # the sentences set aside only

`align` takes WMT24++ (google/wmt24pp, Apache-2.0: openly licensed, every pair out of English; parts from news, speech,
social and literary text) and aligns its words with multilingual BERT (google-bert/bert-base-multilingual-cased,
Apache-2.0): the words whose layer-8 vectors choose each other both ways, as awesome-align does without training (Dou
and Neubig, 2021; no code or weights of it are used). Nothing of the text comes into the repository.

`score` lays each pair out as the policy does, with the reference as the translation, and counts for every head how
often a word's tokens read most of a source word it is aligned with. Two rows are tried for each token: its own and
the one before it, which wrote it. The best heads in at most --layers layers are kept (every layer is another 10.5 kB
of cache a token), as many of them as do best together on the first sentences; what they do on the others is printed
and written beside them. `early` is the error that matters: a word that reads only what comes BEFORE the last source
word it needs, so that it would be spoken too soon.

Transformers 5 or later (the vLLM environment has it).
"""
import argparse
import itertools
import json
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "services" / "gemma-attention")]
DATA = "https://huggingface.co/datasets/google/wmt24pp/resolve/fd7405c06494bc66a57b25f55d217a72f96e60dc/en-{}.jsonl"
REGION = {"es": "es_MX", "fr": "fr_FR", "pt": "pt_BR", "it": "it_IT", "ro": "ro_RO", "de": "de_DE", "ru": "ru_RU",
          "uk": "uk_UA", "pl": "pl_PL", "id": "id_ID", "vi": "vi_VN", "zh": "zh_CN", "ja": "ja_JP", "ko": "ko_KR",
          "hi": "hi_IN", "tr": "tr_TR", "ar": "ar_EG", "sw": "sw_KE", "tl": "fil_PH", "fa": "fa_IR", "bn": "bn_IN",
          "ur": "ur_PK"}
ALIGNER = ("google-bert/bert-base-multilingual-cased", "3f076fdb1ab68d5b2880cb87a0886f315b8146f8")
ALIGNER_LAYER, ALIGNER_SURE = 8, 1e-3
SET_ASIDE = 4                # every fourth sentence is not used to choose


def text_pairs(tgt, count):
    with urllib.request.urlopen(DATA.format(REGION[tgt])) as r:
        rows = [json.loads(line) for line in r.read().decode().splitlines()]
    out = []
    for r in rows:
        a, b = r["source"].split(), r["target"].split()
        if not r.get("is_bad_source") and 8 <= len(a) <= 90 and 4 <= len(b) <= 120 and "http" not in r["source"]:
            out.append((a, b, r["domain"]))
    by_domain = {}
    for x in out:
        by_domain.setdefault(x[2], []).append(x)
    mixed = [x for group in itertools.zip_longest(*by_domain.values()) for x in group if x]      # each kind alike
    return mixed[:count]


def align(args):
    import torch
    from transformers import AutoModel, AutoTokenizer
    src, tgt = args.pair.split("-")
    if "en" not in (src, tgt):
        sys.exit("WMT24++ has pairs with English only")
    tok = AutoTokenizer.from_pretrained(ALIGNER[0], revision=ALIGNER[1])
    bert = AutoModel.from_pretrained(ALIGNER[0], revision=ALIGNER[1]).eval()

    def vectors(words):
        enc = tok(words, is_split_into_words=True, return_tensors="pt", truncation=True, max_length=512)
        with torch.no_grad():
            h = bert(**enc, output_hidden_states=True).hidden_states[ALIGNER_LAYER][0]
        keep = [i for i, w in enumerate(enc.word_ids()) if w is not None]
        return h[keep], [enc.word_ids()[i] for i in keep]
    out = []
    for a, b, domain in text_pairs(tgt if src == "en" else src, args.count):
        if src != "en":
            a, b = b, a
        (x, xw), (y, yw) = vectors(a), vectors(b)
        sim = x @ y.T
        both = (sim.softmax(1) > ALIGNER_SURE) & (sim.softmax(0) > ALIGNER_SURE)
        links = sorted({(xw[i], yw[j]) for i, j in both.nonzero().tolist()
                        if any(c.isalnum() for c in a[xw[i]]) and any(c.isalnum() for c in b[yw[j]])})
        out.append({"source": a, "target": b, "links": links, "domain": domain})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False))
    print(f"{len(out)} pairs, {sum(len({j for _, j in p['links']}) for p in out)} of "
          f"{sum(len(p['target']) for p in out)} target words aligned")


def lay_out(tok, pair, names):
    """The policy's own prompt (server/alignatt.py) in tokens, with the reference as the answer."""
    import alignatt
    ids = lambda text: tok(text, add_special_tokens=False).input_ids       # noqa: E731
    before = ids(alignatt.PROMPT[0] + alignatt.instruction(*names))
    source, target = ids(alignatt.clean(pair["source"])), ids(" ".join(pair["target"]))
    after = ids(alignatt.PROMPT[1])
    source_words = alignatt.words_of(tok.convert_ids_to_tokens(source))
    target_words = alignatt.words_of(tok.convert_ids_to_tokens(target))
    if source_words[-1] + 1 != len(pair["source"]) or target_words[-1] + 1 != len(pair["target"]):
        return None
    return before + source + after + target, len(before), source_words, len(before + source + after), target_words


def score(args):
    import torch
    from attention_rows import parse_heads, source_rows
    from engines.llmmt import NAMES
    from transformers import AutoModelForCausalLM, AutoTokenizer
    src, tgt = args.pair.split("-")
    tok = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForCausalLM.from_pretrained(args.model, dtype="auto", device_map=args.device,
                                                 attn_implementation="eager").eval()
    cases = []
    for pair in json.loads(args.words.read_text()):
        laid = lay_out(tok, pair, (NAMES[src], NAMES[tgt]))
        if laid is None:
            continue
        ids, start, source_words, first, target_words = laid
        with torch.inference_mode():
            att = model(torch.tensor([ids], device=model.device), output_attentions=True, use_cache=False,
                        logits_to_keep=1).attentions
        end = start + len(source_words)
        # [layer][head, token from the one before the answer, source token], and the weight the source got
        rows = torch.stack([a[0, :, first - 1:, start:end].half().cpu() for a in att])
        needs = {}
        for i, j in pair["links"]:
            needs.setdefault(j, set()).add(i)
        letters = [any(c.isalnum() for c in t) for t in tok.convert_ids_to_tokens(ids[first:])]
        cases.append((rows, source_words, target_words, needs, letters))
        if len(cases) % 50 == 0:
            print(f"{len(cases)} sentences read", flush=True)
    chosen = [c for i, c in enumerate(cases) if i % SET_ASIDE]
    aside = [c for i, c in enumerate(cases) if not i % SET_ASIDE]
    layers, count = cases[0][0].shape[:2]

    def head_scores(shift):
        hit, n = torch.zeros(layers, count), 0
        for rows, sw, tw, needs, letters in chosen:
            sw = torch.tensor(sw)
            for t, word in enumerate(tw):
                if word in needs and letters[t]:
                    top = sw[rows[:, :, t + shift].argmax(-1)]
                    hit += torch.isin(top, torch.tensor(sorted(needs[word])))
                    n += 1
        return hit / n

    def together(heads, shift, cases):
        """(right, early, late) shares of the words, read as the policy does: the last source word the word's tokens
        read most of, against the last one it is aligned with."""
        import alignatt
        right = early = late = n = 0
        for rows, sw, tw, needs, letters in cases:
            mine = torch.stack([rows[layer, head] for layer, head in heads]).float()
            share, _ = source_rows(mine, 0, len(sw))
            reads = {}
            for t, word in enumerate(tw):
                if letters[t]:
                    reads[word] = max(reads.get(word, 0), alignatt.most_read(share[t + shift].tolist(), sw))
            for word, need in needs.items():
                if word in reads:
                    n += 1
                    right += reads[word] in need
                    early += reads[word] < max(need)
                    late += reads[word] > max(need)
        return round(right / n, 4), round(early / n, 4), round(late / n, 4)

    shifts = {"before": 0, "self": 1}
    if args.check_only:
        heads = parse_heads(args.heads)
        for row, shift in shifts.items():
            print(row, together(heads, shift, aside))
        return
    best = None
    for row, shift in shifts.items():
        s = head_scores(shift)
        order = [divmod(i, count) for i in s.flatten().argsort(descending=True).tolist()]
        print(f"{row}: " + " ".join(f"{a}.{b}={s[a, b]:.3f}" for a, b in order[:16]), flush=True)
        good = list(dict.fromkeys(a for a, _ in order[:24]))[:8]
        for k in range(1, args.layers + 1):
            for some in itertools.combinations(good, k):
                mine = [h for h in order[:48] if h[0] in some]
                for n in (1, 2, 3, 4, 6, 8):
                    heads = mine[:n]
                    if len({a for a, _ in heads}) < k or len(heads) < n:
                        continue
                    right, early, late = together(heads, shift, chosen[::3])
                    if best is None or right - early > best[0]:
                        best = (right - early, row, shift, heads)
    _, row, shift, heads = best
    right, early, late = together(heads, shift, aside)
    result = {"heads": ",".join(f"{a}.{b}" for a, b in sorted(heads)), "row": row, "right": right, "early": early,
              "late": late, "sentences": [len(chosen), len(aside)]}
    print(f"{args.pair}: {json.dumps(result)}")
    got = json.loads(args.heads_file.read_text()) if args.heads_file.exists() else {"pairs": {}}
    got["pairs"][args.pair] = result
    args.heads_file.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["align", "score"])
    ap.add_argument("--pair", required=True)
    ap.add_argument("--count", type=int, default=400)
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--words", type=pathlib.Path)
    ap.add_argument("--model")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--layers", type=int, default=3)
    ap.add_argument("--heads")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--heads-file", type=pathlib.Path, default=ROOT / "server" / "alignatt_heads.json")
    args = ap.parse_args()
    {"align": align, "score": score}[args.what](args)


if __name__ == "__main__":
    main()
