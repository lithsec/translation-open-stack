#!/usr/bin/env python3
"""services/lowres-gpu/lowres.py: which engine a connection reaches (lang= to the engine that hears it, the rest to
omni), that the token, subprotocols and close codes pass through, /health only while every engine is up, /info,
the per-engine environment, and the supervisor with two stand-in engine processes. deploy.sh's dry run.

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

import support

SVC = os.path.join(support.ROOT, "services", "lowres-gpu")
lowres = support.load("lowres_gpu", os.path.join(SVC, "lowres.py"))


def test_engines_from():
    assert lowres.engines_from({}) == ["omni", "krama"]
    assert lowres.engines_from({"ENGINES": "krama"}) == ["krama"]
    assert lowres.engines_from({"ENGINES": " Omni + krama "}) == ["omni", "krama"]
    for bad in ("omni,lao2", "omni,omni", ","):
        with pytest.raises(SystemExit):
            lowres.engines_from({"ENGINES": bad})


def test_route():
    both = ["omni", "krama"]
    assert lowres.route("/listen?lang=km&rate=16000", both) == ("krama", None)
    assert lowres.route("/listen/?lang=KM", both) == ("krama", None)
    assert lowres.route("/listen?langs=ht,en&transcribe=ht", both) == ("omni", None)
    assert lowres.route("/listen?langs=km", both) == ("omni", None)        # omni's own protocol stays omni's
    assert lowres.route("/speak?voice=coqui", both) == ("omni", None)
    assert lowres.route("/listen", both) == ("omni", None)
    who, why = lowres.route("/listen?lang=lo&rate=16000", both)
    assert who is None and "lang=lo" in why and "km" in why
    # krama alone: it is the default too (krama-stt's /listen with no query is Khmer).
    assert lowres.route("/listen", ["krama"]) == ("krama", None)
    assert lowres.route("/listen?lang=km", ["krama"]) == ("krama", None)
    assert lowres.route("/listen?lang=ht", ["krama"])[0] is None
    # omni alone: lang= is nobody's.
    assert lowres.route("/listen?lang=km", ["omni"])[0] is None
    assert lowres.route("/listen?langs=ht", ["omni"]) == ("omni", None)


def test_a_third_engine_is_one_entry(monkeypatch):
    specs = dict(lowres.ENGINE_SPECS, lao={"port": 8083, "cmd": ["python", "server.py"], "dir": "/opt/lao",
                                           "langs": ("lo",)})
    monkeypatch.setattr(lowres, "ENGINE_SPECS", specs)
    names = lowres.engines_from({"ENGINES": "omni,krama,lao"})
    assert lowres.route("/listen?lang=lo&rate=16000", names) == ("lao", None)
    assert lowres.route("/listen?lang=km", names) == ("krama", None)
    assert lowres.route("/listen?langs=ht", names) == ("omni", None)
    # Two engines that hear one language would make routing a guess: refused.
    monkeypatch.setattr(lowres, "ENGINE_SPECS", dict(specs, lao=dict(specs["lao"], langs=("lo", "km"))))
    with pytest.raises(SystemExit):
        lowres.engines_from({"ENGINES": "omni,krama,lao"})


def test_engine_env():
    env = {"STT_TOKEN": "t", "OMNI_CARD": "c", "KRAMA__STT_MAX_CONNECTIONS": "12", "OMNI__STT_MAX_CONNECTIONS": "6",
           "OMNI__EDITION": "both", "PORT": "8080"}
    k = lowres.engine_env("krama", env)
    o = lowres.engine_env("omni", env)
    assert k["STT_MAX_CONNECTIONS"] == "12" and k["STT_TOKEN"] == "t" and k["PORT"] == "8082"
    assert "EDITION" not in k and not any("__" in x for x in k)
    assert o["STT_MAX_CONNECTIONS"] == "6" and o["EDITION"] == "both" and o["PORT"] == "8081"
    assert o["OMNI_CARD"] == "c"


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


async def _with_router(fn, close_krama=None, krama_healthy=True):
    import websockets
    seen = []
    o = await _engine("omni", seen)
    k = await _engine("krama", seen, close_krama, krama_healthy)
    r = lowres.Router({"omni": f"127.0.0.1:{_port(o)}", "krama": f"127.0.0.1:{_port(k)}"})
    front = await websockets.serve(r.handle, "127.0.0.1", 0, process_request=r.http,
                                   select_subprotocol=lowres.select_subprotocol)
    try:
        await fn(f"127.0.0.1:{_port(front)}", seen, r)
    finally:
        front.close()
        o.close()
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
            assert r.live == {"omni": 0, "krama": 1}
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
        assert r.live == {"omni": 0, "krama": 0}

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
        assert lr["engines"] == ["omni", "krama"] and lr["langs"]["krama"] == ["km"]
        assert lr["info"]["krama"]["service"] == "krama" and "usage" in lr
        status, body = await loop.run_in_executor(None, _get, f"http://{addr}/info?engine=krama")
        assert status == 200 and json.loads(body)["service"] == "krama"
        status, _ = await loop.run_in_executor(None, _get, f"http://{addr}/info?engine=lao")
        assert status == 404

    asyncio.run(_with_router(go, krama_healthy=False))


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
            if "ready on" in line:
                break
        assert any("[lowres] omni up" in x for x in lines) and any("[lowres] krama up" in x for x in lines)

        async def go():
            async with websockets.connect(f"ws://127.0.0.1:{port}/listen?lang=km") as ws:
                return json.loads(await ws.recv())

        assert asyncio.run(go()) == {"service": "krama", "max": "12"}
    finally:
        p.terminate()
        p.wait(10)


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
    out = subprocess.run(["bash", sh, "deploy"], env=dict(env, VARIANT="church"), capture_output=True, text=True,
                         check=True).stdout
    assert "--no-traffic --tag church" in out and "OMNI_CARD=omniASR_LLM_300M_gc" in out
    assert "--set-tags" not in out and "update-traffic" not in out
    assert "--max-instances 1" in out and "--min-instances 0" in out
    out = subprocess.run(["bash", sh, "deploy"], env=dict(env, VARIANT="stock"), capture_output=True, text=True,
                         check=True).stdout
    assert "OMNI_CARD=omniASR_LLM_300M\\;" in out
    for bad in ({"VARIANT": "x"}, {"VARIANT": "stock", "IMAGE": "ghcr.io/x/lowres-gpu:t"},
                {"VARIANT": "stock", "KRAMA_STREAMS": "lots"}):
        r = subprocess.run(["bash", sh, "deploy"], env=dict(env, **bad), capture_output=True, text=True)
        assert r.returncode == 3, bad
    r = subprocess.run(["bash", sh, "build"], env=dict(env, BASE_IMAGE="ghcr.io/x/omni-stt:t"), capture_output=True,
                       text=True)
    assert r.returncode == 3
