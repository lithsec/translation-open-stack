"""Find the attention heads of Gemma 4 that read the source word a translated word comes from, for many pairs at once,
and write them to server/alignatt_heads.json (the "alignatt" commit policy, server/alignatt.py).

    python tools/gemma_heads.py align --pairs all --words work                        # CPU, minutes a pair
    python tools/gemma_heads.py score --pairs all --words work --model <folder or id>      # a 96 GB GPU, one session
    python tools/gemma_heads.py score --pairs en-es --words work --model ... --heads 11.31,23.17      # only check these

`align` takes WMT24++ (google/wmt24pp, Apache-2.0: openly licensed, every pair out of English; parts from news, speech,
social and literary text), and for Haitian Creole, Khmer and Lao, which it does not have, FLORES-200 (CC BY-SA 4.0).
It aligns their words with multilingual BERT (google-bert/bert-base-multilingual-cased,
Apache-2.0): the words whose layer-8 vectors choose each other both ways, as awesome-align does without training (Dou
and Neubig, 2021; no code or weights of it are used). BERT does not know Khmer and Lao: LaBSE does (Apache-2.0).
Nothing of the text comes into the repository.

`score` lays each pair out as the policy does, with the reference as the translation, and counts for every head how
often a word's tokens read most of a source word it is aligned with. Two rows are tried for each token: its own and
the one before it, which wrote it. Every layer is another 10.5 kB of cache a token, for all pairs, so all of them share
--layers layers: those that do best over all pairs. In these each pair keeps its own heads, as many as do best together
on the first sentences; what they do on the others is printed and written beside them. `early` is the error that
matters: a word that reads only what comes BEFORE the last source word it needs, so that it would be spoken too soon.

A pair passes (`"pass": true`) with PASS_RIGHT and PASS_EARLY on the sentences set aside: about where Spanish and
French were, which were then tried on speech. server/alignatt.py uses no other pair: the rest wait for whole sentences.
Passing here is only the first half: how often a live room says something false decides.

Transformers 5 or later (the vLLM environment has it).
"""
import argparse
import bisect
import io
import itertools
import json
import pathlib
import sys
import tarfile
import unicodedata
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "services" / "gemma-attention")]
DATA = "https://huggingface.co/datasets/google/wmt24pp/resolve/fd7405c06494bc66a57b25f55d217a72f96e60dc/en-{}.jsonl"
REGION = {"es": "es_MX", "fr": "fr_FR", "pt": "pt_BR", "it": "it_IT", "ro": "ro_RO", "de": "de_DE", "ru": "ru_RU",
          "uk": "uk_UA", "pl": "pl_PL", "id": "id_ID", "vi": "vi_VN", "zh": "zh_CN", "ja": "ja_JP", "ko": "ko_KR",
          "hi": "hi_IN", "tr": "tr_TR", "ar": "ar_EG", "sw": "sw_KE", "tl": "fil_PH", "fa": "fa_IR", "bn": "bn_IN",
          "ur": "ur_PK"}
FLORES = "https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz"
FLORES_NAME = {"en": "eng_Latn", "ht": "hat_Latn", "km": "khm_Khmr", "lo": "lao_Laoo"}
LABSE = ("sentence-transformers/LaBSE", "836121a0533e5664b21c7aacc5d22951f2b8b25b")
UNKNOWN_TO_BERT = {"km", "lo"}
LANGUAGES = list(FLORES_NAME)[1:] + list(REGION)
# Of the words of the sentences set aside: how many must read a word they are aligned with, and how few too early a one.
PASS_RIGHT, PASS_EARLY = 0.78, 0.10
ALIGNER = ("google-bert/bert-base-multilingual-cased", "3f076fdb1ab68d5b2880cb87a0886f315b8146f8")
ALIGNER_LAYER, ALIGNER_SURE = 8, 1e-3
NO_SPACES = {"km", "lo", "zh", "ja"}
COENG = "\u17d2"              # Khmer: the next letter is written under this one
SET_ASIDE = 4                # every fourth sentence is not used to choose


def pairs_of(value):
    names = [p for lang in LANGUAGES for p in (f"en-{lang}", f"{lang}-en")] if value == "all" else value.split(",")
    for p in names:
        a, _, b = p.partition("-")
        if (a == "en") == (b == "en") or not {a, b} <= {"en", *LANGUAGES}:
            sys.exit(f"{p}: want en-xx or xx-en, of {' '.join(LANGUAGES)}")
    return names


def cut(text, lang):
    """A text's words: by spaces or, in scripts without them, the letters with the marks that belong to them."""
    if lang not in NO_SPACES:
        return text.split()
    out = []
    for c in text:
        if c.isspace():
            out.append("")
        elif out and out[-1] and (unicodedata.category(c)[0] == "M" or out[-1][-1] == COENG):
            out[-1] += c
        else:
            out.append(c)
    return [w for w in out if w]


def text_pairs(tgt, count):
    """[(English, the other language, kind of text)], as text."""
    if tgt in FLORES_NAME:
        with urllib.request.urlopen(FLORES) as r:
            files = tarfile.open(fileobj=io.BytesIO(r.read()))
        lines = lambda lang: files.extractfile(                                         # noqa: E731
            f"./flores200_dataset/dev/{FLORES_NAME[lang]}.dev").read().decode().splitlines()
        return [(a, b, "flores") for a, b in zip(lines("en"), lines(tgt))][:count]
    with urllib.request.urlopen(DATA.format(REGION[tgt])) as r:
        rows = [json.loads(line) for line in r.read().decode().splitlines()]
    by_domain = {}
    for r in rows:
        a, b = len(r["source"].split()), len(cut(r["target"], tgt))
        if not r.get("is_bad_source") and 8 <= a <= 90 and 4 <= b <= 250 and "http" not in r["source"]:
            by_domain.setdefault(r["domain"], []).append((r["source"], r["target"], r["domain"]))
    mixed = [x for group in itertools.zip_longest(*by_domain.values()) for x in group if x]      # each kind alike
    return mixed[:count]


def align(args):
    import torch
    from transformers import AutoModel, AutoTokenizer
    loaded = {}

    def vectors(words, model):
        if model not in loaded:
            loaded[model] = (AutoTokenizer.from_pretrained(model[0], revision=model[1]),
                             AutoModel.from_pretrained(model[0], revision=model[1]).eval())
        tok, bert = loaded[model]
        enc = tok(words, is_split_into_words=True, return_tensors="pt", truncation=True, max_length=512)
        with torch.no_grad():
            h = bert(**enc, output_hidden_states=True).hidden_states[ALIGNER_LAYER][0]
        keep = [i for i, w in enumerate(enc.word_ids()) if w is not None]
        return h[keep], [enc.word_ids()[i] for i in keep]
    args.words.mkdir(parents=True, exist_ok=True)
    for pair in args.pairs:
        src, tgt = pair.split("-")
        other = tgt if src == "en" else src
        model, out = LABSE if other in UNKNOWN_TO_BERT else ALIGNER, []
        for a, b, domain in text_pairs(other, args.count):
            texts = (a, b) if src == "en" else (b, a)
            a, b = cut(texts[0], src), cut(texts[1], tgt)
            (x, xw), (y, yw) = vectors(a, model), vectors(b, model)
            sim = x @ y.T
            both = (sim.softmax(1) > ALIGNER_SURE) & (sim.softmax(0) > ALIGNER_SURE)
            links = sorted({(xw[i], yw[j]) for i, j in both.nonzero().tolist()
                            if any(c.isalnum() for c in a[xw[i]]) and any(c.isalnum() for c in b[yw[j]])})
            out.append({"source": texts[0], "target": texts[1], "links": links, "domain": domain})
        (args.words / f"{pair}.json").write_text(json.dumps(out, ensure_ascii=False))
        print(f"{pair}: {len(out)} sentences, {sum(len({j for _, j in p['links']}) for p in out)} of "
              f"{sum(len(cut(p['target'], tgt)) for p in out)} target words aligned", flush=True)


def places(tok, text, words):
    """(token ids, the word each token ends in) of a text that is made of `words`."""
    enc = tok(text, add_special_tokens=False, return_offsets_mapping=True)
    ends, at = [], 0
    for w in words:
        at = text.index(w, at) + len(w)
        ends.append(at)
    return enc.input_ids, [min(bisect.bisect_left(ends, max(b, 1)), len(ends) - 1) for _, b in enc.offset_mapping]


def lay_out(tok, pair, names, src, tgt):
    """The policy's own prompt (server/alignatt.py) in tokens, with the reference as the answer."""
    import alignatt
    ids = lambda text: tok(text, add_special_tokens=False).input_ids       # noqa: E731
    before = ids(alignatt.PROMPT[0] + alignatt.instruction(*names))
    given, wanted = alignatt.clean(pair["source"].split()), " ".join(pair["target"].split())
    try:
        source, source_words = places(tok, given, cut(given, src))
        target, target_words = places(tok, wanted, cut(wanted, tgt))
    except ValueError:
        return None
    if len(cut(given, src)) != len(cut(pair["source"], src)):
        return None
    after = ids(alignatt.PROMPT[1])
    return before + source + after + target, len(before), source_words, len(before + source + after), target_words


SHIFTS = {"before": 0, "self": 1}


def read(model, tok, device, pair, rows, heads=None):
    """What the heads read in each of these sentences, [(rows, source words, target words, needs, letters)], a row
    [layer][head, token from the one before the answer, source token] as whole tables, or with `heads` theirs only."""
    import torch
    from engines.llmmt import NAMES
    src, tgt = pair.split("-")
    for p in rows:
        laid = lay_out(tok, p, (NAMES[src], NAMES[tgt]), src, tgt)
        if laid is None:
            continue
        ids, start, source_words, first, target_words = laid
        with torch.inference_mode():
            att = model(torch.tensor([ids], device=device), output_attentions=True, use_cache=False,
                        logits_to_keep=1).attentions
        end = start + len(source_words)
        part = lambda a: a[0, :, first - 1:, start:end]                       # noqa: E731
        if heads is None:
            table = torch.stack([part(a).float().cpu() for a in att])
        else:
            table = {h: part(att[h[0]])[h[1]].float().cpu() for h in heads}
        needs = {}
        for i, j in p["links"]:
            needs.setdefault(j, set()).add(i)
        letters = [any(c.isalnum() for c in tok.decode([t])) for t in ids[first:]]
        yield table, source_words, target_words, needs, letters


def head_scores(cases):
    """{row: how often each head reads most of a source word that the token's word is aligned with}"""
    import torch
    hit, n = {row: 0 for row in SHIFTS}, 0
    for table, sw, tw, needs, letters in cases:
        sw = torch.tensor(sw)
        mine = [(t, torch.tensor(sorted(needs[w]))) for t, w in enumerate(tw) if w in needs and letters[t]]
        n += len(mine)
        for row, shift in SHIFTS.items():
            for t, need in mine:
                hit[row] = hit[row] + torch.isin(sw[table[:, :, t + shift].argmax(-1)], need).float()
    return {row: h / max(1, n) for row, h in hit.items()}


def together(heads, shift, cases):
    """(right, early, late) shares of the words, read as the policy does: the last source word the word's tokens
    read most of, against the last one it is aligned with."""
    import alignatt
    import torch
    from attention_rows import source_rows
    right = early = late = n = 0
    for table, sw, tw, needs, letters in cases:
        share, _ = source_rows(torch.stack([table[h] for h in heads]), 0, len(sw))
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
    return tuple(round(x / max(1, n), 4) for x in (right, early, late))


def shared_layers(scores, count):
    """The `count` layers that serve all pairs best: in each pair, the mean of the three best heads they have."""
    import torch
    layers = next(iter(scores.values()))["self"].shape[0]

    def worth(some):
        best = lambda s: s[list(some)].flatten().topk(min(3, len(some) * s.shape[1])).values.mean().item()    # noqa: E731
        return sum(max(best(s[row]) for row in SHIFTS) for s in scores.values())
    each = torch.tensor([worth((layer,)) for layer in range(layers)])
    good = each.topk(min(10, layers)).indices.tolist()
    return sorted(max(itertools.combinations(good, count), key=worth))


def best_heads(scores, layers, cases):
    """(row, heads) in `layers`: the best few together."""
    best = None
    for row, shift in SHIFTS.items():
        mine = [(layer, h) for layer in layers for h in range(scores[row].shape[1])]
        mine.sort(key=lambda h: -scores[row][h[0], h[1]].item())
        for n in (1, 2, 3, 4, 6, 8):
            right, early, _ = together(mine[:n], shift, cases)
            if best is None or right - early > best[0]:
                best = (right - early, row, sorted(mine[:n]))
    return best[1:]


def candidates(scores, layers, count=12):
    return sorted({(layers[i // s.shape[1]], i % s.shape[1]) for s in (scores[r][layers] for r in SHIFTS)
                   for i in s.flatten().topk(min(count, s.numel())).indices.tolist()})


def score(args):
    from attention_rows import parse_heads
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForCausalLM.from_pretrained(args.model, dtype="auto", attn_implementation="eager").eval().to(args.device)
    words = {p: json.loads((args.words / f"{p}.json").read_text()) for p in args.pairs}
    for p in args.pairs:
        words[p] = ([x for i, x in enumerate(words[p]) if i % SET_ASIDE], [x for i, x in enumerate(words[p]) if not i % SET_ASIDE])
    got = json.loads(args.heads_file.read_text()) if args.heads_file.exists() else {"pairs": {}}
    if args.heads:
        heads = parse_heads(args.heads)
        for p in args.pairs:
            aside = list(read(model, tok, args.device, p, words[p][1], heads))
            print(p, {row: together(heads, shift, aside) for row, shift in SHIFTS.items()}, flush=True)
        return
    scores = {}
    for p in args.pairs:            # every head, on a part of the sentences
        scores[p] = head_scores(read(model, tok, args.device, p, words[p][0][:args.first]))
        print(f"{p}: the best head reads right {max(s.max().item() for s in scores[p].values()):.3f}", flush=True)
    layers = shared_layers(scores, args.layers)
    print(f"layers for all pairs: {layers}", flush=True)
    for p in args.pairs:            # the few that count, on all of them
        some = candidates(scores[p], layers)
        only = {row: s.clone().fill_(-1) for row, s in scores[p].items()}
        for row in SHIFTS:
            for a, b in some:
                only[row][a, b] = scores[p][row][a, b]
        row, heads = best_heads(only, layers, list(read(model, tok, args.device, p, words[p][0], some)))
        aside = list(read(model, tok, args.device, p, words[p][1], heads))
        right, early, late = together(heads, SHIFTS[row], aside)
        got["pairs"][p] = {"heads": ",".join(f"{a}.{b}" for a, b in heads), "row": row, "right": right, "early": early,
                           "late": late, "pass": passes(right, early), "sentences": [len(words[p][0]), len(aside)]}
        print(f"{p}: {json.dumps(got['pairs'][p])}", flush=True)
        args.heads_file.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")       # a session cut short keeps the rest


def passes(right, early):
    return right >= PASS_RIGHT and early <= PASS_EARLY


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["align", "score"])
    ap.add_argument("--pairs", type=pairs_of, required=True, help="en-es,es-en,... or all")
    ap.add_argument("--words", type=pathlib.Path, required=True, help="a folder: align writes it, score reads it")
    ap.add_argument("--count", type=int, default=400, help="sentences a pair")
    ap.add_argument("--first", type=int, default=80, help="of these, how many every head is tried on")
    ap.add_argument("--model")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--layers", type=int, default=3)
    ap.add_argument("--heads", help="do not look for heads: say how these do")
    ap.add_argument("--heads-file", type=pathlib.Path, default=ROOT / "server" / "alignatt_heads.json")
    args = ap.parse_args()
    {"align": align, "score": score}[args.what](args)


if __name__ == "__main__":
    main()
