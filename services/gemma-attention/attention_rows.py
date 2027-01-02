"""What chosen attention heads of Gemma 4 read, computed again from the hidden states that enter their layers.

vLLM keeps attention inside fused kernels. But the hidden states that enter a layer are all a head's weights are made
of: a norm, the head's own rows of q_proj and k_proj, their norms, and the rotation by position. With those few
matrices, read from the same checkpoint, a head's weights for the written tokens are one small matrix product.

The idea of reading a decoder-only model's translation heads for AlignAtt is AlignAtt4LLM's (Fuxa and Macháček, 2026,
https://arxiv.org/abs/2606.03967; code https://github.com/QuentinFuxa/AlignAtt4LLM, MIT). No code is taken from it.

torch and safetensors only: tests/test_gemma_attention.py compares it with Transformers' own attention.
"""
import json
import os
from collections import defaultdict

import torch
from safetensors import safe_open

PREFIX = "model.language_model.layers."


def parse_heads(value):
    """"31.5,33.17" -> [(31, 5), (33, 17)]"""
    heads = [tuple(int(n) for n in part.split(".")) for part in value.split(",") if part.strip()]
    if not heads or any(len(h) != 2 for h in heads):
        raise ValueError(f"want layer.head,layer.head..., got {value!r}")
    return heads


def text_config(config):
    return config.get("text_config", config)


def layer_shape(config, layer):
    """(head_dim, heads that share one key head, rope inverse frequencies, sliding window or None) of a layer."""
    kind = config["layer_types"][layer]
    full = kind == "full_attention"
    dim = (config.get("global_head_dim") if full else None) or config["head_dim"]
    keys = (config.get("num_global_key_value_heads") if full else None) or config["num_key_value_heads"]
    if layer >= config["num_hidden_layers"] - (config.get("num_kv_shared_layers") or 0):
        raise ValueError(f"layer {layer} has no keys of its own")
    rope = config["rope_parameters"][kind]
    if rope["rope_type"] not in ("default", "proportional"):
        raise ValueError(f"rope type {rope['rope_type']} is not known here")
    turned = int(rope.get("partial_rotary_factor", 1.0) * dim // 2)     # the rest of the dimensions do not turn
    freq = torch.zeros(dim // 2)
    freq[:turned] = 1.0 / rope["rope_theta"] ** (torch.arange(0, 2 * turned, 2).float() / dim) / rope.get("factor", 1.0)
    return dim, config["num_attention_heads"] // keys, freq, None if full else config["sliding_window"]


def rms_norm(x, weight, eps):
    return x * torch.rsqrt(x.pow(2).mean(-1, keepdim=True) + eps) * weight


def rotate(x, positions, freq):
    angle = positions.float()[:, None] * freq[None].to(x.device)
    cos, sin = angle.cos().repeat(1, 2), angle.sin().repeat(1, 2)
    a, b = x.chunk(2, dim=-1)
    return x * cos + torch.cat((-b, a), dim=-1) * sin


class Heads:
    """`heads`: [(layer, head)]. Only their own rows of the projections are read and kept."""

    def __init__(self, model_dir, heads, device="cpu"):
        with open(os.path.join(model_dir, "config.json")) as f:
            self.config = text_config(json.load(f))
        self.heads, self.layers = list(heads), sorted({layer for layer, _ in heads})
        self.eps = self.config["rms_norm_eps"]
        index = os.path.join(model_dir, "model.safetensors.index.json")
        if os.path.exists(index):
            with open(index) as f:
                where = json.load(f)["weight_map"]
        else:
            where = defaultdict(lambda: "model.safetensors")
        self.device, self.weights, self.shapes = device, {}, {}
        for layer in self.layers:
            self.shapes[layer] = layer_shape(self.config, layer)
            self.weights[layer] = self._read(model_dir, where, layer)

    def _read(self, model_dir, where, layer):
        dim, share, _, _ = self.shapes[layer]
        mine = [h for at, h in self.heads if at == layer]

        def tensor(name, head=None):
            name = f"{PREFIX}{layer}.{name}"
            with safe_open(os.path.join(model_dir, where[name]), "pt") as f:
                if head is None:
                    return f.get_tensor(name).float().to(self.device)
                rows = slice(head * dim, (head + 1) * dim)
                w = f.get_slice(name)[rows].float()
                scale = name + "_scale"           # 8-bit weights: each output row has its own scale
                if scale in f.keys():
                    w = w * f.get_slice(scale)[rows].float()
                return w.to(self.device)
        return {"norm": tensor("input_layernorm.weight"),
                "q_norm": tensor("self_attn.q_norm.weight"), "k_norm": tensor("self_attn.k_norm.weight"),
                "q": {h: tensor("self_attn.q_proj.weight", h) for h in mine},
                "k": {h: tensor("self_attn.k_proj.weight", h // share) for h in mine}}

    @torch.inference_mode()
    def rows(self, hidden, first, heads=None):
        """`hidden`: [tokens, layers, size], what enters each of self.layers. The weights of every head, in the order
        of `heads` (all), from each token at `first` or after to every token: [heads, tokens - first, tokens]."""
        n, out = hidden.shape[0], []
        at = torch.arange(n, device=self.device)
        states = {}
        for i, layer in enumerate(self.layers):
            states[layer] = rms_norm(hidden[:, i].to(self.device).float(), self.weights[layer]["norm"], self.eps)
        for layer, head in heads or self.heads:
            w, (_, _, freq, window) = self.weights[layer], self.shapes[layer]
            q = rotate(rms_norm(states[layer][first:] @ w["q"][head].T, w["q_norm"], self.eps), at[first:], freq)
            k = rotate(rms_norm(states[layer] @ w["k"][head].T, w["k_norm"], self.eps), at, freq)
            back = at[first:, None] - at[None]
            hidden_from = back < 0 if window is None else (back < 0) | (back >= window)
            out.append(torch.softmax((q @ k.T).masked_fill(hidden_from, float("-inf")), dim=-1))
        return torch.stack(out)


def source_rows(rows, start, end):
    """What the heads together read of tokens [start, end), for each written token: the heads' shares of that span
    averaged, each head counted alike however much it looks elsewhere, and how much of their weight the span got."""
    span = rows[:, :, start:end]
    mass = span.sum(-1, keepdim=True)
    return (span / mass.clamp_min(1e-9)).mean(0), mass.squeeze(-1).mean(0)
