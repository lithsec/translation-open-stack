"""Helpers the engines share: audio conversion, level, text splitting and the
non-speech filter. Moved here unchanged from server.py (2026-09-29), so every
engine gets the same seams, the same levels and the same filtering. The
Omnilingual repetition guard joined them from services/omni-stt (2026-10-22)."""
import contextvars
import hashlib
import os
import re
import threading
import unicodedata

from engines.base import RATE, VAD_RATE  # noqa: F401  (re-exported for engines)


def at_once(jobs):
    """Run these functions at the same time (the last in this thread) and merge the dicts they return. Threads of
    their own, not a pool: the jobs wait for one another's models, and a full pool would never let them."""
    jobs = list(jobs)
    got = [None] * len(jobs)

    def run(i):
        try:
            got[i] = jobs[i]()
        except Exception as e:
            got[i] = e
    threads = [threading.Thread(target=contextvars.copy_context().run, args=(run, i), daemon=True)
               for i in range(len(jobs) - 1)]
    for t in threads:
        t.start()
    if jobs:
        run(len(jobs) - 1)
    for t in threads:
        t.join()
    out = {}
    for g in got:
        if isinstance(g, Exception):
            raise g
        out.update(g)
    return out


def hf_snapshot(repo, revision, **kw):
    """A pinned Hugging Face snapshot's local path (from the cache when it is there)."""
    from huggingface_hub import snapshot_download
    return snapshot_download(repo, revision=revision, **kw)


def locked_revision(repo):
    """The revision models.lock pins for a repository a language names without one (its voice); None: no pin."""
    import model_lock
    return model_lock.revision(repo)


def locked_bytes(path, repo, name):
    """The file at `path`, read once and refused when it is not the one models.lock has for `name` of `repo`: for a
    file that is a program (or configuration that builds objects), whatever disk it is on."""
    import model_lock
    with open(path, "rb") as f:
        data = f.read()
    if hashlib.sha256(data).hexdigest() != model_lock.sha256_of(repo, name):
        raise RuntimeError(f"{name} of {repo} is not the file in models.lock")
    return data


# ---------------------------------------------------------------- what the log may say
#
# The server keeps none of the audio or text it handles (docs/user-guide.md,
# "What the server keeps"), and its output goes to a log file. So no line may
# carry speech, recognised text, a translation, a prompt or a gathering's name:
# lengths and timings only. Nor may it carry an exception's message, which is
# often the input quoted back. tests/test_keeps_nothing.py checks both.

def why(e):
    """An exception as the log may show it: its type, a status code or system
    error if it has one, and the line that raised it. Never its message."""
    parts = []
    inner = getattr(e, "reason", None)          # URLError wraps the socket's error
    if isinstance(inner, BaseException) and inner is not e:
        parts.append(why(inner))
    code = getattr(e, "code", None)
    if isinstance(code, int) and not isinstance(code, bool):
        parts.append(f"code {code}")
    if isinstance(e, OSError) and isinstance(e.errno, int):
        parts.append(os.strerror(e.errno))
    tb = e.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    if tb is not None:
        parts.append(f"{os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}")
    return type(e).__name__ + (f" ({', '.join(parts)})" if parts else "")


_TAG_KEY = os.urandom(16)


def log_tag(name):
    """A short stand-in for a name a client chose (a room id, which may be the
    gathering's name): the same for the life of this process, so its lines can
    be told apart, and not computable from the name by anyone else."""
    return hashlib.blake2b(str(name).encode("utf-8", "replace"), key=_TAG_KEY, digest_size=4).hexdigest()


def hush_libraries():
    """Call once the models are loaded, before the first client. From here on a
    library's own log line, warning or traceback shows where it came from and
    never what it said: several quote the text they were given (Coqui logs the
    sentence when a character is not in its vocabulary, pocket-tts and Piper's
    phonemisers likewise)."""
    import logging
    import sys
    import threading
    import warnings

    def record(name, level, path, line, msg, args, exc_info, func=None, sinfo=None, **kw):
        kind = ""
        if exc_info:
            e = exc_info[1] if isinstance(exc_info, tuple) else exc_info
            kind = f", {why(e)}" if isinstance(e, BaseException) else ""
        said = f"{name} ({os.path.basename(str(path))}:{line}{kind}): message withheld, it may quote speech"
        return logging.LogRecord(name, level, path, line, said, (), None, func, None, **kw)

    logging.setLogRecordFactory(record)

    def warned(message, category, filename, lineno, file=None, line=None):
        print(f"{os.path.basename(str(filename))}:{lineno}: {category.__name__}: message withheld",
              file=sys.stderr, flush=True)

    warnings.showwarning = warned

    def died(kind, e, tb=None):
        if kind is not None and issubclass(kind, KeyboardInterrupt):
            return
        print(f"[stack] unhandled {why(e) if e is not None else getattr(kind, '__name__', 'error')}",
              file=sys.stderr, flush=True)

    sys.excepthook = died
    threading.excepthook = lambda a: None if a.exc_type is SystemExit else died(a.exc_type, a.exc_value)
    sys.unraisablehook = lambda a: died(a.exc_type, a.exc_value)

    loguru = sys.modules.get("loguru")
    if loguru is not None:
        loguru.logger.remove()
        # A function format: loguru adds neither the message nor a traceback to it.
        loguru.logger.add(sys.stderr, level="WARNING", backtrace=False, diagnose=False,
                          format=lambda r: "{level} {name}:{line}: message withheld\n")


# ---------------------------------------------------------------- devices

def resolve_device(spec):
    """A [devices] value -> the device to load on: "auto" is the first GPU when
    torch sees one, else the CPU. AMD GPUs under ROCm are "cuda" too (PyTorch's
    HIP build keeps the name), so "cuda:1" is the second card on either vendor."""
    spec = (spec or "auto").strip()
    if spec != "auto":
        return spec
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


def ct2_device(device):
    """"cuda:1" -> ("cuda", 1) for CTranslate2 (faster-whisper, MADLAD), which
    takes the kind and the index separately. Anything but cuda -> ("cpu", 0):
    CTranslate2 has no Apple GPU backend."""
    kind, _, index = device.partition(":")
    if kind != "cuda":
        return "cpu", 0
    return "cuda", int(index or 0)


def is_gpu(device):
    return device.startswith("cuda")


def on_device(device):
    """Make `device` the current GPU for this thread, for libraries that only
    ever say "cuda" (Coqui, Omnilingual): inside it, "cuda" means that card.
    A no-op for the CPU and for plain "cuda"."""
    import contextlib
    kind, _, index = device.partition(":")
    if kind != "cuda" or not index:
        return contextlib.nullcontext()
    import torch
    return torch.cuda.device(int(index))


def gpu_used_mb(device):
    """Memory in use on a CUDA/ROCm device, in MB, by every process and library
    (CTranslate2's allocations included); None for the CPU."""
    if not is_gpu(device):
        return None
    import torch
    if not torch.cuda.is_available():
        return None
    free, total = torch.cuda.mem_get_info(torch.device(device))
    return (total - free) // (1024 * 1024)


# ---------------------------------------------------------------- audio

def float_to_pcm16(x):
    """float samples in [-1, 1] -> little-endian 16-bit PCM bytes (clipped,
    scaled by 32767). No resampling, padding or ramps: that is to_pcm16."""
    import numpy as np
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def to_pcm16(pcm, native):
    """One synthesised segment -> 24kHz PCM16, joinable without a click.

    Simultaneous mode speaks a CLAUSE at a time, so a turn is many short
    segments butt-joined instead of one long one, and every seam shows two
    artifacts. A segment that ends on a non-zero sample followed by one
    that starts non-zero is a step discontinuity — heard as a tick. And
    resampling each short segment independently rings at its edges, since
    the polyphase filter has no signal to work with past the ends.

    Padding before the resample gives the filter that signal, and a 3ms
    ramp at each end guarantees the joins meet at zero. Both are inaudible
    on their own; together they are the difference between clean speech
    and the static reported in simultaneous mode.
    """
    import numpy as np
    from scipy.signal import resample_poly
    from math import gcd
    if native != RATE:
        g = gcd(RATE, native)
        pad = int(native * 0.01)
        pcm = np.pad(pcm, (pad, pad))
        pcm = resample_poly(pcm, RATE // g, native // g)
        cut = int(RATE * 0.01)
        if len(pcm) > 2 * cut:
            pcm = pcm[cut:len(pcm) - cut]
    n = min(int(RATE * 0.003), len(pcm) // 2)
    if n > 0:
        pcm = pcm.copy()
        pcm[:n] *= np.linspace(0.0, 1.0, n, dtype=pcm.dtype)
        pcm[-n:] *= np.linspace(1.0, 0.0, n, dtype=pcm.dtype)
    return float_to_pcm16(pcm)


def peak_normalise(pcm):
    """Bring the peak to -1 dBFS (0.891), gain capped at 4x so a near-silent
    segment is not amplified into noise.

    Piper masters to 1.0; Kokoro peaks around 0.4-0.7 and MMS renders ~11 dB
    below Piper (Haitian RMS -25.5 dBFS against -14 to -15, measured end to end
    over WebRTC). Left alone, a room switching languages hears the level jump,
    and a listener on a quiet voice loses it in the room."""
    import numpy as np
    peak = float(np.abs(pcm).max()) if len(pcm) else 0.0
    if peak > 1e-4:
        pcm = pcm * min(0.891 / peak, 4.0)
    return pcm


# Leading and trailing silence a voice model pads onto a sentence is pure
# listener lag: the first sound arrives late, and the next sentence waits for
# the dead air to play out. What the trim keeps around the speech: 60 ms
# before the first voiced frame (a soft onset below the threshold is inside
# it) and 80 ms after the last (a release or a final fricative tails off, and
# the gap to the next sentence is still a natural one). Measured on the stored
# Haitian Creole samples (eval/2026-10-ht-voices/silence.py): MMS pads 10-300 ms
# in front and 50-380 ms behind, 7% of its output (2-17% per sentence); Coqui
# about a second at each end before its first trim.
TRIM_LEAD_MS = 60
TRIM_TAIL_MS = 80
# A 10 ms frame is voiced when its RMS is within 40 dB of the clip's peak
# (the voices are peak-normalised to -1 dBFS first, so that is -41 dBFS) and
# above -45 dBFS. Both open voices' dead air sits 65-80 dB below the peak, and
# their speech edges are sharp: thresholds from 35 to 50 dB below the peak
# moved the edges by 30 ms at most, so 40 dB is nowhere near the speech. The
# absolute floor keeps a quiet hiss, or a clip that is nothing but hiss, from
# counting as speech.
TRIM_FRAME_MS = 10
TRIM_BELOW_PEAK_DB = 40.0
TRIM_FLOOR_DBFS = -45.0


def voiced_span(pcm, rate, frame_ms=TRIM_FRAME_MS, below_peak_db=TRIM_BELOW_PEAK_DB,
                floor_dbfs=TRIM_FLOOR_DBFS):
    """(start, end) in samples of the voiced part of `pcm` (float32, any rate):
    the first and the last frame whose RMS clears the threshold, frames
    inclusive; None when no frame does (silence, or a hiss under the floor)."""
    import numpy as np
    n = max(1, int(rate * frame_ms / 1000))
    if len(pcm) == 0:
        return None
    pcm = np.asarray(pcm, dtype="float32")
    peak = float(np.abs(pcm).max())
    if peak <= 0.0:
        return None
    frames = len(pcm) // n
    if frames == 0:
        rms = np.sqrt(float((pcm ** 2).mean()))
        rms_db = np.array([20 * np.log10(max(rms, 1e-9))])
        n, frames = len(pcm), 1
    else:
        tail = pcm[frames * n:]
        rms = np.sqrt((pcm[:frames * n].reshape(frames, n) ** 2).mean(axis=1))
        rms_db = 20 * np.log10(np.maximum(rms, 1e-9))
        if len(tail):                   # a last, short frame counts too
            t = np.sqrt(float((tail ** 2).mean()))
            rms_db = np.append(rms_db, 20 * np.log10(max(t, 1e-9)))
    threshold = max(20 * np.log10(peak) - below_peak_db, floor_dbfs)
    voiced = np.flatnonzero(rms_db > threshold)
    if not len(voiced):
        return None
    start = int(voiced[0]) * n
    end = min(len(pcm), (int(voiced[-1]) + 1) * n)
    return start, end


def trim_silence(pcm, rate, lead_ms=TRIM_LEAD_MS, tail_ms=TRIM_TAIL_MS):
    """`pcm` (float32 at `rate`) with its leading and trailing silence cut to
    at most `lead_ms` before and `tail_ms` after the speech. A clip with no
    voiced frame comes back as it is; one whose silence is already shorter is
    not padded. Call it before to_pcm16, whose 3 ms edge ramps then sit on the
    new ends, so the trim adds no click."""
    span = voiced_span(pcm, rate)
    if span is None:
        return pcm
    start, end = span
    a = max(0, start - int(rate * lead_ms / 1000))
    b = min(len(pcm), end + int(rate * tail_ms / 1000))
    if a == 0 and b == len(pcm):
        return pcm
    return pcm[a:b]


def trim_piece(audio, text, rate=24000):
    """One clip of simultaneous mode (PCM16 bytes saying `text`) without the silence its voice puts around it: a
    sentence comes in several clips there, and Kokoro, measured on es and fr, adds 180-400 ms in front and 105-405
    behind each. The pause after a sentence's end stays."""
    import numpy as np
    pcm = np.frombuffer(audio, dtype="<i2").astype("float32") / 32768
    tail = len(pcm) * 1000 / rate if ends_sentence(text) else TRIM_TAIL_MS
    out = trim_silence(pcm, rate, tail_ms=tail)
    return audio if len(out) == len(pcm) else to_pcm16(out, rate)


# The streaming soft limiter and fixed gain for VoxCPM2 live in
# server/voxcpm_service.py: that service runs in its own virtualenv and
# process, so it cannot import this module.


# ---------------------------------------------------------------- text

# Scripts written without spaces between sentences.
NO_SPACE_JOIN = {"zh", "ja"}
# Every sentence end a recogniser or a translator writes in the languages served
# here: . ! ? and the ellipsis; Chinese and Japanese 。！？｡; Arabic, Persian and
# Urdu ؟ and Urdu's ۔; the Devanagari and Bengali dandas । ॥; Khmer ។ ៕; Burmese
# ။; Armenian ։; Ethiopic ። ፧. Live Translation's list (src/main/providers/
# sentence-stops.ts, 2026-12-18). Before it, only . ! ? 。！？ ended a sentence, so
# a Hindi, Urdu, Bengali or Khmer utterance reached MADLAD (which drops sentences
# when given several at once) and the voices as one long piece.
SENTENCE_STOPS = ".!?…‼⁇⁈⁉。！？｡؟۔।॥។៕။։።፧"
_SENTENCE_END = re.compile(rf"(?<=[{SENTENCE_STOPS}])\s+")
# Chinese and Japanese end a sentence with no space after it. For the voice only:
# the translators keep getting a Chinese or Japanese utterance as they always
# have (measured that way). Not before a closing quote or bracket, which belongs
# to the sentence it closes.
_VOICE_END = re.compile(rf"(?<=[{SENTENCE_STOPS};:])\s+|(?<=[。！？｡])(?![\s」』）〕】》〉”’\"')])")


# A full stop that ends an abbreviation, not a sentence: initials ("U.S.", "J.")
# and common titles. Splitting there sent "...announced U.S." and "troops would
# be leaving Syria." to the translator apart, and it came back as two sentences
# with an ellipsis between them (eval/2026-10-english-80).
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Za-z]\.){1,3}|\b(?:Mr|Mrs|Ms|Dr|Prof|St|Mt|Jr|Sr|Gen|Gov|Sen|Rep|"
                           r"Lt|Col|Capt|Sgt|No|vs|approx|e\.g|i\.e)\.)$")


def ends_abbreviation(text):
    """Whether the full stop that ends `text` is an abbreviation's ("Dr.", "U.S."), not a sentence's."""
    return bool(_ABBREVIATION.search(text))


def ends_sentence(text):
    """Whether `text` ends with the end of a sentence, a closing quote or bracket after it or not."""
    text = text.rstrip().rstrip("\"'\u201d\u2019\u00bb)]\u300d\u300f\uff09")
    return text[-1:] in tuple(SENTENCE_STOPS) and not ends_abbreviation(text)


# What a language model writes around a translation: a note about it, a rule, a heading, a list, a fence. A note opens
# a line or a bracket, or follows a sentence's end.
_NOTE = (r"(?:(?:translator(?:['\u2019]s)?\s+|translation\s+)?note|explanation|nota(?:\s+d[eo]l?\s+traduc?tor)?|remarque|"
         r"n\.\s?d\.\s?t|notă|hinweis|anmerkung|catatan|ghi chú|примечание|примітка|ملاحظة|توجه|नोट|टिप्पणी|注释|注意|注|"
         r"참고|비고|កំណត់ចំណាំ|ចំណាំ|ໝາຍເຫດ|nòt)")
_NOTE_AT = re.compile(rf"(?:^|\n|(?<=[{SENTENCE_STOPS}\"'\u201d\u00bb)])\s)[ \t*_>]*{_NOTE}[*_]*\s*[:：]|"
                      rf"[*_]*[(\[（【][\s*_]*{_NOTE}\b", re.I)
_MARKDOWN_AT = re.compile(r"(?:^|\n)[ \t]*(?:\*{3,}|_{3,}|-{3,}|```)|\s\*{3,}[ \t]*\n|(?:^|\n)[ \t]*(?:#{1,6} |> |\* \*?|- \*)")
_NOTE_WORD = re.compile(rf"(?<!\w){_NOTE}[*_]*\s*[:：]|[(\[（【]\s*{_NOTE}\b", re.I)


# ...or in front of it: what it says of the text, or that here is the translation; and what such an opening ends with.
_TEXT = r"(?:text|sentence|phrase|passage|input|prefix|transcript(?:ion)?|source)"
_ABOUT_AT = re.compile(
    rf"\s*[\"'*_(\[]*(?:(?:the|this|your)\s+(?:(?:provided|given|supplied|source|input|original)\s+)*{_TEXT}\s+"
    rf"(?:(?:you\s+)?(?:have\s+)?(?:provided|gave|supplied|given)\b|(?:is|appears|seems|looks)\b[^.:\n]*\b(?:in|like)\s+\w+[^.:\n]*,?\s+not\b|"
    rf"(?:is|appears|seems)\s+(?:to\s+be\s+)?(?:incomplete|unclear|garbled|already)\b)|"
    rf"(?:the|this|your)\s+(?:provided|given|supplied)\s+{_TEXT}\b|"
    r"here(?:'s|\u2019s|\s+is)\s+(?:the|a|your)\b[^:\n]*\btranslation\b|"
    r"(?:the\s+)?(?:\w+\s+)?translation(?:\s+(?:in)?to\s+[^:\n]{1,30})?\s*[:：]|translated\s+(?:in)?to\s+[^:\n]{1,60}[:：]|"
    r"(?:i\s*(?:'|\u2019)?a?m\s+(?:sorry|unable)|sorry|i\s+can(?:no|'|\u2019)t|i\s+can\s+not|as\s+an\s+ai)\b[^.\n]*\b(?:translat|provide|language model))", re.I)
_IT_READS = re.compile(r"(?:\btranslat(?:ed|ion|es|ing)\b[^:\n]{0,80}|\b(?:it|this|which|that)\s+(?:reads|says|means|would\s+be|is)\b[^:\n]{0,20})[*_]*[:：][*_]*", re.I)


def only_translation(text, source):
    """A language model's answer without what it says about it: up to its first line of anything else (a note, a rule,
    markdown), and after an opening that speaks of the text ("The text provided is in ..., it reads:"). "" when that is
    all it is. A note the speaker made ("Note: ..." in the source) stays."""
    if _ABOUT_AT.match(text):
        reads = list(_IT_READS.finditer(text))
        text = text[reads[-1].end():].strip().strip("\"\u201c\u201d") if reads else ""
    cuts = [m.start() for m in (_MARKDOWN_AT.search(text), None if _NOTE_WORD.search(source) else _NOTE_AT.search(text)) if m]
    return (text[:min(cuts)] if cuts else text).strip().strip("*_").strip()


def unbracket(text, source):
    """Without the square brackets an editor puts around a word of their own, when the source has none: a model that
    learned from printed quotations writes them, and a listener's voice reads them."""
    return text if "[" in source else text.replace("[", "").replace("]", "")


def _rejoin_abbreviations(parts):
    out = []
    for p in parts:
        if out and _ABBREVIATION.search(out[-1]):
            out[-1] = f"{out[-1]} {p}"
        else:
            out.append(p)
    return out


def split_sentences(text):
    """Sentences of one utterance, for per-sentence translation. A fragment under
    three words joins the next sentence ("Dr." + "Smith is here.", "Yes." + ...),
    or the previous one when it comes last. A full stop after an abbreviation
    ("U.S.", "Dr.") does not end a sentence."""
    parts = _rejoin_abbreviations([p.strip() for p in _SENTENCE_END.split(text.strip()) if p.strip()])
    out, carry = [], ""
    for p in parts:
        p = f"{carry} {p}".strip() if carry else p
        if content_units(p) < 3:          # a Khmer sentence is one or two space-separated runs
            carry = p
        else:
            out.append(p)
            carry = ""
    if carry:
        if out:
            out[-1] = f"{out[-1]} {carry}"
        else:
            out.append(carry)
    return out or [text]


def join_sentences(parts, lang):
    """Per-sentence translations back into one text: a space between them,
    nothing for the scripts that do not space sentences (zh, ja)."""
    return (" " if lang not in NO_SPACE_JOIN else "").join(parts)


def voice_sentences(text):
    """An utterance split for synthesis, one piece per pool task."""
    sentences = _rejoin_abbreviations([t.strip() for t in _VOICE_END.split(text) if t and t.strip()])
    return sentences or [text]


# ---------------------------------------------------------------- non-speech

# The languages served here that are written in Latin letters.
LATIN_LANGS = {"en", "es", "fr", "pt", "it", "de", "ro", "id", "vi", "tl", "sw", "tr", "ht", "pl", "nl", "cs", "ms"}


def wrong_script(text, lang):
    """Whether a recogniser wrote a language of Latin letters in others: Haitian Creole came out in Arabic ones once,
    and the translator remarked on it aloud. Half the letters or more: a foreign name among them is not that."""
    if lang not in LATIN_LANGS:
        return False
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and 2 * sum(c not in "ªº" and not unicodedata.name(c, "LATIN").startswith("LATIN")
                                     for c in letters) >= len(letters)


# What whisper says when it hears a cough.
#
# Measured, not guessed: eight recorded coughs through this pipeline produced
# "Cough, cough, cough.", "ぷっぷっ", and "ご視聴ありがとうございました"
# ("thank you for watching") -- at no_speech_prob 0.50-0.66, which is the same
# range as quiet real speech, so no confidence threshold separates them. The
# CONTENT is the signal: whisper learned these from captioned video, where
# non-speech is annotated rather than transcribed.
NONSPEECH_ANNOTATION = re.compile(
    r"^[\s\-–—.,!?:;'\"()\[\]{}*♪♫~]*$|"        # punctuation or music glyphs alone
    r"^\s*[\[(*].{0,40}[\])*]\s*$"                # [music], (coughing), *cough*
)
# Whole-segment text that is an annotation or a caption sign-off, never speech
# from a pulpit. Normalised: lowercased, punctuation and spaces removed.
NONSPEECH_PHRASES = {
    # annotations of the sound itself
    "cough", "coughs", "coughing", "coughcoughcough", "coughcough",
    "sneeze", "sneezes", "sneezing", "throatclearing", "clearsthroat",
    "laughs", "laughter", "laughing", "ha", "haha", "hahaha", "hehe", "hmm",
    "tos", "uh", "ah", "eh", "um", "hm",
    "applause", "music", "silence", "noise", "static", "breathing",
    "ぷっ", "ぷっぷっ", "うっ", "ああ", "はは", "ははは",
    "هاها", "ها", "هه",
    # caption sign-offs whisper appends to audio it cannot parse
    "ごしちょうありがとうございました", "ご視聴ありがとうございました",
    "ご視聴ありがとうございます", "チャンネル登録お願いします",
    "thanksforwatching", "thankyouforwatching", "pleasesubscribe",
    "graciasporsucomentario", "graciasporverelvideo",
    "subtitulosrealizadosporlacomunidaddeamaraorg",
    "字幕由amaraorg社群提供", "字幕志愿者",
    "mercidavoirregarde", "abonnezvous",
}


def _nonspeech_key(text):
    """Lowercase, strip everything that is not a letter or digit."""
    return re.sub(r"[^\w]", "", text.lower(), flags=re.UNICODE)


def is_nonspeech(text):
    """True when a segment is whisper annotating a noise, not transcribing speech."""
    t = text.strip()
    if not t or NONSPEECH_ANNOTATION.match(t):
        return True
    key = _nonspeech_key(t)
    if not key:
        return True
    if key in NONSPEECH_PHRASES:
        return True
    # A single NON-LEXICAL token repeated and nothing else -- "Cough, cough,
    # cough.", "Ha, ha, ha." The repetition alone is not enough to judge on:
    # "Holy, holy, holy." and "Amen, amen, amen." are liturgy, and an earlier
    # version of this rule dropped them. The repeated token has to be a noise
    # word in its own right.
    words = [w for w in re.split(r"[\s,.!?;:-]+", t.lower()) if w]
    if len(words) >= 2 and len(set(words)) == 1 and words[0] in NONSPEECH_PHRASES:
        return True
    return False


# Brevity alone is not evidence of noise: a duration+word-count guard (removed
# 2026-08-29) ate "Great." and "Thank you." live. Do not reintroduce it.
#
# no_speech_prob as a SECONDARY signal, only on segments of a token or two:
# short genuine utterances measured p<=0.223 ("Amen." 0.048), coughs p>=0.501.
# NOT safe as a global gate: scripture read through a room mic measured
# 0.53-0.65. Capped at two tokens it can only drop a suspicious fragment.
SHORT_NOISE_P = 0.45
SHORT_NOISE_UNITS = 2

# Khmer, Lao, Thai, Chinese and Japanese are written without spaces between
# words, so text.split() returns 1 for a whole sentence. Counting "words" that
# way let a 6-character cough artefact pass a 3-word test that a real Khmer
# sentence would also have failed.
_SPACELESS = re.compile(r"[ក-៿຀-໿฀-๿"
                        r"一-鿿぀-ヿ]")


def content_units(text):
    """Roughly how many words this is, in a script-aware way."""
    t = text.strip()
    if not t:
        return 0
    dense = _SPACELESS.findall(t)
    if len(dense) >= max(1, len(t) // 2):        # predominantly a spaceless script
        return max(1, len(dense) // 3)
    return len(t.split())


# ---------------------------------------------------------------- repetition guard

# Omnilingual's LLM decoder (the fine-tuned 300M cards and the 7B) sometimes
# turns a fragment under a second into 150-200+ characters of one syllable over
# and over, and the pipeline's own stop (a compression check every 250 steps)
# comes too late for a short clip. Speech runs at ~10-18 characters a second in
# every language served here; 30 a second, plus a little slack for a lone word
# on a very short clip, is past anything a person says. Used by services/omni-stt
# (every utterance) and the stack's Omnilingual engine; STT_MAX_CHARS_PER_S and
# STT_MAX_REPEATS tune both.
MAX_CHARS_PER_S = float(os.environ.get("STT_MAX_CHARS_PER_S", "30"))
# A unit (two characters up to a few words) said this many times in a row is
# the decoder looping, not a speaker: "alelouya" sung four times survives, a
# syllable sixty times does not. (Two characters at least, so "1000000" or a
# held "mmmmm" is not a loop; "aaaaaaaaaaaa" still is, as "aa" six times.)
MAX_REPEATS = int(os.environ.get("STT_MAX_REPEATS", "6"))
GUARD_SLACK_CHARS = 10
REPEAT_UNIT_MAX_CHARS = 40
_LOOPS = {}


def _loop_re(n):
    if n not in _LOOPS:
        # The shortest unit (2..40 characters, non-greedy) followed by n-1 more
        # copies of itself, anywhere in the text (re.search: the leftmost loop).
        _LOOPS[n] = re.compile(r"(.{2,%d}?)\1{%d,}" % (REPEAT_UNIT_MAX_CHARS, max(1, n - 1)), re.S)
    return _LOOPS[n]


def repetition_guard(text, audio_s, max_cps=None, max_repeats=None):
    """(text to send, what the guard did: None | "truncated" | "dropped").

    1. A loop (a unit repeated max_repeats times or more in a row) is cut back to
       the text before it plus one copy of the unit. Truncate, not drop: when
       the decoder loops after real words, the words before the loop are the
       good part of the utterance (and one copy of the unit may be what was
       said). Matched on the text with a trailing space, so the last word of a
       loop that ends the text counts as a copy.
    2. Then the rate: more than max_cps characters per audio second (+ slack)
       is dropped whole. Without a loop to cut at there is no telling which
       part is real, and an invented sentence on a cough is worse than none.
       A loop that WAS the whole over-long text (nothing before it) is dropped
       too, rather than sent as a lone syllable."""
    if not text:
        return text, None
    max_cps = MAX_CHARS_PER_S if max_cps is None else max_cps
    max_repeats = MAX_REPEATS if max_repeats is None else max_repeats
    limit = max_cps * max(0.0, audio_s) + GUARD_SLACK_CHARS
    action = None
    out = text
    if max_repeats > 1:
        m = _loop_re(max_repeats).search(text + " ")
        if m:
            prefix = text[:m.start()]
            out = (prefix + m.group(1)).strip()
            action = "truncated"
            if not prefix.strip() and len(text) > limit:
                return "", "dropped"
    if max_cps > 0 and len(out) > limit:
        return "", "dropped"
    return out, action
