"""services/gemma-attention: the attention computed again from hidden states is the model's own. A tiny Gemma 4 with
random weights, on the CPU; needs a Transformers that has the model (the vLLM environment's, not the stack's).

    python -m pytest tests/test_gemma_attention.py
"""
import json
import pathlib
import shutil
import socket
import sys
import tempfile

import pytest

torch = pytest.importorskip("torch")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "services" / "gemma-attention"))
import attention_rows  # noqa: E402

KINDS = ["sliding_attention", "sliding_attention", "full_attention"] * 2


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    pytest.importorskip("transformers.models.gemma4")
    from safetensors.torch import save_file
    from transformers.models.gemma4 import Gemma4ForCausalLM, Gemma4TextConfig
    torch.manual_seed(1)
    settings = dict(          # the names and the shape of the real config.json
        vocab_size=100, hidden_size=48, intermediate_size=64, num_hidden_layers=6, num_attention_heads=8,
        num_key_value_heads=4, num_global_key_value_heads=2, head_dim=8, global_head_dim=16, layer_types=KINDS,
        sliding_window=7, attention_k_eq_v=True, num_kv_shared_layers=0, hidden_size_per_layer_input=0,
        enable_moe_block=False, use_bidirectional_attention="vision", rms_norm_eps=1e-6,
        rope_parameters={"full_attention": {"partial_rotary_factor": 0.25, "rope_theta": 1e6, "rope_type": "proportional"},
                         "sliding_attention": {"rope_theta": 1e4, "rope_type": "default"}})
    model = Gemma4ForCausalLM(Gemma4TextConfig(**settings, attn_implementation="eager")).eval()
    with torch.no_grad():
        for name, p in model.named_parameters():
            if "norm" in name:
                p.copy_(0.5 + torch.rand_like(p))
    folder = tmp_path_factory.mktemp("tiny")
    # quantised as the 8-bit checkpoint is: 8-bit floats with a scale for each output row
    state = {}
    for name, w in model.model.state_dict().items():
        name = "model.language_model." + name
        if ".self_attn." in name and name.endswith("_proj.weight"):
            scale = w.abs().amax(1, keepdim=True) / 448
            eight = (w / scale).to(torch.float8_e4m3fn)
            state[name], state[name + "_scale"] = eight, scale.to(torch.bfloat16)
            w.copy_(eight.float() * scale.to(torch.bfloat16).float())
        else:
            state[name] = w.clone()
    save_file(state, folder / "model.safetensors")
    (folder / "config.json").write_text(json.dumps({"text_config": settings}))
    return folder, model


def test_the_rows_are_the_models_own_attention(tiny):
    folder, model = tiny
    heads = [(1, 5), (1, 0), (2, 7), (4, 3), (5, 2)]       # both kinds of layer, two heads that share keys
    reader = attention_rows.Heads(folder, heads)
    ids = torch.randint(0, 100, (1, 23))
    with torch.no_grad():
        out = model(ids, output_hidden_states=True, output_attentions=True)
    hidden = torch.stack([out.hidden_states[layer][0] for layer in reader.layers], dim=1)
    rows = reader.rows(hidden, 15)
    assert rows.shape == (5, 8, 23)
    for i, (layer, head) in enumerate(heads):
        torch.testing.assert_close(rows[i], out.attentions[layer][0, head, 15:], atol=1e-5, rtol=1e-4)
    assert (rows[0, 0, :9] == 0).all() and rows[2, 0, 0] > 0        # the sliding window, and a layer without one


def test_source_rows_count_each_head_alike():
    rows = torch.tensor([[[0.9, 0.1, 0.0, 0.0]], [[0.0, 0.0, 0.01, 0.99]]])      # one reads the span little
    share, mass = attention_rows.source_rows(rows, 1, 3)
    assert torch.allclose(share, torch.tensor([[0.5, 0.5]])) and torch.allclose(mass, torch.tensor([0.055]))


def test_heads_are_written_layer_dot_head():
    assert attention_rows.parse_heads("31.5, 33.17") == [(31, 5), (33, 17)]
    for bad in ("", "31", "31.5.2", "a.b"):
        with pytest.raises(ValueError):
            attention_rows.parse_heads(bad)


# ---------------------------------------------------------------- the connector, on stand-ins for vLLM's classes

@pytest.fixture
def connector(tiny, monkeypatch):
    """gemma_attention.GemmaAttention as vLLM 0.31.0 makes it, its parts of vLLM replaced by what it uses of them."""
    import logging
    import types
    folder, model = tiny

    class Base:
        def __init__(self, vllm_config, role, kv_cache_config):
            self._vllm_config, self._kv_transfer_config = vllm_config, vllm_config.kv_transfer_config
            self._block_size, self._pending_saves, self._kv_cache, self._meta = 8, {}, None, None

        def register_kv_caches(self, kv_caches):
            self._kv_cache = kv_caches["states"]

        def has_connector_metadata(self):
            return self._meta is not None

        def _get_connector_metadata(self):
            return self._meta

    class Meta:
        def __init__(self):
            self.pending_saves = []

    def module(name, **parts):
        m = types.ModuleType(name)
        m.__dict__.update(parts)
        monkeypatch.setitem(sys.modules, name, m)
    path = "vllm.distributed.kv_transfer.kv_connector.v1.example_hidden_states_connector"
    for i in range(1, path.count(".") + 1):
        module(".".join(path.split(".")[:i]))
    module(path, ExampleHiddenStatesConnector=Base, ExampleHiddenStatesConnectorMetadata=Meta,
           extract_from_kv_cache=lambda kv, slots, n: kv[slots // kv.shape[2], :, slots % kv.shape[2]][:n])
    module("vllm.logger", init_logger=logging.getLogger)
    monkeypatch.delitem(sys.modules, "gemma_attention", raising=False)
    import gemma_attention
    import answers
    monkeypatch.setattr(answers, "WAIT_S", 0.1)
    folder_s = tempfile.mkdtemp(dir="/tmp")           # a socket's path must be short
    sock, made = folder_s + "/s", []

    def make(heads="1.5,4.3", layers=(1, 4)):
        extra = {"heads": heads, "socket": sock}
        made.append(gemma_attention.GemmaAttention(types.SimpleNamespace(
            kv_transfer_config=types.SimpleNamespace(get_from_extra_config=lambda k, d: extra.get(k, d)),
            speculative_config=types.SimpleNamespace(draft_model_config=types.SimpleNamespace(
                hf_config=types.SimpleNamespace(eagle_aux_hidden_state_layer_ids=list(layers)))),
            model_config=types.SimpleNamespace(model=str(folder), revision=None)), None, None))
        return made[-1]
    yield make, model, sock
    for c in made:
        if c.answers:
            c.answers.close()
    shutil.rmtree(folder_s)
    sys.modules.pop("gemma_attention", None)


def _ask(where):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect(where[0])
        s.sendall(where[1].encode() + b"\n")
        return s.makefile("rb").read()


def _request(ids, question, name="cmpl-1"):
    import types
    return types.SimpleNamespace(request_id=name, all_token_ids=ids,
                                 kv_transfer_params=question and {"gemma_attention": question})


def test_a_request_that_asks_gets_what_its_heads_read(connector):
    make, model, sock = connector
    c = make()
    ids = torch.randint(0, 100, (1, 22))
    with torch.no_grad():
        out = model(ids[:, :21], output_hidden_states=True, output_attentions=True)
    cache = torch.zeros(9, 2, 8, 48)                          # blocks, layers, tokens in a block, size
    blocks = [7, 2, 5]
    for t in range(21):
        for i, layer in enumerate((1, 4)):
            cache[blocks[t // 8], i, t % 8] = out.hidden_states[layer][0, t]
    c.register_kv_caches({"states": cache})
    later, told = c.request_finished(_request(ids[0].tolist(), {"heads": "1.5,4.3", "first": 15, "start": 10, "end": 14}), blocks)
    assert later and told == {"gemma_attention": [sock, "cmpl-1"]}
    c._meta = c.build_connector_meta(None)
    assert c.get_finished({"cmpl-1"}) == ({"cmpl-1"}, None)
    got = json.loads(_ask(told["gemma_attention"]))
    want = torch.stack([out.attentions[1][0, 5, 15:], out.attentions[4][0, 3, 15:]])
    share, mass = attention_rows.source_rows(want, 10, 14)
    torch.testing.assert_close(torch.tensor(got["share"]), share, atol=2e-4, rtol=0)
    torch.testing.assert_close(torch.tensor(got["mass"]), mass, atol=2e-4, rtol=0)
    assert _ask(told["gemma_attention"]) == b"" and not c.answers.kept          # read once, then forgotten
    assert [p.name for p in pathlib.Path(sock).parent.iterdir()] == ["s"]       # the socket, and no file
    c._meta = c.build_connector_meta(None)
    assert c.get_finished(set()) == (None, None)              # once


def test_what_does_not_ask_or_does_not_fit_keeps_no_blocks(connector):
    make, _, _ = connector
    c, ids = make(), list(range(22))
    good = {"heads": "1.5", "first": 15, "start": 10, "end": 14}
    assert c.request_finished(_request(ids, good), [0, 1, 2])[0]
    for bad in (None, {**good, "heads": "1.6"}, {**good, "end": 16}, {**good, "first": 21}, {**good, "start": -1},
                {**good, "first": "x"}, {"heads": "1.5"}):
        assert c.request_finished(_request(ids, bad), [0, 1, 2]) == (False, None), bad


def test_a_failure_frees_the_blocks_and_gives_no_answer(connector):
    make, _, _ = connector
    c = make()
    c.register_kv_caches({"states": torch.zeros(1, 2, 8, 48)})
    c.request_finished(_request(list(range(22)), {"heads": "1.5", "first": 15, "start": 10, "end": 14}), [0, 1, 99])
    c._meta = c.build_connector_meta(None)
    assert c.get_finished(set()) == ({"cmpl-1"}, None) and not c.answers.kept


def test_the_layers_kept_must_be_the_heads(connector):
    with pytest.raises(ValueError):
        connector[0](layers=(1, 3))
