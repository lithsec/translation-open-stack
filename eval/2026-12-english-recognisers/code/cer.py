# Copied verbatim from eval/2026-12-hearing-all-languages/code/cer.py (PR #107, commit 1d51c1a) so this directory runs on its own.
# Character error rate against the FLEURS transcript: NFC, lower case, spaces and punctuation removed (so Khmer, Lao,
# Thai, Burmese, Chinese and Japanese, written without spaces between words, score like the rest).
import unicodedata
def norm(s):
    return "".join(c for c in unicodedata.normalize("NFC", s).lower() if not (c.isspace() or unicodedata.category(c)[0] in "PS"))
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
