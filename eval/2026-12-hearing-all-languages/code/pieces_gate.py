# The app's speech gate, ported line for line from RouteHearHub.gate()/finish() (lithos-translate, LithosSpike/
# RouteHearHub.swift): 100 ms chunks of 16 kHz PCM16 (AudioIO.chunkBytes = 3200); per chunk the RMS (Float); while the
# gate is shut the noise floor moves 5% toward the chunk's RMS (it starts at 0.01); a chunk is loud above
# max(0.012, floor * 2.5); the first loud chunk opens the gate with up to 3 preroll chunks before it; `end_quiet`
# quiet chunks in a row end the utterance (the app: 6, 0.6 s); 15 s (maxBytes = 15 * 32000) cuts it; under 0.3 s
# (minBytes = 3 * 3200) it is dropped unheard. Only full chunks are fed, as AudioIO sends. Times are the clip's audio
# clock: a chunk "arrives" at its end.
import numpy as np
CHUNK, MAX_BYTES, MIN_BYTES = 3200, 15 * 32000, 3 * 3200

def rms(pcm):
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / np.float32(32768)
    return np.float32(np.sqrt(np.float32((x * x).sum(dtype=np.float32)) / np.float32(len(x)))) if len(x) else np.float32(0)

def pieces(pcm, end_quiet=6, dropped=None):
    """Pieces the gate sends, in order: dict(a, b = byte range in the clip, start = utteranceStart, close = when the gate
    closed it (lastChunkAt), speech_start/speech_end = start of its first, end of its last loud chunk, why = "quiet" | "max"). Utterances too short to send go to `dropped` if given."""
    out, preroll, gate_open, quiet, floor = [], [], False, 0, np.float32(0.01)
    utt_a = utt_b = 0; start = first_loud = last_loud = 0.0

    def finish(at, why):
        nonlocal gate_open, quiet, utt_a, utt_b
        if utt_b - utt_a >= MIN_BYTES:
            out.append({"a": utt_a, "b": utt_b, "start": start, "speech_start": first_loud, "close": at, "speech_end": last_loud, "why": why})
        elif dropped is not None: dropped.append({"a": utt_a, "b": utt_b, "speech_end": last_loud})
        gate_open, quiet = False, 0; utt_a = utt_b = 0

    for off in range(0, len(pcm) - CHUNK + 1, CHUNK):
        at = (off + CHUNK) / 32000; r = rms(pcm[off: off + CHUNK])
        if not gate_open: floor = np.float32(floor * np.float32(0.95) + r * np.float32(0.05))
        loud = r > max(np.float32(0.012), floor * np.float32(2.5))
        if loud:
            if not gate_open:
                gate_open = True
                utt_a = preroll[0] if preroll else off; utt_b = off; preroll = []
                start = at - (utt_b - utt_a + CHUNK) / 32000; first_loud = at - CHUNK / 32000
            quiet = 0; utt_b = off + CHUNK; last_loud = at
        elif gate_open:
            utt_b = off + CHUNK; quiet += 1
            if quiet >= end_quiet: finish(at, "quiet")
        else:
            preroll.append(off)
            if len(preroll) > 3: preroll.pop(0)
        if utt_b - utt_a >= MAX_BYTES: finish(at, "max")
    if gate_open: finish(len(pcm) // CHUNK * CHUNK / 32000, "end")  # the clip ran out mid-utterance
    return out
