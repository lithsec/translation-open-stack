"""An LLM translator served beside the stack by an OpenAI-compatible server
(vLLM), for languages Hy-MT2 does not have: Haitian Creole and Lao.

MADLAD-400 7B translates them today. On correct text (eval/2026-10-ht-lo-translators)
Gemma 4 31B scored en->ht 90 / ht->en 86 / en->lo 94 against MADLAD's 78 / 77 / 80,
and MiLMMT-46 12B (Lao, not Haitian Creole) en->lo 94 / lo->en 98. Both are
chat or completion LMs too large to load inside the stack's process next to
everything else, so this engine talks HTTP to a server started beside it:

    vllm serve google/gemma-4-31B-it-qat-w4a16-ct --port 8101 --gpu-memory-utilization 0.3 ...

A language names its server in languages.toml as "<style> <base url> <model id>",
or several, a list in priority order (the first that answers serves):

    [ht]
    translator = "llmmt"
    llmmt = "chat http://127.0.0.1:8101/v1 google/gemma-4-31B-it-qat-w4a16-ct"

    [lo]
    translator = "llmmt"
    llmmt = ["milmmt http://127.0.0.1:8102/v1 xiaomi-research/MiLMMT-46-12B-v1.0",
             "chat http://127.0.0.1:8101/v1 google/gemma-4-31B-it-qat-w4a16-ct"]

The stack picks a translator per direction: into a language, that language's
translator; into English, the source's translator_to_en when it names one (else
[en]'s). A list is tried in order, so translator = ["llmmt", "hymt"] means this
engine while its server answers and Hy-MT2 otherwise. A pair is sent to the
server its non-English side names (the source's, else the target's), and any
pair neither side names goes to Hy-MT2 as before (MADLAD if Hy-MT2 can't).
With a list, the side that names servers decides (the source's, else the
target's), and its first server that answers serves: Lao -> Spanish and
Spanish -> Lao alike go to MiLMMT-46 while it answers, to Gemma 4 otherwise
(Spanish -> Lao: Spanish's own line, Gemma, as with one line).

Health: at load, and every HEALTH_EVERY_S after, each named server is asked for
/models (HEALTH_TIMEOUT_S). Any HTTP answer counts as up; a refused or timed-out
connection as down. A pair goes to the first of its servers that is up; while
none is, supports_pair() says no, so the stack uses the next translator in the
list. A call that cannot connect marks its server down and goes to the next
server line at once (MADLAD when there is none). Each change is logged.
LLMMT_HEALTH=0 skips the checks and treats every named server as up.

Weights: `llmmt_weights = "fp8"` in a language's table sends into that language
only to a server whose /models lists a model id with that in it (any case). The
4-bit and the 8-bit Gemma both answer to the id in the server lines, and
scripts/start-llmmt.sh serves the 8-bit one under its own name as well. Khmer
needs it: out of English 7% of the 8-bit Gemma's translations had a major error,
43% of the 4-bit one's (eval/2026-12-gemma-precision-domain). Without a server
that fits, and with LLMMT_HEALTH=0, the language's next translator serves.

Styles: "chat" (the shootout's prompt as one user message, temperature 0) and
"milmmt" (MiLMMT's model-card completion prompt). One request per sentence,
all of an utterance's sentences at once; vLLM batches them.

Latin letters in Khmer and Lao: Gemma sometimes writes a word, or its end, in
Latin letters there. An answer with Latin letters that are not in words of the
source is asked for once more with a line about it, for LLMMT_LATIN_RETRY_S (3)
seconds at most, and the answer with fewer of them is used. 0 turns it off.

Context (?context=1, server/translation_context.py): as for Hy-MT2, the pieces
before this one (at most two) and the newest translation into the target go
ABOVE the instruction, marked as context only; the sentence to translate stays
last. MiLMMT's completion prompt takes the previous pair as one earlier
"{source}: ... / {target}: ..." exchange instead, and only when there is a
previous translation to pair with. No context: exactly the prompts above.

Prompt pack (?setting= or a token's "setting" claim, server/gathering.py): its
line, the target's name filled in, goes first in a chat prompt (and in
agree.py's, through context_head); a pack with its own prompt replaces the
instruction above, the sentence still last; the request carries the pack's
cache_salt. MiLMMT's completion prompt takes no pack.

Licence: the served model's, not this file's. server/licences.py classifies
each server by its model id: Gemma 4 is Apache-2.0 (✅, both editions);
MiLMMT-46 is under Google's Gemma Terms of Use (restricted, ❓), so the
commercial edition drops that server line and Lao uses its next one (Gemma 4),
unless [licence_review] names the model id (or "llmmt", for every server). A
model with no entry there is ❓ too. A language left with no server line drops
llmmt from its translator lists (its next translator serves).
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from engines import register
from engines.base import Translator
from engines.common import join_sentences, only_translation, why
from gathering import line_for, render

NAMES = {
    "en": "English", "ht": "Haitian Creole", "lo": "Lao", "km": "Khmer", "es": "Spanish", "fr": "French",
    "pt": "Portuguese", "ja": "Japanese", "zh": "Chinese", "de": "German", "it": "Italian", "ru": "Russian",
    "uk": "Ukrainian", "ar": "Arabic", "hi": "Hindi", "vi": "Vietnamese", "ko": "Korean", "tl": "Filipino",
    "fa": "Persian", "id": "Indonesian", "tr": "Turkish", "bn": "Bengali", "ur": "Urdu", "sw": "Swahili",
    "ro": "Romanian",
}
TIMEOUT_S = 30
HEALTH_EVERY_S = 30
# Languages whose own script is not Latin and into which Gemma now and then writes a word, or half of one, in Latin
# letters: such an answer is asked for once more, for at most LATIN_RETRY_S (chat servers only).
OWN_SCRIPT = {"km", "lo"}
LATIN_RETRY_S = float(os.environ.get("LLMMT_LATIN_RETRY_S") or 3)
LATIN = re.compile(r"[A-Za-z\u00c0-\u024f]+")
HEALTH_TIMEOUT_S = 2


def server_models(url, timeout=HEALTH_TIMEOUT_S):
    """The model ids an OpenAI-compatible server at this base url lists, lower case; None when nothing answers
    there. Any status counts as an answer, and an answer that is not a list as no ids."""
    try:
        with urllib.request.urlopen(url + "/models", timeout=timeout) as r:
            reply = json.loads(r.read())
        return frozenset(str(m["id"]).lower() for m in reply["data"])
    except (urllib.error.HTTPError, ValueError, KeyError, TypeError):
        return frozenset()
    except Exception:
        return None


def server_lines(value):
    """A language's llmmt value as its server lines, in priority order (a string is one line)."""
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def parse_server(value):
    """"<style> <url> <model>" -> (style, url, model), or ValueError."""
    parts = str(value).split()
    if len(parts) != 3 or parts[0] not in ("chat", "milmmt") or not parts[1].startswith("http"):
        raise ValueError(f"want \"chat|milmmt <base url> <model id>\", got {value!r}")
    return parts[0], parts[1].rstrip("/"), parts[2]


CONTEXT_PIECES = ("The {a} text before this one, for context only. Do not translate it and do not "
                  "repeat it:\n\n{pieces}\n\n")
CONTEXT_TRANSLATION = ("How the text before this one was translated into {b}, for context only. "
                       "Do not repeat it:\n\n{translation}\n\n")

# For the first piece of a sentence that a pause cut in two (context["unfinished"], server/lanes.py), when it has a
# negation. Told of negations in every cut piece, Gemma put in some that nobody had said.
UNFINISHED = ("The {a} text below is the beginning of a sentence: the speaker paused and will go on with it. Translate "
              "only the words that are there. Add no word for what is still to come, and leave the {b} open at the end. "
              "Keep its negation with the word it stands with in the {a}: \"not everyone who\" is \"not everyone who\" "
              "in {b} too, never \"everyone who\".\n\n")
NEGATION = {"en": re.compile(r"\b(not|no|never|none|nothing|nobody|neither|nor|without|cannot)\b|n['’]t\b", re.I)}


def sentence_contexts(context, n):
    """The context for each of the n sentences of a piece: only the last can be unfinished."""
    if not context or n < 2 or not context.get("unfinished"):
        return [context] * n
    return [{k: v for k, v in context.items() if k != "unfinished"}] * (n - 1) + [context]


def _context(context, tgt):
    """(pieces, previous translation into tgt) from the stack's context dict."""
    if not context:
        return [], None
    pieces = [p.strip() for p in (context.get("pieces") or []) if p and p.strip()][-2:]
    previous = ((context.get("translations") or {}).get(tgt) or "").strip() or None
    return pieces, previous


def foreign_latin(text, source):
    """The Latin letters in `text` that are in words its source does not have (names and acronyms it has may stay)."""
    known = {w.casefold() for w in LATIN.findall(source)}
    return sum(len(w) for w in LATIN.findall(text) if w.casefold() not in known)


def _pack(context):
    """The connection's prompt pack (server/gathering.py), or None."""
    return (context or {}).get("setting")


def setting_head(context, tgt):
    """The pack's line for a chat prompt into tgt, or ""."""
    pack = _pack(context)
    return render(line_for(pack, tgt), NAMES.get(tgt, tgt)) + "\n\n" if pack else ""


def context_head(context, src, tgt):
    """The context lines request() puts before a chat prompt, for prompts built elsewhere (server/agree.py)."""
    a, b = NAMES.get(src, src), NAMES.get(tgt, tgt)
    pieces, previous = _context(context, tgt)
    head = setting_head(context, tgt)
    head += CONTEXT_PIECES.format(a=a, pieces="\n".join(pieces)) if pieces else ""
    return head + (CONTEXT_TRANSLATION.format(b=b, translation=previous) if previous else "")


def request(style, model, sentence, src, tgt, context=None, own_script=False):
    """(path, body) for one sentence. `context` as in engines/base.py; None
    gives exactly the prompt the engine has always sent."""
    a, b = NAMES.get(src, src), NAMES.get(tgt, tgt)
    pieces, previous = _context(context, tgt)
    if style == "milmmt":   # the model card's prompt, the previous pair as one earlier exchange
        head = f"{a}: {' '.join(pieces)}\n{b}: {previous}\n" if pieces and previous else ""
        return "/completions", {"model": model,
                                "prompt": f"Translate this from {a} to {b}:\n{head}{a}: {sentence.strip()}\n{b}:",
                                "temperature": 0, "max_tokens": 600, "stop": ["\n"]}
    head = setting_head(context, tgt)   # the gathering's line first: the same for every request of a room
    if pieces:
        head += CONTEXT_PIECES.format(a=a, pieces="\n".join(pieces))
    if previous:
        head += CONTEXT_TRANSLATION.format(b=b, translation=previous)
    if (context or {}).get("unfinished") and src in NEGATION and NEGATION[src].search(sentence):
        head += UNFINISHED.format(a=a, b=b)
    if own_script:     # the second question of LlmMT.call
        head += (f"Write every word in {b} letters. Latin letters are only for names and abbreviations that are "
                 f"written with them in the {a} text.\n\n")
    pack = _pack(context)
    if pack and pack["prompt"]:   # the pack's own instruction, {text} last (gathering.make_pack checks it)
        text = head + pack["prompt"].replace("{src}", a).replace("{tgt}", b).replace("{text}", sentence.strip())
    else:
        text = (head + f"Translate this {a} sentence into natural {b}. Keep numbers, names and negation exact. "
                f"Output only the {b}.\n\n{sentence.strip()}")
    body = {"model": model, "messages": [{"role": "user", "content": text}], "temperature": 0, "max_tokens": 600,
            "chat_template_kwargs": {"enable_thinking": False}}
    if pack:   # its own prefix-cache space: no other pack's requests can time it
        body["cache_salt"] = pack["salt"]
    return "/chat/completions", body


def answer(style, reply):
    choice = (reply.get("choices") or [{}])[0]
    if style == "milmmt":   # a completion: its first line (the stop sequence, should a server ignore it)
        return (choice.get("text") or "").strip().split("\n")[0].strip()
    return ((choice.get("message") or {}).get("content") or "").strip()


def translation(text, source, src, tgt):
    """The model's answer without what is not the translation (common.only_translation); "", which the next translator
    takes over, when nothing is left or it is far longer than any translation of `source`."""
    out = only_translation(text, source)
    if len(out) > (10 if src in ("zh", "ja", "ko") else 4) * len(source) + 80:
        out = ""
    if text and not out:
        print(f"[stack] llmmt {src}->{tgt}: an answer that is not a translation, not used", flush=True)
    return out


@register
class LlmMT(Translator):
    name = "llmmt"
    title = "LLM translator (OpenAI-compatible server)"
    lang_key = (str, list)   # one server line, or a list of them in priority order
    licence = "the served model's (see each language's llmmt = ...)"
    takes_context = True      # prompted LMs: see request() and the module docstring

    @classmethod
    def check_lang(cls, lang, value):
        lines = server_lines(value)
        if not lines:
            return "llmmt: want a server line or a list of them, got an empty list"
        for line in lines:
            if not isinstance(line, str):
                return f"llmmt: each server line must be a string, got {line!r}"
            try:
                parse_server(line)
            except ValueError as e:
                return str(e)
        if len(set(lines)) != len(lines):
            return "llmmt: the same server line is listed twice"
        return None

    def load(self):
        # Calls in flight across every room (each room sends all its targets at once; vLLM batches them).
        self.pool = ThreadPoolExecutor(max_workers=int(os.environ.get("LLMMT_WORKERS", "64")))
        self._up = {}
        self._models = {}      # server -> the ids it lists
        self._servers = self._configured()
        self._checks = os.environ.get("LLMMT_HEALTH", "1") != "0"
        self.check_servers()
        if self._checks and self._servers:
            threading.Thread(target=self._watch, daemon=True, name="llmmt-health").start()
        self.available = True

    def _configured(self):
        """{server: [languages naming it]}, for the served languages (all when none are given)."""
        served = set(self.ctx.langs) | set(self.ctx.srcs)
        out = {}
        for lang, entry in self.ctx.table.items():
            value = entry.get(self.name) if isinstance(entry, dict) else None
            if not value or (served and lang not in served):
                continue
            for line in server_lines(value):
                try:
                    out.setdefault(parse_server(line), []).append(lang)
                except ValueError:
                    pass
        return out

    def _set(self, server, up):
        before = self._up.get(server)
        self._up[server] = up
        if before is up:
            return
        style, url, model = server
        langs = ",".join(sorted(self._servers.get(server, [])))
        if up:
            print(f"[stack] llmmt: {url} ({model}) answering — {langs} use it", flush=True)
        else:
            print(f"[stack] llmmt: {url} ({model}) not answering — {langs} use their next server line or "
                  f"translator (checking every {HEALTH_EVERY_S} s)", flush=True)
        if os.environ.get("HYMT") == "0" and not any(self._up.values()):
            print("[stack] llmmt: no server answers and Hy-MT2 is not loaded (HYMT=0): MADLAD translates everything",
                  flush=True)

    def check_servers(self):
        for server in self._servers:
            models = server_models(server[1]) if self._checks else frozenset()
            if models is not None:
                self._models[server] = models     # before _set: a pair must not reach weights it may not use
            self._set(server, models is not None)

    def _watch(self):
        while True:
            time.sleep(HEALTH_EVERY_S)
            self.check_servers()

    def _is_up(self, server):
        return getattr(self, "_up", {}).get(server, not getattr(self, "_checks", False))

    def _fits(self, server, tgt):
        """Whether the server has the weights `tgt` asks for (llmmt_weights), when it asks for any."""
        want = self.ctx.table.get(tgt, {}).get("llmmt_weights")
        return not want or any(want.lower() in m for m in getattr(self, "_models", {}).get(server, ()))

    def status(self):
        """For GET /status: each server's model, whether it answers, and the ids it lists."""
        return [{"model": s[2], "up": self._is_up(s), "serves": sorted(self._models.get(s, ()))}
                for s in self._servers]

    def supports_pair(self, src, tgt):
        """Only while a server this pair may go to answers (and one is named)."""
        server = self.server_for(src, tgt)
        return server is not None and self._is_up(server) and self._fits(server, tgt)

    def supports_source(self, lang):
        return True   # reads Haitian Creole and Lao itself: no English pivot

    def servers_for(self, src, tgt):
        """The servers the pair's non-English side names (the source's, else the target's), in order."""
        for lang in (src, tgt):
            lines = server_lines(self.setting(lang))
            if lines:
                return [parse_server(line) for line in lines]
        return []

    def server_for(self, src, tgt):
        """The first of the pair's servers that answers (and has the weights tgt asks for); the first named when none does; None when none is named."""
        servers = self.servers_for(src, tgt)
        return next((s for s in servers if self._is_up(s) and self._fits(s, tgt)), servers[0] if servers else None)

    def call(self, server, sentence, src, tgt, context=None):
        style, url, model = server
        path, body = request(style, model, sentence, src, tgt, context)
        req = urllib.request.Request(url + path, data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            first = translation(answer(style, json.loads(r.read())), sentence, src, tgt)
        if style != "chat" or tgt not in OWN_SCRIPT or LATIN_RETRY_S <= 0 or not foreign_latin(first, sentence):
            return first
        return self.in_own_script(first, server, sentence, src, tgt, context)

    def in_own_script(self, first, server, sentence, src, tgt, context):
        """`first` has Latin letters its source does not: the answer to asking once more, if that has fewer of them
        and is about as long; else `first`. Whatever goes wrong here costs LATIN_RETRY_S and nothing else."""
        style, url, model = server
        path, body = request(style, model, sentence, src, tgt, context, own_script=True)
        req = urllib.request.Request(url + path, data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
        second = ""
        try:
            with urllib.request.urlopen(req, timeout=LATIN_RETRY_S) as r:
                second = translation(answer(style, json.loads(r.read())), sentence, src, tgt)
        except Exception as e:
            print(f"[stack] llmmt {src}->{tgt} second question failed ({why(e)})", flush=True)
        better = (foreign_latin(second, sentence) < foreign_latin(first, sentence)
                  and len(first) / 2 <= len(second) <= len(first) * 2)
        print(f"[stack] llmmt {src}->{tgt} wrote Latin letters: asked again, {'better' if better else 'kept the first'}",
              flush=True)
        return second if better else first

    def ask(self, src, tgt, prompt):
        """One prompt, as is, to the chat server src -> tgt goes to (simultaneous mode's agree policy,
        server/agree.py); its text. Raises when no chat server serves the pair or the call fails."""
        server = self.server_for(src, tgt) if self.supports_pair(src, tgt) else None
        if server is None or server[0] != "chat":
            raise RuntimeError(f"no chat server for {src}->{tgt}")
        style, url, model = server
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
                "max_tokens": 600, "chat_template_kwargs": {"enable_thinking": False}}
        req = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                return answer(style, json.loads(r.read()))
        except urllib.error.URLError as e:
            if not isinstance(e, urllib.error.HTTPError):
                self._set(server, False)     # unreachable: no turn agrees until it answers again (agree_turn)
            raise

    def translate(self, sentences, src, targets, text=None, context=None):
        out, others, jobs = {}, [], {}
        contexts = sentence_contexts(context, len(sentences))
        # Every target's sentences go to the servers at once, not one target after another: vLLM batches requests
        # that arrive together, so a room heard in nine Gemma languages costs about one call's time, not nine
        # (one room in 12 languages took 5-8 s per utterance one target at a time, eval/2026-10-room-capacity).
        for tgt in targets:
            server = self.server_for(src, tgt)
            if server is None:
                others.append(tgt)
                continue
            jobs[tgt] = (server, [self.pool.submit(self.call, server, s, src, tgt, c)
                                  for s, c in zip(sentences, contexts)])
        while jobs:
            retry = {}
            for tgt, (server, futures) in jobs.items():
                try:
                    got = [f.result() for f in futures]
                except Exception as e:   # this target only: the next server line, else MADLAD, translates it whole
                    nxt = None
                    if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError):
                        self._set(server, False)   # unreachable: the next server or translator until it answers
                        nxt = self.server_for(src, tgt)
                    if nxt is not None and nxt != server and self._is_up(nxt):
                        print(f"[stack] llmmt {src}->{tgt} failed ({why(e)}) — {nxt[2]} instead", flush=True)
                        retry[tgt] = (nxt, [self.pool.submit(self.call, nxt, s, src, tgt, c)
                                            for s, c in zip(sentences, contexts)])
                    else:
                        print(f"[stack] llmmt {src}->{tgt} failed ({why(e)}) — MADLAD instead", flush=True)
                    continue
                if all(got):
                    prev = _context(context, tgt)[1]
                    if prev:   # a repeat of the previous translation is dropped, as for Hy-MT2 (exact prefix only)
                        got = [g[len(prev):].strip() or g if g.startswith(prev) else g for g in got]
                    out[tgt] = join_sentences(got, tgt)
            jobs = retry   # each round marks a server down, so this ends
        if others:   # pairs no server is named for: Hy-MT2, as without this engine
            hymt = self.ctx.engine("translator", "hymt")
            if hymt is not None and hymt.available and hymt.supports_source(src):
                kw = {"context": context} if context and getattr(hymt, "takes_context", False) else {}
                out.update({k: v for k, v in (hymt.translate(sentences, src, others, text=text, **kw) or {}).items()
                            if k in others})
        return out
