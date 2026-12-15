#!/usr/bin/env python3
"""services/fatiman-tts: stock voices only, the engine settings, the /speak protocol and its caps (with a stand-in
model), and the batch engine's per-slot attention against Pocket TTS's own cache (when pocket_tts is installed).

    python -m pytest tests/test_fatiman_tts.py

Needs websockets; torch and pocket_tts only for the attention test.
"""
import asyncio
import json
import os
import queue
import sys
import threading

import pytest

import support

SVC = os.path.join(support.ROOT, "services", "fatiman-tts")
sys.path.insert(0, SVC)
ft = support.load("fatiman_tts", os.path.join(SVC, "fatiman_tts.py"))
server = support.load("fatiman_server", os.path.join(SVC, "server.py"))


def test_stock_voices_only():
    assert ft.voices_wanted({}) == ["female6", "man2"]
    assert ft.voices_wanted({"TTS_VOICES": "man2, female1"}) == ["man2", "female1"]
    # Anything but the model's own nine voices is dropped (no cloned voices).
    assert ft.voices_wanted({"TTS_VOICES": "cmu-EV,zilora-sp001"}) == ["female6", "man2"]
    assert str(ft.voice_path("/m", "female6")) == "/m/voices/female6.safetensors"
    with pytest.raises(ValueError):
        ft.voice_path("/m", "../clip")


def test_settings():
    assert ft.settings({}, cuda=True) == {"engine": "batch", "slots": 16, "cuda_graph": True, "threads": 1}
    assert ft.settings({}, cuda=False)["engine"] == "lock"
    s = ft.settings({"TTS_ENGINE": "batch", "TTS_SLOTS": "8", "TTS_CUDA_GRAPH": "1"}, cuda=False)
    assert s["slots"] == 8 and not s["cuda_graph"]          # graphs need cuda
    assert ft.settings({"TTS_SLOTS": "x"}, cuda=True)["slots"] == 16
    with pytest.raises(ValueError):
        ft.settings({"TTS_ENGINE": "procs"})


def test_auth_and_caps():
    assert server.auth_mode({}) is None and server.auth_mode({"STT_OPEN": "1"}) == "open"
    assert server.subject_for({"Authorization": "Bearer t"}, {"STT_TOKEN": "t"}) == "static"
    assert server.subject_for({"Authorization": "Bearer x"}, {"STT_TOKEN": "t"}) is None
    assert server.subject_for({"Authorization": "Bearer n"}, {"STT_TOKEN_NONPROFIT": "n"}) == "static:nonprofit"
    assert server.max_connections({}, slots=12) == 12
    assert server.max_connections({"TTS_MAX_CONNECTIONS": "4"}, slots=12) == 4
    assert server.spell("3") != "3"          # omni-stt's Haitian speller is found in a checkout


class _Model:
    """Stand-in for fatiman_tts.Fatiman: 'audio' is the text's bytes, in two frames."""
    voices = {"female6": None, "man2": None}
    rate = 24000
    cfg = {"slots": 2}

    def start(self, text, voice):
        q, stop = queue.Queue(), threading.Event()
        b = f"{voice}:{text}".encode()
        q.put(b[:4])
        q.put(b[4:])
        q.put(None)
        return q, stop


def test_speak_protocol_and_full():
    import websockets

    async def go():
        model = _Model()
        async with websockets.serve(lambda ws: server.handle(ws, model), "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            url = f"ws://127.0.0.1:{port}"
            h = {"Authorization": "Bearer t"}
            async with websockets.connect(url + "/speak?voice=man2", additional_headers=h) as a:
                hello = json.loads(await a.recv())
                assert hello["type"] == "hello" and hello["voice"] == "man2" and hello["voices"] == ["female6", "man2"]
                assert hello["max_connections"] == 2 and hello["rate"] == 24000
                await a.send(json.dumps({"type": "speak", "text": "Bonjou 2", "id": "7"}))
                assert json.loads(await a.recv()) == {"type": "sentence", "id": "7", "index": 0}
                audio = await a.recv() + await a.recv()
                done = json.loads(await a.recv())
                assert done["type"] == "done" and done["id"] == "7" and done["voice"] == "man2"
                assert audio.startswith(b"man2:Bonjou ") and not audio.endswith(b"2")   # digits spelled out
                await a.send(json.dumps({"type": "speak", "text": "", "id": "8"}))
                assert json.loads(await a.recv())["type"] == "error"
                async with websockets.connect(url + "/speak", additional_headers=h) as b:
                    await b.recv()
                    # Two slots, two sockets: a third is refused at once (4429), never queued.
                    async with websockets.connect(url + "/speak", additional_headers=h) as c:
                        with pytest.raises(websockets.ConnectionClosed):
                            await c.recv()
                        assert c.close_code == 4429
            async with websockets.connect(url + "/speak", additional_headers={"Authorization": "Bearer bad"}) as d:
                with pytest.raises(websockets.ConnectionClosed):
                    await d.recv()
                assert d.close_code == 4401
            async with websockets.connect(url + "/listen?lang=ht", additional_headers=h) as e:
                with pytest.raises(websockets.ConnectionClosed):
                    await e.recv()
                assert e.close_code == 4400

    old = dict(os.environ)
    os.environ.pop("STT_OPEN", None)
    os.environ["STT_TOKEN"] = "t"
    try:
        asyncio.run(go())
    finally:
        os.environ.clear()
        os.environ.update(old)


def test_slot_attention_matches_pocket_tts():
    """Rows at different positions in one slot cache give what Pocket TTS's own batch-1 cache gives each row."""
    torch = pytest.importorskip("torch")
    pytest.importorskip("pocket_tts")
    import fatiman_batch  # noqa: F401  (patches StreamingMultiheadAttention.forward)
    from pocket_tts.modules.attention import StreamingMultiheadAttention
    from pocket_tts.modules.rope import RotaryEmbedding
    torch.manual_seed(0)
    for context in (None, 5):
        attn = StreamingMultiheadAttention(embed_dim=32, num_heads=4, rope=RotaryEmbedding(), context=context).eval()
        attn._module_absolute_name = "a"
        L, lens = 24, [3, 9]   # two rows: prompts of 3 and 9 tokens, then 4 steps of 1 token each
        slot = {"a": {"slots": True, "cache": torch.zeros(2, 2, L, 4, 8), "pos": torch.zeros(2, dtype=torch.long)}}
        refs = [{"a": attn.init_state(1, L)} for _ in lens]
        with torch.no_grad():
            for r, n in enumerate(lens):
                x = torch.randn(1, n, 32)
                ref = attn(x, refs[r])
                refs[r]["a"]["offset"] += n
                one = {"a": {"slots": True, "cache": slot["a"]["cache"][:, r:r + 1], "pos": slot["a"]["pos"][r:r + 1]}}
                got = attn(x, one)
                slot["a"]["pos"][r] += n
                assert torch.allclose(got, ref, atol=1e-5)
            for _ in range(4):
                x = torch.randn(2, 1, 32)
                got = attn(x, slot)
                slot["a"]["pos"] += 1
                for r in range(2):
                    ref = attn(x[r:r + 1], refs[r])
                    refs[r]["a"]["offset"] += 1
                    assert torch.allclose(got[r:r + 1], ref, atol=1e-5)
