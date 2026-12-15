#!/usr/bin/env python3
"""services/lowres-gpu/lowres.py: which engine a connection reaches (lang= to the engine that hears it, the rest to
the Omnilingual variant its signed token's "omni" claim names, else LOWRES_OMNI_DEFAULT), that nothing unsigned
picks the church-trained card, that the token, subprotocols and close codes pass through, /health only while every
engine is up, per-engine readiness (the port opens at once, a loading engine's requests are held, the others
served), /info, the per-engine environment, and the supervisor with stand-in engine processes. deploy.sh's dry run.

    python -m pytest tests/test_lowres_gpu.py

Needs websockets; no models, no GPU.
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import textwrap
import urllib.request
from http import HTTPStatus

import pytest
import shutil

import support

SVC = os.path.join(support.ROOT, "services", "lowres-gpu")
lowres = support.load("lowres_gpu", os.path.join(SVC, "lowres.py"))


def test_engines_from():
    assert lowres.engines_from({}) == ["omni", "krama"]
    assert lowres.engines_from({"ENGINES": "omni,omni-church,krama"}) == ["omni", "omni-church", "krama"]
    assert lowres.engines_from({"ENGINES": "krama"}) == ["krama"]
    assert lowres.engines_from({"ENGINES": " Omni + krama "}) == ["omni", "krama"]
    for bad in ("omni,lao2", "omni,omni", ","):
        with pytest.raises(SystemExit):
            lowres.engines_from({"ENGINES": bad})


ALL = ["omni", "omni-church", "krama"]


def test_route():
    both = ["omni", "krama"]
    assert lowres.route("/listen?lang=km&rate=16000", both) == ("krama", None)
    assert lowres.route("/listen/?lang=KM", both) == ("krama", None)
    assert lowres.route("/listen?langs=ht,en&transcribe=ht", both) == ("omni", None)
    assert lowres.route("/listen?langs=km", both) == ("omni", None)        # omni's own protocol stays omni's
    assert lowres.route("/speak?voice=coqui", both) == ("omni", None)
    assert lowres.route("/listen", both) == ("omni", None)
    who, why = lowres.route("/listen?lang=lo&rate=16000", both)
    assert who is None and why[0] == 4400 and "lang=lo" in why[1] and "km" in why[1]
    # krama alone: it is the default too (krama-stt's /listen with no query is Khmer).
    assert lowres.route("/listen", ["krama"]) == ("krama", None)
    assert lowres.route("/listen?lang=km", ["krama"]) == ("krama", None)
    assert lowres.route("/listen?lang=ht", ["krama"])[0] is None
    # omni alone: lang= is nobody's.
    assert lowres.route("/listen?lang=km", ["omni"])[0] is None
    assert lowres.route("/listen?langs=ht", ["omni"]) == ("omni", None)


def test_speak_goes_to_fatiman():
    names = ["krama", "lao", "lao-church", "fatiman"]
    assert lowres.engines_from({"ENGINES": ",".join(names)}) == names
    assert lowres.route("/speak", names) == ("fatiman", None)
    assert lowres.route("/speak?voice=man2", names) == ("fatiman", None)
    assert lowres.route("/listen?lang=km", names) == ("krama", None)
    assert lowres.route("/listen?lang=lo", names) == ("lao", None)
    # fatiman hears nothing: a /listen without lang= is not its.
    assert lowres.route("/listen", names)[0] is None
    assert lowres.route("/listen?lang=ht", names)[0] is None
    # The first engine in ENGINES that speaks takes /speak.
    assert lowres.route("/speak", ["fatiman", "omni"]) == ("fatiman", None)
    assert lowres.route("/speak", ["omni", "fatiman"]) == ("omni", None)
    assert lowres.health_target("/health?engine=fatiman", names) == "fatiman"
    env = lowres.engine_env("fatiman", {"FATIMAN__TTS_SLOTS": "8", "KRAMA__X": "1", "STT_TOKEN": "t"})
    assert env["TTS_SLOTS"] == "8" and env["TTS_ENGINE"] == "batch" and env["TTS_VOICES"] == "female6,man2"
    assert env["PORT"] == "8086" and env["STT_TOKEN"] == "t" and "X" not in env


def test_after_from():
    names = ["krama", "lao", "fatiman"]
    assert lowres.after_from(names, {}) == []
    assert lowres.after_from(names, {"LOWRES_AFTER": "fatiman"}) == ["fatiman"]
    assert lowres.after_from(names, {"LOWRES_AFTER": " Fatiman, lao "}) == ["lao", "fatiman"]
    for bad in ("omni", "krama,lao,fatiman"):
        with pytest.raises(SystemExit):
            lowres.after_from(names, {"LOWRES_AFTER": bad})


def test_route_by_variant():
    assert lowres.route("/listen?langs=ht&transcribe=ht", ALL, "stock") == ("omni", None)
    assert lowres.route("/listen?langs=ht&transcribe=ht", ALL, "church") == ("omni-church", None)
    assert lowres.route("/listen?lang=km", ALL, "church") == ("krama", None)       # krama has one variant
    assert lowres.route("/speak", ALL, "church") == ("omni", None)                 # the voices load in omni only
    # A church connection on a stock-only service gets stock; a stock one on a church-only service is refused.
    assert lowres.route("/listen?langs=ht", ["omni", "krama"], "church") == ("omni", None)
    who, why = lowres.route("/listen?langs=ht", ["omni-church", "krama"], "stock")
    assert who is None and why[0] == 4403


def _tok(key, **extra):
    import stack_auth
    return stack_auth.sign(key, "lithos:org-1", 600, aud="omni-stt", extra=extra)


def test_variant_comes_only_from_a_signed_claim():
    from websockets.datastructures import Headers
    env = {"STT_SIGNING_KEY": "k1", "STT_TOKEN": "static"}
    v = lambda headers, query=None, e=env: lowres.variant_for(Headers(headers), query or {}, e)
    assert v([("Authorization", "Bearer " + _tok("k1", omni="church"))]) == ("church", "claim")
    assert v([("Authorization", "Bearer " + _tok("k1", omni="stock"))]) == ("stock", "claim")
    assert v([("Authorization", "Bearer " + _tok("k1", omni="CHURCH"))]) == ("stock", "claim")   # only "church"
    assert v([("Authorization", "Bearer " + _tok("k1"))]) == ("stock", "default")
    assert v([("Sec-WebSocket-Protocol", "omni-stt, bearer." + _tok("k1", omni="church"))]) == ("church", "claim")
    assert v([], {"token": [_tok("k1", omni="church")]}) == ("church", "claim")
    # Signed with another key, expired, or not signed at all: never church.
    assert v([("Authorization", "Bearer " + _tok("other", omni="church"))]) == ("stock", "default")
    import stack_auth
    old = stack_auth.sign("k1", "x", 60, now=1000, aud="omni-stt", extra={"omni": "church"})
    assert v([("Authorization", "Bearer " + old)]) == ("stock", "default")
    assert v([("Authorization", "Bearer static")]) == ("stock", "default")
    assert v([("Authorization", "Bearer static")], {"omni": ["church"], "variant": ["church"]}) == ("stock", "default")
    payload = _tok("k1", omni="stock").split(".")[0]
    forged = _tok("k1", omni="church").split(".")[1]
    assert v([("Authorization", f"Bearer {payload}.{forged}")]) == ("stock", "default")
    # A report token (aud "report") is not a connection token.
    rep = stack_auth.sign("k1", "pod:1", 600, aud="report", extra={"omni": "church"})
    assert v([("Authorization", "Bearer " + rep)]) == ("stock", "default")
    # The deployment's default serves tokens without the claim; a claim still wins.
    church_env = dict(env, LOWRES_OMNI_DEFAULT="church")
    assert v([("Authorization", "Bearer static")], e=church_env) == ("church", "default")
    assert v([("Authorization", "Bearer " + _tok("k1", omni="stock"))], e=church_env) == ("stock", "claim")
    with pytest.raises(SystemExit):
        lowres.default_variant({"LOWRES_OMNI_DEFAULT": "gc"})


def test_a_third_engine_is_one_entry(monkeypatch):
    specs = dict(lowres.ENGINE_SPECS, lao={"port": 8084, "cmd": ["python", "server.py"], "dir": "/opt/lao",
                                           "langs": ("lo",)})
    monkeypatch.setattr(lowres, "ENGINE_SPECS", specs)
    names = lowres.engines_from({"ENGINES": "omni,omni-church,krama,lao"})
    assert lowres.route("/listen?lang=lo&rate=16000", names) == ("lao", None)
    assert lowres.route("/listen?lang=km", names) == ("krama", None)
    assert lowres.route("/listen?langs=ht", names, "church") == ("omni-church", None)
    # Two engines that hear one language would make routing a guess: refused.
    monkeypatch.setattr(lowres, "ENGINE_SPECS", dict(specs, lao=dict(specs["lao"], langs=("lo", "km"))))
    with pytest.raises(SystemExit):
        lowres.engines_from({"ENGINES": "omni,krama,lao"})


def test_lao_sockets_pick_their_weights_and_share_one_cap(monkeypatch):
    """Through the router: the signed claim reaches lao-church, everything else lao; past LOWRES_LAO_STREAMS Lao
    sockets (both engines together) a new one is closed 4429 while krama still opens."""
    import websockets
    monkeypatch.setenv("STT_SIGNING_KEY", "k1")
    monkeypatch.setenv("LOWRES_LAO_STREAMS", "2")

    async def go():
        seen = []
        engines = {n: await _engine(n, seen) for n in ("krama", "lao", "lao-church")}
        r = lowres.Router({n: f"127.0.0.1:{_port(e)}" for n, e in engines.items()})
        front = await websockets.serve(r.handle, "127.0.0.1", 0, **lowres.serve_options(r))
        base = f"ws://127.0.0.1:{_port(front)}"
        church = {"Authorization": "Bearer " + _tok("k1", lao="church")}
        try:
            a = await websockets.connect(f"{base}/listen?lang=lo", additional_headers=church)
            assert json.loads(await a.recv())["service"] == "lao-church"
            b = await websockets.connect(f"{base}/listen?lang=lo", additional_headers={"Authorization": "Bearer static"})
            assert json.loads(await b.recv())["service"] == "lao"
            c = await websockets.connect(f"{base}/listen?lang=lo", additional_headers=church)
            with pytest.raises(websockets.exceptions.ConnectionClosed):
                await c.recv()
            assert c.close_code == 4429
            k = await websockets.connect(f"{base}/listen?lang=km")
            assert json.loads(await k.recv())["service"] == "krama"
            for w in (a, b, k):
                await w.close()
        finally:
            front.close()
            for e in engines.values():
                e.close()

    asyncio.run(go())


def test_lao_variants_by_the_signed_claim(monkeypatch):
    """Both Lao weights hear lo: the token's signed "lao" claim picks church-b, anything else the stock weights."""
    from websockets.datastructures import Headers
    names = lowres.engines_from({"ENGINES": "krama,lao,lao-church"})
    r = lambda claims=None, n=names: lowres.route("/listen?lang=lo&rate=16000", n, "stock", claims)
    assert r() == ("lao", None)
    assert r({"lao": "church"}) == ("lao-church", None)
    assert r({"lao": "stock"}) == ("lao", None) and r({"omni": "church"}) == ("lao", None)
    assert lowres.route("/listen?lang=km", names, "stock", {"lao": "church"}) == ("krama", None)
    # A church claim on a service without lao-church: stock. Stock on a service with only lao-church: refused.
    assert r({"lao": "church"}, lowres.engines_from({"ENGINES": "krama,lao"})) == ("lao", None)
    only = lowres.engines_from({"ENGINES": "lao-church"})
    assert r(n=only)[1][0] == lowres.CLOSE_FORBIDDEN and r({"lao": "church"}, only) == ("lao-church", None)
    # The claim comes from a valid signature only.
    env = {"STT_SIGNING_KEY": "k1"}
    good = lowres.signed_claims(Headers([("Authorization", "Bearer " + _tok("k1", lao="church"))]), {}, env)
    assert good and good["lao"] == "church"
    assert lowres.signed_claims(Headers([("Authorization", "Bearer " + _tok("k2", lao="church"))]), {}, env) is None
    assert lowres.group_streams("lao", {}) == 24 and lowres.group_streams("lao", {"LOWRES_LAO_STREAMS": "6"}) == 6
    assert lowres.group_streams("lao", {"LOWRES_LAO_STREAMS": "x"}) == 24


def test_engine_env():
    env = {"STT_TOKEN": "t", "KRAMA__STT_MAX_CONNECTIONS": "12", "OMNI__STT_MAX_CONNECTIONS": "6",
           "OMNI_CHURCH__OMNI_CARD": "omniASR_LLM_300M_mine", "OMNI_CARD": "ignored", "PORT": "8080"}
    k = lowres.engine_env("krama", env)
    o = lowres.engine_env("omni", env)
    c = lowres.engine_env("omni-church", env)
    assert k["STT_MAX_CONNECTIONS"] == "12" and k["STT_TOKEN"] == "t" and k["PORT"] == "8082"
    assert not any("__" in x for x in k)
    assert o["STT_MAX_CONNECTIONS"] == "6" and o["PORT"] == "8081" and o["OMNI_CARD"] == "omniASR_LLM_300M"
    assert "STT_SERVE" not in o
    assert c["OMNI_CARD"] == "omniASR_LLM_300M_mine" and c["STT_SERVE"] == "listen" and c["PORT"] == "8083"
    assert "STT_MAX_CONNECTIONS" not in c and c["STT_TOKEN"] == "t"


def test_forward_headers_carry_only_the_token():
    from websockets.datastructures import Headers
    h = Headers([("Authorization", "Bearer abc"), ("Host", "x"), ("Cookie", "c")])
    assert lowres.forward_headers(h) == {"Authorization": "Bearer abc"}
    assert lowres.offered_protocols(Headers([("Sec-WebSocket-Protocol", "omni-stt, bearer.tok")])) == \
        ["omni-stt", "bearer.tok"]


# ---------------------------------------------------------------- the router with stand-in engines

async def _engine(name, seen, close_with=None, healthy=True):
    import websockets

    async def handle(ws):
        seen.append({"name": name, "path": ws.request.path, "auth": ws.request.headers.get("Authorization"),
                     "proto": ws.subprotocol})
        if close_with:
            await ws.close(code=close_with[0], reason=close_with[1])
            return
        await ws.send(json.dumps({"type": "hello", "service": name}))
        async for m in ws:
            await ws.send(m)

    def http(connection, request):
        if request.path == "/health":
            return connection.respond(HTTPStatus.OK if healthy else HTTPStatus.SERVICE_UNAVAILABLE, "ok\n")
        if request.path == "/info":
            return connection.respond(HTTPStatus.OK, json.dumps({"service": name, "auth": request.headers.get("Authorization")}))
        return None

    return await websockets.serve(handle, "127.0.0.1", 0, process_request=http,
                                  select_subprotocol=lowres.select_subprotocol)


def _port(server):
    return server.sockets[0].getsockname()[1]


async def _with_router(fn, close_krama=None, krama_healthy=True, warming=False, hold=None):
    import websockets
    seen = []
    o = await _engine("omni", seen)
    c = await _engine("omni-church", seen)
    k = await _engine("krama", seen, close_krama, krama_healthy)
    r = lowres.Router({"omni": f"127.0.0.1:{_port(o)}", "omni-church": f"127.0.0.1:{_port(c)}",
                       "krama": f"127.0.0.1:{_port(k)}"}, warming=warming, hold=hold)
    front = await websockets.serve(r.handle, "127.0.0.1", 0, **dict(lowres.serve_options(r), max_size=None))
    try:
        await fn(f"127.0.0.1:{_port(front)}", seen, r)
    finally:
        front.close()
        o.close()
        c.close()
        k.close()


def _get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_routes_and_passes_everything_through():
    import websockets

    async def go(addr, seen, r):
        async with websockets.connect(f"ws://{addr}/listen?lang=km&rate=16000",
                                      additional_headers={"Authorization": "Bearer tok"}) as ws:
            assert json.loads(await ws.recv())["service"] == "krama"
            assert r.live == {"omni": 0, "omni-church": 0, "krama": 1}
            await ws.send(b"\x01\x02")
            assert await ws.recv() == b"\x01\x02"
        async with websockets.connect(f"ws://{addr}/listen?langs=ht,en&transcribe=ht",
                                      subprotocols=["omni-stt", "bearer.tok2"]) as ws:
            assert json.loads(await ws.recv())["service"] == "omni"
            assert ws.subprotocol == "omni-stt"
        assert seen[0] == {"name": "krama", "path": "/listen?lang=km&rate=16000", "auth": "Bearer tok", "proto": None}
        assert seen[1]["name"] == "omni" and seen[1]["path"] == "/listen?langs=ht,en&transcribe=ht"
        assert seen[1]["proto"] == "omni-stt"
        await asyncio.sleep(0.05)
        assert r.live == {"omni": 0, "omni-church": 0, "krama": 0}

    asyncio.run(_with_router(go))


def test_church_claim_reaches_the_church_engine(monkeypatch):
    import websockets
    monkeypatch.setenv("STT_SIGNING_KEY", "k1")
    monkeypatch.delenv("LOWRES_OMNI_DEFAULT", raising=False)

    async def go(addr, seen, r):
        for tok, want in ((_tok("k1", omni="church"), "omni-church"), (_tok("k1"), "omni"),
                          ("static", "omni"), (_tok("k2", omni="church"), "omni")):
            async with websockets.connect(f"ws://{addr}/listen?langs=ht&transcribe=ht",
                                          additional_headers={"Authorization": f"Bearer {tok}"}) as ws:
                assert json.loads(await ws.recv())["service"] == want, tok
        assert r.variants == {"stock": 3, "church": 1}

    asyncio.run(_with_router(go))


def test_unheard_lang_is_4400_and_engine_close_codes_come_back():
    import websockets

    async def go(addr, seen, r):
        async with websockets.connect(f"ws://{addr}/listen?lang=lo") as ws:
            with pytest.raises(websockets.ConnectionClosed):
                await ws.recv()
            assert ws.close_code == 4400 and "lang=lo" in ws.close_reason
        async with websockets.connect(f"ws://{addr}/listen?lang=km") as ws:
            with pytest.raises(websockets.ConnectionClosed):
                await ws.recv()
            assert (ws.close_code, ws.close_reason) == (4429, "this instance is full")
        assert [s["name"] for s in seen] == ["krama"]

    asyncio.run(_with_router(go, close_krama=(4429, "this instance is full")))


def test_health_needs_every_engine_and_info_merges():
    async def go(addr, seen, r):
        loop = asyncio.get_running_loop()
        status, _ = await loop.run_in_executor(None, _get, f"http://{addr}/health")
        assert status == 503
        status, body = await loop.run_in_executor(None, _get, f"http://{addr}/info", {"Authorization": "Bearer t"})
        info = json.loads(body)
        assert status == 200 and info["service"] == "omni" and info["auth"] == "Bearer t"   # omni's, as clients read it
        lr = info["lowres"]
        assert lr["engines"] == ["omni", "omni-church", "krama"] and lr["langs"]["krama"] == ["km"]
        assert lr["info"]["krama"]["service"] == "krama" and "usage" in lr
        status, body = await loop.run_in_executor(None, _get, f"http://{addr}/info?engine=krama")
        assert status == 200 and json.loads(body)["service"] == "krama"
        status, _ = await loop.run_in_executor(None, _get, f"http://{addr}/info?engine=lao")
        assert status == 404

    asyncio.run(_with_router(go, krama_healthy=False))


def test_a_held_request_outlives_the_handshake_timeout():
    """websockets' open_timeout covers process_request: shorter than the hold, it dropped held /health requests and
    Cloud Run replaced the instance for each (2026-12-14). Here: a 0.5 s handshake timeout must not cut a probe
    held 1.5 s when the router's options are used."""
    import websockets
    r = lowres.Router({"krama": "127.0.0.1:1"}, warming=True, hold=1.0)
    assert lowres.serve_options(r)["open_timeout"] > r.hold
    assert lowres.serve_options(lowres.Router({"krama": "127.0.0.1:1"}, hold=90))["open_timeout"] > 90

    async def held(open_timeout):
        k = await _engine("krama", [])
        r = lowres.Router({"krama": f"127.0.0.1:{_port(k)}"}, warming=True, hold=5.0)
        opts = lowres.serve_options(r)
        if open_timeout is not None:
            opts["open_timeout"] = open_timeout
        front = await websockets.serve(r.handle, "127.0.0.1", 0, **opts)
        loop = asyncio.get_running_loop()
        try:
            probe = loop.run_in_executor(None, _get_or_error, f"http://127.0.0.1:{_port(front)}/health?engine=krama")
            await asyncio.sleep(1.5)
            r.ready("krama")
            return await probe
        finally:
            front.close()
            k.close()

    assert asyncio.run(held(0.5))[0] == "dropped"          # the hazard: a handshake timeout under the hold
    assert asyncio.run(held(None)) == (200, "ok\n")         # the router's own options


def _get_or_error(url):
    try:
        return _get(url)
    except Exception:   # noqa: BLE001 (the connection was dropped mid-request)
        return ("dropped", None)


def test_health_target():
    names = ["omni", "krama"]
    assert lowres.health_target("/health", names) is None
    assert lowres.health_target("/health?engine=krama", names) == "krama"
    assert lowres.health_target("/health/krama", names) == "krama"
    assert lowres.health_target("/health/krama/?wait=0", names) == "krama"
    assert lowres.health_target("/health?lang=km", names) == "krama"
    assert lowres.health_target("/health?lang=KM&wait=0", names) == "krama"
    assert lowres.health_target("/health?engine=lao", names) == ""
    assert lowres.health_target("/health?lang=lo", names) == ""
    assert lowres.health_target("/health?engine=omni-church", names) == ""
    assert lowres.hold_s({}) == 90.0 and lowres.hold_s({"LOWRES_HOLD_S": "5"}) == 5.0
    assert lowres.hold_s({"LOWRES_HOLD_S": "x"}) == 90.0


def test_a_loading_engine_is_held_and_the_others_served():
    import websockets

    async def go(addr, seen, r):
        loop = asyncio.get_running_loop()
        get = lambda path: loop.run_in_executor(None, _get, f"http://{addr}{path}")   # noqa: E731
        # Nothing ready: every probe that doesn't wait says what is loading; /info is never held.
        assert await get("/health?wait=0") == (503, "warming: omni,omni-church,krama\n")
        assert await get("/health?engine=krama&wait=0") == (503, "warming: krama\n")
        status, body = await get("/info")
        lr = json.loads(body)["lowres"]
        assert status == 200 and lr["ready"] == {"omni": False, "omni-church": False, "krama": False}
        assert lr["info"]["krama"] == {"warming": True}
        # Held past LOWRES_HOLD_S (0.3 s here): 503 for a probe, 1013 for a socket, nothing reaches the engine.
        assert await get("/health/krama") == (503, "warming: krama\n")
        async with websockets.connect(f"ws://{addr}/listen?lang=km") as ws:
            with pytest.raises(websockets.ConnectionClosed):
                await ws.recv()
            assert ws.close_code == 1013 and "loading" in ws.close_reason
        assert seen == []
        # krama ready, Omnilingual still loading: krama is served and probes as ready; the whole service doesn't.
        r.ready("krama")
        assert await get("/health?engine=krama&wait=0") == (200, "ok\n")
        assert await get("/health?lang=km") == (200, "ok\n")
        assert (await get("/health?wait=0"))[0] == 503
        async with websockets.connect(f"ws://{addr}/listen?lang=km&rate=16000") as ws:
            assert json.loads(await ws.recv())["service"] == "krama"
        assert json.loads((await get("/info"))[1])["lowres"]["ready"]["krama"] is True
        # A socket that arrives while its engine loads waits for it (open, no hello), then reaches it.
        r.hold = 5

        async def late():
            async with websockets.connect(f"ws://{addr}/listen?langs=ht&transcribe=ht") as ws:
                return json.loads(await ws.recv())["service"]

        held = asyncio.ensure_future(late())
        probe = asyncio.ensure_future(get("/health"))
        await asyncio.sleep(0.3)
        assert not held.done() and not probe.done()
        r.ready("omni")
        r.ready("omni-church")
        assert await held == "omni"
        assert await probe == (200, "ok\n")

    asyncio.run(_with_router(go, warming=True, hold=0.3))


# ---------------------------------------------------------------- the supervisor, end to end

STAND_IN = textwrap.dedent("""
    import asyncio, json, os, sys, time
    from http import HTTPStatus
    import websockets
    NAME = sys.argv[1]
    time.sleep(float(os.environ.get("LOAD_S", "0")))
    if os.environ.get("DIE") == NAME:
        sys.exit(3)
    async def handle(ws):
        await ws.send(json.dumps({"service": NAME, "max": os.environ.get("STT_MAX_CONNECTIONS")}))
    def http(c, r):
        return c.respond(HTTPStatus.OK, "ok\\n") if r.path == "/health" else None
    async def main():
        async with websockets.serve(handle, "127.0.0.1", int(os.environ["PORT"]), process_request=http):
            await asyncio.Future()
    asyncio.run(main())
""")


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _supervise(tmp_path, extra_env):
    stand_in = tmp_path / "stand_in.py"
    stand_in.write_text(STAND_IN)
    port = _free_port()
    env = dict(os.environ, PORT=str(port), ENGINES="omni,krama", LOAD_S="0.3",
               OMNI_CMD=f"{sys.executable} {stand_in} omni", KRAMA_CMD=f"{sys.executable} {stand_in} krama",
               OMNI_DIR=str(tmp_path), KRAMA_DIR=str(tmp_path), KRAMA__STT_MAX_CONNECTIONS="12", **extra_env)
    return port, subprocess.Popen([sys.executable, os.path.join(SVC, "lowres.py")], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def test_supervisor_starts_both_and_routes(tmp_path):
    import websockets
    port, p = _supervise(tmp_path, {})
    try:
        lines = []
        for line in p.stdout:
            lines.append(line)
            if "all up" in line:
                break
        assert any("[lowres] omni up" in x for x in lines) and any("[lowres] krama up" in x for x in lines)

        async def go():
            async with websockets.connect(f"ws://127.0.0.1:{port}/listen?lang=km") as ws:
                return json.loads(await ws.recv())

        assert asyncio.run(go()) == {"service": "krama", "max": "12"}
    finally:
        p.terminate()
        p.wait(10)


def test_supervisor_opens_the_port_at_once_and_serves_each_engine_when_ready(tmp_path):
    """krama loads in 0.3 s, omni in 4 s: the port is open before either, krama is served (and probes ready) while
    omni still loads, and the whole-service /health answers once omni is up too."""
    import websockets
    port, p = _supervise(tmp_path, {"OMNI__LOAD_S": "4"})
    try:
        for line in p.stdout:
            if "listening on" in line:
                break
        base = f"http://127.0.0.1:{port}"
        assert _get(f"{base}/health?wait=0")[0] == 503
        assert _get(f"{base}/health?engine=krama")[0] == 200    # held the ~0.3 s krama takes, then ready

        async def go():
            async with websockets.connect(f"ws://127.0.0.1:{port}/listen?lang=km") as ws:
                return json.loads(await ws.recv())

        assert asyncio.run(go())["service"] == "krama"
        assert _get(f"{base}/health?wait=0") == (503, "warming: omni\n")
        assert json.loads(_get(f"{base}/info")[1])["lowres"]["ready"] == {"omni": False, "krama": True}
        assert _get(f"{base}/health")[0] == 200                  # held until omni is up
    finally:
        p.terminate()
        p.wait(10)


def test_supervisor_starts_a_late_engine_after_the_others(tmp_path):
    """LOWRES_AFTER=krama: krama's process starts only once omni is up; a krama socket that arrives first is held
    and served; an exit of the late engine still stops the service."""
    import websockets
    port, p = _supervise(tmp_path, {"LOWRES_AFTER": "krama", "OMNI__LOAD_S": "1"})
    try:
        lines = []
        for line in p.stdout:
            lines.append(line)
            if "listening on" in line:
                break

        async def go():
            async with websockets.connect(f"ws://127.0.0.1:{port}/listen?lang=km") as ws:
                return json.loads(await ws.recv())

        assert asyncio.run(go())["service"] == "krama"
        for line in p.stdout:
            lines.append(line)
            if "all up" in line:
                break
        text = "".join(lines)
        assert text.index("[lowres] omni up") < text.index("starting krama") < text.index("started krama")
        assert "started omni" in text.split("listening on")[0] and "started krama" not in text.split("listening on")[0]
        info = json.loads(_get(f"http://127.0.0.1:{port}/info")[1])["lowres"]
        assert set(info["usage"]["engines"]) == {"omni", "krama"}
    finally:
        p.terminate()
        p.wait(10)
    port, p = _supervise(tmp_path, {"LOWRES_AFTER": "krama", "DIE": "krama"})
    out, _ = p.communicate(timeout=30)
    assert p.returncode != 0 and "krama exited (3)" in out


def test_supervisor_exits_when_an_engine_dies(tmp_path):
    port, p = _supervise(tmp_path, {"DIE": "krama"})
    out, _ = p.communicate(timeout=30)
    assert p.returncode != 0 and "krama exited (3)" in out


def test_deploy_dry_run():
    base = "us-central1-docker.pkg.dev/proj/omni-stt/omni-stt@sha256:" + "a" * 64
    env = dict(os.environ, PROJECT="proj", BASE_IMAGE=base, DRY_RUN="1", TAG="t1")
    sh = os.path.join(SVC, "deploy.sh")
    out = subprocess.run(["bash", sh, "build"], env=env, capture_output=True, text=True, check=True).stdout
    assert "us-central1-docker.pkg.dev/proj/omni-stt/lowres-gpu:t1" in out and "--region us-central1" in out
    out = subprocess.run(["bash", sh, "deploy"], env=dict(env, ENGINES="omni,omni-church,krama"), capture_output=True,
                         text=True, check=True).stdout
    assert "--no-traffic --tag shared" in out and "OMNI_CHURCH__OMNI_CARD=omniASR_LLM_300M_gc" in out
    assert "ENGINES=omni\\,omni-church\\,krama" in out and "LOWRES_OMNI_DEFAULT=stock" in out
    assert "--cpu 6 --memory 24Gi" in out and "--concurrency 64" in out
    assert "--set-tags" not in out and "update-traffic" not in out
    assert "--max-instances 1" in out and "--min-instances 0" in out
    # The default (owner, 2026-12-14): krama, both Lao engines and Fatiman (all at once: measured no slower), on the
    # instance size the managed server's price assumes; Lao's two engines share one cap.
    out = subprocess.run(["bash", sh, "deploy"], env=env, capture_output=True, text=True, check=True).stdout
    assert "ENGINES=krama\\,lao\\,lao-church\\,fatiman\\;KRAMA__STT_MAX_CONNECTIONS=24" in out and "OMNI" not in out
    assert "LOWRES_LAO_STREAMS=24" in out
    assert "FATIMAN__TTS_SLOTS=12\\;FATIMAN__TTS_MAX_CONNECTIONS=12" in out and "LOWRES_AFTER" not in out
    assert "--cpu 4 --memory 16Gi" in out and "--concurrency 68" in out and "--no-traffic --tag shared" in out
    # LOWRES_AFTER=fatiman starts it late; without fatiman in ENGINES it drops out.
    out = subprocess.run(["bash", sh, "deploy"], env=dict(env, LOWRES_AFTER="fatiman"), capture_output=True,
                         text=True, check=True).stdout
    assert "LOWRES_AFTER=fatiman" in out
    out = subprocess.run(["bash", sh, "deploy"], env=dict(env, ENGINES="krama,lao", LOWRES_AFTER="fatiman"),
                         capture_output=True, text=True, check=True).stdout
    assert "LOWRES_AFTER" not in out and "FATIMAN" not in out
    # build-slim takes Lao's weights from lao-stt's private GPU images, both by name, never a public one.
    lao = "us-east4-docker.pkg.dev/proj/omni-stt/lao-stt@sha256:" + "b" * 64
    church = "us-east4-docker.pkg.dev/proj/omni-stt/lao-stt@sha256:" + "c" * 64
    slim_env = dict(env, REGION="us-east4", LAO_IMAGE=lao, LAO_CHURCH_IMAGE=church)
    out = subprocess.run(["bash", sh, "build-slim"], env=slim_env, capture_output=True, text=True, check=True).stdout
    assert "us-east4-docker.pkg.dev/proj/omni-stt/lowres-gpu:t1-slim" in out and "--region us-east4" in out
    for bad in ({"LAO_IMAGE": ""}, {"LAO_CHURCH_IMAGE": "docker.io/x/lao:1"}):
        r = subprocess.run(["bash", sh, "build-slim"], env=dict(slim_env, **bad), capture_output=True, text=True)
        assert r.returncode != 0, bad
    ctx = subprocess.run(["bash", sh, "stage", "slim"], env=env, capture_output=True, text=True, check=True).stdout
    try:
        assert sorted(os.listdir(os.path.join(ctx, "lao"))) == [
            "endpointer.py", "fc_batch.py", "fc_stream.py", "requirements-gpu.txt", "server.py", "stack_auth.py"]
        assert sorted(os.listdir(os.path.join(ctx, "fatiman"))) == [
            "LICENSE.model.txt", "fatiman_batch.py", "fatiman_tts.py", "ht_numbers.py", "requirements.txt", "server.py",
            "stack_auth.py"]
    finally:
        shutil.rmtree(ctx)
    r = subprocess.run(["bash", sh, "deploy"], capture_output=True, text=True,
                       env=dict(env, ENGINES="omni,krama", IMAGE="us-east4-docker.pkg.dev/proj/omni-stt/lowres-gpu:t1-slim"))
    assert r.returncode == 3 and "slim" in r.stderr
    for bad in ({"IMAGE": "ghcr.io/x/lowres-gpu:t"}, {"KRAMA_STREAMS": "lots"}, {"LOWRES_OMNI_DEFAULT": "gc"},
                {"REVISION_TAG": "Bad Tag"}):
        r = subprocess.run(["bash", sh, "deploy"], env=dict(env, **bad), capture_output=True, text=True)
        assert r.returncode == 3, bad
    r = subprocess.run(["bash", sh, "build"], env=dict(env, BASE_IMAGE="ghcr.io/x/omni-stt:t"), capture_output=True,
                       text=True)
    assert r.returncode == 3
