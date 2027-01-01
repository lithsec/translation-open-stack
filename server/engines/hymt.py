"""Hy-MT2 7B (Tencent, Apache 2.0), 4-bit NF4: the main translator, for the
36 languages it supports (translator = "hymt", the default). Loaded from the
LOCAL directory scripts/prepare-mt.sh builds from the pinned revision
(--hymt DIR); nothing is fetched at runtime.

Measured 2026-09-27, 24 sentences x 20 directions through this stack's own
ASR, graded blind: Hy-MT2 95% with 13 critical errors, MADLAD 7B 87% / 23,
MADLAD 3B 82% / 26, Gemini Live 79% / 38. Hy-MT2 does not support ht (10%,
answers partly in French).

A source it does not know (a Haitian Creole speaker) is pivoted through
English by MADLAD first; a target it fails on falls back to MADLAD.

Context (?context=1, server/translation_context.py): Hy-MT2 is a chat-prompted
causal LM, so earlier text can go into the prompt where a tagged-sentence
model (MADLAD) has no room for it. prompt() puts the previous pieces, and the
previous translation into the target, BEFORE the instruction, each under a
line that says it is context only and must not be translated or repeated,
and the piece to translate last, under the stack's usual instruction, so the
answer is still that piece's translation alone. Each sentence of a piece gets
the same context (the pieces before it, not its own earlier sentences).
only_new() drops the one failure mode that can be told from the outside, an
answer that begins by repeating the previous translation. The output cap is
still set by the sentence, not the prompt. UNMEASURED: whether this helps
Hy-MT2 as it helped a cloud LLM (judge 2.15-2.21 -> 2.52-2.67 on short
pieces, eval/2026-10-continuous-ht) is not known until a GPU run compares the
two prompts; docs/dev/protocol.md says how.

Batches: whatever waits, from every room, is decoded together (engines/batcher.py),
and each sentence is handed back at its own end, not at the end of the longest in
the batch. The LONG languages have a batch of their own each, run beside the others:
a sentence takes this tokenizer 8 times as many tokens in Khmer as in English (median
of 40; Bengali 6, Hindi 5, Urdu 4, Persian 3, the rest 1-3), so a Khmer one holds
everything that shares a batch or a queue with it.
"""
import os

from engines import register
from engines.base import Translator
from engines.batcher import Batcher
from engines.common import at_once, join_sentences, why

# Code -> the language name its prompt uses (the model card's 36 plus English).
HYMT_NAMES = {
    "en": "English", "zh": "Chinese", "fr": "French", "pt": "Portuguese", "es": "Spanish", "ja": "Japanese",
    "tr": "Turkish", "ru": "Russian", "ar": "Arabic", "ko": "Korean", "th": "Thai", "it": "Italian",
    "de": "German", "vi": "Vietnamese", "ms": "Malay", "id": "Indonesian", "tl": "Filipino", "hi": "Hindi",
    "pl": "Polish", "cs": "Czech", "nl": "Dutch", "km": "Khmer", "my": "Burmese", "fa": "Persian",
    "gu": "Gujarati", "ur": "Urdu", "te": "Telugu", "mr": "Marathi", "he": "Hebrew", "bn": "Bengali",
    "ta": "Tamil", "uk": "Ukrainian", "bo": "Tibetan", "kk": "Kazakh", "mn": "Mongolian", "ug": "Uyghur",
    "yue": "Cantonese",
}
# Languages that take 4 or more of this tokenizer's tokens per English token (km bn hi ur measured on the sentences
# in eval/; the others by their scripts): decoded in a batch of their own, one per language.
LONG = frozenset({"km", "my", "bo", "ug", "bn", "hi", "ur", "gu", "te", "ta", "mr"})
# Most new tokens per source token: only a runaway meets it. The most seen: km 14.5 (its median 8.4; none of 40 was
# over 10 x + 64, 25 were over 5 x + 64), bn 9.9, hi 8.5, ur 6.6, every other language 5.1.
CAP_LONG, CAP = 10, 6

# The stack's instruction (the model card's), unchanged since the first run.
INSTRUCTION = ("Translate the following text into {lang}. Note that you should only output "
               "the translated result without any additional explanation:\n\n{text}")
# Context goes ABOVE it. The piece to translate stays last, under the usual
# instruction, so the model's job reads the same as without context.
CONTEXT_PIECES = ("The text before this one, for context only. Do not translate it and do not "
                  "repeat it:\n\n{pieces}\n\n")
CONTEXT_TRANSLATION = ("How the text before this one was translated into {lang}, for context only. "
                       "Do not repeat it:\n\n{translation}\n\n")


def prompt(lang, text, context=None):
    """The user message for one (target language, sentence) pair. With no
    context it is exactly the prompt the stack has always sent."""
    body = INSTRUCTION.format(lang=HYMT_NAMES[lang], text=text)
    if not context:
        return body
    pieces = [p for p in (context.get("pieces") or []) if p]
    previous = (context.get("translations") or {}).get(lang)
    head = ""
    if pieces:
        head += CONTEXT_PIECES.format(pieces="\n".join(pieces))
    if previous:
        head += CONTEXT_TRANSLATION.format(lang=HYMT_NAMES[lang], translation=previous)
    return head + body


def only_new(answer, lang, context=None):
    """The answer without the previous translation, should the model have
    repeated it before (or instead of) translating the new piece. Exact
    prefix only: anything subtler is a guess about the model's output."""
    previous = ((context or {}).get("translations") or {}).get(lang)
    if previous and answer.startswith(previous):
        rest = answer[len(previous):].strip()
        return rest if rest else answer
    return answer


@register
class HyMT(Translator):
    name = "hymt"
    title = "Hy-MT2"
    languages = frozenset(HYMT_NAMES)
    licence = "Apache-2.0"
    takes_context = True      # a prompted LM: see prompt() and the module docstring

    @classmethod
    def enabled(cls, ctx):
        return bool(ctx.options.get("hymt"))

    def __init__(self, ctx):
        super().__init__(ctx)
        self.hymt = None
        self._batchers = {}

    def supports(self, lang):
        return self.available and lang in HYMT_NAMES

    def supports_source(self, lang):
        return lang in HYMT_NAMES

    def load(self):
        from transformers import AutoModelForCausalLM, AutoTokenizer
        path = self.ctx.options["hymt"]
        print(f"[stack] loading Hy-MT2 from {path}…", flush=True)
        tok = AutoTokenizer.from_pretrained(path, local_files_only=True)
        tok.padding_side = "left"
        kw = {}
        if os.environ.get("HYMT_LOAD_NF4") == "1":
            # The release itself, made 4-bit as it loads, as prepare-mt.sh does before it saves it: a start that
            # trusts nothing on the volume can check the release's files (models.lock), not a build's.
            import torch
            from transformers import BitsAndBytesConfig
            kw["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16,
                bnb_4bit_use_double_quant=True)
        model = AutoModelForCausalLM.from_pretrained(path, local_files_only=True,
                                                     device_map=self.device, **kw).eval()
        self.hymt = (tok, model)
        self.available = True

    def batcher(self, lang):
        """The queue `lang` is decoded in: its own for a LONG one, else the one the others share."""
        key = lang if lang in LONG else "all"
        # setdefault: two threads asking at once get the same one
        return self._batchers.get(key) or self._batchers.setdefault(key, Batcher(self.generate, f"hymt-{key}"))

    def translate(self, sentences, src, targets, text=None, context=None):
        """Hy-MT2 over every (language, sentence) pair, batched with whatever else
        waits; {lang: joined translation}, without the languages that failed
        (MADLAD then serves them). `context` (engines/base.py), when given, goes
        into each prompt as context only; the answer is still each sentence's own
        translation."""
        try:
            tok, _ = self.hymt
            longest = max(len(tok.encode(x, add_special_tokens=False)) for x in sentences)
            queues = {}
            for lg in targets:
                queues.setdefault(id(self.batcher(lg)), (self.batcher(lg), []))[1].append(lg)
        except Exception as e:
            print(f"[stack] Hy-MT2 failed ({why(e)}) — MADLAD instead", flush=True)
            return {}

        def one(batcher, langs):
            try:
                items = [(tok.apply_chat_template([{"role": "user", "content": prompt(lg, x, context)}],
                                                  tokenize=False, add_generation_prompt=True),
                          min(1024, longest * (CAP_LONG if lg in LONG else CAP) + 64)) for lg in langs for x in sentences]
                texts = batcher.call(items)
            except Exception as e:
                print(f"[stack] Hy-MT2 failed ({why(e)}) — MADLAD instead", flush=True)
                return {}
            if context:
                texts = [only_new(t, lg, context) for lg, t in zip((lg for lg in langs for _ in sentences), texts)]
            n = len(sentences)
            return {lg: join_sentences(texts[i * n:(i + 1) * n], lg) for i, lg in enumerate(langs)}
        return at_once([lambda b=b, langs=langs: one(b, langs) for b, langs in queues.values()])

    def generate(self, items, done):
        """One left-padded greedy decode of (prompt, most new tokens) items; done(i, text)
        at each one's own end."""
        import torch
        from transformers import StoppingCriteria, StoppingCriteriaList
        tok, model = self.hymt
        inp = tok([p for p, _ in items], return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        inp.pop("token_type_ids", None)
        start = inp["input_ids"].shape[1]
        ends = model.generation_config.eos_token_id
        ends = set(ends if isinstance(ends, (list, tuple)) else [ends])
        out = [None] * len(items)

        class Ends(StoppingCriteria):
            def __call__(self, ids, scores, **kw):
                n = ids.shape[1] - start
                for i, last in enumerate(ids[:, -1].tolist()):
                    if out[i] is None and (last in ends or n >= items[i][1]):
                        out[i] = tok.decode(ids[i, start:], skip_special_tokens=True).strip()
                        done(i, out[i])
                return torch.tensor([o is not None for o in out], device=ids.device)

        with torch.inference_mode():
            model.generate(**inp, max_new_tokens=max(n for _, n in items), do_sample=False, repetition_penalty=1.05,
                           stopping_criteria=StoppingCriteriaList([Ends()]))
        return out
