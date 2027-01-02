"""The engines one server runs, and how a language is routed to them.

Pipeline (server/pipeline.py) owns one EngineSet. It decides, per language:

  recognition   asr = "<name>[:<arg>]" for the SOURCE language, if that engine
                is running and supports it; otherwise Whisper.
  translation   translator = "<name>" for each TARGET language (default
                "hymt"), if running and supporting it; otherwise MADLAD. One
                batched call per engine, all engines at the same time; MADLAD pivots sources an engine does
                not know into English first, and fills in any target an engine
                leaves out.
  voice         the chain: `voice = [...]` in the language's table if given,
                else every running voice that supports the language, by
                priority (kokoro, voxcpm, coqui, piper, mms; a new engine
                goes first), then the last-resort voice (eSpeak NG, which
                languages.toml need not name). The first that returns audio
                speaks. VoxCPM2 at capacity waits briefly for a slot, then
                returns None, so its overflow goes down the chain. A streaming
                voice in the chain takes the sentence in streaming mode, with
                the rest of the chain as its fallback.

Nothing here knows a model by name except the two fallbacks (whisper, madlad)
and the default translator (hymt), which are what the stack has always done.

Licences (server/licences.py): the EngineSet runs in one edition,
ctx.options["edition"] (server.py --edition, from EDITION; default nonprofit).
In "commercial" it enforces the licence data itself, whatever the caller
passed in: the language table is re-derived with stack_config.apply_edition()
before any engine is built (so Piper never even opens a non-commercial voice),
an engine whose own licence is not allowed (MMS-TTS; an unclassified plug-in)
is never constructed even if its flag is on, every chain is filtered again when
it is built, and a non-commercial item left anywhere is a RuntimeError.
"""
import threading
from concurrent.futures import Future

import engines
import licences
from engines.base import AudioStream
from engines.common import at_once, gpu_used_mb, split_sentences, voice_sentences, why, wrong_script
from pace import faster

# The fallbacks: always loaded, and what serves a language whose configured
# engine is not running.
FALLBACK_RECOGNIZER = "whisper"
FALLBACK_TRANSLATOR = "madlad"
DEFAULT_TRANSLATOR = "hymt"

# Load order of the built-in engines (the order server.py loaded them in
# before the split, so GPU allocation is laid out as before); others follow,
# by name.
LOAD_ORDER = ["whisper", "omni", "cosyvoice", "coqui", "voxcpm", "hymt", "kokoro", "madlad", "piper", "mms", "espeak"]


class EngineSet:
    def __init__(self, ctx, serial_tts=False, classes=None, share_from=None, share_voices=()):
        """classes: {kind: {name: class}} to use instead of the registry (tests).

        share_from: another EngineSet, in the other edition, on the same server
        (EDITION=both, pipeline.py). This one then uses its recognisers (the same
        in both editions), every translator configured identically in both
        tables (shareable_translators: Hy-MT2, MADLAD), the voices named in
        share_voices (those configured identically in both), and its voice
        locks, so a shared model is never called by both sets at once. Every
        other engine is this set's own, built from this edition's table: llmmt
        when a server line differs (MiLMMT-46's Lao line is nonprofit only), so
        this set's llmmt never sends a pair to a server its edition left out.
        Routing (translator_for) always reads this set's own table."""
        self.ctx = ctx
        # One lock PER MODEL (keyed by language: each language has its own model
        # or pipeline in every locked engine). Different languages overlap, but
        # one language's sentences, each submitted to the pool separately, are
        # serialised through its model: Kokoro's pipeline and Coqui's synthesiser
        # are not thread-safe (heard as robotic tremors when they were called
        # concurrently). --serial-tts forces one lock for every voice.
        self._serial_tts = serial_tts
        if share_from is not None:
            self._tts_locks = share_from._tts_locks
            self._tts_locks_guard = share_from._tts_locks_guard
            self.gpu_tts_lock = share_from.gpu_tts_lock
        else:
            self._tts_locks = {}
            self._tts_locks_guard = threading.Lock()
            self.gpu_tts_lock = threading.Lock()  # used only when --serial-tts
        ctx.voice_lock = self.voice_lock
        ctx.voice_after = self.voice_after
        ctx.engine = self.get
        classes = classes or engines.registry()
        self._apply_edition(ctx)
        self.engines = {k: {} for k in engines.KINDS}
        share = {"voice": set(share_voices)}
        if share_from is not None:
            share["translator"] = set(share_from.shareable_translators(ctx.table))
        for kind in engines.KINDS:
            if share_from is not None and kind == "recognizer":
                # As with any shared engine, not one this edition leaves out (krama): its rooms use the next.
                for name, eng in share_from.engines[kind].items():
                    if name in licences.PER_ITEM or self._allowed(name, None, type(eng)):
                        self.engines[kind][name] = eng
                    else:
                        print(f"[licence] {self.edition}: not sharing {kind} {name}", flush=True)
                continue
            for name, cls in classes.get(kind, {}).items():
                shared = share_from is not None and name in share.get(kind, ()) and name in share_from.engines[kind]
                if not shared and not cls.enabled(ctx):
                    continue
                if name not in licences.PER_ITEM and not self._allowed(name, None, cls):
                    li = licences.lookup(name, cls=cls)
                    print(f"[licence] {self.edition}: NOT loading {kind} {name} "
                          f"({licences.SYMBOL[li.cls]} {li.licence}: {li.reason})", flush=True)
                    continue
                # A shared engine passes the same licence check: sharing can't smuggle one in.
                self.engines[kind][name] = share_from.engines[kind][name] if shared else cls(ctx)
        self._chains = {}
        self._assert_clean()

    def shareable_voices(self, table):
        """The voice engines of this set that a set for another edition, whose
        effective table is `table`, can use as they are: configured the same
        for every language in both (Kokoro, eSpeak NG). VoxCPM2 never: its
        language list differs by edition, and it shares its services' slots
        instead (engines/voxcpm.py). The other set still licence-checks them."""
        mine = self.ctx.table
        langs = set(mine) | set(table)
        return [n for n in self.engines["voice"] if n != "voxcpm"
                and all(mine.get(l, {}).get(n) == table.get(l, {}).get(n)
                        and mine.get(l, {}).get("voice") == table.get(l, {}).get("voice") for l in langs)]

    def shareable_translators(self, table):
        """The translators of this set that a set for another edition, whose
        effective table is `table`, can use as they are: the same per-language
        setting everywhere in both (Hy-MT2 and MADLAD always; llmmt only when no
        server line differs). Which translator serves a direction is each set's
        own business (translator_for reads its table); this is only which model
        objects both may call. The other set still licence-checks them."""
        mine = self.ctx.table
        langs = set(mine) | set(table)
        return [n for n in self.engines["translator"]
                if all(mine.get(l, {}).get(n) == table.get(l, {}).get(n) for l in langs)]

    # ------------------------------------------------------------ licences

    def _apply_edition(self, ctx):
        """Re-derive the language table for the edition (stack_config.apply_edition),
        whatever table the caller passed in."""
        import stack_config
        self.edition = stack_config.edition(ctx.options.get("edition") or "nonprofit")
        self.reviews = stack_config.validate_reviews(dict(ctx.options.get("licence_review") or {}))
        self.unclear_ok = bool(ctx.options.get("allow_unclear")) or stack_config.allow_unclear()
        table, self.licence_report = stack_config.apply_edition(ctx.table, self.edition, self.reviews,
                                                                self.unclear_ok)
        if self.edition == "commercial":
            ctx.table = table
            ctx.tables = stack_config.tables(table)
        elif any("commercial" in e for e in ctx.table.values() if isinstance(e, dict)):
            # nonprofit: the table as written, without the commercial alternatives.
            ctx.table = table

    def _allowed(self, name, value, cls=None):
        li = licences.lookup(name, value if isinstance(value, str) else None, cls=cls)
        return licences.allowed(li, self.edition, licences.reviewed(self.reviews, name, value), self.unclear_ok)

    def _assert_clean(self):
        """Belt and braces: in commercial, no language may still name a voice
        that is not allowed, and no disallowed engine may exist."""
        if self.edition != "commercial":
            return
        for lang, entry in self.ctx.table.items():
            for name in [k for k in entry if k in self.engines["voice"] or k in engines.registry("voice")] \
                    + list(entry.get("voice") or []):
                if not self._allowed(name, entry.get(name), type(self.engines["voice"].get(name))
                                     if name in self.engines["voice"] else None):
                    raise RuntimeError(f"licence: [{lang}] {name} {entry.get(name)!r} is not allowed in commercial")
            # A served translator's server lines (llmmt): the model each names must be allowed.
            for name in [k for k in entry if k in licences.SERVED]:
                for line in licences.served_lines(entry[name]):
                    if not self._allowed(name, line):
                        raise RuntimeError(f"licence: [{lang}] {name} {line!r} is not allowed in commercial")
        for kind, es in self.engines.items():
            for name, eng in es.items():
                if name not in licences.PER_ITEM and not self._allowed(name, None, type(eng)):
                    raise RuntimeError(f"licence: {kind} {name} is not allowed in commercial")

    # ------------------------------------------------------------ lifecycle

    def load(self, names=None):
        """Load the named engines (default: all not yet loaded), in LOAD_ORDER."""
        pending = [(k, n, e) for k, es in self.engines.items() for n, e in es.items()
                   if not getattr(e, "_loaded", False) and (names is None or n in names)]
        rank = {n: i for i, n in enumerate(LOAD_ORDER)}
        pending.sort(key=lambda t: (rank.get(t[1], len(LOAD_ORDER)), t[1]))
        for kind, name, eng in pending:
            if name not in rank:
                print(f"[stack] loading {kind} {name} ({type(eng).__module__})…", flush=True)
            eng._loaded = True
            dev = self.ctx.device_for(name)
            before = gpu_used_mb(dev)
            eng.load()
            after = gpu_used_mb(dev)
            # Per model and card: the numbers a [devices] split is planned from.
            if before is not None and after is not None and after != before:
                print(f"[stack] {name} on {dev}: +{(after - before) / 1024:.1f} GB "
                      f"({after / 1024:.1f} GB in use there)", flush=True)
        if names is None:
            for kind, name, eng in pending:
                eng.wait_ready()
            self._report()
            self._licence_log()

    def _report(self):
        """Say which served languages asked for an engine that is not running."""
        served = set(self.ctx.langs) | set(self.ctx.srcs)
        missing = {}
        for lang in sorted(served):
            entry = self.ctx.table.get(lang, {})
            want = self.translator_choices(lang)[0]
            got = self.translator_for(lang).name
            if lang in self.ctx.langs and got != want:
                missing.setdefault(("translator", want, got), []).append(lang)
            if lang in self.ctx.srcs and lang != "en" and "translator_to_en" in entry and "en" in self.ctx.langs:
                want, got = self.translator_choices("en", lang)[0], self.translator_for("en", lang).name
                if got != want:
                    missing.setdefault(("translator", want, got), []).append(f"{lang}->en")
            asr = entry.get("asr", FALLBACK_RECOGNIZER).split(":", 1)[0]
            if lang in self.ctx.srcs and self.recognizer_for(lang).name != asr:
                missing.setdefault(("recogniser", asr, FALLBACK_RECOGNIZER), []).append(lang)
        for (kind, want, fb), langs in missing.items():
            print(f"[stack] {kind} {want} not running — {fb} serves {','.join(langs)}", flush=True)

    def _licence_log(self):
        """Per served language: the voice chain that will actually run, its
        licences, what was left out, and TEXT ONLY where nothing is left."""
        if self.edition != "commercial":
            print(f"[licence] edition {self.edition}: every configured voice may load "
                  "(non-commercial use only; EDITION=commercial filters by licence)", flush=True)
            return
        print("[licence] edition commercial: only ✅ permissive and ⚠️ attribution/share-alike voices and models",
              flush=True)
        if self.unclear_ok:
            print("[licence] !!! COMMERCIAL_ALLOW_UNCLEAR=1: ❓ unclear items may load — you asserted your own "
                  "review of every one !!!", flush=True)
        global_ob = {}
        for lang in self.ctx.langs:
            chain = self.chain(lang)
            parts = []
            for eng in chain:
                value = eng.setting(lang)
                li = licences.lookup(eng.name, value if isinstance(value, str) else None, cls=type(eng))
                parts.append(f"{eng.name}{' ' + value if isinstance(value, str) else ''} {licences.SYMBOL[li.cls]}")
                if eng.name in licences.GLOBAL_OBLIGATION:
                    global_ob.setdefault(eng.name, (li, []))[1].append(lang)
                elif li.cls in (licences.ATTRIBUTION, licences.SHARE_ALIKE):
                    print(f"[licence] {lang} voice {eng.name} {value}: {li.obligation or li.licence}", flush=True)
                elif li.cls == licences.UNCLEAR:
                    print(f"[licence] {lang} voice {eng.name} {value}: ❓ loaded after review "
                          f"({licences.review_note(self.reviews, eng.name, value) or 'COMMERCIAL_ALLOW_UNCLEAR=1'})",
                          flush=True)
            for name in sorted(licences.SERVED & set(self.ctx.table.get(lang, {}))):
                lines = licences.served_lines(self.ctx.table[lang][name])
                for i, value in enumerate(lines):
                    li = licences.lookup(name, value)
                    reason = licences.review_note(self.reviews, name, value) or "COMMERCIAL_ALLOW_UNCLEAR=1"
                    note = f": ❓ loaded after review ({reason})" if li.cls == licences.UNCLEAR else ""
                    order = f" (server {i + 1} of {len(lines)})" if len(lines) > 1 else ""
                    print(f"[licence] {lang}: translator {name} {licences.served_model(value)}{order} "
                          f"{licences.SYMBOL[li.cls]} {li.licence}{note}", flush=True)
            for name, value, li in self.licence_report.get(lang, {}).get("translators_dropped", []):
                kept = licences.served_lines(self.ctx.table.get(lang, {}).get(name))
                nxt = (f"its directions use its next server line, {licences.served_model(kept[0])}" if kept
                       else "its directions use the next translator")
                print(f"[licence] {lang}: left out translator {name} {licences.served_model(value)} "
                      f"({licences.SYMBOL[li.cls]} {li.licence}): {nxt}", flush=True)
            for name, value, li in self.licence_report.get(lang, {}).get("dropped", []):
                print(f"[licence] {lang}: left out {name} ({licences.SYMBOL[li.cls]} {li.cls})", flush=True)
            if chain:
                print(f"[licence] {lang}: voice {' > '.join(parts)}", flush=True)
            else:
                print(f"[licence] {lang}: TEXT ONLY in commercial (no commercially licensed voice)", flush=True)
        for name, (li, langs) in global_ob.items():
            print(f"[licence] voice {name} ({len(langs)} languages): {li.obligation or li.licence}", flush=True)

    def get(self, kind, name):
        eng = self.engines[kind].get(name)
        return eng if eng is not None and eng.available else None

    def voice_lock(self, lang):
        """The lock guarding ONE language's model, so its sentences serialise
        while other languages run alongside."""
        if self._serial_tts:
            return self.gpu_tts_lock
        with self._tts_locks_guard:
            if lang not in self._tts_locks:
                self._tts_locks[lang] = threading.Lock()
            return self._tts_locks[lang]

    # ------------------------------------------------------------ recognition

    def recognizer_for(self, src):
        name = self.ctx.table.get(src, {}).get("asr", FALLBACK_RECOGNIZER).split(":", 1)[0]
        eng = self.get("recognizer", name)
        if eng is not None and eng.supports(src):
            return eng
        return self.engines["recognizer"][FALLBACK_RECOGNIZER]

    def transcribe(self, pcm16k, src="en", want_segments=False, confidence=None):
        """What `src`'s recogniser hears. Text in letters that language is not written in (common.wrong_script) is not
        used: Whisper hears the audio again, told the language, and if it writes them too, nothing was heard.
        `confidence`: a list that gets a probability for each word, from a recogniser that has them."""
        def hear(eng):
            more = {"confidence": confidence} if confidence is not None and eng.word_confidence else {}
            if more:
                confidence.clear()
            return eng.transcribe(pcm16k, src, want_segments=want_segments, **more)
        eng, again = self.recognizer_for(src), self.engines["recognizer"][FALLBACK_RECOGNIZER]
        heard = hear(eng)
        if not wrong_script(heard[0] if want_segments else heard, src):
            return heard
        if eng is not again:
            heard = hear(again)
            if not wrong_script(heard[0] if want_segments else heard, src):
                print(f"[stack] {eng.name} wrote {src} in another script: {again.name} heard it again", flush=True)
                return heard
        print(f"[stack] {src} heard in another script: dropped", flush=True)
        return ("", []) if want_segments else ""

    def live_for(self, src):
        """The running live recogniser for `src` (engines/live_stt.py: `krama = true` in [km],
        `fclao = true` in [lo]), or None."""
        for eng in self.engines["recognizer"].values():
            if getattr(eng, "live", False) and eng.available and eng.supports_live(src):
                return eng
        return None

    def may_hear(self, eng):
        """Whether this set's edition allows a recogniser another edition's set loaded (EDITION=both)."""
        return self.engines["recognizer"].get(eng.name) is eng

    # ------------------------------------------------------------ translation

    def translator_choices(self, lang, src=None):
        """The translators named for src -> lang, in the order they are tried:
        the source's translator_to_en into English when it names one, else the
        target's translator (Hy-MT2 when it names none). languages.toml."""
        table = self.ctx.table
        if lang == "en" and src and src != "en" and "translator_to_en" in table.get(src, {}):
            v = table[src]["translator_to_en"]
        else:
            v = table.get(lang, {}).get("translator", DEFAULT_TRANSLATOR)
        return [v] if isinstance(v, str) else list(v)

    def translator_for(self, lang, src=None):
        """The first named translator that is running and serves src -> lang
        now (llmmt only while its server answers); MADLAD when none does."""
        for name in self.translator_choices(lang, src):
            eng = self.get("translator", name)
            if eng is not None and eng.supports(lang) and eng.supports_pair(src or "en", lang):
                return eng
        return self.engines["translator"][FALLBACK_TRANSLATOR]

    def translate_batch(self, text, langs, src=None, context=None):
        """ONE batched call per translator for every target language, and the
        translators at the same time: a slow one (Khmer on Hy-MT2) costs the
        others nothing but the card they share. A room asks for one language at
        a time (rooms.py, Lane), so that none waits for another; the engines
        put what arrives together back into one batch (engines/batcher.py, or
        vLLM).

        `context` (server/translation_context.py: the previous pieces and their
        translations, when the client asked for them) goes only to an engine
        that declares takes_context, and only when it reads the source itself:
        on the English pivot the earlier pieces are in a language it does not
        know. Without context, or for every other engine, the calls are exactly
        the ones made before context existed (MADLAD never sees it)."""
        sentences = split_sentences(text)
        src = src or "en"
        base = self.engines["translator"][FALLBACK_TRANSLATOR]
        groups = {}
        for lg in langs:
            groups.setdefault(self.translator_for(lg, src).name, []).append(lg)

        def one(name, targets):
            if name == base.name:
                return base.translate(sentences, src, targets, text=text)
            eng = self.engines["translator"][name]
            # A source this engine does not know (a Haitian Creole speaker for
            # Hy-MT2) pivots through English, MADLAD's strongest direction.
            pivot, via = sentences, src
            if not eng.supports_source(src):
                pivot, via = base.to_english(sentences), "en"
            extra = {}
            if context and getattr(eng, "takes_context", False):
                if pivot is sentences:
                    extra["context"] = context
                elif context.get("setting"):   # the gathering's line reads the same in any source
                    extra["context"] = {"setting": context["setting"]}
            try:
                got = eng.translate(pivot, via, targets, text=text if pivot is sentences else None, **extra) or {}
            except Exception as e:
                print(f"[stack] {eng.title or name} failed ({why(e)}) — MADLAD instead", flush=True)
                got = {}
            return {lg: got.get(lg) or base.translate_text(text, lg) for lg in targets}

        out = at_once([lambda n=name, t=targets: one(n, t) for name, targets in groups.items()])
        return [out[lg] for lg in langs]

    # ------------------------------------------------------------ voices

    def chain(self, lang):
        """The voices that may speak `lang`, in the order they are tried."""
        if lang in self._chains:
            return self._chains[lang]
        voices = self.engines["voice"]
        front = [e for e in voices.values() if getattr(e, "front", False)]
        explicit = self.ctx.table.get(lang, {}).get("voice")
        last = sorted((e for e in voices.values() if getattr(e, "last_resort", False)),
                      key=lambda e: (e.priority, e.name))
        if explicit:
            chosen = [e for e in front if e.name not in explicit]
            chosen = sorted(chosen, key=lambda e: e.priority) + [voices[n] for n in explicit if n in voices]
        else:
            chosen = sorted((e for e in voices.values() if e not in last), key=lambda e: (e.priority, e.name))
        # The last resort (eSpeak NG) goes at the end, named or not.
        chosen = [e for e in chosen if e not in last] + last
        chain = [e for e in chosen if e.available and e.supports(lang)]
        if self.edition == "commercial":
            ok = [e for e in chain if self._allowed(e.name, e.setting(lang), type(e))]
            for e in chain:
                if e not in ok:
                    print(f"[licence] {lang}: refusing {e.name} in commercial", flush=True)
            chain = ok
        self._chains[lang] = chain
        return chain

    def voice_after(self, lang, name):
        """True when some voice follows `name` in `lang`'s chain."""
        names = [e.name for e in self.chain(lang)]
        return name in names and names.index(name) < len(names) - 1

    def synthesise(self, text, lang, exclude=(), speed=1.0):
        """24 kHz mono PCM16 bytes, or None when this language is text-only. `speed`: 1.1 is a tenth faster (pace.py)."""
        # Empty or punctuation-only text crashes VITS-family TTS (MMS:
        # "narrow(): length must be non-negative") — and there is nothing to
        # say anyway.
        if not text or not any(c.isalnum() for c in text):
            return None
        for eng in self.chain(lang):
            if eng.name in exclude:
                continue
            out = eng.synthesise(text, lang)
            if out is not None:
                return faster(out, speed)
        return None

    def synthesise_futures(self, text, lang, pool, speeds=None):
        """Submit this utterance sentence-by-sentence and return the futures,
        in order, immediately.

        Piper runs at roughly 1.6x real time, which is fast enough to stream
        but nowhere near fast enough to WAIT for: the old path synthesised a
        whole utterance (3.5s for 5.6s of audio) before sending a byte, and
        since the room processed utterances one at a time, ASR+MT+TTS came to
        ~6.2s of work per 5s of speech. Slower than real time means the lag
        does not just start high, it GROWS for as long as someone keeps
        talking — which is exactly what the operator reported.

        Sentences are independent, so they go out to a pool and decode
        concurrently; yielding the futures in order keeps playback sequential
        while the tail of the utterance is still being made.

        `speeds`: one for each of them (pace.py); None: as the voice speaks.
        """
        sentences = voice_sentences(text)
        speeds = speeds or [1.0] * len(sentences)
        streamer = next((e for e in self.chain(lang) if e.streaming), None)
        if streamer is not None:
            # A streaming voice (VoxCPM2) sends each sentence as it is
            # generated. The streams open lazily, in order, when the sender
            # reaches them: opening them all at once would take a listener's later
            # sentences into the service's batch ahead of other listeners' first
            # ones, and they are not needed yet. The sender iterates each
            # on its own thread (server.send_speech), not on `pool`: a stream
            # may wait seconds for a VoxCPM2 slot, and the fallback runs there.
            done = []
            for sent, speed in zip(sentences, speeds):
                f = Future()
                fallback = (lambda s=sent: self.synthesise(s, lang, exclude=(streamer.name,)))
                f.set_result(faster(AudioStream(streamer.stream(sent, lang, fallback)), speed))
                done.append(f)
            return done
        return [pool.submit(self.synthesise, sent, lang, (), speed) for sent, speed in zip(sentences, speeds)]

