"""The "agree" commit policy for simultaneous mode (?stream=1 with ?policy=agree, or LITHOS_STREAM_POLICY=agree).

Simultaneous mode's default speaks a turn clause by clause: the committed words are cut at a sentence end, a comma
after STREAM_COMMA_WORDS, or STREAM_MAX_WORDS, and each piece is translated on its own. Agree lets the translator
decide instead. At each pass that commits new words, Gemma translates the whole turn so far; only the words two
successive translations agree on, beyond what is already spoken, are spoken, a few at a time (AGREE_MIN_WORDS). A word is never taken back. When the
turn ends, one call completes the translation given what was spoken.

Measured on recorded streaming recognition, en<->es and en<->fr (eval/2026-10-llm-commit-policy): with MAI's
transcripts agree scored 69.2 out of English and 82.2 into English, against 65.0 and 71.1 for the 8-word phrase rule
and 68.8 and 89.0 for whole sentences, first audio 4.4-4.9 s into a sentence against 3.8-4.2 s (phrases) and
9.9-11.0 s (sentences). Live Translation runs the same policy on the phones of managed rooms (lithos-server
src/agree.ts), with the target list below.

Only directions Gemma serves (the target's llmmt, or the source's for into English) agree, and only those in
AGREE_TARGETS / AGREE_SOURCES_TO_EN (none, unless LITHOS_AGREE_TO_EN names some): the others in the room keep the clause rule, or wait for whole sentences
(LITHOS_STREAM_REST=sentence), and so do all of them while Gemma does not answer.
"""
import os
import re

from engines.common import ends_sentence, only_translation, why

# Out of English: targets whose translation settles from the start before the sentence ends (lithos-server
# src/agree.ts AGREE_TARGETS; es and fr measured live here, eval/2026-10-agree-live). Not the verb-late targets
# Live Translation lets agree anyway (de, hi, tr): live on the stack en->de lost 6.6 points to whole utterances
# (67.8 against 74.4, the thought-live eval in draft PR #87), and on Bedrock agree trailed sentences by 11.7 (de), 12.4 (hi)
# and 9.6 (tr) (eval/2026-10-complete-thought-endpointing). Those wait for whole clauses instead.
AGREE_TARGETS = frozenset({"es", "fr", "pt", "it", "ro", "ru", "pl", "id", "vi", "zh"})
# Into English: the speakers measured (es, fr). Hindi and Turkish broke down into English (two prefixes agree on a
# guessed verb: 60.5 and 66.7 against 90+ for whole sentences, eval/2026-10-llm-commit-policy-bedrock-de-hi-tr).
# None by default: in a live room (January 2027, 90 s of speech) agree cut English between words that belong together
# ("never | been so | important"), and its voice took 147 s from es and 108 s from fr, against 84 s for whole sentences
# from pt. LITHOS_AGREE_TO_EN=es,fr brings them back.
AGREE_SOURCES_TO_EN = frozenset(c.strip() for c in os.environ.get("LITHOS_AGREE_TO_EN", "").split(",") if c.strip())
# More untranslated words than this and the latest translation is spoken whole, agreed or not: without it a turn of
# irregular pauses could hold 13-17 s of speech (the eval's slowest tenth).
AGREE_MAX_PENDING = int(os.environ.get("LITHOS_AGREE_MAX_PENDING", 10))
# Agreed words wait until there are this many to speak (each piece is a voice clip of its own), unless they end a
# sentence. 1: each is spoken as soon as it is agreed, wherever that leaves the piece's end.
AGREE_MIN_WORDS = int(os.environ.get("LITHOS_AGREE_MIN_WORDS") or 4)
# ...and a piece does not end on one of these, by the target's name as the prompts give it.
DANGLING = {name: frozenset(words.split()) for name, words in {
    "English": "the a an of to in on at by for from with and or but that which who when if as is are was were not my "
               "your his her its our their he she they we i you it this these",
    "Spanish": "el la los las lo un una unos unas al del a ante bajo con contra de desde en entre hacia hasta para por "
               "según sin sobre y e o u ni que si pero porque cuando como mi tu su mis tus sus",
    "French": "le la les un une des du au aux à de en dans par pour sur sous avec sans chez vers entre et ou ni mais "
              "que qui si car donc quand comme mon ma mes ton ta tes son sa ses notre votre leur leurs ce cet cette ces",
    "Portuguese": "o a os as um uma uns umas ao aos à às do da dos das no na nos nas de em com para por pelo pela "
                  "pelos pelas sem sobre até entre e ou nem que se mas porque quando como meu minha seu sua seus suas",
    "Italian": "il lo la i gli le un uno una al allo alla ai agli alle del dello della dei degli delle nel nello nella "
               "nei negli nelle dal dalla sul sulla di a da in con su per tra fra e ed o né che se ma perché quando come",
    "Romanian": "un o niște al a ai ale cel cea cei cele de la în din pe cu fără pentru prin spre sub despre până între "
                "și sau ori nici că să dacă dar iar când ca cum",
}.items()}
# Translation calls a turn may make before it waits for the end (one at the end is always made).
AGREE_MAX_CALLS = int(os.environ.get("LITHOS_AGREE_MAX_CALLS", 8))


def eligible(src, tgt):
    """Whether src -> tgt may agree (the translator must also be Gemma: see AgreeTurn)."""
    if src == "en":
        return tgt in AGREE_TARGETS
    return tgt == "en" and src in AGREE_SOURCES_TO_EN


def lcp(a, b):
    """Length of the common start of two word lists."""
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def size(words):
    """How many words these are. Chinese has no spaces: two of its characters count as one."""
    return sum(max(1, sum("\u3400" <= c <= "\u9fff" for c in w) // 2) for w in words)


def piece(words, b, forced=False):
    """How many of these agreed words into `b` to speak now: AGREE_MIN_WORDS or more, without words at the end that
    lean on the next one; else up to a sentence's end; else none. `forced`: as many as there are, but for those."""
    if AGREE_MIN_WORDS <= 1:
        return len(words)
    n, leaning = len(words), DANGLING.get(b, ())
    while n and words[n - 1].lower() in leaning:
        n -= 1
    if forced:
        return n or len(words)
    if size(words[:n]) >= AGREE_MIN_WORDS:
        return n
    for i in range(n, 0, -1):
        if ends_sentence(words[i - 1]):
            return i
    return 0


NOTHING = "[NONE]"             # what finish_prompt asks for when everything was spoken; and what else may come
SAYS_NOTHING = re.compile(r"\W*(?:none|nothing(?: else| more| further)? (?:is |was )?(?:missing|needed|to add|left)|"
                          r"(?:it is |it's )?already (?:fully )?(?:covered|spoken|translated)|\[?no (?:output|further words))\b.{0,20}",
                          re.I | re.S)
# An answer longer than this for the source words it covers, in words, is not their translation.
LONGEST_PER_WORD, LONGEST_SPARE = 2, 8


def too_long(answer, source_words):
    return size(answer) > LONGEST_PER_WORD * source_words + LONGEST_SPARE


def prefix_prompt(a, b, so_far):
    return (f"Translate this {a} sentence prefix, transcribed from live speech while the speaker is still talking "
            f"(it may contain recognition errors and is probably unfinished), into natural {b}. Translate only what "
            f"has been said; do not guess how it ends. Output only the {b}.\nPrefix: {so_far}")


def finish_prompt(a, b, sentence, spoken):
    return (f"You are a live interpreter translating {a} speech into spoken {b}. The {a} comes from live speech "
            f"recognition and may contain errors. Spoken words cannot be taken back.\n"
            f"The speaker has finished this {a} text: \"{sentence}\"\n"
            f"Already spoken in {b} for it: \"{spoken}\"\n"
            f"Output ONLY the {b} words that complete the translation so that, together with what was already spoken, "
            f"it covers the whole text. Never repeat or contradict what was already spoken. Never explain or comment. If "
            f"nothing is missing, output exactly {NOTHING}. Keep numbers, names and negation exact.")


class AgreeTurn:
    """One target language's agree state for one turn. `ask(prompt)` sends a prompt to the target's Gemma and
    returns its text (raises on failure); `head` goes before every prompt (the previous pieces, for ?context=1)."""

    def __init__(self, ask, a, b, head=""):
        self.ask, self.a, self.b = (lambda prompt: ask(head + prompt)), a, b
        self.spoken = []        # target words already spoken
        self.last = []          # the previous translation of the turn so far
        self.asked_n = 0        # committed source words at the last call
        self.covered_n = 0      # committed source words at the last time something was spoken
        self.covered = []       # and those words
        self.last_of = []       # the committed source words `last` translates
        self.calls = 0
        self.failed = False     # a failed call ends agree for this turn: the end translates the rest

    def step(self, committed):
        """Committed source words so far -> the target text to speak now ("" for nothing)."""
        if self.failed or len(committed) <= self.asked_n or self.calls >= AGREE_MAX_CALLS:
            return ""
        self.asked_n = len(committed)
        self.calls += 1
        so_far = " ".join(committed)
        try:
            tr = only_translation(self.ask(prefix_prompt(self.a, self.b, so_far)), so_far).split()
        except Exception as e:
            print(f"[stack] agree {self.a}->{self.b} failed ({why(e)}): the end of the turn translates the rest", flush=True)
            self.failed = True
            return ""
        if too_long(tr, size(committed)):
            print(f"[stack] agree {self.a}->{self.b}: an answer too long to be the translation, not used", flush=True)
            return ""
        prev, self.last, self.last_of = self.last, tr, list(committed)
        upto = lcp(tr, prev)
        forced = len(committed) - self.covered_n > AGREE_MAX_PENDING
        if forced:
            upto = len(tr)     # too much waiting: speak the latest translation
        # Only a continuation of what was spoken: a translation that rewrites the spoken start waits.
        if lcp(tr, self.spoken) < len(self.spoken) or upto <= len(self.spoken):
            return ""
        out = tr[len(self.spoken):upto]
        out = out[:piece(out, self.b, forced)]      # the rest is not spoken: a later step, or the end, says it
        if not out:
            return ""
        self.spoken += out
        self.covered_n, self.covered = len(committed), list(committed)
        return " ".join(out)

    def finish(self, sentence, translate_whole):
        """The turn is over: the rest of the translation. `translate_whole(sentence)` translates it as utterance
        mode would, used when nothing was spoken yet."""
        if not self.spoken:
            return translate_whole(sentence)
        try:
            rest = self.ask(finish_prompt(self.a, self.b, sentence, " ".join(self.spoken)))
        except Exception as e:
            print(f"[stack] agree {self.a}->{self.b} finish failed ({why(e)}): what was said since is translated "
                  "by itself", flush=True)
            return self.finish_without(sentence.split(), translate_whole)
        words = sentence.split()
        left = self.uncovered(words)
        rest = "" if SAYS_NOTHING.fullmatch(rest) else rest.replace(NOTHING, " ")
        rest = only_translation(rest, sentence).strip('"').split()
        n = len(self.spoken)
        if n > 1 and rest[:n] == self.spoken:
            rest = rest[n:]                # it began again from the start
        if too_long(rest, left) or (not rest and left >= 4):
            print(f"[stack] agree {self.a}->{self.b}: the end came back {'too long' if rest else 'empty'}: what was "
                  "said since is translated by itself", flush=True)
            return self.finish_without(words, translate_whole)
        self.spoken += rest
        return " ".join(rest)

    def uncovered(self, words):
        """About how many of the turn's source words nothing spoken translates yet."""
        n, covered = len(self.spoken), len(self.covered)
        if self.last[:n] == self.spoken:
            covered = len(self.last_of) * n / len(self.last)
        return max(0, size(words) - covered)

    def finish_without(self, words, translate_whole):
        """The rest when the last call failed: what the latest translation has beyond what was spoken (nothing, if
        it rewrote that), then the source words after the ones it translates, by themselves."""
        from rooms import resume_point
        n, rest, done = len(self.spoken), [], self.covered
        if self.last[:n] == self.spoken:
            rest, done = self.last[n:], self.last_of
        left = " ".join(words[resume_point(done, words):])
        if left:
            rest = rest + (translate_whole(left) or "").split()
        self.spoken += rest
        return " ".join(rest)
