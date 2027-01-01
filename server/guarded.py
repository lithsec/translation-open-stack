"""The "guarded" commit policy for simultaneous rooms (?stream=1 with ?policy=guarded, or
LITHOS_STREAM_POLICY=guarded): "clause", but never inside a phrase. Off by default; English speech only, every other
language waits for the end of a sentence (rooms.py, room_flush).

A recogniser puts a full stop where the audio it has so far stops, so a stop counts only once the next word is heard.
A piece never ends on a word that needs the next one (the, of, to, and...). Otherwise it ends, from LEAST words on, at a
comma, or after some more words at a pause, or before a word that opens a clause.

Written by hand; nothing was trained.
"""
LEAST = 5               # words of a piece that does not end a sentence
PAUSE_S = 0.2           # between two words
PAUSE_WAITING = 6       # words that must wait before a pause is enough...
OPENS_WAITING = 8       # ...and before a word that opens a clause is

NEEDS_NEXT = frozenset(
    "a an the this that these those my your his her its our their and or but nor of in on at to for from with by as "
    "into upon than if when while because who which whose is are was were be been am have has had do does did will "
    "would shall should can could may might must not no very so more most every each some any all such i we you he she "
    "they it let about through between among over under".split())
OPENS = frozenset(
    "and but or that which who whom whose when where while because if so as for to in with by from through after "
    "before until unless although though then than".split())


def key(word):
    return word.strip(".,;:!?\"'”’“-—").lower()


def cut(words, spoken, committed, least, times=None):
    """How many of `words` (the turn so far) may be spoken now, or 0. The first `spoken` were; only the first
    `committed` are sure. `least`: words of a piece that ends a sentence. `times`: each word's (start, end) in
    seconds, or None for a word without."""
    at, kind = 0, 0                                     # the best place so far: a later one of the same kind is better
    for k in range(spoken + least, min(committed, len(words) - 1) + 1):       # the next word must have been heard
        last, following, n = words[k - 1], words[k], k - spoken
        if last[-1] in ".!?":
            here = 9
        elif n < LEAST:
            continue
        elif last[-1] in ",;:":
            here = 5
        elif key(last) in NEEDS_NEXT:
            continue
        else:
            here = key(following) in OPENS
            if times and times[k] and times[k - 1] and times[k][0] - times[k - 1][1] >= PAUSE_S:
                here += 2
        if here and here >= kind:
            at, kind = k, here
    waiting = committed - spoken
    if kind >= 5 or (kind >= 2 and waiting >= PAUSE_WAITING) or (kind and waiting >= OPENS_WAITING):
        return at
    return 0
