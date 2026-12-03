# Character error rate against the FLEURS transcript: NFC, lower case, spaces and punctuation removed (so Khmer, Lao,
# Thai, Burmese, Chinese and Japanese, written without spaces between words, score like the rest). Unicode format
# characters (category Cf: zero-width spaces U+200B, ZWNJ/ZWJ U+200C/U+200D, soft hyphens) are removed too (correction,
# 2026-12-03): FLEURS' Khmer references carry U+200B between words and recognisers rarely write them.
import unicodedata
def norm(s):
    return "".join(c for c in unicodedata.normalize("NFC", s).lower() if not (c.isspace() or unicodedata.category(c)[0] in "PS" or unicodedata.category(c) == "Cf"))
def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
def cer(pairs):
    e = n = 0
    for ref, hyp in pairs:
        r, h = norm(ref), norm(hyp); e += lev(r, h); n += len(r)
    return 100 * e / max(n, 1)
