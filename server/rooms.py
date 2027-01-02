"""
Rooms (?room=): one speaker's audio, translated once per listener language and
fanned out. Room and ROOMS (the rooms open now, keyed by token subject), the
connection that joins one (handle_room: primary, promotion when it leaves),
and what a room does with its audio: an utterance at a time (room_utterance:
passthrough) or, in simultaneous mode (?stream=1), a pass at a time (room_pass:
LocalAgreement, trimming, the clause and agree policies). Both end by handing
the words to each listening language's Lane (lanes.py), which translates and
speaks them while the room listens on.
Part of the server (server/server.py is the entry point).
"""
import asyncio, json, os, time

from engines.base import RATE, VAD_RATE
from engines.common import ends_sentence, float_to_pcm16, log_tag, trim_piece, voice_sentences, why
from alignatt import settled
import first_pass
from lanes import MAX_PENDING_UTTERANCES, Lane, Piece, Utterance
from translation_context import TranslationMemory
from pipeline import (PASSTHROUGH_MIN_CONF, PASSTHROUGH_MIN_S, STREAM_PASS_MS, STREAM_MAX_WORDS,
                      STREAM_MIN_WORDS, STREAM_COMMA_WORDS, STREAM_REST, STREAM_TRIM, STREAM_TRIM_S,
                      SWITCH_MIN_CONF, SWITCH_FREE_S, TRAILING_KEEP_MS,
                      endpointing, min_speech_ms, short_turn, common_prefix_words, forced_cut)
from connection import AudioMeter, Fanout, clean, send_json, send_speech, too_fast

# Live hearing (engines/live_stt.py): after a live recogniser fails or is full, the room hears
# with its own turns for this long before it tries the service again.
LIVE_RETRY_S = float(os.environ.get("LIVE_STT_RETRY_S", "30"))
# Microphone audio kept for the same-language relay of a live piece (a piece is at most 12 s,
# and its final comes a second or two after its end).
LIVE_KEEP_S = 40.0


class Room:
    """Connections that share ONE audio source — the app's real shape: it
    streams the same microphone to a session per target language. Without
    this, the fanout bench transcribed the identical clip seven times and
    queued seven MT decodes single-file; the last language came back ~15s
    after the first. With it: VAD once, ASR once, and each language
    translated and spoken on its own (Lane), the models batching what arrives
    together. The first connection in the room drives the audio;
    the rest have their (identical) audio drained and discarded.

    A room belongs to ONE token subject: ROOMS is keyed by (subject, ?room=),
    so two tenants who both say ?room=main get two rooms and never hear, drive
    or displace each other. Within a subject any number of connections may
    listen to the same language; each gets the output, and one leaving takes
    only itself out."""

    def __init__(self, edition=None, name="?"):
        self.name = name           # for the log
        self.edition = edition     # whose translators and voices the room uses (EDITION=both: per room)
        self.members = {}          # ws -> lang, in joining order
        self.primary = None        # the connection whose audio we process
        import numpy as np
        self.buf = np.zeros(0, dtype=np.float32)
        self.quiet_ms = 0.0
        self.vad = None  # the room's own speech detector (pipe.new_vad), made on first audio
        self.boost = None  # and the gain for its copy of the audio (audio_in.QuietBoost)
        # No utterance until a human has actually spoken. The benches never
        # exposed this: their clips speak immediately. A LIVE microphone idles,
        # and without this gate silence alone satisfied the endpoint — the
        # server transcribed ever-growing silence buffers on a loop, whisper
        # hallucinated subtitle credits into them ("Subtitulado...",
        # "Société Radio-Canada" — its classic silence artifacts), MADLAD
        # translated the credits, and real speech queued behind it all.
        self.speech_seen = False
        # The reader must never block on the pipeline: utterances go through
        # this queue to the worker, so the socket keeps draining (and VAD keeps
        # listening) while one is synthesised.
        self.queue = None
        self.worker = None
        self.heartbeat = None
        # Last language we were CONFIDENT about, for utterances too short to
        # identify on their own.
        self.last_src = None
        # Detected language awaiting proof that the pass was speech, so a
        # cough cannot make itself the room's language.
        self.lid_commit = None
        # Simultaneous mode, decided by whoever opens the room (?stream=1), and its commit
        # policy (?policy=): "clause", "sentence", "agree" or "alignatt" (agree.py, alignatt.py: lang -> that turn's state).
        self.stream = False
        self.policy = "clause"
        # Simultaneous mode only, the opener's too: a language whose voice is behind is spoken faster (pace.py).
        self.catch_up = False
        self.agree = {}
        self.since_asr_ms = 0.0
        self.last_pass = ""       # previous pass's text, for LocalAgreement
        self.hearings = []        # the turn as each pass heard it, for alignatt.settled
        self.translated_n = 0     # words already translated AND spoken
        # The actual words spoken, for aligning the next pass by TEXT rather
        # than by a count that a re-transcription can invalidate.
        self.spoken_words = []
        # Buffer trimming (LITHOS_TRIM=1). fixed_words is transcription that
        # can no longer change because its audio has left the decode window;
        # trimmed_audio keeps the raw samples for the same-language relay at
        # turn end; turn_gen guards a trim landing after the buffer was reset.
        self.fixed_words = []
        self.trimmed_audio = []
        self.turn_gen = 0
        self.turn_src = None      # language of the turn in progress
        # language -> Lane: what each has still to translate and say.
        self.lanes = {}
        # Connections that said ?priority=1 — the room's PA feed. Their
        # languages are translated before others that wait for the same model.
        self.priority_ws = set()
        # Whether the translator gets the previous pieces (?context=1 on the
        # primary, a room-wide setting like `stream`), and the prompt pack. Each
        # lane keeps a memory of its own with these settings. Off here; the
        # primary replaces it when it joins.
        self.context = TranslationMemory(False)
        # Live hearing (?stream=1 with a fixed km/lo source whose table names a live recogniser):
        # the open engines.live_stt.LiveStream, the microphone audio it was fed (for the relay)
        # from sample live_base on, and when a failed stream may be tried again.
        self.live = None
        self.live_audio = None
        self.live_base = 0
        self.live_retry_at = 0.0
        # A streaming recogniser that hears the turn before Whisper does (first_pass.py), or None; and the words it
        # gave for the turn the worker is at.
        self.first = None
        self.first_words = []

    def close_live(self):
        if self.live is not None:
            self.live.close()
        self.live, self.live_audio, self.live_base = None, None, 0

    def lane(self, pipe, lang):
        if lang not in self.lanes:
            self.lanes[lang] = Lane(pipe, self, lang)
        return self.lanes[lang]

    def close_lanes(self):
        for lane in self.lanes.values():
            lane.close()
        self.lanes = {}

    async def drain(self):
        """Wait until every language has said what it was given (tests)."""
        while any(lane.unfinished for lane in self.lanes.values()):
            await asyncio.sleep(0.002)

    @property
    def priority(self):
        """Languages a ?priority=1 connection is listening to."""
        return {self.members[w] for w in self.priority_ws if w in self.members}

    def pairs(self):
        """(lang, ws) for every connection, several per language possible."""
        return [(lg, w) for w, lg in self.members.items()]

    def groups(self):
        """lang -> [ws]: each language once, with everyone listening to it."""
        out = {}
        for w, lg in self.members.items():
            out.setdefault(lg, []).append(w)
        return out


# (token subject, room id) -> Room. The subject is part of the key on purpose:
# see Room.
ROOMS = {}


async def room_heartbeat(room, room_id):
    """Say what the room is doing every few seconds.

    A room can stop translating while every connection stays open and no error
    is raised — a wedged worker, a queue that never drains, a buffer that never
    endpoints, or no primary at all. From outside they are indistinguishable:
    captions simply stop. This prints the state that tells them apart.
    """
    last = None
    while True:
        await asyncio.sleep(5)
        try:
            qsize = room.queue.qsize() if room.queue else -1
            state = (
                f"members={len(room.members)} primary={'yes' if room.primary else 'NONE'} "
                f"queue={qsize} waiting={','.join(f'{lg}:{len(x.waiting)}' for lg, x in room.lanes.items() if x.waiting) or 0} "
                f"buf={len(room.buf) / VAD_RATE:.1f}s "
                f"speech_seen={room.speech_seen} quiet={room.quiet_ms:.0f}ms "
                f"worker={'alive' if room.worker and not room.worker.done() else 'DEAD'}"
            )
            if state != last:
                print(f"[stack] room {room_id}: {state}", flush=True)
                last = state
        except Exception as e:
            print(f"[stack] heartbeat failed: {why(e)}", flush=True)
            return


async def room_worker(pipe, room, src):
    """Process utterances in order, off the read path."""
    while True:
        job = await room.queue.get()
        if job is None:
            return
        try:
            kind, audio = job[0], job[1]
            if kind == "utt":
                await room_utterance(pipe, room, audio, src)
            elif kind == "words":
                await room_words(pipe, room, src, audio)
            elif kind == "live":
                await room_utterance(pipe, room, audio, src, heard=job[2])
            else:
                await room_pass(pipe, room, audio, src, job[2],
                                job[3] if len(job) > 3 else None)
        except Exception as e:
            print(f"[stack] {job[0]} failed: {why(e)}", flush=True)


async def room_utterance(pipe, room, utterance, src, heard=None):
    """One utterance through the shared pipeline, fanned out to every member.

    `heard`: the text a live recogniser already heard for this audio (a piece of
    live hearing, start_live): no language ID (the source is fixed) and no
    recognition, the rest as for any utterance.

    src="auto" is the hybrid: identify THIS utterance's language, transcribe
    with the right engine (distil / whisper / Omnilingual by resource level),
    then translate to every member language as usual. A Spanish speaker's
    utterance therefore reaches the room's English session as English — the
    PA case — while the Spanish session hears Spanish, which is exactly the
    semantics the cloud providers give the app today.
    """
    loop = asyncio.get_running_loop()
    t0 = time.perf_counter()
    stage = {}
    # lang -> [ws]: each language is translated and synthesised once, and sent
    # to everyone listening to it.
    groups = room.groups()
    everyone = [w for ws_ in groups.values() for w in ws_]
    this_src = src
    lid_conf = 0.0
    lid_commit = None
    if src == "auto" and heard is None:
        detected, lid_conf = await loop.run_in_executor(None, pipe.identify_conf, utterance)
        switching = bool(room.last_src) and detected != room.last_src
        bar = (SWITCH_MIN_CONF
               if switching and len(utterance) / VAD_RATE < SWITCH_FREE_S
               else PASSTHROUGH_MIN_CONF)
        if detected and lid_conf >= bar:
            this_src = detected
            # Do NOT make it sticky yet. Noise can be identified CONFIDENTLY as
            # the wrong language -- a cough was read as Khmer at >=0.75 -- and
            # committing here poisoned room.last_src, so every following
            # utterance went to Khmer too. That is the "src ja / src km while
            # speaking English" in the service log. It sticks below, once the
            # utterance has proved to be speech.
            lid_commit = detected
        else:
            # Measured: 1.5s of Spanish is read as ENGLISH at ~0.5 confidence,
            # on every clip tried — short fragments do not carry the language.
            # Falling back to "en" made every "sí, gracias" an English
            # transcription; the speaker has not changed language since the
            # last utterance we were sure about, so stay there.
            this_src = room.last_src or detected or "en"
        # Known limit: per-utterance ID jitters on very short utterances (a
        # 2-3s fragment misread as a neighbour language in CPU testing).
        # Full-clip accuracy measured 100% constrained; a stickiness window
        # like the app's SourceLanguageTracker is the fix if it shows up on
        # real speech.
        await send_json(everyone, {"type": "route", "src": this_src})
    stage["lid"] = time.perf_counter() - t0
    if heard is None:
        text = await loop.run_in_executor(None, pipe.transcribe, utterance, this_src)
        stage["asr"] = time.perf_counter() - t0
    else:
        text = heard
        stage["live"] = 0.0
    if not text:
        return
    if lid_commit:
        room.last_src = lid_commit      # speech, so the language may stick
    await send_json(everyone, {"type": "inputTranscript", "text": text})
    # A listener whose language is the one being SPOKEN gets the microphone
    # itself (the real voice, no model in the path), not a translation into
    # their own language. Only on a language we are SURE of: a misread replaces
    # a translation with raw speech (seen live: Spanish out of an English PA
    # after LID read it as English). Short fragments are where LID jitters, so
    # length is part of the test.
    sure = (src != "auto" or (lid_conf >= PASSTHROUGH_MIN_CONF
                              and len(utterance) / VAD_RATE >= PASSTHROUGH_MIN_S))
    same = [(lg, ws_) for lg, ws_ in groups.items() if lg == this_src] if sure else []
    others = [(lg, ws_) for lg, ws_ in groups.items() if lg != this_src] if sure else list(groups.items())
    if not sure and this_src in groups:
        stage["unsure"] = round(lid_conf, 2)
    if same and len(utterance):
        from scipy.signal import resample_poly
        pcm = resample_poly(utterance, RATE, VAD_RATE)
        passthrough = float_to_pcm16(pcm)
        for lg, ws_ in same:
            for w in ws_:
                try:
                    await w.send(json.dumps({"type": "transcript", "delta": text}))
                    await w.send(passthrough)
                except Exception:
                    pass
        stage["passthrough"] = time.perf_counter() - t0
    if not others:
        stage["done"] = time.perf_counter() - t0
        Utterance(len(utterance) / VAD_RATE, stage, t0, 0).print()
        return
    # Each language from here on its own: a slow one holds neither the others nor the next utterance.
    utterance_ = Utterance(len(utterance) / VAD_RATE, stage, t0, len(others))
    for lg, ws_ in others:
        room.lane(pipe, lg).put(Piece(this_src, text, ws_, utterance_))


def trim_point(seg_ends, buf_s, trim_s):
    """Where to cut a long streaming buffer, or None.

    Cut at the end of the second-to-last segment: the most recent boundary is
    still liable to move on the next pass (both reference implementations use
    the same margin -- sents[-2] in whisper_streaming, a 2s sentence_buffer in
    HF speech-to-speech). Requires at least two segments and a buffer over
    trim_s; refuses cuts so early they would churn for no gain.
    """
    if buf_s <= trim_s or len(seg_ends) < 2:
        return None
    cut = seg_ends[-2]
    return cut if cut > 1.0 else None


def resume_point(spoken, words):
    """Where a new transcription continues past what was already SPOKEN.

    room_flush used to slice by index -- words[translated_n:] -- which assumes
    the prefix of the turn never changes. It does. A live read produced, over
    three consecutive passes:

        But behold, my beloved brother, in this kind of world,
        But behold, my beloved brother, and thus came the voice of t
        But behold, my beloved brethren, thus came the voice of the

    and the final pass hands room_flush the WHOLE re-transcription. Slicing
    that by a count derived from an earlier, differently-worded pass lands in
    the wrong place: words already spoken get said again (the reader sees
    lines being added) or a word is skipped.

    So align by text instead. Find where the tail of what was actually spoken
    occurs in the new transcription and continue from there; fall back to the
    old index only when no anchor is found.
    """
    if not spoken:
        return 0
    def key(w):
        return w.strip(".,!?;:\u2014-").lower()
    tail = [key(w) for w in spoken[-3:] if key(w)]
    if tail:
        low = [key(w) for w in words]
        ends = [k + len(tail) for k in range(len(low) - len(tail) + 1) if low[k:k + len(tail)] == tail]
        if ends:        # said twice in the turn: the one where the spoken words should end, not the last
            return min(ends, key=lambda end: abs(end - len(spoken)))
    return min(len(spoken), len(words))


async def room_speak(pipe, room, lg, w, tr, end=" ", pace=None, piece=False):
    """Send one piece of translation, text then speech, to everyone listening to lg (w): each sentence the
    moment it is ready, in order. When its first audio was ready (perf_counter), or None. `pace`: this language's
    (pace.py), which says how fast and is told what was said. `piece`: of the alignatt policy, whose clips follow
    one another within a sentence (trim_piece)."""
    out, first = Fanout(w), None
    try:
        await out.send(json.dumps({"type": "transcript", "delta": tr + end}))
    except Exception:
        return first
    said = voice_sentences(tr)
    speeds = pace.speeds(said) if pace else []
    how = {"speeds": speeds} if pace else {}
    futures = list(pipe.synthesise_futures(tr, lg, room.edition, **how))
    texts = said if len(said) == len(futures) else [""] * (len(futures) - 1) + [tr]      # what each clip says
    for i, (fut, text) in enumerate(zip(futures, texts)):
        try:
            audio = await asyncio.wrap_future(fut)
            if piece and isinstance(audio, bytes) and len(audio) % 2 == 0:
                audio = trim_piece(audio, text, RATE)
        except Exception as e:
            print(f"[stack] tts failed ({lg}): {why(e)}", flush=True)
            continue
        if audio:
            first = first or time.perf_counter()
            before, at = out.audio_bytes, time.perf_counter()
            try:
                if pace and speeds[i] != pace.speed:
                    await out.send(json.dumps({"type": "pace", "speed": speeds[i]}))
                await send_speech(out, audio)
            except Exception:
                break
            if pace:
                pace.said((out.audio_bytes - before) / 2 / RATE, said[i], speeds[i], at)
    return first


async def room_flush(pipe, room, words, final):
    """Hand each language's lane what the committed words allow: by the room's policy for the directions that agree
    (agree.py), by whole clauses, or whole sentences (STREAM_REST), for the rest (room_clause_flush). Those are also
    all of them while Gemma does not answer. Policy "sentence": whole sentences for every language.
    Policy "alignatt": whole sentences for those that have no calibrated heads (alignatt.py).

    A member whose language is the one being spoken is served the microphone at the turn boundary, not a
    piece-by-piece re-speak of their own words."""
    members = [(lg, ws_) for lg, ws_ in room.groups().items() if lg != room.turn_src]
    if room.policy in ("agree", "alignatt") and members:
        made = pipe.agree_turn if room.policy == "agree" else pipe.align_turn
        for lg, _ in members:
            if lg not in room.agree:
                # Decided at the turn's first pass with any words; None: this direction keeps the clause rule. The
                # lane makes the turn itself, once it has said the one before (whose words are its context).
                room.agree[lg] = {"policy": room.policy} if made(room.turn_src, lg, None, room.edition) else None
        said = words
        if room.policy == "alignatt" and not final and room.hearings:
            said = settled(room.hearings)       # it speaks within a sentence: more certain words than the others need
        room_agree_flush(pipe, room, said, final, [(lg, w) for lg, w in members if room.agree.get(lg) is not None])
        members = [(lg, w) for lg, w in members if room.agree.get(lg) is None]
    if members:
        sentences = room.policy in ("sentence", "alignatt") or (room.policy == "agree" and STREAM_REST == "sentence")
        room_clause_flush(pipe, room, words, final, members, sentences)


def room_agree_flush(pipe, room, words, final, members):
    """The agree policy for these members (agree.AgreeTurn per language): speak what two successive translations
    of the turn so far agree on; at the end of the turn, the rest."""
    if words:
        for lg, w in members:
            room.lane(pipe, lg).put(Piece(room.turn_src, " ".join(words), w, words=words, final=final,
                                          turn=room.agree[lg]))


def sentence_end(words):
    """How many of these words are whole sentences. An end at the last word does not count yet: a recogniser also
    puts a full stop where the audio it has so far stops, and takes it back when the speaker goes on."""
    for i in range(len(words) - 2, -1, -1):
        if ends_sentence(words[i]):
            return i + 1
    return 0


def room_clause_flush(pipe, room, words, final, members, sentences=False):
    """Have the committed words that complete a clause translated and spoken; with `sentences`, only those that
    complete a sentence, or the turn (whose length is capped: max_utterance_s).

    Audio cannot be un-said, so only COMMITTED words get here, and only whole
    clauses: MT reorders across a clause boundary, so half a clause is not
    half a translation, it is a wrong one.
    """
    pending = words[resume_point(room.spoken_words, words):]
    if not pending:
        return
    # Prefer a SENTENCE end. MADLAD reorders across a clause boundary, so a
    # comma-sized fragment is translated without the context that decides its
    # word order — measured against utterance mode, that is where "los
    # sustantivos que se usan en el mundo" degraded to "los nombres que el
    # mundo dice". Take a comma only once waiting costs more than the context
    # is worth.
    clause_end = 0
    for i, w in enumerate(pending):
        if w and w[-1] in ".!?":
            clause_end = i + 1
    if final:
        clause_end = len(pending)       # no later pass says what comes after the last break
    elif sentences:
        clause_end = sentence_end(pending)
        if clause_end < STREAM_MIN_WORDS:
            return
    if not clause_end and len(pending) >= STREAM_COMMA_WORDS:
        for i, w in enumerate(pending):
            if w and w[-1] in ",;:":
                clause_end = i + 1
    if not clause_end and len(pending) >= STREAM_MAX_WORDS:
        clause_end = len(pending)
    # A comma two words in is not a clause worth speaking on its own. Measured
    # on a read-aloud: flushing at every punctuation mark produced fragments
    # like "letra mayúscula," and one utterance that was the single word "a",
    # each its own TTS call with its own silence around it. Wait for the next
    # break unless the turn has ended or the backlog is already long.
    if (clause_end and clause_end < STREAM_MIN_WORDS
            and not final and len(pending) < STREAM_MAX_WORDS):
        return
    if not clause_end:
        return
    segment = " ".join(pending[:clause_end])
    room.spoken_words.extend(pending[:clause_end])
    room.translated_n += clause_end
    for lg, w in members:
        room.lane(pipe, lg).put(Piece(room.turn_src, segment, w))


async def say_route(room):
    for w in list(room.members):
        try:
            await w.send(json.dumps({"type": "route", "src": room.turn_src}))
        except Exception:
            pass


async def room_words(pipe, room, src, words):
    """The turn so far from the streaming recogniser (first_pass.py), whose words do not change: what a pass does
    with what two hearings agree on."""
    if not room.members:
        return
    if room.turn_src is None:
        room.turn_src = src
        await say_route(room)
    room.first_words = words
    await room_flush(pipe, room, words, False)


def room_spoke(room):
    """Whether anything of the turn under way has been said in some language."""
    return bool(room.spoken_words) or any(t and t.get("turn") and t["turn"].spoken for t in room.agree.values())


async def room_pass(pipe, room, audio, src, final, ctx=None):
    """One pass over the turn so far: re-transcribe, commit, speak.

    Words identical across two consecutive passes are committed — the same
    LocalAgreement-2 rule handle_streaming() uses, so ASR flicker never
    reaches the room. The buffer is not cleared between passes; the turn ends
    on the same endpoint rule utterance mode uses.
    """
    loop = asyncio.get_running_loop()
    if len(audio) < VAD_RATE // 2:
        return
    members = room.pairs()     # (lang, ws), one per connection
    if not members:
        return
    t0 = time.perf_counter()

    if room.turn_src is None:
        if src != "auto":
            room.turn_src = src
        else:
            detected, conf = await loop.run_in_executor(None, pipe.identify_conf, audio)
            switching = bool(room.last_src) and detected != room.last_src
            bar = (SWITCH_MIN_CONF
                   if switching and len(audio) / VAD_RATE < SWITCH_FREE_S
                   else PASSTHROUGH_MIN_CONF)
            if (detected and conf >= bar
                    and len(audio) / VAD_RATE >= PASSTHROUGH_MIN_S):
                room.turn_src = detected
                # Deferred for the same reason as the utterance path: a noise
                # burst identified confidently as the wrong language must not
                # become the room's sticky source. Committed after the pass
                # proves to be speech.
                room.lid_commit = detected
            elif final:
                room.turn_src = room.last_src or detected or "en"
            else:
                # Too little audio to name the language, and committing words
                # transcribed by the wrong model is not recoverable once
                # spoken. Wait for the next pass.
                return
        await say_route(room)

    fixed = (ctx or {}).get("fixed") or []
    sure = []               # of each word, for the policy that asks (alignatt.settled)
    how = {"confidence": sure} if room.policy == "alignatt" and not final else {}
    text, segs = await loop.run_in_executor(
        None, lambda: pipe.transcribe(audio, room.turn_src, want_segments=True, **how))
    # With trimming, `audio` is only the tail of the turn; the fixed words are
    # transcription whose audio has already left the window. Prepending them
    # keeps everything downstream -- LocalAgreement, the clause gate, the
    # spoken-word alignment -- working on the whole turn, unchanged.
    full_text = (" ".join(fixed) + " " + text).strip() if fixed else text
    if final and not full_text and room_spoke(room):
        full_text = " ".join(room.first_words)      # Whisper took it for noise, but its translation has begun
    words = full_text.split()
    if room.lid_commit:
        room.last_src = room.lid_commit
        room.lid_commit = None
    if final:
        committed = words          # the turn is over: everything is final
    else:
        committed = common_prefix_words(room.last_pass, full_text)
        room.last_pass = full_text
        room.hearings.append((words, [1.0] * (len(words) - len(sure)) + sure))
    if final and full_text:
        for _, w in members:
            try:
                await w.send(json.dumps({"type": "inputTranscript", "text": full_text}))
            except Exception:
                pass
    spoke = room.translated_n
    await room_flush(pipe, room, committed, final)

    # Trim AFTER speaking, so it never delays a commit. Only on an interim
    # pass, only in the turn the audio came from (gen), and only at the end of
    # the second-to-last segment -- the last is still liable to move.
    if (STREAM_TRIM and not final
            and (ctx or {}).get("gen") == room.turn_gen):
        cut = trim_point([e for _, e in segs], len(audio) / VAD_RATE,
                         STREAM_TRIM_S)
        if cut:
            n = int(cut * VAD_RATE)
            if n <= len(room.buf):
                room.trimmed_audio.append(audio[:n])
                room.buf = room.buf[n:]
                add = " ".join(t for t, _ in segs[:-1]).split()
                room.fixed_words.extend(add)
                print("[stack] trimmed %.1fs (%d words fixed, %.1fs left)" % (
                    cut, len(add), len(room.buf) / VAD_RATE), flush=True)

    if final:
        if room.turn_src and any(lg == room.turn_src for lg, _ in members):
            import numpy as np
            from scipy.signal import resample_poly
            # The relay is the WHOLE turn: trimming removed audio from the
            # decode window, not from what a same-language member is owed.
            raw = ((ctx or {}).get("raw") or []) + [audio]
            pcm = resample_poly(np.concatenate(raw) if len(raw) > 1 else audio,
                                RATE, VAD_RATE)
            relay = float_to_pcm16(pcm)
            for lg, w in members:
                if lg != room.turn_src:
                    continue
                try:
                    await w.send(json.dumps({"type": "transcript", "delta": full_text}))
                    await w.send(relay)
                except Exception:
                    pass
        turn_s = (sum(len(a) for a in (ctx or {}).get("raw") or [])
                  + len(audio)) / VAD_RATE
        print("[stack] turn %.1fs speech | %d words | pass %.2fs%s" % (
            turn_s, len(words), time.perf_counter() - t0,
            "" if room.turn_src is None else " | src " + room.turn_src), flush=True)
        room.last_pass = ""
        room.hearings = []
        room.translated_n = 0
        room.spoken_words = []
        room.agree = {}
        room.first_words = []
        room.turn_src = None
    elif room.translated_n > spoke:
        print("[stack] commit %d->%d words at %.1fs buffered (%.2fs)" % (
            spoke, room.translated_n, len(audio) / VAD_RATE,
            time.perf_counter() - t0), flush=True)


def start_live(pipe, room, src, room_id):
    """Open live hearing for this room's primary when `src` has a live recogniser
    (engines/live_stt.py). Each piece the service finishes (at a 0.5 s pause or
    12 s) goes to the worker as a "live" job with its own audio, and is
    translated and voiced like an utterance (room_utterance(heard=...)). A
    failure hands the room back to its own turns until LIVE_RETRY_S has passed."""
    eng = pipe.live_for(src, room.edition)
    if eng is None:
        room.live_retry_at = float("inf")      # nothing to try: never look again for this room
        return
    import numpy as np
    loop = asyncio.get_running_loop()
    stream = None

    def piece(text, start_ms, end_ms):
        if room.live is not stream or room.queue is None:
            return                               # a stream the room has already let go of
        a = max(0, int(start_ms * VAD_RATE / 1000) - room.live_base)
        b = max(a, int(end_ms * VAD_RATE / 1000) - room.live_base)
        audio = room.live_audio[a:b] if room.live_audio is not None else np.zeros(0, dtype=np.float32)
        if room.queue.qsize() >= MAX_PENDING_UTTERANCES:
            dropped = room.queue.get_nowait()
            print(f"[stack] room {room_id}: pipeline behind, dropped {len(dropped[1]) / VAD_RATE:.1f}s "
                  "live piece", flush=True)
        room.queue.put_nowait(("live", audio, text))

    def failed(reason):
        if room.live is not stream:
            return
        print(f"[stack] room {room_id}: {eng.title} stopped ({reason}) — the room hears {src} with its own "
              f"turns, live again in {LIVE_RETRY_S:.0f}s", flush=True)
        room.close_live()
        room.live_retry_at = time.time() + LIVE_RETRY_S
        room.buf = np.zeros(0, dtype=np.float32)
        room.speech_seen, room.quiet_ms = False, 0.0

    stream = eng.open_live(src, lambda t, a, b: loop.call_soon_threadsafe(piece, t, a, b),
                           lambda r: loop.call_soon_threadsafe(failed, r))
    room.live, room.live_audio, room.live_base = stream, np.zeros(0, dtype=np.float32), 0
    room.buf = np.zeros(0, dtype=np.float32)       # anything the room's own turns held goes to the stream from now
    print(f"[stack] room {room_id}: live hearing for {src} through {eng.title}", flush=True)


def feed_live(room, pcm16k):
    """Send a block to the live stream and keep the last LIVE_KEEP_S of it for the relay."""
    import numpy as np
    room.live.feed(pcm16k)
    room.live_audio = np.concatenate([room.live_audio, pcm16k])
    extra = len(room.live_audio) - int(LIVE_KEEP_S * VAD_RATE)
    if extra > VAD_RATE * 5:                      # trim in steps, not every block
        room.live_audio = room.live_audio[extra:]
        room.live_base += extra


async def handle_room(ws, pipe, key, lang, src, stream=False, priority=False, context=False, policy="clause",
                      setting=None, catch_up=False):
    """One connection in the room `key`: (token subject, ?room= id, edition). The
    edition is part of the key, so a room's voices are always its members' edition."""
    import numpy as np

    room_id = f"{clean(key[0], 24)}/{log_tag(key[1])}"   # for the log: a room's id can be the gathering's name
    room = ROOMS.get(key)
    if room is None:
        room = ROOMS[key] = Room(key[2] if len(key) > 2 else None, room_id)
    room.members[ws] = lang
    if priority:
        room.priority_ws.add(ws)
    meter = AudioMeter()
    from audio_in import AudioIn, QuietBoost, QUIET_ASR, vad_block  # numpy: loaded with the rest, not at import
    conn_in = AudioIn(f"room {room_id}")
    endpoint_ms, long_utterance_s, long_endpoint_ms, max_utterance_s = endpointing(src)
    min_ms = min_speech_ms(src)
    is_primary = room.primary is None
    if is_primary:
        room.primary = ws
        room.stream = stream
        room.policy = policy
        room.catch_up = stream and catch_up
        room.context = TranslationMemory(context, setting=setting)   # ?setting=: the primary's, like context
        room.queue = asyncio.Queue()
        room.worker = asyncio.create_task(room_worker(pipe, room, src))
        url = first_pass.wanted(src, policy) if stream else None
        if url:
            room.first = first_pass.FirstPass(
                url, os.environ.get("LIVE_STT_TOKEN", "").strip(), asyncio.get_running_loop(),
                lambda words: room.queue.put_nowait(("words", words)), room_id, every=first_pass.stops_s())
        if os.environ.get("LITHOS_ROOM_HEARTBEAT") == "1":
            room.heartbeat = asyncio.create_task(room_heartbeat(room, room_id))
    mode = ("simultaneous, " + room.policy + (", nemotron hears first" if room.first else "")) if room.stream else "utterance"
    print(f"[stack] room {room_id}: +{lang}{' (primary, ' + mode + ')' if is_primary else ''}")

    try:
        async for msg in ws:
            # Every connection is metered, the discarded ones too: their
            # frames still cost a read.
            if not meter.take(len(msg)):
                await too_fast(ws, f"room {room_id}")
                return
            if not isinstance(msg, bytes):
                continue
            # Consult the CURRENT primary, not a flag captured at join: a
            # session promoted after the original primary left must start
            # driving the room immediately.
            if ws is not room.primary:
                continue  # same audio as the primary — drain and discard
            # Fixed 96 ms blocks, whatever size of message the client sends (audio_in.py, issue #13).
            for pcm16 in conn_in.feed(msg):
                if room.vad is None:
                    room.vad = pipe.new_vad()
                    room.boost = QuietBoost()   # a quiet talker, brought up for the VAD (audio_in.py)
                loud = room.boost(pcm16)
                if room.stream and src != "auto":
                    if room.live is None and time.time() >= room.live_retry_at:
                        start_live(pipe, room, src, room_id)
                    if room.live is not None:
                        feed_live(room, loud if QUIET_ASR else pcm16)
                        continue      # the live recogniser ends the pieces, not this loop's turns
                room.buf = np.concatenate([room.buf, loud if QUIET_ASR else pcm16])
                chunk_ms = len(pcm16) / VAD_RATE * 1000
                prob = vad_block(room.vad, loud)
                if prob > 0.5:
                    room.speech_seen = True
                    room.quiet_ms = 0.0
                else:
                    room.quiet_ms += chunk_ms
                if not room.speech_seen:
                    # Idle mic: keep only a half-second pre-roll so the eventual
                    # first word arrives with its onset, not with minutes of room
                    # tone in front of it.
                    room.buf = room.buf[-(VAD_RATE // 2):]
                    room.turn_gen += 1   # origin moved: no stale trim may land
                    continue
                if room.first:
                    if room.first.open:
                        room.first.block(room.buf[-len(pcm16):], prob > 0.5)
                    else:
                        room.first.begin(room.buf)
                    if prob > 0.5 and room.first.due():     # beside the worker: the words do not wait for it
                        room.first.listening = asyncio.create_task(room.first.listen(
                            lambda audio: pipe.transcribe(audio, src).split(), room.buf.copy()))
                if room.stream and room.speech_seen:
                    room.since_asr_ms += chunk_ms
                    # Coalesce: never stack passes behind a slow one, or the
                    # commits fall further behind the speaker every second.
                    if (room.since_asr_ms >= STREAM_PASS_MS
                            and not (room.first and room.first.hearing)
                            and len(room.buf) >= VAD_RATE and room.queue.empty()):
                        room.since_asr_ms = 0.0
                        room.queue.put_nowait(("pass", room.buf.copy(), False,
                                               {"gen": room.turn_gen,
                                                "fixed": list(room.fixed_words)}))
                buf_s = len(room.buf) / VAD_RATE
                # Long buffer -> settle for a clause gap; very long -> cut anyway.
                need_ms = endpoint_ms if buf_s < long_utterance_s else long_endpoint_ms
                forced = buf_s >= max_utterance_s
                if not forced and (room.quiet_ms < need_ms or len(room.buf) < VAD_RATE):
                    continue
                if not forced and short_turn(buf_s, room.quiet_ms, need_ms, min_ms):
                    continue   # a short piece: wait for the rest of its sentence
                if forced:
                    # No pause for MAX_UTTERANCE_S (a speech, a reading): cut after the
                    # last sentence the recogniser heard, carrying the unfinished one
                    # into the next utterance, so the translation gets whole
                    # sentences. Awaited here on purpose: audio arriving meanwhile
                    # waits in the socket, so the carry stays in order. Without a
                    # sentence or clause end, the least bad instant as before.
                    cut, how = await forced_cut(pipe, room.buf, src, room.last_src)
                    print(f"[stack] room {room_id}: forced cut at {cut / VAD_RATE:.1f}s of "
                          f"{len(room.buf) / VAD_RATE:.1f}s ({how})", flush=True)
                    utterance, room.buf = room.buf[:cut], room.buf[cut:]
                    room.quiet_ms = 0.0
                else:
                    # Hand over the SPEECH, not the pause that ended it. Whisper
                    # fills silence with polite filler it has seen at the end of
                    # captioned video — "gracias por su comentario", "thanks for
                    # watching" — and MADLAD dutifully translates the invention.
                    # The endpoint already measured the trailing quiet; drop all
                    # but a short tail so no word loses its release.
                    trail = int(VAD_RATE * max(0.0, room.quiet_ms - TRAILING_KEEP_MS) / 1000)
                    utterance = room.buf[:-trail] if 0 < trail < len(room.buf) else room.buf
                    room.buf, room.quiet_ms = np.zeros(0, dtype=np.float32), 0.0
                room.speech_seen = forced  # still talking: keep listening, no pre-roll trim
                # The turn is over: snapshot what trimming carried for the final
                # pass, then start the next turn clean. The gen bump also voids
                # any in-flight interim pass's right to trim the new buffer.
                trim_ctx = {"gen": room.turn_gen, "fixed": room.fixed_words,
                            "raw": room.trimmed_audio}
                room.fixed_words, room.trimmed_audio = [], []
                room.turn_gen += 1
                if room.first:
                    room.first.end(again=forced)
                if room.stream:
                    room.queue.put_nowait(("pass", utterance, True, trim_ctx))
                    room.since_asr_ms = 0.0
                    continue
                if room.queue.qsize() >= MAX_PENDING_UTTERANCES:
                    # Never silently: a drop here is the pipeline losing to a
                    # talker, and the operator needs to see it in the log.
                    dropped = await room.queue.get()
                    print(f"[stack] room {room_id}: pipeline behind, dropped "
                          f"{len(dropped[1]) / VAD_RATE:.1f}s utterance", flush=True)
                room.queue.put_nowait(("utt", utterance))
    finally:
        # Only this connection leaves: another listener of the same language stays.
        room.members.pop(ws, None)
        room.priority_ws.discard(ws)
        if room.primary is ws:
            room.close_live()      # its audio was this connection's
            if room.first:
                room.first.end()
                if not room.members:
                    room.first.close()
            # PROMOTE a survivor: the primary is the only connection whose audio
            # is processed, so without one the room goes deaf while the other
            # members stay connected. A room outlives any one connection (the app
            # opens a session per language and any of them can blip).
            survivor = next(iter(room.members), None)
            room.primary = survivor
            if survivor is None:
                if room.worker:
                    room.worker.cancel()
                    room.worker = None
                room.close_lanes()
                if room.heartbeat:
                    room.heartbeat.cancel()
                    room.heartbeat = None
            else:
                print(f"[stack] room {room_id}: primary left, promoted a survivor", flush=True)
                # That buffer belonged to the old connection's audio; a new
                # speaker's first words must not be glued onto its tail.
                room.buf = np.zeros(0, dtype=np.float32)
                room.fixed_words, room.trimmed_audio = [], []
                room.agree, room.hearings, room.first_words = {}, [], []
                room.turn_gen += 1
                room.quiet_ms = 0.0
                room.speech_seen = False
        if not room.members and ROOMS.get(key) is room:
            ROOMS.pop(key, None)
