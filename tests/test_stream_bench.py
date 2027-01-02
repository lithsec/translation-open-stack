"""tools/stream_bench.py: what it measures, and a run against a server that answers as the stack does.

    python -m pytest tests/test_stream_bench.py
"""
import asyncio
import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import stream_bench  # noqa: E402


def test_clips_wait_for_the_ones_before_them():
    assert stream_bench.playout([[2, 3], [3, 1], [9, 1]]) == [(2, 0, 3), (5, 2, 1), (9, 0, 1)]
    m = stream_bench.measure(10, {"clips": [[2, 3], [3, 1], [9, 1]], "texts": [[2, "a b c d"], [3, "e"], [9, "f g h i"]]})
    assert (m["first"], m["wait_max"], m["wait_last"], m["ends"], m["ratio"]) == (2, 2, 0, 0, 0.5)
    assert (m["pieces"], m["words"], m["short"]) == (3, 4, 1)
    assert stream_bench.measure(10, {"clips": [], "texts": []}) is None


def test_sooner_is_against_the_first_file():
    def run(policy, at):
        return {"policy": policy, "seconds": 10, "langs": {"es": {"texts": [[at, "uno dos"]], "clips": [[at, 2]]}}}
    out = stream_bench.compare([run("sentence", 6), run("alignatt", 4)], text=True)
    assert "+2.0 s" in out and "4.0     4.0  uno dos" in out


def test_what_was_faster_and_tighter():
    lang = {"texts": [[1, "uno", False], [3, "dos", True]], "clips": [[1, 4, 1.0], [3, 4, 1.1], [5, 2, 1.3]]}
    m = stream_bench.measure(10, lang)
    assert (m["sped"], round(m["speed"], 3), m["speed_max"], m["tight"]) == (0.6, 1.167, 1.3, 1)
    out = stream_bench.compare([{"policy": "sentence", "seconds": 10, "langs": {"es": lang}}], text=True)
    assert "60% faster, by 17% (most 30%)   1 tight" in out and "dos (tight)" in out


def test_a_run_plays_into_one_room_at_the_speed_of_speech():
    websockets = pytest.importorskip("websockets")
    asked, heard = [], bytearray()

    async def stack(ws):
        asked.append(ws.request.path)
        await ws.send(json.dumps({"type": "hello", "rate": 24000}))
        if len(asked) == 2:
            await ws.send(json.dumps({"type": "pace", "speed": 1.2}))
            await ws.send(json.dumps({"type": "transcript", "delta": "un deux"}))
            await ws.send(b"\0\0" * 2400)
        async for m in ws:
            heard.extend(m)

    async def go():
        async with websockets.serve(stack, "127.0.0.1", 0) as s:
            port = s.sockets[0].getsockname()[1]
            return await stream_bench.play(f"ws://127.0.0.1:{port}", "", b"\1\0" * 12000, "alignatt", ["es", "fr"], "en", 0.3,
                                           {"catch_up": 1})
    run = asyncio.run(go())
    assert run["seconds"] == 0.5 and bytes(heard).startswith(b"\1\0" * 12000)
    assert run["langs"]["fr"]["clips"][0][1:] == [0.1, 1.2] and run["langs"]["fr"]["texts"][0][1] == "un deux"
    assert run["langs"]["es"] == {"texts": [], "clips": []}
    assert all("stream=1&policy=alignatt&catch_up=1" in p for p in asked) and asked[0].split("room=")[1] == asked[1].split("room=")[1]
