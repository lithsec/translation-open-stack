# Test sentences for the app languages FLEURS doesn't have, from the public sets named in languages_extra.json, written
# like fetch.py's: OUT/<data>/<file>.wav (16 kHz mono float32) + set.json [{file, id, raw, norm, gender, speaker}].
# Downloads go to RAW/<code>/ and are treated as data only (nothing in them is run). Needs pyarrow for the parquet
# sources and ffmpeg on PATH to decode.
#   python3 -I fetch_extra.py languages_extra.json OUT N RAW [code ...]
# Selection is seeded, not "first in the file": candidates are ordered by sha256(SEED:id), one per speaker per round
# (so up to N distinct speakers), one recording per sentence, and kept only if 2-30 s long.
import hashlib, io, json, os, re, struct, subprocess, sys, tarfile, unicodedata, urllib.request, zipfile

LANGS, OUT, N, RAW = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
ONLY = set(sys.argv[5:])
SEED, MIN_S, MAX_S, SR = "hearall-2026-12", 2.0, 30.0, 16000
UA = {"User-Agent": "hearall-eval-fetch"}

def get(url, rng=None, timeout=300):
    h = dict(UA)
    if rng: h["Range"] = "bytes=%d-%d" % rng
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout)

def download(url, path):
    if os.path.exists(path): return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with get(url, timeout=1800) as r, open(path + ".part", "wb") as f:
        while b := r.read(1 << 20): f.write(b)
    os.replace(path + ".part", path)
    return path

class RangeFile(io.RawIOBase):
    """A seekable read-only view of a remote file over HTTP ranges, so zipfile can pull single members."""
    def __init__(self, url):
        self.url, self.pos = url, 0
        with get(url, (0, 0)) as r: self.size = int(r.headers["Content-Range"].split("/")[1])
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos
    def read(self, n=-1):
        if n < 0: n = self.size - self.pos
        n = min(n, self.size - self.pos)
        if n <= 0: return b""
        for _ in range(4):
            try:
                with get(self.url, (self.pos, self.pos + n - 1)) as r: b = r.read()
                break
            except Exception: pass
        else: raise IOError("range read failed: " + self.url)
        self.pos += len(b)
        return b
    def readinto(self, b):
        d = self.read(len(b)); b[:len(d)] = d; return len(d)

def to_wav(data):
    """Decode any audio bytes to 16 kHz mono float32 WAV; returns seconds."""
    pcm = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", str(SR), "-f", "f32le",
                          "pipe:1"], input=data, capture_output=True, check=True).stdout
    n = len(pcm) // 4
    hdr = b"RIFF" + struct.pack("<I", 4 + 26 + 12 + 8 + len(pcm)) + b"WAVE"
    hdr += b"fmt " + struct.pack("<IHHIIHHH", 18, 3, 1, SR, SR * 4, 4, 32, 0)
    hdr += b"fact" + struct.pack("<II", 4, n) + b"data" + struct.pack("<I", len(pcm))
    return pcm, hdr, n / SR

def clean(s):
    s = unicodedata.normalize("NFC", s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()

def norm(s):  # like FLEURS' normalised column: lower case, punctuation dropped
    return re.sub(r"\s+", " ", "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in s.lower())).strip()

def order(cands):
    """cands: dicts with id, speaker, text. Seeded order, one per speaker per round."""
    h = lambda x: hashlib.sha256(f"{SEED}:{x}".encode()).hexdigest()
    cands = sorted(cands, key=lambda c: h(c["id"]))
    rank, seen = {}, {}
    for c in cands:
        k = c.get("speaker") or c["id"]
        rank[c["id"]] = seen.get(k, 0); seen[k] = rank[c["id"]] + 1
    return sorted(cands, key=lambda c: (rank[c["id"]], h(c["id"])))

def take(cands, d, audio_of):
    got, texts = [], set()
    for c in order(cands):
        if len(got) >= N: break
        key = norm(c["text"])
        if not key or key in texts: continue
        try: pcm, hdr, secs = to_wav(audio_of(c))
        except Exception as e: print("  skip", c["id"], e, flush=True); continue
        if not MIN_S <= secs <= MAX_S: continue
        texts.add(key)
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", c["id"]) + ".wav"
        open(os.path.join(d, name), "wb").write(hdr + pcm)
        got.append({"file": name, "id": c["id"], "raw": c["text"], "norm": key, "gender": c.get("gender"),
                    "speaker": c.get("speaker"), "seconds": round(secs, 2)})
    return got

# ---- sources -------------------------------------------------------------------------------------------------------

def cmu_haitian(src, raw):
    base = src["url"].rstrip("/")
    txt = download(f"{base}/etc/txt.done.data", os.path.join(raw, "txt.done.data"))
    cands = []
    for line in open(txt, encoding="utf-8"):
        m = re.match(r'\(\s*(\S+)\s+"(.*)"\s*\)\s*$', line.strip())
        if not m: continue
        uid, text = m.group(1), clean(m.group(2))
        spk = uid.split("_")[0]
        region = spk[2:4].upper()  # gender + where the speaker grew up (cmu_haitian_speech/ReadMe)
        if region not in src["regions"]: continue
        cands.append({"id": uid, "speaker": spk, "text": text, "gender": {"M": "MALE", "F": "FEMALE"}[region[0]]})
    return cands, lambda c: get(f"{base}/wav/{c['id']}.wav").read()

def openslr_zip(src, raw):
    """Google crowd-sourced OpenSLR sets: one or more zips, a TSV of file id -> text (inside a zip or beside it)."""
    zips = {z: zipfile.ZipFile(RangeFile(u)) for z, u in src["zips"].items()}
    cands = []
    for z, zf in zips.items():
        names = {os.path.basename(n): n for n in zf.namelist()}
        if src.get("index_url"):
            lines = get(src["index_url"][z]).read().decode("utf-8").splitlines()
        else:
            lines = zf.read(names["line_index.tsv"]).decode("utf-8").splitlines()
        for l in lines:
            p = l.split("\t")
            if len(p) < 2 or p[0] + ".wav" not in names: continue
            uid = p[0]
            spk = "_".join(uid.split("_")[:2])  # e.g. euf_01208 / suf_01234
            cands.append({"id": uid, "speaker": spk, "text": clean(p[-1]), "zip": z, "member": names[uid + ".wav"],
                          "gender": "FEMALE" if uid[2] == "f" else "MALE" if uid[2] == "m" else None})
    return cands, lambda c: zips[c["zip"]].read(c["member"])

def openslr_targz(src, raw):
    """SLR30-style: a lines file "( id \"text\" )" and a tar.gz of wavs. Tar.gz can't be range-read, so download it."""
    lines = get(src["lines_url"]).read().decode("utf-8").splitlines()
    cands = []
    for l in lines:
        m = re.match(r'\(\s*(\S+)\s+"(.*)"\s*\)\s*$', l.strip())
        if m: cands.append({"id": m.group(1), "speaker": m.group(1).split("_")[1], "text": clean(m.group(2))})
    tgz = download(src["tar_url"], os.path.join(raw, os.path.basename(src["tar_url"])))
    wanted, audio = {c["id"] for c in cands}, {}
    with tarfile.open(tgz, "r:gz") as tf:
        for m in tf:
            b = os.path.basename(m.name)
            if m.isfile() and b.endswith(".wav") and b[:-4] in wanted: audio[b[:-4]] = tf.extractfile(m).read()
    return [c for c in cands if c["id"] in audio], lambda c: audio[c["id"]]

def hf_parquet(src, raw):
    import pyarrow.parquet as pq
    rows = []
    for u in src["files"]:
        t = pq.read_table(download(u, os.path.join(raw, u.split("/")[-1])))
        rows += t.to_pylist()
    f = src["fields"]
    cands, audio = [], {}
    for i, r in enumerate(rows):
        text = clean(r.get(f["text"]) or "")
        if not text or (src.get("reject") and re.search(src["reject"], r.get(f["text"]) or "")): continue
        if "max_cer" in src and float(r.get("cer") or 1) > src["max_cer"]: continue
        uid = str(r.get(f["id"]) if f.get("id") else f"{src['id_prefix']}{i:06d}")
        a = r[f["audio"]]
        audio[uid] = a["bytes"] if isinstance(a, dict) else a
        g = (r.get(f["gender"]) or "").upper() if f.get("gender") else ""
        cands.append({"id": uid, "speaker": str(r.get(f["speaker"])) if f.get("speaker") else None, "text": text,
                      "gender": {"MALE": "MALE", "FEMALE": "FEMALE", "M": "MALE", "F": "FEMALE"}.get(g)})
    return cands, lambda c: audio[c["id"]]

SOURCES = {"cmu_haitian": cmu_haitian, "openslr_zip": openslr_zip, "openslr_targz": openslr_targz,
           "hf_parquet": hf_parquet}

for l in json.load(open(LANGS))["languages"]:
    if ONLY and l["code"] not in ONLY: continue
    src = l.get("source")
    if not src or src.get("type") not in SOURCES: print(l["code"], "no fetchable source:", l.get("status")); continue
    d = os.path.join(OUT, l["data"])
    if os.path.exists(os.path.join(d, "set.json")): print(l["code"], "cached"); continue
    os.makedirs(d, exist_ok=True)
    cands, audio_of = SOURCES[src["type"]](src, os.path.join(RAW, l["code"]))
    print(l["code"], len(cands), "candidates", len({c.get("speaker") for c in cands}), "speakers", flush=True)
    got = take(cands, d, audio_of)
    json.dump(got, open(os.path.join(d, "set.json"), "w"), ensure_ascii=False, indent=1)
    print(l["code"], len(got), "kept,", len({g["speaker"] for g in got}), "speakers,",
          round(sum(g["seconds"] for g in got) / 60, 1), "min", flush=True)
