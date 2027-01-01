#!/usr/bin/env python3
"""lowres-gpu: several hearing engines on one GPU, behind one port.

One Cloud Run service on one NVIDIA L4 hosts the low-resource languages' recognisers, each in its own process,
so that one L4 serves all of a church's low-resource languages until one of them is busy enough for its own
(README.md, "Splitting an engine out"). Which engines run is configuration only:

    ENGINES=omni,krama                  (the default: stock only, what a public image can run)
    ENGINES=omni,omni-church,krama      (an image on a base with the church-trained card: deploy.sh's default)

    omni         services/omni-stt/server.py   Omnilingual 300M, stock (omniASR_LLM_300M): Haitian Creole
                                               (/listen?langs=..., /speak, /mic)
    omni-church  services/omni-stt/server.py   the same server on the church-trained card (OMNI_CARD, default
                                               omniASR_LLM_300M_gc; private image only), /listen only
    krama        services/krama-stt/server.py  krama, batched on the GPU: live Khmer (/listen?lang=km)
    lao          services/lao-stt/server.py    FastConformer Lao, batched on the GPU (LAO_ENGINE=batch), stock weights
                                               with stock-fixed's decoding (/listen?lang=lo)
    lao-church   services/lao-stt/server.py    the same on the church-trained weights (church-b, with church-b-bp14's
                                               decoding; private image only), /listen?lang=lo for a "lao" claim
    fatiman      services/fatiman-tts/server.py  Fatiman-TTS-v2 (Pocket TTS), batched + CUDA graphs: a Haitian Creole
                                               voice (/speak), stock voices female6 and man2 only

Clients point here unchanged. A WebSocket is routed by what it asks for:

    /listen?lang=<code>       the engine that hears <code> (krama-stt's protocol: krama km, FastConformer lo)
    /speak                    the first engine in ENGINES that speaks: fatiman, or omni (its own voices)
    anything else             an Omnilingual variant, per connection (below)

The variant: a signed token's "omni" claim ("church" or "stock"), checked here with the same key the engines use
(STT_SIGNING_KEY; stack_auth.signed_claims). The managed server sets it from a church's church_models switch. A
token without the claim (the static tokens, a signed token from an issuer that doesn't say) gets
LOWRES_OMNI_DEFAULT (stock unless set: the setting that keeps a deployment that used to serve the church card
behind its own URL working). Nothing else picks it: not the URL, not a query, not an unsigned value. A claim
of anything but "church" is stock. A church claim on a service without omni-church gets stock; a connection
that should get stock on a service with only omni-church is closed 4403.

FastConformer Lao has the same two variants, picked the same way by the token's "lao" claim ("church": lao-church;
anything else, or no claim: lao, the stock weights). A church claim on a service without lao-church gets stock; a
connection that should get stock on a service with only lao-church is closed 4403. Both Lao engines together take at
most LOWRES_LAO_STREAMS (24) streams: past that a Lao socket is closed 4429 (full), as an engine closes it.

/listen with a lang= nobody here hears is closed 4400. Path, query, the Authorization header and the offered
subprotocols reach the engine unchanged, so each engine checks the token itself (the same secrets: STT_TOKEN,
STT_SIGNING_KEY, STT_TOKEN_NONPROFIT), and its close code and reason come back to the client as sent (4401,
4429, ...). Frames are relayed both ways as they arrive.

COLD START: the port opens at once, before any engine is up, and each engine is served as soon as IT is ready
(its own /health answers), not when every engine is. A request for an engine that is still loading is HELD
until it is ready (LOWRES_HOLD_S, 90 s; the clients' own waits are shorter: the managed server's 45 s, the
app's 40 s), then answered as if the engine had been up all along: Cloud Run held requests the same way while
the port was closed, so a client that waited for a cold service before waits the same way now, just not for
the engines it doesn't use. Past LOWRES_HOLD_S a held /health answers 503 "warming" and a held WebSocket is
closed 1013 (try again later); the clients fall back to their other hearer for both.

    GET /health                200 once every engine in ENGINES is ready and answers its own /health (held
                               while any is loading)
    GET /health?engine=krama   that engine only (also /health/krama, and /health?lang=km for the engine that
                               hears km): what a client of one engine should ask, so another engine's load
                               never delays it. ?wait=0: answer at once (503 "warming: krama" while loading).
    GET /info     the default engine's /info (what omni's clients read), plus "lowres": the engines, which are
                  ready (and when they came up), their own /info, live connections per engine, and the
                  container's GPU, CPU and memory use. Never held. /info?engine=<name> is that engine's own
                  /info, unchanged (held while it loads).
    GET /mic      omni's test page

Cloud Run's startup probe (a TCP check on the port) passes at once, so the instance takes requests from its
first second. If any engine exits, or is not ready within LOWRES_WAIT_S, the others are stopped and the
container exits non-zero; Cloud Run starts a new one.

LAZY ENGINES: LOWRES_AFTER names engines started only once every other engine is ready (default: none), so their
model loads never compete with the others' cold start. A request for one of them is held as for any loading engine.
fatiman is a voice the managed server only uses when the GPU is already awake (it never waits for it), so it can
come up last without anyone noticing (README "Cold start").

Per-engine settings: a variable named <ENGINE>__<NAME> (two underscores; omni-church is OMNI_CHURCH__) reaches
only that engine, as <NAME>: KRAMA__STT_MAX_CONNECTIONS=12 caps krama at 12 streams. Everything else in the
environment reaches every engine (the credentials, HF_HUB_OFFLINE, ...); an engine's own defaults (its card)
come between the two.

Adding an engine (README.md, "A third engine"): one entry in ENGINE_SPECS (its command, working directory, port,
and the lang= codes it hears), its files and models in the image (Dockerfile), and its name in ENGINES.

Environment: PORT (8080), ENGINES, LOWRES_AFTER, LOWRES_OMNI_DEFAULT (stock), LOWRES_WAIT_S (600: how long the engines may
take to come up), LOWRES_HOLD_S (90: how long a request waits for a loading engine), <ENGINE>_CMD /
<ENGINE>_DIR (override an engine's command and directory: tests and a laptop run), LOWRES_STACK_AUTH (the directory holding stack_auth.py, default /opt/stt).
"""
import asyncio
import json
import logging
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.request
from http import HTTPStatus
from urllib.parse import parse_qs, urlparse

AUTH_PROTOCOL = "omni-stt"          # omni's: picked when a browser offers it
CLOSE_BAD_REQUEST = 4400
CLOSE_FORBIDDEN = 4403              # omni-stt's code for a token this server will not serve
CLOSE_UPSTREAM = 1011               # the chosen engine refused the handshake or is gone
CLOSE_WARMING = 1013                # the chosen engine is still loading after LOWRES_HOLD_S: try again later
DEFAULT_HOLD_S = 90.0
MAX_FRAME_BYTES = 1 << 20           # each engine enforces its own (lower) limit

# The engines this image can run. port: the engine's own, on localhost. langs: the lang= codes of krama-stt's
# protocol it hears (None: an Omnilingual engine, which takes everything else). variant: which Omnilingual card.
# speak: it serves /speak. env: its own defaults, between the shared environment and its <ENGINE>__ variables.
# The commands are the image's paths (Dockerfile); <NAME>_CMD and <NAME>_DIR override them.
ENGINE_SPECS = {
    "omni": {"port": 8081, "cmd": ["python", "server.py"], "dir": "/opt/stt", "langs": None, "variant": "stock",
             "speak": True, "env": {"OMNI_CARD": "omniASR_LLM_300M"}},
    "omni-church": {"port": 8083, "cmd": ["python", "server.py"], "dir": "/opt/stt", "langs": None,
                    "variant": "church", "speak": False,
                    "env": {"OMNI_CARD": "omniASR_LLM_300M_gc", "STT_SERVE": "listen"}},
    "krama": {"port": 8082, "cmd": ["/opt/krama/venv/bin/python", "server.py"], "dir": "/opt/krama",
              "langs": ("km",)},
    # FastConformer Lao, both weights on the batched GPU engine. claim: the signed token's claim that picks the variant
    # where two engines hear one language. group: engines whose streams count together against LOWRES_<GROUP>_STREAMS.
    # The decoding settings are those of lao-stt's CPU revisions the managed server uses today: stock-fixed (stock
    # weights, penalty 1,3,14, greedy final) and church-b-bp14 (church-b, penalty 1,3,14, its default final).
    "lao": {"port": 8084, "cmd": ["/opt/lao/venv/bin/python", "server.py"], "dir": "/opt/lao", "langs": ("lo",),
            "variant": "stock", "claim": "lao", "group": "lao",
            "env": {"LAO_ENGINE": "batch", "MODEL_DIR": "/opt/models/fc-lao", "SILERO_PATH": "/opt/models/lao/silero_vad.onnx",
                    "LAO_BLANK_PENALTY": "1,3,14", "LAO_FINAL_BEAM": "0", "STT_MAX_CONNECTIONS": "24"}},
    "lao-church": {"port": 8085, "cmd": ["/opt/lao/venv/bin/python", "server.py"], "dir": "/opt/lao", "langs": ("lo",),
                   "variant": "church", "claim": "lao", "group": "lao",
                   "env": {"LAO_ENGINE": "batch", "MODEL_DIR": "/opt/models/fc-lao-church",
                           "SILERO_PATH": "/opt/models/lao/silero_vad.onnx", "LAO_BLANK_PENALTY": "1,3,14",
                           "STT_MAX_CONNECTIONS": "24"}},
    # Fatiman-TTS-v2: no lang= (it hears nothing), /speak only. Its own venv (Pocket TTS needs numpy 2, krama numpy
    # 1). 16 slots: the 2026-12-13 L4 measurement's capacity alone (RTF <= 0.49); TTS_MAX_CONNECTIONS caps the
    # sockets (past it 4429: the client's other voice speaks).
    "fatiman": {"port": 8086, "cmd": ["/opt/fatiman/venv/bin/python", "server.py"], "dir": "/opt/fatiman", "langs": (),
                "speak": True,
                "env": {"TTS_ENGINE": "batch", "TTS_SLOTS": "16", "TTS_MAX_CONNECTIONS": "16",
                        "TTS_VOICES": "female6,man2", "FATIMAN_DIR": "/opt/models/fatiman"}},
}
VARIANTS = ("stock", "church")
VARIANT_CLAIM = "omni"
GROUP_STREAMS = {"lao": 24}         # LOWRES_<GROUP>_STREAMS overrides
CLOSE_BUSY = 4429
AUDIENCES = ("omni-stt", "stack")    # the tokens omni-stt and krama-stt accept
TOKEN_PROTOCOL_PREFIX = "bearer."    # omni-stt's browser form of the token


def log(msg):
    print(f"[lowres] {msg}", flush=True)


# ---------------------------------------------------------------- configuration

def engines_from(env=None):
    """ENGINES -> the engine names, in order. Unknown or repeated names stop the start."""
    env = os.environ if env is None else env
    names = [n.strip().lower() for n in (env.get("ENGINES") or "omni,krama").replace("+", ",").split(",") if n.strip()]
    if not names:
        raise SystemExit("[lowres] ENGINES names no engine")
    bad = [n for n in names if n not in ENGINE_SPECS]
    if bad:
        raise SystemExit(f"[lowres] unknown engine(s) {','.join(bad)}; this image has {','.join(ENGINE_SPECS)}")
    if len(set(names)) != len(names):
        raise SystemExit("[lowres] ENGINES names an engine twice")
    variants = [ENGINE_SPECS[n].get("variant") for n in names if ENGINE_SPECS[n]["langs"] is None]
    if len(set(variants)) != len(variants):
        raise SystemExit("[lowres] two engines serve the same Omnilingual variant")
    claimed = {}
    for n in names:
        spec = ENGINE_SPECS[n]
        for lang in spec["langs"] or ():
            other = claimed.get(lang)
            if other and not (spec.get("claim") and ENGINE_SPECS[other].get("claim") == spec["claim"]
                              and ENGINE_SPECS[other].get("variant") != spec.get("variant")):
                raise SystemExit(f"[lowres] {lang} is heard by both {other} and {n}: run one")
            claimed.setdefault(lang, n)
    return names


def after_from(names, env=None):
    """LOWRES_AFTER -> the engines of `names` started only once the others are ready (never all of them)."""
    env = os.environ if env is None else env
    late = [n.strip().lower() for n in (env.get("LOWRES_AFTER") or "").replace("+", ",").split(",") if n.strip()]
    bad = [n for n in late if n not in names]
    if bad:
        raise SystemExit(f"[lowres] LOWRES_AFTER names {','.join(bad)}, not in ENGINES")
    if late and set(late) >= set(names):
        raise SystemExit("[lowres] LOWRES_AFTER names every engine: nothing would start first")
    return [n for n in names if n in late]


def lang_engine(lang, names, claims=None):
    """The engine for /listen?lang=<lang>: the one that hears it; where two variants do (lao, lao-church), the one
    the token's claim names ("church"), else stock, a church claim falling back to stock. (engine, None) or
    (None, (close code, reason)); (None, None): nobody here hears it."""
    hear = [n for n in names if lang in (ENGINE_SPECS[n]["langs"] or ())]
    if len(hear) <= 1 and not any(ENGINE_SPECS[n].get("claim") for n in hear):
        return (hear[0] if hear else None), None
    claim = ENGINE_SPECS[hear[0]].get("claim")
    want = "church" if claims and claims.get(claim) == "church" else "stock"
    by = {ENGINE_SPECS[n].get("variant", "stock"): n for n in hear}
    if want in by:
        return by[want], None
    if want == "church" and "stock" in by:
        return by["stock"], None
    return None, (CLOSE_FORBIDDEN, "this service serves church-trained models only")


def group_streams(group, env=None):
    env = os.environ if env is None else env
    try:
        v = int((env.get(f"LOWRES_{group.upper()}_STREAMS") or "").strip())
        return v if v > 0 else GROUP_STREAMS[group]
    except ValueError:
        return GROUP_STREAMS[group]


def default_engine(names, variant=None):
    """The engine for a request no lang= claims: the Omnilingual engine of `variant` (None: the first one), with
    a church request falling back to stock; the only engine when there is no Omnilingual one. None: refuse."""
    omni = [n for n in names if ENGINE_SPECS[n]["langs"] is None]
    if not omni:
        return names[0] if len(names) == 1 else None
    if variant is None:
        return omni[0]
    by = {ENGINE_SPECS[n].get("variant", "stock"): n for n in omni}
    if variant in by:
        return by[variant]
    return by.get("stock") if variant == "church" else None


def engine_env(name, env=None):
    """The environment one engine starts with: everything, minus every engine's <ENGINE>__ variables, then the
    engine's own defaults (ENGINE_SPECS env), then its <ENGINE>__ variables without the prefix, and PORT its own."""
    env = dict(os.environ if env is None else env)
    prefixes = tuple(prefix(n) for n in ENGINE_SPECS)
    out = {k: v for k, v in env.items() if not k.startswith(prefixes)}
    out.update(ENGINE_SPECS[name].get("env") or {})
    mine = prefix(name)
    out.update({k[len(mine):]: v for k, v in env.items() if k.startswith(mine) and len(k) > len(mine)})
    out["PORT"] = str(ENGINE_SPECS[name]["port"])
    return out


def prefix(name):
    """omni-church -> OMNI_CHURCH__"""
    return name.upper().replace("-", "_") + "__"


def engine_cmd(name, env=None):
    env = os.environ if env is None else env
    spec = ENGINE_SPECS[name]
    key = name.upper().replace("-", "_")
    cmd = env.get(f"{key}_CMD")
    return (shlex.split(cmd) if cmd else list(spec["cmd"])), env.get(f"{key}_DIR") or spec["dir"]


# ---------------------------------------------------------------- routing

def route(path, names, variant="stock", claims=None):
    """A request path (with its query), the connection's Omnilingual variant and its token's signed claims (the
    Lao variant) -> (engine, None) or (None, (close code, reason))."""
    url = urlparse(path)
    q = parse_qs(url.query, keep_blank_values=True)
    if url.path.rstrip("/") == "/listen" and "lang" in q:
        lang = (q["lang"][0] or "").strip().lower()
        n, why = lang_engine(lang, names, claims)
        if n or why:
            return n, why
        heard = sorted(lang for n in names for lang in (ENGINE_SPECS[n]["langs"] or ()))
        return None, (CLOSE_BAD_REQUEST,
                      f"no engine here hears lang={lang[:16]} (lang= takes {','.join(heard) or 'nothing'})")
    if url.path.rstrip("/") == "/speak":
        for n in names:
            if ENGINE_SPECS[n].get("speak"):
                return n, None
    d = default_engine(names, variant)
    if d is None:
        if any(ENGINE_SPECS[n]["langs"] is None for n in names):
            return None, (CLOSE_FORBIDDEN, "this service serves church-trained models only")
        return None, (CLOSE_BAD_REQUEST, "name a language: /listen?lang=<code>")
    return d, None


def health_target(path, names):
    """A /health request -> (engine name, or None for every engine, or "" for a request naming no engine here).
    /health?engine=<name>, /health/<name> and /health?lang=<code> (the engine that hears it) name one."""
    url = urlparse(path)
    q = parse_qs(url.query, keep_blank_values=True)
    rest = url.path[len("/health"):].strip("/")
    want = (rest or (q.get("engine") or [""])[0] or "").strip().lower()
    if want:
        return want if want in names else ""
    lang = ((q.get("lang") or [""])[0] or "").strip().lower()
    if lang:
        for n in names:
            if lang in (ENGINE_SPECS[n]["langs"] or ()):
                return n
        return ""
    return None


def hold_s(env=None):
    env = os.environ if env is None else env
    try:
        v = float((env.get("LOWRES_HOLD_S") or "").strip())
        return v if v >= 0 else DEFAULT_HOLD_S
    except ValueError:
        return DEFAULT_HOLD_S


def presented_token(headers, query):
    """omni-stt's order: the Authorization header, the bearer.<token> subprotocol, ?token= (deprecated)."""
    auth = (headers.get("Authorization", "") if headers is not None else "") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    for p in offered_protocols(headers):
        if p.startswith(TOKEN_PROTOCOL_PREFIX) and len(p) > len(TOKEN_PROTOCOL_PREFIX):
            return p[len(TOKEN_PROTOCOL_PREFIX):]
    return (query.get("token") or [""])[0]


def _stack_auth():
    for d in (os.environ.get("LOWRES_STACK_AUTH"), "/opt/stt",
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "server")):
        if d and os.path.isfile(os.path.join(d, "stack_auth.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            break
    import stack_auth
    return stack_auth


def default_variant(env=None):
    env = os.environ if env is None else env
    v = (env.get("LOWRES_OMNI_DEFAULT") or "stock").strip().lower()
    if v not in VARIANTS:
        raise SystemExit(f"[lowres] LOWRES_OMNI_DEFAULT must be stock or church, not {v[:16]!r}")
    return v


def signed_claims(headers, query, env=None):
    """A valid signed token's claims, or None (no key here, a static token, a bad signature: the engine judges)."""
    env = os.environ if env is None else env
    key = (env.get("STT_SIGNING_KEY") or "").strip()
    return _stack_auth().signed_claims(presented_token(headers, query), key, audience=AUDIENCES) if key else None


def variant_for(headers, query, env=None, claims=None):
    """(variant, why): a valid signed token's "omni" claim ("claim"; anything but "church" is stock), else
    LOWRES_OMNI_DEFAULT ("default"). The engine still checks the token: an invalid one is refused there."""
    env = os.environ if env is None else env
    if claims is None:
        claims = signed_claims(headers, query, env)
    if claims and VARIANT_CLAIM in claims:
        return ("church" if claims[VARIANT_CLAIM] == "church" else "stock"), "claim"
    return default_variant(env), "default"


def forward_headers(headers):
    """The handshake headers an engine needs: the token, and nothing else (Host, Sec-WebSocket-* and the rest
    belong to this hop)."""
    auth = headers.get("Authorization") if headers is not None else None
    return {"Authorization": auth} if auth else {}


def offered_protocols(headers):
    if headers is None:
        return []
    out = []
    for v in headers.get_all("Sec-WebSocket-Protocol"):
        out += [p.strip() for p in v.split(",") if p.strip()]
    return out


def select_subprotocol(connection, subprotocols):
    return AUTH_PROTOCOL if AUTH_PROTOCOL in subprotocols else None


def http_get(addr, path, headers=None, timeout=5.0):
    req = urllib.request.Request(f"http://{addr}{path}", headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8")


def http_ok(addr, path="/health", timeout=2.0):
    try:
        return http_get(addr, path, timeout=timeout)[0] == 200
    except Exception:
        return False


# ---------------------------------------------------------------- usage (for /info and benchmarks)

def _proc_cpu_s(pid):
    try:
        with open(f"/proc/{pid}/stat") as fh:
            f = fh.read().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def _proc_rss_mb(pid):
    try:
        with open(f"/proc/{pid}/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024)
    except (OSError, ValueError, IndexError):
        pass
    return None


def _children(pid):
    """Every descendant of pid (an engine's python may start helpers)."""
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        try:
            with open(f"/proc/{p}/task/{p}/children") as fh:
                kids = [int(x) for x in fh.read().split()]
        except (OSError, ValueError):
            kids = []
        out += kids
        todo += kids
    return out


def _container_mem_mb():
    for path in ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        try:
            with open(path) as fh:
                return round(int(fh.read().strip()) / 2**20)
        except (OSError, ValueError):
            continue
    return None


def gpu_usage():
    for exe in ("nvidia-smi", "/usr/local/nvidia/bin/nvidia-smi"):
        try:
            r = subprocess.run([exe, "--query-gpu=utilization.gpu,memory.used,memory.total",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
            if r.returncode == 0 and r.stdout.strip():
                g = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
                return {"gpu_util": int(g[0]), "gpu_mem_mb": int(g[1]), "gpu_mem_total_mb": int(g[2])}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue
    return {}


def usage(pids):
    """{engine: {cpu_s, rss_mb}} over each engine's process tree, the container's memory, the GPU's counters."""
    out = {"t": round(time.time(), 2), "cpus": os.cpu_count(), "engines": {}}
    total = 0.0
    for name, pid in pids.items():
        tree = [pid] + _children(pid)
        cpu = [c for c in (_proc_cpu_s(p) for p in tree) if c is not None]
        rss = [m for m in (_proc_rss_mb(p) for p in tree) if m is not None]
        out["engines"][name] = {"cpu_s": round(sum(cpu), 2), "rss_mb": sum(rss)}
        total += sum(cpu)
    out["cpu_s"] = round(total + (_proc_cpu_s("self") or 0.0), 2)
    mem = _container_mem_mb()
    if mem is not None:
        out["mem_mb"] = mem
    out.update(gpu_usage())
    return out


# ---------------------------------------------------------------- the router

class Router:
    def __init__(self, backends, pids=None, warming=False, hold=None):
        """backends: {engine name: "host:port"}, in ENGINES order. warming: the engines are still loading (main()
        marks each ready() as its /health first answers); otherwise they are taken as up. hold: seconds a request
        waits for a loading engine (LOWRES_HOLD_S)."""
        self.backends = dict(backends)
        self.names = list(backends)
        self.pids = pids or {}
        self.live = {n: 0 for n in self.names}
        self.default = default_engine(self.names)
        self.variants = {v: 0 for v in VARIANTS}
        self.caps = {g: group_streams(g) for g in {ENGINE_SPECS[n].get("group") for n in self.names} if g}
        self.mic = None
        self.hold = hold_s() if hold is None else hold
        self.t0 = time.time()
        self.up_s = {}
        self._ready = {n: asyncio.Event() for n in self.names}
        if not warming:
            for n in self.names:
                self.ready(n)

    def ready(self, name):
        """Engine `name` answers its /health: serve it from now on."""
        if not self._ready[name].is_set():
            self.up_s[name] = round(time.time() - self.t0, 1)
            self._ready[name].set()

    def is_ready(self, name):
        return self._ready[name].is_set()

    async def wait_ready(self, names, hold=None):
        """True once every engine in `names` is ready; False if that takes longer than `hold` seconds."""
        hold = self.hold if hold is None else hold
        pending = [n for n in names if not self._ready[n].is_set()]
        if not pending:
            return True
        if hold <= 0:
            return False
        try:
            await asyncio.wait_for(asyncio.gather(*(self._ready[n].wait() for n in pending)), hold)
            return True
        except asyncio.TimeoutError:
            return False

    def warming(self, names=None):
        return [n for n in (names or self.names) if not self._ready[n].is_set()]

    async def healthy(self, names=None):
        loop = asyncio.get_running_loop()
        names = names or self.names
        oks = await asyncio.gather(*(loop.run_in_executor(None, http_ok, self.backends[n]) for n in names))
        return all(oks)

    async def info(self, headers):
        loop = asyncio.get_running_loop()
        fwd = forward_headers(headers)

        async def one(name):
            try:
                _, body = await loop.run_in_executor(None, http_get, self.backends[name], "/info", fwd)
                return json.loads(body)
            except Exception as e:  # noqa: BLE001 (an engine that cannot answer is reported, not fatal)
                return {"error": type(e).__name__}

        up = [n for n in self.names if self.is_ready(n)]
        got = dict(zip(up, await asyncio.gather(*(one(n) for n in up))))
        infos = {n: got.get(n, {"warming": True}) for n in self.names}
        out = dict(infos.get(self.default) or {}) if self.default else {}
        out["lowres"] = {
            "service": "lowres-gpu", "engines": self.names, "default": self.default,
            "langs": {n: list(ENGINE_SPECS[n]["langs"] or ()) for n in self.names},
            "ready": {n: self.is_ready(n) for n in self.names}, "up_s": dict(self.up_s),
            "since_start_s": round(time.time() - self.t0, 1),
            "live": dict(self.live), "omni_connections_by_variant": dict(self.variants), "caps": dict(self.caps),
            "info": infos,
            "usage": await loop.run_in_executor(None, usage, self.pids)}
        return out

    async def http(self, connection, request):
        url = urlparse(request.path)
        path = url.path
        if path == "/health" or path.startswith("/health/"):
            which = health_target(request.path, self.names)
            if which == "":
                return connection.respond(HTTPStatus.NOT_FOUND, "no such engine here\n")
            names = [which] if which else self.names
            wait = (parse_qs(url.query).get("wait") or [""])[0].strip()
            if not await self.wait_ready(names, 0 if wait == "0" else None):
                return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, f"warming: {','.join(self.warming(names))}\n")
            if await self.healthy(names):
                return connection.respond(HTTPStatus.OK, "ok\n")
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "an engine is down\n")
        if path == "/info":
            want = (parse_qs(url.query).get("engine") or [""])[0]
            if want:
                if want not in self.backends:
                    return connection.respond(HTTPStatus.NOT_FOUND, f"no engine {want[:16]} here\n")
                if not await self.wait_ready([want]):
                    return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, f"warming: {want}\n")
                try:
                    status, body = await asyncio.get_running_loop().run_in_executor(
                        None, http_get, self.backends[want], "/info", forward_headers(request.headers))
                except Exception:
                    return connection.respond(HTTPStatus.BAD_GATEWAY, "the engine did not answer\n")
            else:
                status, body = HTTPStatus.OK, json.dumps(await self.info(request.headers)) + "\n"
            resp = connection.respond(status, body)
            resp.headers["Content-Type"] = "application/json"
            resp.headers["Cache-Control"] = "no-store"
            return resp
        if path == "/mic" and "omni" in self.backends:
            if self.mic is None and not await self.wait_ready(["omni"]):
                return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "warming: omni\n")
            if self.mic is None:
                try:
                    _, self.mic = await asyncio.get_running_loop().run_in_executor(
                        None, http_get, self.backends["omni"], "/mic")
                except Exception:
                    return connection.respond(HTTPStatus.BAD_GATEWAY, "no test page\n")
            resp = connection.respond(HTTPStatus.OK, self.mic)
            resp.headers["Content-Type"] = "text/html; charset=utf-8"
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return None

    async def handle(self, ws):
        import websockets
        url0 = urlparse(ws.request.path)
        claims = signed_claims(ws.request.headers, parse_qs(url0.query))
        variant, _ = variant_for(ws.request.headers, parse_qs(url0.query), claims=claims or {})
        which, why = route(ws.request.path, self.names, variant, claims)
        if which is None:
            await ws.close(code=why[0], reason=why[1][:120])
            return
        if ENGINE_SPECS[which]["langs"] is None:
            self.variants[ENGINE_SPECS[which].get("variant", "stock")] += 1
        group = ENGINE_SPECS[which].get("group")
        if group and sum(self.live[n] for n in self.names if ENGINE_SPECS[n].get("group") == group) >= self.caps[group]:
            await ws.close(code=CLOSE_BUSY, reason=f"the {group} engines are full")
            return
        url = f"ws://{self.backends[which]}{ws.request.path}"
        protos = offered_protocols(ws.request.headers)
        self.live[which] += 1
        try:
            # A loading engine: the socket waits (open, no hello yet) until it is ready, as it would have waited
            # for Cloud Run to open the port.
            if not await self.wait_ready([which]):
                await ws.close(code=CLOSE_WARMING, reason=f"the {which} engine is still loading")
                return
            try:
                up = await websockets.connect(url, additional_headers=forward_headers(ws.request.headers),
                                              subprotocols=protos or None, max_size=None,
                                              ping_interval=None, open_timeout=10, compression=None)
            except Exception as e:  # noqa: BLE001
                log(f"{which} refused the connection: {type(e).__name__}")
                await ws.close(code=CLOSE_UPSTREAM, reason=f"the {which} engine is unavailable")
                return
            async with up:
                await self._pipe(ws, up)
        finally:
            self.live[which] -= 1

    @staticmethod
    async def _pipe(client, up):
        """Relay both ways until either side closes; the engine's close code and reason reach the client, and
        the client's the engine."""
        from websockets.exceptions import ConnectionClosed

        async def copy(src, dst):
            try:
                async for m in src:
                    await dst.send(m)
            except ConnectionClosed:
                pass

        a = asyncio.create_task(copy(client, up))
        b = asyncio.create_task(copy(up, client))
        done, pending = await asyncio.wait({a, b}, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if b in done:
            code = up.close_code or CLOSE_UPSTREAM
            if code in (1005, 1006):
                code = 1000 if code == 1005 else CLOSE_UPSTREAM
            await client.close(code=code, reason=up.close_reason or "")
        else:
            code = client.close_code
            await up.close(code=code if code and code not in (1005, 1006) else 1000)


# ---------------------------------------------------------------- the supervisor

class Engines:
    """The engine processes: started together (their models load in parallel), each one's output prefixed."""

    def __init__(self, names, env=None):
        self.names = names
        self.env = os.environ if env is None else env
        self.procs = {}
        self.added = asyncio.Event()

    async def start(self, names=None):
        """Start `names` (default: every engine); a later call starts more (LOWRES_AFTER)."""
        for n in (self.names if names is None else names):
            cmd, cwd = engine_cmd(n, self.env)
            p = await asyncio.create_subprocess_exec(*cmd, cwd=cwd, env=engine_env(n, self.env),
                                                     stdout=asyncio.subprocess.PIPE,
                                                     stderr=asyncio.subprocess.STDOUT)
            self.procs[n] = p
            asyncio.ensure_future(self._echo(n, p))
            log(f"started {n} (pid {p.pid}) on :{ENGINE_SPECS[n]['port']}")
        self.added.set()

    @staticmethod
    async def _echo(name, p):
        while True:
            line = await p.stdout.readline()
            if not line:
                return
            sys.stdout.write(f"[{name}] {line.decode('utf-8', 'replace')}")
            sys.stdout.flush()

    def pids(self):
        return {n: p.pid for n, p in self.procs.items()}

    async def first_exit(self):
        """(name, exit code) of the first engine to exit, engines started later included."""
        while True:
            self.added.clear()
            waits = {asyncio.ensure_future(p.wait()): n for n, p in self.procs.items()}
            more = asyncio.ensure_future(self.added.wait())
            done, _ = await asyncio.wait(set(waits) | {more}, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t in waits:
                    for o in list(waits) + [more]:
                        if o is not t:
                            o.cancel()
                    return waits[t], t.result()
            for o in waits:
                o.cancel()

    async def stop(self):
        for p in self.procs.values():
            if p.returncode is None:
                try:
                    p.send_signal(signal.SIGTERM)
                except ProcessLookupError:
                    pass
        try:
            await asyncio.wait_for(asyncio.gather(*(p.wait() for p in self.procs.values())), 10)
        except asyncio.TimeoutError:
            for p in self.procs.values():
                if p.returncode is None:
                    p.kill()


def serve_options(router):
    """websockets.serve's options. open_timeout covers the whole opening handshake, process_request included: its
    default (10 s) would drop a /health held for a loading engine, and Cloud Run answers a dropped connection with
    its own 503 and REPLACES the instance (seen 2026-12-14: three cold starts in a row). So it outlasts the hold."""
    return {"max_size": MAX_FRAME_BYTES, "ping_interval": None, "process_request": router.http,
            "select_subprotocol": select_subprotocol, "compression": None, "open_timeout": router.hold + 30}


async def watch_up(router, names, exited, wait_s, t0):
    """Marks each engine ready as its own /health first answers (each opens its port only once its models are
    warm). Returns None when all are up, or (why, exit code) when an engine exits first or LOWRES_WAIT_S passes."""
    loop = asyncio.get_running_loop()
    while router.warming():
        if exited.done():
            n, code = exited.result()
            return f"{n} exited ({code}) {time.time() - t0:.0f} s after start, before it was up", code or 1
        if time.time() - t0 > wait_s:
            return f"not ready after {wait_s:.0f} s: {','.join(router.warming())}", 1
        for n in router.warming():
            if await loop.run_in_executor(None, http_ok, router.backends[n]):
                router.ready(n)
                log(f"{n} up {time.time() - t0:.1f} s after start: serving it")
        await asyncio.sleep(0.25)
    log(f"all up {time.time() - t0:.1f} s after start ({', '.join(f'{n} {router.up_s[n]} s' for n in names)})")
    return None


async def main():
    import websockets
    names = engines_from()
    late = after_from(names)
    default_variant()
    wait_s = float(os.environ.get("LOWRES_WAIT_S", "600"))
    t0 = time.time()
    engines = Engines(names)
    await engines.start([n for n in names if n not in late])
    router = Router({n: f"127.0.0.1:{ENGINE_SPECS[n]['port']}" for n in names}, engines.pids(), warming=True)
    router.t0 = t0
    exited = asyncio.ensure_future(engines.first_exit())
    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopping.set)

    # The port opens now, before any engine is up: Cloud Run's startup probe (TCP) passes at once, and each
    # engine is served as soon as it is ready; requests for one still loading are held (Router.wait_ready).
    port = int(os.environ.get("PORT", "8080"))
    # websockets logs a failed handler with its traceback, which may quote a message passing through.
    logging.disable(logging.CRITICAL)
    async with websockets.serve(router.handle, "0.0.0.0", port, **serve_options(router)):
        log(f"listening on :{port} {time.time() - t0:.1f} s after start; engines loading: {', '.join(names)}")
        watch = asyncio.ensure_future(watch_up(router, names, exited, wait_s, t0))
        if late:
            async def start_late():
                await router.wait_ready([n for n in names if n not in late], hold=wait_s)
                log(f"the others are up {time.time() - t0:.1f} s after start: starting {', '.join(late)}")
                await engines.start(late)
                router.pids.update(engines.pids())
            router.starter = asyncio.ensure_future(start_late())  # held: a bare task may be collected
        stop = asyncio.ensure_future(stopping.wait())
        done, _ = await asyncio.wait({watch, stop}, return_when=asyncio.FIRST_COMPLETED)
        if watch in done and watch.result() is not None:
            why, code = watch.result()
            log(why)
            stop.cancel()
            await engines.stop()
            raise SystemExit(code)
        if stop not in done:
            done, _ = await asyncio.wait({exited, stop}, return_when=asyncio.FIRST_COMPLETED)
        watch.cancel()
    if exited in done:
        n, code = exited.result()
        log(f"{n} exited ({code}) {time.time() - t0:.0f} s after start; stopping the others")
        await engines.stop()
        raise SystemExit(code or 1)
    await engines.stop()


if __name__ == "__main__":
    asyncio.run(main())
