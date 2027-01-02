#!/usr/bin/env python3
"""models.lock: the sha256 of every model file the stack may load, and what uses it.

A network volume cannot be mounted read-only, so a pod on a shared one treats it as data another pod may have
written. With STACK_UNTRUSTED_VOLUME=1 the start (scripts/untrusted-start.sh) loads nothing from it directly:

    python3 server/model_lock.py stage --volume /workspace --to /var/lib/stack    # what this configuration loads
    python3 server/model_lock.py stage --volume ... --to ... --sections gemma-w4  # named sections
    python3 server/model_lock.py stage --download --to ...      # from the network; a volume's right files first
    python3 server/model_lock.py fill --volume /workspace       # download what is missing or wrong, then check
    python3 server/model_lock.py verify --volume /workspace     # check only
    python3 server/model_lock.py revision google/gemma-...      # the locked revision of a repository

`stage` reads each locked file ONCE, hashing the bytes as it writes them to the container's own disk, and gives
the copy its name only when the hash is the locked one. The stack then loads the copy. So there is no moment
between the check and the load in which another pod can change a file: what was checked is what is loaded. Files
the lock does not name are never read, whatever they are called.

With --download (STACK_DOWNLOAD=1) no volume is needed. A file is fetched from $STACK_MODELS_URL/<sha256>, sent
"Authorization: Bearer $STACK_MODELS_TOKEN", else from the lock's own address, which never sees that token. What was
written is what is hashed, so a wrong or broken mirror can only cost time. Nothing here logs the token.

Exit status: 0 done; 3 a file is not the locked one; 4 a file is missing, or this configuration names a model the
lock does not; 5 anything else (no space, no volume). On 3, 4 and 5 the reason is also written to
$STACK_REFUSED_FILE when that is set.

models.lock (written by scripts/lock-models.py):

    [<section>] hf <repo> <revision> <directory, or "hub" for the Hugging Face cache layout>
    [<section>] url <name> - <directory>
    [<section>] built <name> - <directory>
    <sha256>  <bytes>  <file>  [<url>]

A `built` section's files are made from a pinned release by a fill (scripts/fill-volume.sh), which gives the same
bytes each time. Piper's voices are in voices.lock. Standard library only.
"""
import argparse
import concurrent.futures as cf
import hashlib
import http.client
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque, namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOCK = os.path.join(ROOT, "models.lock")
VOICES_LOCK = os.path.join(ROOT, "voices.lock")
CHUNK = 16 << 20
AHEAD = 4                    # chunks of one file read ahead of its hash (a network volume is faster so)
WORKERS = 8
VOICE_MAX = 256 << 20        # voices.lock has no sizes
MISMATCH, MISSING, OTHER = 3, 4, 5

Section = namedtuple("Section", "name kind ref revision dir files")
File = namedtuple("File", "section path sha256 size url")     # path: under the volume
WHISPER_REPOS = {"large-v3": "Systran/faster-whisper-large-v3"}


class Refused(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code


def hub_dir(repo, revision):
    return f"hf-cache/hub/models--{repo.replace('/', '--')}/snapshots/{revision}"


def _clean(path):
    """A relative path that stays where it is put, or ValueError."""
    parts = path.split("/")
    if path.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"models.lock: bad path {path!r}")
    return path


def read(path=LOCK):
    """{section name: Section}"""
    out, cur = {}, None
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            p = line.split()
            if not p or p[0].startswith("#"):
                continue
            if p[0].startswith("["):
                name, kind, ref, rev, where = p[0].strip("[]"), *p[1:]
                if kind not in ("hf", "url", "built") or name in out:
                    raise ValueError(f"{path}:{n}: bad section line")
                where = hub_dir(ref, rev) if where == "hub" else where
                cur = out[name] = Section(name, kind, ref, rev, _clean(where), [])
                continue
            if cur is None or len(p[0]) != 64 or len(p) not in (3, 4):
                raise ValueError(f"{path}:{n}: expected <sha256> <bytes> <file>")
            url = p[3] if len(p) == 4 else None
            if cur.kind == "hf":
                url = f"https://huggingface.co/{cur.ref}/resolve/{cur.revision}/{p[2]}"
            cur.files.append(File(cur.name, f"{cur.dir}/{_clean(p[2])}", p[0], int(p[1]), url))
    return out


def revision(repo, lock=None):
    """The locked revision of a Hugging Face repository; None when the lock does not have it."""
    for s in (lock or read()).values():
        if s.kind == "hf" and s.ref == repo:
            return s.revision
    return None


def sha256_of(repo, name, lock=None):
    """The locked sha256 of one file of a repository; None when the lock does not have it."""
    for s in (lock or read()).values():
        if s.kind == "hf" and s.ref == repo:
            for f in s.files:
                if f.path == f"{s.dir}/{name}":
                    return f.sha256
    return None


def voices(names):
    """voices.lock's files for these Piper voices, and the names it does not have."""
    import stack_config
    repo = rev = ""
    sums = {}
    with open(VOICES_LOCK, encoding="utf-8") as f:
        for line in f:
            p = line.split()
            if not p or p[0].startswith("#"):
                continue
            if p[0] == "repo":
                repo = p[1]
            elif p[0] == "revision":
                rev = p[1]
            else:
                sums[p[1]] = p[0]
    out, unknown = [], []
    for v in names:
        for ext in (".onnx", ".onnx.json"):
            if v + ext not in sums:
                unknown.append(v + ext)
                continue
            out.append(File("piper", f"voices/{v}{ext}", sums[v + ext], None,
                            f"https://huggingface.co/{repo}/resolve/{rev}/{stack_config.piper_path(v)}{ext}"))
    return out, unknown


# ---------------------------------------------------------------- what this configuration loads

def needed(lock, env=None):
    """(sections, Piper voices, problems): what scripts/run.sh's server and services load with this environment
    (LANGS, SRCS, EDITION, OMNI_LARGE, VOXCPM, ...; not the vLLM models, which start-llmmt.sh asks for by name).
    A problem is a model the configuration names and the lock does not have, at that revision."""
    import stack_config as c
    env = os.environ if env is None else env
    split = lambda v: [x.strip() for x in v.split(",") if x.strip()]  # noqa: E731
    table, _ = c.load()
    models, _ = c.load_models()
    langs, srcs = split(env.get("LANGS") or ",".join(table)), split(env.get("SRCS") or ",".join(table))
    ed = c.edition(env.get("EDITION"))
    want, problems, piper = [], [], []
    by_repo = {s.ref: s for s in lock.values() if s.kind == "hf"}

    def hf(repo, rev=None):
        s = by_repo.get(repo)
        if s is None or (rev is not None and rev != s.revision):
            problems.append(f"{repo} @ {rev or 'any revision'}")
        elif s.name not in want:
            want.append(s.name)

    def named(section, ref):
        s = lock.get(section)
        if s is None or s.ref != ref:
            problems.append(ref)
        elif section not in want:
            want.append(section)

    w = models["whisper"]
    hf(WHISPER_REPOS.get(w["model"], w["model"]), w["revision"])
    if w["multi_model"] and w["multi_model"] != w["model"]:
        hf(WHISPER_REPOS.get(w["multi_model"], w["multi_model"]), w["multi_revision"])
    hf(models["lid"]["repo"], models["lid"]["revision"])
    named("omnilingual", models["omnilingual"]["card"])
    if env.get("OMNI_LARGE") == "1":
        named("omnilingual-large", models["omnilingual_large"]["card"])
    if env.get("HYMT") != "0":
        hf(models["hymt"]["repo"], models["hymt"]["revision"])
    m = "madlad3b" if env.get("MADLAD") == "3b" else "madlad"
    named(m, f"{models[m]['repo']}@{models[m]['revision']}")
    reviews = c.load_reviews()
    for e in c.editions_of(ed):
        t = c.apply_edition(table, e, reviews)[0]
        off = c.EDITION_OFF[ed]
        for lang in langs:
            entry = t.get(lang, {})
            if entry.get("kokoro"):
                hf(models["kokoro"]["repo"], models["kokoro"]["revision"])
                s = by_repo.get(models["kokoro"]["repo"])
                voice = f"voices/{entry['kokoro'].split(':')[1]}.pt"
                if s and f"{s.dir}/{voice}" not in [f.path for f in s.files]:
                    problems.append(f"{s.ref} {voice}")
            for name in ("mms", "coqui"):
                if entry.get(name) and name not in off:
                    hf(entry[name])
            if entry.get("voxcpm") and env.get("VOXCPM", "1") == "1":
                hf(models["voxcpm"]["repo"], env.get("VOXCPM_REV") or models["voxcpm"]["revision"])
            if entry.get("piper") and entry["piper"] not in piper:
                piper.append(entry["piper"])
    if "ht" in langs and env.get("FATIMAN", "1") == "1":
        want.append("fatiman")
    live = env.get("LIVE_STT", "1") == "1"
    krama = env.get("KRAMA") or "auto"
    krama = krama == "1" or (krama == "auto" and ed != "commercial")
    if live and krama and "km" in langs + srcs:
        want += ["krama", "silero-onnx"]
    if live and env.get("FCLAO", "1") == "1" and "lo" in langs + srcs:
        want += [s for s in ("fclao", "silero-onnx") if s not in want]
    if env.get("NEMOTRON") == "1" and "en" in srcs:
        want.append("nemotron")
    return want, piper, problems


# What a start goes on without when the volume does not have it (never when it has another file in its place):
# its languages then use their next recogniser or translator. The Lao export needs a login to make
# (scripts/fill-volume.sh); Gemma is only ever an addition.
OPTIONAL = {"fclao", "nemotron", "gemma-w4", "gemma-fp8", "milmmt"}


# ---------------------------------------------------------------- reading, hashing, copying

def _pread(fd, offset, n):
    out = []
    while n > 0:
        b = os.pread(fd, n, offset)
        if not b:
            break
        out.append(b)
        offset += len(b)
        n -= len(b)
    return out[0] if len(out) == 1 else b"".join(out)


def checked(src, want, out, readers):
    """Read `src` once, to `out` (a file object, or None to only check), and compare. None when it is the locked
    file, else why not. Opened without blocking and looked at through its descriptor: a pipe, a device or a link to
    one, put there by another pod, is refused and not waited for."""
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except OSError as e:
        return f"cannot be read ({os.strerror(e.errno)})"
    ahead = deque()
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "is not a regular file"
        size = want.size if want.size is not None else st.st_size
        if st.st_size != size or size > (want.size or VOICE_MAX):
            return f"is {st.st_size} bytes" + (f", not {want.size}" if want.size is not None else "")
        h, pos, done = hashlib.sha256(), 0, 0
        while done < size:
            while pos < size and len(ahead) < AHEAD:
                n = min(CHUNK, size - pos)
                ahead.append((n, readers.submit(_pread, fd, pos, n)))
                pos += n
            n, fut = ahead.popleft()
            try:
                b = fut.result()
            except OSError as e:
                return f"cannot be read ({os.strerror(e.errno)})"
            if len(b) != n:
                return "changed while it was read"
            h.update(b)
            if out is not None:
                out.write(b)
            done += n
        return None if h.hexdigest() == want.sha256 else f"has sha256 {h.hexdigest()}"
    finally:
        cf.wait([fut for _, fut in ahead])        # nothing may still be reading when it closes
        os.close(fd)


def _run(files, job, workers=WORKERS):
    """job(file, readers) for each, the largest first; {file: result}."""
    files = sorted(files, key=lambda f: -(f.size or 0))
    with cf.ThreadPoolExecutor(workers * 2) as readers, cf.ThreadPoolExecutor(workers) as pool:
        futs = {f: pool.submit(job, f, readers) for f in files}
        return {f: fut.result() for f, fut in futs.items()}


def stage(files, volume, dest, workers=WORKERS):
    """Copy `files` to `dest` (this container's own disk) as they are checked: {file: why not} for the rest."""
    def job(f, readers):
        to = os.path.join(dest, f.path)
        # A copy from before a restart of this container: only this script writes here, but check it again.
        if os.path.isfile(to) and checked(to, f, None, readers) is None:
            return None
        os.makedirs(os.path.dirname(to), exist_ok=True)
        part = to + ".part"
        try:
            with open(part, "wb") as out:
                bad = checked(os.path.join(volume, f.path), f, out, readers)
            if bad is None:
                os.replace(part, to)
            return bad
        finally:
            if os.path.exists(part):
                os.unlink(part)
    return {f: bad for f, bad in _run(files, job, workers).items() if bad}


def verify(files, volume, workers=WORKERS):
    found = _run(files, lambda f, readers: checked(os.path.join(volume, f.path), f, None, readers), workers)
    return {f: bad for f, bad in found.items() if bad}


# ---------------------------------------------------------------- without a volume: from the network

RANGE = 128 << 20            # one request's part of a large file (few requests: Hugging Face counts them)
CONNECTIONS = 24
STALL_S = 20                 # no byte for this long, or to connect
SLOW = (60, 50_000)          # after 60 s, less than 50 kB/s is a stall too
MIRROR_TRIES, TRIES = 3, 8   # in a row, before the next source; before giving up when there is none
MIRROR_GIVE_UP = 40          # failures in a row, over all files: the mirror is down, or refuses the token
AGENT = {"User-Agent": "translation-open-stack"}       # some hosts refuse urllib's own
NOT_DOWNLOADED = "could not be downloaded"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would send the Authorization header on to wherever it is redirected."""
    def redirect_request(self, *args, **kw):
        return None


class Mirror:
    """$STACK_MODELS_URL: one address per file, by its sha256."""
    def __init__(self, url, token):
        u = urllib.parse.urlsplit(url)
        if not u.hostname or u.query or u.username or not (
                u.scheme == "https" or u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
            raise Refused(OTHER, "STACK_MODELS_URL must be an https address")
        if token and not (token.isascii() and token.isprintable() and " " not in token):
            raise Refused(OTHER, "STACK_MODELS_TOKEN is not a token")
        self.url, self._token = url.rstrip("/"), token
        self.opener = urllib.request.build_opener(_NoRedirect)
        self.failures, self.off, self.lock = 0, False, threading.Lock()

    def request(self, f):
        r = urllib.request.Request(f"{self.url}/{f.sha256}", headers=AGENT)
        if self._token:
            r.add_unredirected_header("Authorization", f"Bearer {self._token}")
        return r

    def result(self, ok):
        with self.lock:
            self.failures = 0 if ok else self.failures + 1
            if self.failures >= MIRROR_GIVE_UP and not self.off:
                self.off = True
                print("[models] the mirror does not answer as it should: using the other addresses", flush=True)


class _Gone(Exception):
    """Nowhere left to get this file from; str() is why."""


class _Fetch:
    """One file's download: its sources in order, shared by its ranges, so that one source given up on is given up
    on for all of them."""
    def __init__(self, f, mirror, count):
        self.f, self.count, self.stop = f, count, threading.Event()
        self.mirror, self.skip, self.used, self.why = mirror, set(), set(), "no address for it"

    def source(self):
        if self.mirror and "mirror" not in self.skip and not (self.mirror.off and self.f.url):
            return "mirror"
        if self.f.url and "origin" not in self.skip:
            return "origin"
        raise _Gone(self.why)

    def _read(self, where, fd, pos, end):
        """One request: write from `pos` on, yielding how far it is after each piece. end None: the whole file."""
        req = self.mirror.request(self.f) if where == "mirror" else urllib.request.Request(self.f.url, headers=AGENT)
        if pos or end != self.f.size:
            req.add_header("Range", f"bytes={pos}-" + ("" if end is None else str(end - 1)))
        ranged = req.has_header("Range")
        send = self.mirror.opener.open if where == "mirror" else urllib.request.urlopen
        with send(req, timeout=STALL_S) as r:
            at = r.headers.get("Content-Range", "") if r.status == 206 else "bytes 0-"
            if r.status not in (200, 206) or not at.startswith(f"bytes {pos}-") or (ranged and pos and r.status != 206):
                raise OSError("did not send the part asked for")
            length = r.headers.get("Content-Length")
            limit = end if end is not None else pos + int(length) if length else None
            if (limit or 0) > (end if end is not None else VOICE_MAX):
                raise OSError("is too large")
            buf, t0, start = memoryview(bytearray(1 << 20)), time.monotonic(), pos
            while limit is None or pos < limit:
                if self.stop.is_set():
                    raise _Gone(self.why)
                n = r.readinto(buf if limit is None else buf[:min(len(buf), limit - pos)])
                if not n:
                    if limit is None:
                        break
                    raise OSError("the connection ended early")
                if pos + n > (limit or VOICE_MAX):
                    raise OSError("is too large")
                done = 0
                while done < n:
                    done += os.pwrite(fd, buf[done:n], pos + done)
                pos += n
                self.count(n)
                yield pos
                dt = time.monotonic() - t0
                if dt > SLOW[0] and (pos - start) / dt < SLOW[1]:
                    raise OSError("is too slow")

    def part(self, fd, start, end):
        """Get [start, end), going on from where a broken connection stopped. Returns where it ended."""
        pos, tries = start, {"mirror": 0, "origin": 0}
        while not self.stop.is_set():
            where = self.source()
            self.used.add(where)
            if end is None and not tries[where]:
                pos = start                # the size is not known: never one source's beginning and another's end
            try:
                for pos in self._read(where, fd, pos, end):
                    tries[where] = 0       # it moves: count only failures in a row
                    if where == "mirror" and self.mirror.failures:
                        self.mirror.result(True)
                return pos
            except urllib.error.HTTPError as e:
                why, final, wait = f"HTTP {e.code}", e.code not in (408, 425, 429) and e.code < 500, e.headers.get("Retry-After")
                e.close()
            except (OSError, http.client.HTTPException, ValueError) as e:
                why, final, wait = str(getattr(e, "reason", e)) or type(e).__name__, False, None
            tries[where] += 1
            self.why = f"{'the mirror' if where == 'mirror' else urllib.parse.urlsplit(self.f.url).hostname}: {why}"
            if where == "mirror" and why != "HTTP 404":
                self.mirror.result(False)
            if final or tries[where] >= (MIRROR_TRIES if where == "mirror" and self.f.url else TRIES):
                self.skip.add(where)
                continue
            self.stop.wait(min(30, int(wait)) if wait and wait.isdigit() else min(30, 2 ** (tries[where] - 1)))
        raise _Gone(self.why)


def get(f, part, mirror, connections, count=lambda n: None):
    """Download a locked file to `part`, on this container's own disk, and hash what was written. None, or why not."""
    skip = set()
    while True:
        job = _Fetch(f, mirror, count)
        job.skip |= skip
        futs = []
        fd = os.open(part, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o644)
        try:
            ends = [None] if f.size is None else [min(p + RANGE, f.size) for p in range(0, f.size, RANGE)] or [0]
            starts = [0] + ends[:-1]
            futs = [connections.submit(job.part, fd, a, b) for a, b in zip(starts, ends)]
            h = hashlib.sha256()
            for a, fut in zip(starts, futs):
                end = fut.result()
                while a < end:
                    b = os.pread(fd, min(CHUNK, end - a), a)
                    if not b:
                        raise _Gone("the disk lost what was written")
                    h.update(b)
                    a += len(b)
            if h.hexdigest() == f.sha256:
                return None
            why = f"the bytes are not the locked ones (sha256 {h.hexdigest()})"
            if "mirror" in job.used and f.url and "origin" not in job.skip:
                print(f"[models] {f.path} from the mirror: {why}; trying its own address", flush=True)
                skip = {"mirror"}
                continue
            return f"{NOT_DOWNLOADED}: {why}"
        except _Gone as e:
            return f"{NOT_DOWNLOADED}: {e}"
        finally:
            job.stop.set()
            for fut in futs:
                fut.cancel()
            cf.wait(futs)                          # nothing may still be writing when it closes
            os.close(fd)


def stage_from_network(files, volume, dest, mirror, workers=WORKERS):
    """As stage(), but what the volume does not have right (or all, without one) is downloaded."""
    left = {}
    if volume and os.path.isdir(volume):
        left = stage(files, volume, dest, workers)
    else:
        left = {f: "missing" for f in files}
    for f, why in left.items():
        if why != "missing":
            print(f"[models] {f.path} on {volume} {why}: not used", flush=True)
    total, t0, got, lock = sum(f.size or 0 for f in left), time.monotonic(), [0], threading.Lock()

    def count(n):
        with lock:
            got[0] += n
    done = threading.Event()

    def progress():
        while not done.wait(15):
            print(f"[models] downloaded {got[0] / 1e9:.1f} of {total / 1e9:.1f} GB "
                  f"({got[0] / 1e6 / (time.monotonic() - t0):.0f} MB/s)", flush=True)

    with cf.ThreadPoolExecutor(CONNECTIONS) as connections:
        def job(f, readers):
            to = os.path.join(dest, f.path)
            if os.path.isfile(to) and checked(to, f, None, readers) is None:
                return None
            os.makedirs(os.path.dirname(to), exist_ok=True)
            part = to + ".part"
            try:
                why = get(f, part, mirror, connections, count)
                if why is None:
                    os.replace(part, to)
                return why
            finally:
                if os.path.exists(part):
                    os.unlink(part)
        threading.Thread(target=progress, daemon=True).start()
        try:
            return {f: why for f, why in _run(list(left), job, workers).items() if why}
        finally:
            done.set()


# ---------------------------------------------------------------- filling the volume

def _own_dir(volume, path):
    """Make path's directory on the volume, and refuse one that leads out of it through a link."""
    d = volume
    for part in os.path.dirname(path).split("/"):
        d = os.path.join(d, part)
        if os.path.islink(d):
            raise Refused(OTHER, f"{d} is a link: remove it, then fill again")
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
    return d


def download(f, volume, tries=4):
    """Fetch a locked file beside its place, and put it there only when it is the locked one."""
    d = _own_dir(volume, f.path)
    to = os.path.join(volume, f.path)
    part = os.path.join(d, f".{os.path.basename(f.path)}.{os.getpid()}.{threading.get_ident()}.part")
    why = ""
    for i in range(tries):
        try:
            h, n = hashlib.sha256(), 0
            fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            # No token is ever sent: every file here is public.
            with os.fdopen(fd, "wb") as out, urllib.request.urlopen(f.url, timeout=60) as r:
                for b in iter(lambda: r.read(4 << 20), b""):
                    h.update(b)
                    n += len(b)
                    out.write(b)
            if h.hexdigest() == f.sha256:
                os.replace(part, to)           # a link there (the hub cache's) is replaced, not followed
                return None
            why = f"downloaded {n} bytes with sha256 {h.hexdigest()}"
        except OSError as e:                    # URLError and HTTPError too
            why = f"download failed: {e}"
        finally:
            if os.path.lexists(part):
                os.unlink(part)
        time.sleep(0 if i == tries - 1 else 2 ** i)
    return why


def fill(files, volume, log=print):
    """Download what is missing or not the locked file. {file: why} for what is still wrong; built files are only
    checked (scripts/fill-volume.sh makes them)."""
    bad = verify(files, volume)
    get = {f for f in bad if f.url}
    if get:
        log(f"{len(get)} files to download, {sum(f.size or 0 for f in get) / 1e9:.1f} GB")
    still = {f: why for f, why in bad.items() if not f.url}

    def job(f, _):
        why = download(f, volume)
        log(f"  {'ok    ' if why is None else 'FAILED'} {f.path}" + (f": {why}" if why else ""))
        return why
    still.update({f: why for f, why in _run(get, job, 4).items() if why})
    return still


# ---------------------------------------------------------------- the command

def select(lock, a):
    """The files a command works on, by section or for this configuration, and the sections."""
    if a.sections:
        names, piper, problems = [s for s in a.sections.split(",") if s], [], []
        problems = [n for n in names if n not in lock]
    else:
        names, piper, problems = needed(lock)
    files, unknown = voices(piper)
    problems += unknown
    if problems:
        raise Refused(MISSING, "not in models.lock, so it cannot be checked: " + ", ".join(problems))
    for n in names:
        files += lock[n].files
    empty = [n for n in names if not lock[n].files]
    if [n for n in empty if n not in OPTIONAL]:
        raise Refused(MISSING, "models.lock has no checksums yet for: " + ", ".join(empty))
    return names, files


def report(bad, where):
    """Raise Refused for what is wrong; a wrong file before a missing one. Optional sections that are only
    missing (no file of theirs is another one) are returned instead, to go on without."""
    absent = lambda w: w == "missing" or w.startswith(NOT_DOWNLOADED)  # noqa: E731
    wrong = {f: w for f, w in bad.items() if not absent(w)}
    if wrong:
        raise Refused(MISMATCH, f"{len(wrong)} model file(s) on {where} are not the ones in models.lock: "
                      + "; ".join(f"{f.path} {w}" for f, w in sorted(wrong.items())[:5]))
    need = sorted(f.path for f in bad if f.section not in OPTIONAL)
    if need and where is None:
        raise Refused(MISSING, f"{len(need)} model file(s) {NOT_DOWNLOADED}: " + "; ".join(
            f"{f.path} ({w[len(NOT_DOWNLOADED) + 2:]})" for f, w in sorted(bad.items()) if f.path in need[:5]))
    if need:
        raise Refused(MISSING, f"{len(need)} model file(s) are missing on {where} (fill it: STACK_FILL=1): "
                      + ", ".join(need[:5]))
    return {f.section for f in bad}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("stage", "fill", "verify", "list", "revision", "dir"))
    ap.add_argument("item", nargs="?", help="revision: a repository; dir: a section")
    ap.add_argument("--volume")
    ap.add_argument("--to")
    ap.add_argument("--download", action="store_true", help="stage: get what the volume does not have")
    ap.add_argument("--sections", help="comma separated; default: what this environment's configuration loads")
    a = ap.parse_args(argv)
    sys.path.insert(0, HERE)
    try:
        lock = read()
        if a.cmd == "revision":
            print(revision(a.item, lock) or "")
            return 0
        if a.cmd == "dir":
            print(lock[a.item].dir)
            return 0
        names, files = select(lock, a)
        if a.cmd == "list":
            for n in names:
                print(f"{n:20} {sum(f.size for f in lock[n].files) / 1e9:7.2f} GB  {lock[n].ref} {lock[n].revision}")
            return 0
        token = os.environ.pop("STACK_MODELS_TOKEN", "")
        url = os.environ.get("STACK_MODELS_URL", "")
        mirror = Mirror(url, token) if a.download and url else None
        if not (a.download and a.cmd == "stage") and (not a.volume or not os.path.isdir(a.volume)):
            raise Refused(OTHER, f"no volume at {a.volume}")
        total, t0 = sum(f.size or 0 for f in files), time.time()
        print(f"[models] {a.cmd}: {len(files)} files, {total / 1e9:.1f} GB ({', '.join(names)}, Piper voices)"
              if not a.sections else f"[models] {a.cmd}: {len(files)} files, {total / 1e9:.1f} GB ({a.sections})", flush=True)
        if a.cmd == "stage":
            os.makedirs(a.to, exist_ok=True)
            have = sum(f.size or 0 for f in files if os.path.isfile(os.path.join(a.to, f.path)))
            st = os.statvfs(a.to)
            free = st.f_bavail * st.f_frsize
            if free < total - have + (1 << 30):
                raise Refused(OTHER, f"{a.to} has {free / 1e9:.0f} GB free; the models need {(total - have) / 1e9:.0f} GB "
                              "more: give the container a larger disk")
            bad = stage_from_network(files, a.volume, a.to, mirror) if a.download else stage(files, a.volume, a.to)
        elif a.cmd == "fill":
            bad = fill(files, a.volume, lambda s: print(f"[models] {s}", flush=True))
        else:
            bad = verify(files, a.volume)
        without = report(bad, None if a.download else a.volume)
        dt = max(time.time() - t0, 1e-3)
        print(f"[models] {a.cmd}: done in {dt:.0f} s ({total / 1e6 / dt:.0f} MB/s)", flush=True)
        for s in sorted(without):
            # Half a model is none: take away what was staged of it.
            if a.cmd == "stage":
                for f in lock[s].files:
                    if os.path.exists(os.path.join(a.to, f.path)):
                        os.unlink(os.path.join(a.to, f.path))
            why = next((w for f, w in bad.items() if f.section == s and w != "missing"), "is not on the volume")
            print(f"[models] WARNING: {s} {why}: going on without it", flush=True)
        return MISSING if a.sections and without else 0
    except Refused as e:
        code, why = e.code, str(e)
    except (OSError, ValueError) as e:
        code, why = OTHER, f"{type(e).__name__}: {e}"
    print(f"[models] ERROR: {why}", file=sys.stderr, flush=True)
    if os.environ.get("STACK_REFUSED_FILE"):
        with open(os.environ["STACK_REFUSED_FILE"], "w") as f:
            f.write(why + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
