"""A vLLM connector that answers one question about a finished request: which tokens of its prompt did the chosen
attention heads read while each token was written? The "alignatt" commit policy (server/alignatt.py) asks it.

vLLM (0.31.0) is not patched. Its `extract_hidden_states` mode keeps what enters the chosen layers in a cache of its
own beside the keys and values, so it is there for prefix-cached tokens too and CUDA graphs stay on. vLLM's example
connector writes those states to a file for every request; this one makes no file. A request that asks gets the heads'
weights, numbers from which the text cannot be read, from this process's memory over a local socket (answers.py).

    vllm serve ... --no-enable-chunked-prefill --max-num-batched-tokens 8192 \\
      --speculative-config '{"method": "extract_hidden_states", "num_speculative_tokens": 1, "draft_model_config":
         {"hf_config": {"eagle_aux_hidden_state_layer_ids": [31, 33]}}}' \\
      --kv-transfer-config '{"kv_connector": "GemmaAttention", "kv_role": "kv_producer",
         "kv_connector_module_path": "gemma_attention",
         "kv_connector_extra_config": {"heads": "31.5,33.17", "socket": "/tmp/gemma-attention/socket"}}'

with this folder on PYTHONPATH (scripts/start-llmmt.sh). A request asks with

    "kv_transfer_params": {"gemma_attention": {"heads": "31.5", "first": 211, "start": 40, "end": 77}}

for the rows of token 211 and after over tokens 40-76, and its answer says where to ask for them, `"gemma_attention": [socket, name]`:
{"share": [[...], ...], "mass": [...]} (attention_rows.source_rows).
"""
import json
import os

import torch
from answers import Answers
from attention_rows import Heads, parse_heads, source_rows
from vllm.distributed.kv_transfer.kv_connector.v1.example_hidden_states_connector import (
    ExampleHiddenStatesConnector, ExampleHiddenStatesConnectorMetadata, extract_from_kv_cache)
from vllm.logger import init_logger

logger = init_logger("vllm.gemma_attention")
ASK = "gemma_attention"


def asked(params, tokens, heads):
    """The request's question, checked: (heads, first, start, end), or None when it asks none or not one that fits."""
    q = (params or {}).get(ASK)
    if not isinstance(q, dict):
        return None
    try:
        mine = parse_heads(str(q["heads"]))
        first, start, end = int(q["first"]), int(q["start"]), int(q["end"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (0 <= start < end <= first < tokens) or any(h not in heads for h in mine):
        return None
    return mine, first, start, end


class GemmaAttention(ExampleHiddenStatesConnector):
    def __init__(self, vllm_config, role, kv_cache_config):
        super().__init__(vllm_config=vllm_config, role=role, kv_cache_config=kv_cache_config)
        self.socket = self._kv_transfer_config.get_from_extra_config("socket", "/tmp/gemma-attention/socket")
        self.heads = parse_heads(self._kv_transfer_config.get_from_extra_config("heads", ""))
        layers = list(self._vllm_config.speculative_config.draft_model_config.hf_config.eagle_aux_hidden_state_layer_ids)
        if layers != sorted({layer for layer, _ in self.heads}):
            raise ValueError(f"the layers vLLM keeps ({layers}) are not the heads' ({self.heads})")
        self.reader = self.answers = None

    # ------------------------------------------------------------ in the scheduler

    def build_connector_meta(self, scheduler_output):
        meta = ExampleHiddenStatesConnectorMetadata()
        meta.pending_saves = list(self._pending_saves.values())
        self._pending_saves.clear()
        return meta

    def request_finished(self, request, block_ids):
        """True keeps the request's blocks until the worker has read them. The last token was never an input, so
        nothing is known of it."""
        tokens = min(len(request.all_token_ids) - 1, len(block_ids) * self._block_size)
        question = asked(request.kv_transfer_params, tokens, self.heads)
        if question is None:
            return False, None
        self._pending_saves[request.request_id] = (request.request_id, tokens, list(block_ids), question)
        return True, {ASK: [self.socket, request.request_id]}

    # ------------------------------------------------------------ in the worker

    def wait_for_save(self):
        pass                                        # no files, so no locks

    def register_kv_caches(self, kv_caches):
        super().register_kv_caches(kv_caches)
        model = self._vllm_config.model_config.model
        if not os.path.isdir(model):
            from huggingface_hub import snapshot_download
            model = snapshot_download(model, revision=self._vllm_config.model_config.revision, local_files_only=True)
        self.reader = Heads(model, self.heads, device=self._kv_cache.device)
        self.answers = Answers(self.socket)
        logger.info("Reading attention of heads %s", self.heads)

    def get_finished(self, finished_req_ids):
        """Answer what the scheduler passed on; each of those requests is over, so its blocks are free after this."""
        over = set()
        if self.has_connector_metadata():
            meta = self._get_connector_metadata()
            if isinstance(meta, ExampleHiddenStatesConnectorMetadata):
                for req_id, *question in meta.pending_saves:
                    try:
                        self.answers.put(req_id, self._answer(*question))
                    except Exception as e:          # the client waits a moment and goes on without
                        logger.error("no attention for a request: %s", type(e).__name__)
                    over.add(req_id)
        return over or None, None

    def _answer(self, tokens, block_ids, question):
        heads, first, start, end = question
        size, device = self._block_size, self._kv_cache.device
        slots = (torch.tensor(block_ids, device=device)[:, None] * size + torch.arange(size, device=device)).flatten()
        rows = self.reader.rows(extract_from_kv_cache(self._kv_cache, slots, tokens), first, heads)
        share, mass = source_rows(rows, start, end)
        return json.dumps({"share": [[round(x, 4) for x in row] for row in share.tolist()],
                           "mass": [round(x, 4) for x in mass.tolist()]}).encode()
