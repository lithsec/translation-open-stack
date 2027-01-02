"""The "alignatt" commit policy for simultaneous mode (?stream=1 with ?policy=alignatt, or
LITHOS_STREAM_POLICY=alignatt). A trial: off by default.

At each pass that commits new words Gemma goes on with the translation from exactly what was spoken, a few words
ahead. For each word it writes, a few of its attention heads say which source word it was reading (AlignAtt for
decoder-only models: Fuxa and Macháček, 2026, https://arxiv.org/abs/2606.03967). Words that read only source words with
at least HOLD more behind them are spoken; the first that leans on the newest ones, and all after it, wait for the next
pass. So a word is spoken as soon as what it depends on was said, and never because two guesses happened to agree.

Words of the source count once they have settled (settled()). Whisper hears the turn again every 900 ms and changes its
mind about the newest words: of those under 0.5 s old, 27% are another word at the end of the turn, 3% up to 1 s, and
under 1% from then on (nine recordings of English, 7,700 words). Two hearings in a row, as the other policies ask, let
2.0 wrong words in a thousand through in the recordings that the rule was not chosen on, and 14 in the two harder ones it
was; the rule here 1.1 and 6.5, for 0.2 and 0.3 s more on average. Three in a row for every word cost 0.8 s. A wrong
word that the last hearing of a turn has is spoken by every policy.

The heads are found for each pair by tools/gemma_heads.py and listed in server/alignatt_heads.json; a pair that is not
there waits for the end of a sentence, as with the policy "sentence". So does the rest of a turn in which anything
here fails. vLLM must run with services/gemma-attention (scripts/start-llmmt.sh starts it so for this policy).
"""
import json
import os
import re
import socket
import urllib.request
from difflib import SequenceMatcher

from engines.common import ends_sentence, only_translation, why

HEADS_FILE = os.environ.get("LITHOS_ALIGNATT_HEADS") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                     "alignatt_heads.json")
# How many committed source words must follow the last one a spoken word may have read.
HOLD = int(os.environ.get("LITHOS_ALIGNATT_HOLD") or 1)
# How many hearings in a row must have a source word; one that an earlier hearing heard otherwise; and one of which the
# recogniser was less sure than this (settled()).
AGREE = int(os.environ.get("LITHOS_ALIGNATT_AGREE") or 2)
AGREE_DISPUTED = int(os.environ.get("LITHOS_ALIGNATT_AGREE_DISPUTED") or 3)
AGREE_UNSURE = int(os.environ.get("LITHOS_ALIGNATT_AGREE_UNSURE") or 4)
SURE = float(os.environ.get("LITHOS_ALIGNATT_SURE") or 0.5)
# A piece is a voice clip of its own: this many words at least, unless it ends a sentence...
MIN_WORDS = int(os.environ.get("LITHOS_ALIGNATT_MIN_WORDS") or 4)
# ...and it does not end on a word that leans on the next one.
LEANING = {lang: frozenset(words.split()) for lang, words in {
    "en": "a an the this that these those my your his her its our their no not never nor neither hardly scarcely only without "
          "of to in on at by for from with into onto upon about over under between among through during against until "
          "toward towards and or but if than as is are was were be been being am has have had do does did will would can "
          "could may might must shall should isn't aren't wasn't weren't don't doesn't didn't won't wouldn't can't cannot "
          "couldn't shouldn't haven't hasn't hadn't every each any some all both more most less very so too",
    "es": "el la los las lo un una unos unas al del a ante bajo con contra de desde en entre hacia hasta para por "
          "según sin sobre y e o u ni que si pero porque cuando como mi tu su mis tus sus se no muy más nunca ha han he "
          "hemos había es son era eran está están fue ser este esta estos estas ese esa tal tan buen gran cada yo él ella "
          "nos me te le les",
    "fr": "le la les un une des du au aux à de en dans par pour sur sous avec sans chez vers entre et ou ni mais "
          "que qui si car donc quand comme mon ma mes ton ta tes son sa ses notre votre leur leurs ce cet cette ces "
          "ne se très plus a ont ai avons avez est sont était étaient être tel telle tous toutes chaque bon bonne je tu il "
          "elle on nous vous ils elles y",
    "pt": "o a os as um uma uns umas ao à aos às do da dos das no na nos nas pelo pela pelos pelas num numa de em por para "
          "com sem sob sobre entre até desde contra e ou nem que se mas porque quando como meu minha meus minhas seu sua seus "
          "suas nosso nossa nossos nossas este esta estes estas esse essa esses essas não nunca muito mais tão cada é são "
          "era eram foi foram ser está estão tem têm há eu ele ela nós eles elas me te lhe lhes",
    "it": "il lo la i gli le un uno una di a da in con su per tra fra del dello della dei degli delle al allo alla ai agli "
          "alle dal dallo dalla dai dagli dalle nel nello nella nei negli nelle sul sullo sulla sui sugli sulle senza verso "
          "e ed o né che se ma perché quando come mio mia miei mie tuo tua suo sua suoi sue nostro nostra nostri nostre "
          "questo questa questi queste non mai molto più così ogni è sono era erano fu ha hanno ho essere io lui lei noi "
          "loro mi ti si ci vi",
    "de": "der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner nicht nie niemals in im "
          "an am auf aus bei beim mit nach von vom zu zum zur für durch gegen ohne um über unter vor zwischen bis seit und "
          "oder aber sondern dass daß wenn weil als wie ob mein meine meinen sein seine seinen ihr ihre ihren unser unsere "
          "unseren dieser diese dieses diesen diesem jeder jede jedes sehr mehr so ist sind war waren wird werden wurde "
          "hat haben hatte ich er sie es wir mich sich uns",
    "ro": "un o unui unei niște al a ai ale cel cea cei cele de la în din pe cu fără pentru prin spre sub peste între până "
          "despre către și sau nici că să dacă dar când ca cum meu mea mei mele său sa săi sale nostru noastră noștri "
          "noastre acest această acești aceste nu niciodată foarte mai tot fiecare este e sunt era erau fost fi are au am "
          "va vor eu el ea noi ei ele se îi îl își ne le",
    "ht": "yon yo nan pou ak san sou anba ant jiska depi kont pa janm ki ke si men paske lè kòm e epi oswa chak tout pi trè "
          "se te ap pral gen li mwen nou ou",
}.items()}
# A source word can wait for the one that says what it means (closes()): what leans on the next word, as above, and
# behind a number a stretch of time: "19 years" goes on with "later", "ago" or "old", or with none of them.
TIME = {lang: frozenset(words.split()) for lang, words in {
    "en": "second seconds minute minutes hour hours day days night nights week weeks month months year years decade decades "
          "century centuries generation generations",
    "es": "segundo segundos minuto minutos hora horas día días noche noches semana semanas mes meses año años década "
          "décadas siglo siglos",
    "fr": "seconde secondes minute minutes heure heures jour jours nuit nuits semaine semaines mois an ans année années "
          "décennie décennies siècle siècles",
    "pt": "segundo segundos minuto minutos hora horas dia dias noite noites semana semanas mês meses ano anos década "
          "décadas século séculos",
    "it": "secondo secondi minuto minuti ora ore giorno giorni notte notti settimana settimane mese mesi anno anni "
          "decennio decenni secolo secoli",
    "de": "sekunde sekunden minute minuten stunde stunden tag tage tagen nacht nächte nächten woche wochen monat monate "
          "monaten jahr jahre jahren jahrzehnt jahrzehnte jahrzehnten jahrhundert jahrhunderte jahrhunderten",
    "ro": "secundă secunde minut minute oră ore zi zile noapte nopți săptămână săptămâni lună luni an ani deceniu decenii "
          "secol secole",
    "ht": "segonn minit èdtan jou nwit semèn mwa an ane dekad syèk",
}.items()}
NUMBERS = {lang: frozenset(words.split()) for lang, words in {
    "en": "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
          "eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion few "
          "several many couple half dozen",
    "es": "un una dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince veinte treinta cuarenta "
          "cincuenta sesenta setenta ochenta noventa cien ciento mil millón millones pocos pocas varios varias muchos "
          "muchas",
    "fr": "un une deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize vingt trente "
          "quarante cinquante soixante cent cents mille million millions quelques plusieurs",
    "pt": "um uma dois duas três quatro cinco seis sete oito nove dez onze doze treze quinze vinte trinta quarenta "
          "cinquenta sessenta setenta oitenta noventa cem cento mil milhão milhões poucos poucas vários várias muitos muitas",
    "it": "un una due tre quattro cinque sei sette otto nove dieci undici dodici tredici quindici venti trenta quaranta "
          "cinquanta sessanta settanta ottanta novanta cento mille mila milione milioni pochi poche alcuni alcune molti molte",
    "de": "ein eine einem einer zwei drei vier fünf sechs sieben acht neun zehn elf zwölf zwanzig dreißig vierzig fünfzig "
          "sechzig siebzig achtzig neunzig hundert tausend million millionen wenige wenigen einige einigen viele vielen",
    "ro": "un o doi două trei patru cinci șase șapte opt nouă zece douăzeci treizeci patruzeci cincizeci șaizeci șaptezeci "
          "optzeci nouăzeci sută sute mie mii milion milioane câțiva câteva mulți multe",
    "ht": "yon de twa kat senk sis sèt uit nèf dis onz douz kenz ven trant karant senkant swasant san mil milyon kèk plizyè",
}.items()}
# Their words are not written apart, and a piece would end inside one.
NO_SPACES = {"km", "lo", "my", "th", "zh", "ja"}
DRAFT_TOKENS = 32           # a step: about 20 words ahead
ANSWER_WAIT_S = 0.5         # for the attention, once the words are there
TIMEOUT_S = 15
# Longer than this for its source, in words, is not a translation.
LONGEST_PER_WORD, LONGEST_SPARE = 2, 8

PROMPT = ("<bos><|turn>user\n", "<turn|>\n<|turn>model\n<|channel>thought\n<channel|>")     # Gemma 4's, not thinking
WORD = re.compile(r"\w")
INITIAL = re.compile(r"[A-Z]\.")


# In front of it while the voice is behind and the room wants fewer words (a lane sets AlignTurn.tight).
TIGHT = ("The {b} is read aloud to people who listen live, and the voice is behind the speaker. Of all the ways to say the "
         "same in good spoken {b}, take the one that is quickest to say: short words, short constructions, nothing twice. "
         "Shorten how it is said, never what is said: every statement, name, number, negation, reason, condition and "
         "question stays, and so do words of degree, time and feeling (\"especially\", \"often\", \"gladly\"). Where nothing "
         "can be shortened, translate as usual.\n\n")


def settled(hearings):
    """The words, from the turn's first, that the recogniser will hardly change now. `hearings`: the turn as each pass
    heard it, [(words, how sure of each)], the newest last. A word counts once AGREE hearings in a row have it:
    AGREE_DISPUTED when an earlier hearing had another word, or none, between the same neighbours (but for a word at
    that hearing's end, which is often half heard), AGREE_UNSURE when the recogniser was not SURE of it.

    A full stop is part of a word that others follow, so one that comes late is a change; behind the last word it says
    only where the audio stopped (rooms.sentence_end)."""
    newest, sure = hearings[-1]
    letters = [_letters(w) for w in newest]
    runs, going, disputed = [0] * len(newest), [True] * len(newest), [False] * len(newest)
    doubtful = [q < SURE for q in sure]
    for age, (words, confidence) in enumerate(reversed(hearings)):
        for op, a, b, c, d in SequenceMatcher(None, letters, [_letters(w) for w in words], autojunk=False).get_opcodes():
            for i in range(a, b):
                j = c + i - a
                if op == "equal" and (i + 1 == len(newest) or j + 1 == len(words)
                                      or ends_sentence(newest[i]) == ends_sentence(words[j])):
                    runs[i] += going[i]
                    doubtful[i] |= age < AGREE and confidence[j] < SURE
                else:
                    going[i] = False
                    disputed[i] |= op == "equal" or d < len(words) or d - c > 1
    for i, run in enumerate(runs):
        if run < max(AGREE, AGREE_DISPUTED if disputed[i] else 0, AGREE_UNSURE if doubtful[i] else 0):
            return newest[:i]
    return newest


def closes(words, src):
    """For each word of `src`, the place of the last word that it must not be translated without: itself, or for one
    that leans on the next ("not", "of the", "19") the first that does not, and behind a number and a stretch of time
    the word that follows. A word that ends in punctuation waits for nothing. len(words): that one is not there yet."""
    opening, numbers, time = LEANING.get(src, ()), NUMBERS.get(src, ()), TIME.get(src, ())
    bare = [w.strip("\"'“”‘’«»()¿¡").replace("’", "'").lower() for w in words]
    number = [w in numbers or w[:1].isdigit() for w in bare]
    out = [len(words)] * len(words)
    for i in range(len(words) - 1, -1, -1):
        if bare[i][-1:] in ".,;:?!…":
            out[i] = i
        elif i and bare[i] in time and number[i - 1]:
            out[i] = i + 1
        elif number[i] or bare[i] in opening:
            out[i] = out[i + 1] if i + 1 < len(words) else len(words)
        else:
            out[i] = i
    return out


def _letters(word):
    return "".join(c for c in word.casefold() if c.isalnum()) or word


def instruction(a, b):
    return (f"Translate this {a} text, transcribed from live speech, into natural {b}. The speaker may not have "
            f"finished: translate only what is there. Keep numbers, names and negation exact. Output only the {b}.\n\n")


def heads_for(src, tgt, _cache={}):
    """The pair's calibrated heads ({"heads": "31.5,...", "row": "before" | "self"}), or None: no heads read it well
    enough (tools/gemma_heads.py), the words of a language are not written apart, or nobody has listed those it must not
    end a piece on."""
    if HEADS_FILE not in _cache:
        try:
            with open(HEADS_FILE, encoding="utf-8") as f:
                _cache[HEADS_FILE] = json.load(f)["pairs"]
        except FileNotFoundError:
            _cache[HEADS_FILE] = {}
    pair = _cache[HEADS_FILE].get(f"{src}-{tgt}")
    return pair if pair and pair.get("pass", True) and not {src, tgt} & NO_SPACES and {src, tgt} <= set(LEANING) else None


def post(url, body, timeout=TIMEOUT_S):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


class Gemma:
    """The chat server of a pair, asked to go on from given tokens. `url` ends in /v1."""

    def __init__(self, url, model, heads, salt=None):
        self.url, self.model, self.heads, self.salt = url, model, heads, salt
        self.known = {}

    def tokens(self, text, keep=False):
        """(ids, strings) of a text; `keep`: of one that comes again at every step."""
        if text in self.known:
            return self.known[text]
        r = post(self.url.rsplit("/v1", 1)[0] + "/tokenize", {"model": self.model, "prompt": text,
                                                              "add_special_tokens": False, "return_token_strs": True})
        got = r["tokens"], r["token_strs"]
        if keep:
            self.known[text] = got
        return got

    def go_on(self, head, source, spoken, limit, attention=True):
        """The tokens after `spoken` (ids) as [(id, text, source word or None)], whether the model came to its end, and
        how the source splits. The source word is the one the heads read most while they wrote the token."""
        before, after = self.tokens(PROMPT[0] + head, keep=True)[0], self.tokens(PROMPT[1], keep=True)[0]
        ids, strings = self.tokens(source)
        word_of = words_of(strings)
        if word_of[-1] + 1 != len(source.split()):
            raise ValueError("the source's words and tokens do not match")
        prompt = before + ids + after + spoken
        body = {"model": self.model, "prompt": prompt, "max_tokens": limit, "temperature": 0, "logprobs": 0,
                "return_token_ids": True}
        if self.salt:
            body["cache_salt"] = self.salt
        if attention:
            body["kv_transfer_params"] = {"gemma_attention": {
                "heads": self.heads["heads"], "first": len(prompt) - 1, "start": len(before),
                "end": len(before) + len(ids)}}
        reply = post(self.url + "/completions", body)
        choice = reply["choices"][0]
        out, texts = choice["token_ids"], choice["logprobs"]["tokens"]
        ended = choice["finish_reason"] == "stop"
        if ended and len(out) and len(texts) == len(out) and texts[-1] in ("<turn|>", "<eos>", ""):
            out, texts = out[:-1], texts[:-1]
        if len(out) != len(texts):
            raise ValueError("the answer's tokens and texts do not match")
        reads = [None] * len(out)
        if attention and out:
            share = self.answer((reply.get("kv_transfer_params") or {}).get("gemma_attention"))["share"]
            shift = 0 if self.heads.get("row") == "before" else 1       # the first row is the token before the answer
            reads = [most_read(share[i + shift], word_of) if i + shift < len(share) else None for i in range(len(out))]
        return list(zip(out, texts, reads)), ended

    def answer(self, where):
        """What services/gemma-attention keeps in memory for this request; it is there a moment after the words are."""
        if not where:
            raise ValueError("vLLM gave no attention")
        path, name = where
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(ANSWER_WAIT_S)
            s.connect(path)
            s.sendall(name.encode() + b"\n")
            with s.makefile("rb") as f:
                return json.loads(f.read())


def words_of(strings):
    """The word each token belongs to. A word begins at a token that begins with a space (▁)."""
    out, n = [], -1
    for i, s in enumerate(strings):
        n += i == 0 or s.startswith("\u2581")
        out.append(n)
    return out


def most_read(row, word_of):
    """The source word with the most of a token's attention."""
    total = [0.0] * (word_of[-1] + 1)
    for share, w in zip(row, word_of):
        total[w] += share
    return max(range(len(total)), key=total.__getitem__)


class HalfWord(ValueError):
    """The model would go on with the last word spoken instead of after it."""


def split_words(out, going_on):
    """[(text, token ids, source word)] of go_on's tokens. A word's source word is the last one its tokens read, those
    with letters if it has any. Punctuation that belongs to the word before (spoken already, when `going_on`) is not
    said, but the model goes on from it."""
    groups = []
    for token in out:
        if not groups or token[1][:1].isspace():
            groups.append([])
        groups[-1].append(token)
    words, skipped = [], []
    if going_on and groups and not groups[0][0][1][:1].isspace():
        first = groups.pop(0)
        if any(WORD.search(t) for _, t, _ in first):
            raise HalfWord("the model goes on with a word that was spoken")
        skipped = [i for i, _, _ in first]
    for group in groups:
        ids, text = [i for i, _, _ in group], "".join(t for _, t, _ in group).strip()
        if not text:
            skipped += ids
            continue
        reads = [r for _, t, r in group if WORD.search(t)] or [r for _, _, r in group]
        words.append((text, skipped + ids, None if None in reads else max(reads)))
        skipped = []
    return words


def clean(words):
    """The source for a prompt made of tokens: nothing in it may read as one of the model's own marks."""
    return " ".join(w.replace("<|", "").replace("|>", "") or "-" for w in words)


class AlignTurn:
    """One target language's state for one turn. `gemma`: a Gemma; `whole(text)` translates as utterance mode does,
    with every guard it has; `a`, `b` the languages' names, `src`, `lang` their codes; `head` what goes before the instruction."""

    def __init__(self, gemma, whole, a, b, src, lang, head=""):
        self.gemma, self.whole, self.a, self.b, self.src, self.lang = gemma, whole, a, b, src, lang
        self.before = head
        self.tight = False      # in fewer words from here
        self.spoken = []        # target words already spoken
        self.ids = []           # and their tokens: the model goes on from these, whatever it would write now
        self.asked_n = 0        # committed source words at the last call
        self.asked_ends = 0     # and the sentence ends in them
        self.covered = []       # the source words, from the first to the last one a spoken word read
        self.ended = []         # and whether each ended a sentence then
        self.following = ""     # the word after those that may be spoken now
        self.failed = False     # from here to the end of the turn: whole sentences

    @property
    def head(self):
        return self.before + (TIGHT.format(b=self.b) if self.tight else "") + instruction(self.a, self.b)

    def step(self, committed):
        """Committed source words so far -> the target text to speak now ("" for nothing)."""
        if self.failed:
            return self.sentences(committed)
        ends = sum(map(ends_sentence, committed))           # one can come after its word (first_pass.full_stops)
        if len(committed) <= self.asked_n and ends <= self.asked_ends:
            return ""
        if len(committed) < len(self.covered) + HOLD + 1 or len(committed) <= MIN_WORDS:
            return ""
        self.asked_n, self.asked_ends = len(committed), ends
        source = clean(committed)
        try:
            out, ended = self.gemma.go_on(self.head, source, self.ids, DRAFT_TOKENS)
            words = self.supported(out, ended, committed)
        except HalfWord:
            return ""
        except Exception as e:
            self.failed = True
            self.note(why(e))
            return self.sentences(committed)
        words = words[:self.piece(words)]
        if words:
            self.spoken += [w for w, _, _ in words]
            self.ids += [i for _, ids, _ in words for i in ids]
            self.covered = committed[:max([len(self.covered)] + [reads + 1 for _, _, reads in words])]
            self.ended += map(ends_sentence, self.covered[len(self.ended):])
        return " ".join(w for w, _, _ in words)

    def supported(self, out, ended, committed):
        """The words of an answer that may be spoken now: [(text, token ids, last source word read)]."""
        words = split_words(out, bool(self.spoken))
        if not ended:
            words = words[:-1]              # perhaps half a word
        text = " ".join(self.spoken + [w for w, _, _ in words])
        source = " ".join(committed)
        good = only_translation(text, source)
        if not text.startswith(good) or len(good.split()) < len(self.spoken):
            raise ValueError("an answer that is not a translation")
        words = words[:len(good.split()) - len(self.spoken)]
        if len(words) + len(self.spoken) > LONGEST_PER_WORD * len(committed) + LONGEST_SPARE:
            raise ValueError("an answer too long to be a translation")
        # Sentences may end in the translation only as often as they did in the source: the model closes an
        # unfinished one too, with a full stop that would be heard.
        ends = sum(ends_sentence(w) for w in committed[:-1]) - sum(ends_sentence(w) for w in self.spoken)
        # Not one that came when what follows it had been spoken of already: its place has passed.
        ends -= sum(ends_sentence(w) and not then for w, then in zip(committed, self.ended[:-1]))
        allowed, last, closed = [], len(committed) - HOLD, closes(committed, self.src)
        for word, ids, reads in words:
            if reads is None or reads >= last or closed[reads] >= len(committed):
                break
            if ends_sentence(word):
                if ends <= 0:
                    break
                ends -= 1
            allowed.append((word, ids, reads))
        self.following = words[len(allowed)][0] if len(words) > len(allowed) else ""
        return allowed

    def piece(self, words):
        """How many of these words to speak now: to the last sentence end, if there is one (the start of the next
        sentence would wait for this clip anyway); not inside a name (two capitals, or an initial), nor after an
        opening quote."""
        n, leaning = len(words), LEANING.get(self.lang, ())
        texts = [w for w, _, _ in words] + [self.following]
        while n and (texts[n - 1].lower() in leaning or not WORD.search(texts[n - 1]) or INITIAL.fullmatch(texts[n - 1])
                     or (texts[n - 1][:1].isupper() and texts[n][:1].isupper() and texts[n - 1][-1].isalpha())):
            n -= 1
        end = next((i for i in range(n, 0, -1) if ends_sentence(texts[i - 1]) and not INITIAL.fullmatch(texts[i - 1])), 0)
        return end or (n if n >= MIN_WORDS else 0)

    def finish(self, sentence, whole=None):
        """The turn is over: the rest of the translation, whatever it reads."""
        words = sentence.split()
        if self.failed or not self.spoken:
            return self.rest(words)
        try:
            out, ended = self.gemma.go_on(self.head, clean(words), self.ids, 600, attention=False)
            rest = [w for w, _, _ in split_words(out, True)]
            text = " ".join(self.spoken + rest)
            good = only_translation(text, sentence)
            if not ended or not text.startswith(good) or len(good.split()) < len(self.spoken):
                raise ValueError("an end that is not a translation")
            rest = good.split()[len(self.spoken):]
            left = len(words) - len(self.covered)
            if len(rest) > LONGEST_PER_WORD * left + LONGEST_SPARE or (not rest and left >= 4):
                raise ValueError(f"an end that is {'too long' if rest else 'empty'}")
        except Exception as e:
            self.note(why(e))
            return self.rest(words)
        self.spoken += rest
        return " ".join(rest)

    # ------------------------------------------------------------ without attention

    def note(self, reason):
        print(f"[stack] alignatt {self.a}->{self.b}: {reason}: whole sentences for the rest of this turn", flush=True)

    def sentences(self, committed):
        """The policy "sentence", from the first source word that nothing spoken covers."""
        from rooms import resume_point, sentence_end
        begin = resume_point(self.covered, committed)
        return self.by_itself(committed, begin, begin + sentence_end(committed[begin:]))

    def rest(self, words):
        from rooms import resume_point
        return self.by_itself(words, resume_point(self.covered, words), len(words))

    def by_itself(self, words, begin, end):
        if end <= begin:
            return ""
        out = self.whole(" ".join(words[begin:end])) or ""
        self.covered = words[:end]
        self.spoken += out.split()
        return out
