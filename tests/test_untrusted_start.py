"""STACK_UNTRUSTED_VOLUME=1 (scripts/untrusted-start.sh) and STACK_FILL=1 (scripts/fill-volume.sh), started with the
start command pods use: the volume is only read, its keys are not, and a wrong file stops the pod's stack. What they
would run (the server, vLLM, curl) is stood in for by small scripts. No GPU, no network.

    python -m pytest tests/test_untrusted_start.py
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

from support import ROOT
from test_shared_volume import START, env, read, until

RIGHT = hashlib.sha256(b"right").hexdigest()
CORE = ("whisper", "lid", "omnilingual", "hymt", "madlad")


def tree(root):
    """Everything on the volume: names, contents, links."""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            out[os.path.relpath(p, root)] = (os.readlink(p) if os.path.islink(p) else
                                             None if os.path.isdir(p) else open(p, "rb").read())
    return out


@pytest.fixture
def pod(tmp_path):
    repo, volume, path, own = (tmp_path / n for n in ("repo", "volume", "bin", "own"))
    for d in (repo, volume, path):
        d.mkdir()
    for d in ("scripts", "server"):
        shutil.copytree(os.path.join(ROOT, d), repo / d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("languages.toml", "voices.lock"):
        shutil.copy(os.path.join(ROOT, f), repo)

    def stub(p, code):
        p.write_text("#!/usr/bin/env bash\n" + code)
        p.chmod(0o755)
    # The lock as it is, but every file is five bytes.
    sys.path.insert(0, os.path.join(ROOT, "server"))
    import model_lock
    lock = model_lock.read()
    text = ""
    for s in lock.values():
        where = "hub" if s.dir.startswith("hf-cache/") else s.dir
        text += f"[{s.name}] {s.kind} {s.ref} {s.revision} {where}\n"
        for name in [f.path for f in s.files] or [f"{s.dir}/model.bin"]:
            text += f"{RIGHT}  5  {name[len(s.dir) + 1:]}" + ("  http://127.0.0.1:1/x\n" if s.kind == "url" else "\n")
            (volume / name).parent.mkdir(parents=True, exist_ok=True)
            (volume / name).write_bytes(b"right")
    (repo / "models.lock").write_text(text)
    # The server: says what it was given, and answers /health.
    stub(repo / "scripts" / "run.sh", '''
echo "home=$STACK_HOME hf=$HF_HOME torch=$TORCH_HOME fairseq=$FAIRSEQ2_CACHE_DIR refs=$VOXCPM_REF_DIR offline=$HF_HUB_OFFLINE"
echo "key=${STACK_SIGNING_KEY:-} token=${STACK_TOKEN:-} report=${STACK_REPORT_URL:-} hf_token=${HF_TOKEN:-}"
touch "$STACK_HOME/up"
exec sleep 60
''')
    stub(repo / "scripts" / "idle-stop.sh", "exit 0\n")
    stub(path / "curl", '[ -e "$STACK_HOME/up" ]\n')
    stub(path / "nvidia-smi", "exit 1\n")
    stub(path / "pgrep", "exit 1\n")
    stub(path / "python3", f'exec {sys.executable} "$@"\n')
    for name, what in ((".stack-signing-key", "volume-key"), (".stack-token", "volume-token"),
                       (".stack-report-url", "http://127.0.0.1:1/volume")):
        (volume / name).write_text(what + "\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    f = repo / "scripts" / "untrusted-start.sh"
    f.write_text(f.read_text().replace("PORT=8790", f"PORT={port}"))
    started = []

    def start(**more):
        e = env(volume, "pod1", path, STACK_LOCAL=str(own), LANGS="en,km,lo", SRCS="en,km,lo", VOXCPM="0",
                STACK_CONSOLE=str(tmp_path / "console"), **{"STACK_UNTRUSTED_VOLUME": "1", "LLMMT": "0", **more})
        # bash's own children: a group of their own, so that all of them end with the test
        p = subprocess.Popen(["bash", "-c", START.format(repo=repo, volume=volume).replace("exec sleep 0", "wait")],
                             env=e, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        started.append(p)
        return p
    start.volume, start.own, start.port, start.repo, start.path = volume, own, port, repo, path
    start.console = lambda: read(tmp_path / "console")
    start.log = lambda: read(own / "stack.log")
    # Piper's voices are checked too: point the lock at ours.
    v = repo / "voices.lock"
    lines = [x if x.startswith(("#", "repo", "revision")) else f"{RIGHT}  {x.split()[1]}"
             for x in v.read_text().splitlines()]
    v.write_text("\n".join(lines) + "\n")
    (volume / "voices").mkdir()
    for x in lines:
        if x.startswith(RIGHT):
            (volume / "voices" / x.split()[1]).write_bytes(b"right")
    yield start
    for p in started:
        try:
            os.killpg(p.pid, 9)
        except ProcessLookupError:
            pass
        p.wait()
    # The server and vLLM run in groups of their own: whatever still has this pod's directory in its command.
    subprocess.run(["pkill", "-9", "-f", str(tmp_path)], check=False)


def health(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError:
        return None, b""


def test_a_good_volume_is_copied_from_and_not_touched(pod):
    (pod.volume / "stack.log").write_text("")        # the start command's redirection makes it
    before = tree(pod.volume)
    pod(STACK_SIGNING_KEY="env-key", HF_TOKEN="hf_secret", HF_HOME=str(pod.volume / "hf-cache"))
    assert until(lambda: "ready after" in pod.console()), pod.log()
    log, own = pod.log(), pod.own
    assert f"home={own} hf={own}/hf-cache torch={own}/torch-cache fairseq={own}/fairseq2-cache " \
           f"refs={pod.repo}/voices/voxcpm offline=1" in log
    assert "key=env-key token= report= hf_token=\n" in log and "volume-" not in log + pod.console()
    import model_lock
    for s in CORE + ("krama", "fclao"):
        d = model_lock.read()[s].dir
        assert tree(own / d) == tree(pod.volume / d) != {}
    assert (own / "models/silero_vad.onnx").exists() and not (own / "models/fatiman").exists()     # not served
    assert tree(pod.volume) == before


@pytest.mark.parametrize("how", ["wrong", "missing", "no key"])
def test_a_bad_start_refuses_and_says_why(pod, how):
    import model_lock
    f = pod.volume / model_lock.read()["hymt"].dir / "config.json"
    if how == "wrong":
        f.write_bytes(b"wrong")
    elif how == "missing":
        f.unlink()
    pod(**({} if how == "no key" else {"STACK_TOKEN": "t"}))
    assert until(lambda: health(pod.port)[0] == 503), pod.log()
    body = json.loads(health(pod.port)[1])
    want = {"wrong": "config.json has sha256", "missing": "config.json", "no key": "no STACK_SIGNING_KEY or STACK_TOKEN"}[how]
    assert body["ok"] is False and want in body["reason"]
    assert "REFUSED to start" in pod.console() and not (pod.own / "up").exists()
    assert "volume-" not in pod.log() + pod.console() + body["reason"]


def test_gemmas_weights_found_wrong_while_it_serves_stop_the_stack(pod):
    import model_lock
    venv = pod.own.parent / "venv" / "bin"
    venv.mkdir(parents=True)
    for n in ("vllm", "python"):
        (venv / n).write_text(f'#!/bin/sh\necho "{n} $*" >> {pod.own}/vllm.ran\n')
        (venv / n).chmod(0o755)
    more = dict(STACK_TOKEN="t", LLMMT="auto", VLLM_VENV=str(venv.parent), LLMMT_GPUS_GB="96", LLMMT_POLL_S="0.2")
    s = model_lock.read()["gemma-w4"]
    (pod.volume / s.dir / "model.safetensors").write_bytes(b"wrong")
    pod(**more)
    assert until(lambda: health(pod.port)[0] == 503), pod.log()
    assert b"model.safetensors has sha256" in health(pod.port)[1]
    assert "vllm serve" not in read(pod.own / "vllm.ran")


def test_gemma_is_served_from_the_checked_copy(pod):
    import model_lock
    venv = pod.own.parent / "venv" / "bin"
    venv.mkdir(parents=True)
    for n in ("vllm", "python"):
        (venv / n).write_text(f'#!/bin/sh\necho "{n} $*" >> {pod.own}/vllm.ran\n')
        (venv / n).chmod(0o755)
    pod(STACK_TOKEN="t", LLMMT="auto", VLLM_VENV=str(venv.parent), LLMMT_GPUS_GB="96", LLMMT_POLL_S="0.2", GEMMA_QUANT="auto")
    assert until(lambda: "vllm serve" in read(pod.own / "vllm.ran")), pod.log()
    s = model_lock.read()["gemma-fp8"]
    ran = read(pod.own / "vllm.ran")
    assert f"vllm serve {pod.own}/{s.dir} --port 8101" in ran and str(pod.volume) not in ran
    assert "--served-model-name google/gemma-4-31B-it-qat-w4a16-ct RedHatAI/" in ran


def test_gemma_is_told_to_keep_what_its_heads_read_for_alignatt(pod):
    venv = pod.own.parent / "venv" / "bin"
    venv.mkdir(parents=True)
    for n in ("vllm", "python"):
        (venv / n).write_text(f'#!/bin/sh\nfor a in "$@"; do echo "$a"; done >> {pod.own}/{n}.args\n'
                              f'echo "$PYTHONPATH" > {pod.own}/{n}.path\n')
        (venv / n).chmod(0o755)
    heads = pod.own.parent / "heads.json"
    heads.write_text('{"pairs": {"en-es": {"heads": "33.17,31.5"}}}')
    pod(STACK_TOKEN="t", LLMMT="auto", VLLM_VENV=str(venv.parent), LLMMT_GPUS_GB="96", LLMMT_POLL_S="0.2",
        GEMMA_QUANT="auto", LITHOS_STREAM_POLICY="alignatt", LITHOS_ALIGNATT_HEADS=str(heads))
    assert until(lambda: read(pod.own / "vllm.path")), pod.log()
    args = read(pod.own / "vllm.args").splitlines()
    value = {a: b for a, b in zip(args, args[1:]) if a.startswith("--")}
    assert json.loads(value["--speculative-config"]) == {
        "method": "extract_hidden_states", "num_speculative_tokens": 1,
        "draft_model_config": {"hf_config": {"eagle_aux_hidden_state_layer_ids": [31, 33]}}}
    kv = json.loads(value["--kv-transfer-config"])
    assert kv["kv_connector_extra_config"]["heads"] == "31.5,33.17" and kv["kv_connector_module_path"] == "gemma_attention"
    assert "--no-enable-chunked-prefill" in args and value["--max-num-batched-tokens"] == value["--max-model-len"]
    assert 11.5 < int(value["--kv-cache-memory-bytes"]) / 2**30 < 12.5         # 1 GB less than without
    assert str(pod.repo / "services" / "gemma-attention") in read(pod.own / "vllm.path")


@pytest.mark.parametrize("name", ["VLLM_VENV", "KRAMA_VENV", "SILERO_HUB_DIR"])
def test_a_program_on_the_volume_is_refused(pod, name):
    pod(STACK_TOKEN="t", **{name: str(pod.volume / "venv")})
    assert until(lambda: health(pod.port)[0] == 503), pod.log()
    assert name.encode() in health(pod.port)[1]


def test_without_a_volume_everything_is_downloaded_and_the_token_goes_no_further(pod):
    """STACK_DOWNLOAD=1 with an empty /workspace; vLLM's weights too. Nothing started afterwards has the token."""
    import http.server
    import threading

    class Mirror(http.server.BaseHTTPRequestHandler):
        asked = set()

        def do_GET(self):
            ok = self.headers.get("Authorization") == "Bearer models-secret" and self.path == f"/m/{RIGHT}"
            self.asked.add((self.path, ok))
            self.send_response(200 if ok else 403)
            self.send_header("content-length", "5" if ok else "0")
            self.end_headers()
            self.wfile.write(b"right" if ok else b"")

        def log_message(self, *a):
            pass
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mirror)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    for p in pod.volume.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    venv = pod.own.parent / "venv" / "bin"
    venv.mkdir(parents=True)
    for n in ("vllm", "python"):
        (venv / n).write_text(f'#!/bin/sh\necho "{n} $* token=$STACK_MODELS_TOKEN." >> {pod.own}/vllm.ran\n')
        (venv / n).chmod(0o755)
    for n in ("run.sh", "idle-stop.sh"):
        f = pod.repo / "scripts" / n
        f.write_text(f.read_text().replace("\n", f'\nenv > {pod.own}/{n}.env\n', 1))
    pod(STACK_TOKEN="t", STACK_UNTRUSTED_VOLUME="0", STACK_DOWNLOAD="1", STACK_MODELS_TOKEN="models-secret",
        STACK_MODELS_URL=f"http://127.0.0.1:{web.server_address[1]}/m", LLMMT="auto", VLLM_VENV=str(venv.parent),
        LLMMT_GPUS_GB="96", LLMMT_POLL_S="0.2", GEMMA_QUANT="auto", LITHOS_STREAM_POLICY="agree",
        LITHOS_STREAM_REST="sentence", LITHOS_CONTEXT="1")
    assert until(lambda: "ready after" in pod.console() and "vllm serve" in read(pod.own / "vllm.ran")), pod.log()
    import model_lock
    lock = model_lock.read()
    for s in [s for s in CORE if s != "hymt"] + ["krama", "fclao", "gemma-fp8"]:
        assert tree(pod.own / lock[s].dir), s
    assert not (pod.own / lock["hymt"].dir).exists() and "HYMT=0\n" in read(pod.own / "run.sh.env")   # Gemma's 8 bits
    # 8-bit Gemma: 49 GB, 13 of them a cache of a fixed size, which what the stack loads meanwhile cannot shrink.
    ran = read(pod.own / "vllm.ran")
    assert "--gpu-memory-utilization 0.51 --max-model-len 8192 --kv-cache-memory-bytes " in ran, ran
    assert 12.5 < int(ran.split("--kv-cache-memory-bytes ")[1].split()[0]) / 2**30 < 13.5
    for line in ("LITHOS_STREAM_POLICY=agree", "LITHOS_STREAM_REST=sentence", "LITHOS_CONTEXT=1"):
        assert line in read(pod.own / "run.sh.env").splitlines()        # the server is run.sh's child
    assert not (pod.own / lock["gemma-w4"].dir).exists()
    assert Mirror.asked == {(f"/m/{RIGHT}", True)}
    assert os.listdir(pod.volume) == ["stack.log"] and read(pod.volume / "stack.log") == ""
    for log in (pod.log(), pod.console(), read(pod.own / "vllm.ran"), read(pod.own / "run.sh.env"), read(pod.own / "idle-stop.sh.env"),
                *(read(p) for p in (pod.own / "logs").rglob("*.log"))):
        assert "models-secret" not in log
    web.shutdown()
    web.server_close()


@pytest.mark.parametrize("times", [1, 9])
def test_a_server_that_stops_while_starting_is_tried_once_more_then_refused(pod, times):
    f = pod.repo / "scripts" / "run.sh"
    f.write_text(f.read_text().replace("\n", f"""
n=$(( $(cat {pod.own}/starts 2>/dev/null || echo 0) + 1 )); echo $n > {pod.own}/starts
[ $n -gt {times} ] || {{ echo "Traceback: a secret sentence"; exit 1; }}
""", 1))
    pod(STACK_TOKEN="t", STACK_POLL_S="0.1")
    if times == 1:
        assert until(lambda: "ready after" in pod.console()), pod.log()
        return
    assert until(lambda: health(pod.port)[0] == 503), pod.log()
    reason = json.loads(health(pod.port)[1])["reason"]
    assert "stopped twice while it started (exit 1)" in reason and "sentence" not in reason + pod.console()
    assert read(pod.own / "starts") == "2\n" and read(pod.own / "refused")       # idle-stop.sh stops the pod by it


def alive(pid):
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] not in ("", "Z")


def test_a_server_that_died_leaves_nothing_running(pod):
    """VoxCPM2's model runs in a child of its service, and one that outlived its server held 10 GB. Here the child
    does not go when asked, either."""
    f = pod.repo / "scripts" / "run.sh"
    f.write_text(f"""#!/usr/bin/env bash
echo "$STACK_HOME" > /dev/null
( trap '' TERM; bash -c 'trap "" TERM; while :; do sleep 0.2; done' voxcpm-child & echo $! >> {pod.own}/children; wait ) &
sleep 0.5
n=$(wc -l < {pod.own}/children)
[ "$n" -gt 1 ] || exit 1
touch "$STACK_HOME/up"
exec sleep 60
""")
    pod(STACK_TOKEN="t", STACK_POLL_S="0.1", END_GROUP_S="1")
    assert until(lambda: "ready after" in pod.console()), pod.log()
    first, second = (int(x) for x in read(pod.own / "children").split())
    assert not alive(first) and alive(second)


GEMMA_STUB = """#!/usr/bin/env bash
echo "$*" >> {own}/vllm.ran
n=$(wc -l < {own}/vllm.ran)
rm -f {own}/gemma-up
{what}
touch {own}/gemma-up
exec sleep 60
"""


@pytest.mark.parametrize("error,free,share,length", [
    # what vLLM said on the 80 GB card while the stack was still loading; then there is room: the same again
    ("ValueError: Free memory on device (35.4/79.25 GiB) on startup is less than desired GPU memory utilization", 45000, "0.40", 8192),
    ("ValueError: Free memory on device (30.0/79.25 GiB) is less than desired", 32000, "0.37", 4096),        # less is free
    ("ValueError: (5.23 GiB KV cache is needed, which is larger than the available KV cache memory (4.1 GiB). Try", 45000,
     "0.40", 4096),
    ("KeyError: 'a secret sentence'", 45000, "0.40", 8192)])
def test_gemma_is_started_again_with_what_is_free(pod, error, free, share, length):
    venv = pod.own.parent / "venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "vllm").write_text(GEMMA_STUB.format(own=pod.own, what=f'[ "$n" -gt 1 ] || {{ echo "{error}"; exit 1; }}'))
    (venv / "python").write_text("#!/bin/sh\n")
    for p in venv.iterdir():
        p.chmod(0o755)
    (pod.path / "curl").write_text("""#!/bin/sh
case "$*" in *:8101/*) [ -e "$STACK_HOME/gemma-up" ] ;; *) [ -e "$STACK_HOME/up" ] ;; esac
""")
    pod(STACK_TOKEN="t", LLMMT="auto", VLLM_VENV=str(venv.parent), LLMMT_GPUS_GB="80", LLMMT_POLL_S="0.1",
        LLMMT_FREE_MIB=str(free), END_GROUP_S="1")
    assert until(lambda: read(pod.own / "llmmt-state") == "serving w4\n"), pod.log() + read(pod.own / "logs/pod1/llmmt.log")
    first, second = read(pod.own / "vllm.ran").splitlines()
    assert "--gpu-memory-utilization 0.40 --max-model-len 8192" in first
    assert f"--gpu-memory-utilization {share} --max-model-len {length}" in second
    log = read(pod.own / "logs/pod1/llmmt.log")
    assert "secret" not in log and "--kv-cache" not in first + second          # 4 bits: measured, as before
    assert "5.23" not in error or "5.23 GiB KV cache is needed, which is larger than the available KV cache memory (4.1 GiB)" in log


def test_gemma_that_never_starts_is_given_up_and_said_so(pod):
    venv = pod.own.parent / "venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "vllm").write_text(GEMMA_STUB.format(own=pod.own, what="echo 'torch.OutOfMemoryError: CUDA out of memory.'; exit 1"))
    (venv / "python").write_text("#!/bin/sh\n")
    for p in venv.iterdir():
        p.chmod(0o755)
    (pod.path / "curl").write_text("""#!/bin/sh
case "$*" in *:8101/*) exit 1 ;; *) [ -e "$STACK_HOME/up" ] ;; esac
""")
    pod(STACK_TOKEN="t", LLMMT="auto", VLLM_VENV=str(venv.parent), LLMMT_GPUS_GB="80", LLMMT_POLL_S="0.1",
        LLMMT_FREE_MIB="45000", END_GROUP_S="1")
    assert until(lambda: read(pod.own / "llmmt-state") == "failed\n"), pod.log() + read(pod.own / "logs/pod1/llmmt.log")
    shares = [x.split("--gpu-memory-utilization ")[1].split()[0] for x in read(pod.own / "vllm.ran").splitlines()]
    assert shares == ["0.40", "0.40", "0.39", "0.38"]
    assert until(lambda: "ready after" in pod.console()), pod.log()       # the stack serves without it
    assert "REFUSED" not in pod.log()


def test_the_switches_are_0_or_1(pod):
    p = pod(STACK_TOKEN="t", STACK_FILL="yes")
    p.wait(timeout=20)
    assert "must be 0 or 1" in read(pod.volume / "stack.log")


def test_fill_keeps_what_is_right_and_reports(pod):
    """Everything is there: nothing is fetched or built. Then a wrong built model, which cannot be built here."""
    for name in ("prepare-mt.sh", "prepare-live-stt.sh"):
        (pod.repo / "scripts" / name).write_text("exit 1\n")
    (pod.path / "runpodctl").write_text(f'#!/bin/sh\necho "$*" >> {pod.volume}/stopped\n')
    (pod.path / "runpodctl").chmod(0o755)
    pod(STACK_FILL="1").wait(timeout=60)
    log = read(pod.volume / "stack.log")
    assert "done: every model file" in log and "stop pod pod1" in read(pod.volume / "stopped"), log
    (pod.volume / "mt/madlad7b-ct2/model.bin").write_bytes(b"wrong")
    pod(STACK_FILL="1", HF_TOKEN="hf_secret").wait(timeout=60)
    log = read(pod.volume / "stack.log")
    assert "NOT done" in log and "madlad: could not be made" in log and "hf_secret" not in log
    assert (pod.volume / "mt/madlad7b-ct2.replaced/model.bin").read_bytes() == b"wrong"


@pytest.mark.parametrize("by_hand", (False, True))
def test_fill_downloads_without_hf_transfer(pod, by_hand):
    """The base image sets HF_HUB_ENABLE_HF_TRANSFER=1 and has no hf_transfer: every Hugging Face download then fails."""
    for name in ("prepare-mt.sh", "prepare-live-stt.sh"):
        (pod.repo / "scripts" / name).write_text(f'echo "{name} $HF_HUB_ENABLE_HF_TRANSFER" >> {pod.volume}/transfer\n')
    (pod.path / "runpodctl").write_text("#!/bin/sh\n")
    (pod.path / "runpodctl").chmod(0o755)
    (pod.path / "python3").write_text(f"""#!/usr/bin/env bash
[ "$*" != "-c import hf_transfer" ] || exit 1
exec {sys.executable} "$@"
""")
    for built in ("mt/madlad7b-ct2", "models/fc-lao"):
        shutil.rmtree(pod.volume / built)
    more = dict(HF_TOKEN="hf_x", HF_HUB_ENABLE_HF_TRANSFER="1")
    if by_hand:
        subprocess.run(["bash", str(pod.repo / "scripts/fill-volume.sh")], timeout=60, stdout=subprocess.DEVNULL,
                       env=env(pod.volume, "pod1", pod.path, LANGS="en,km,lo", SRCS="en,km,lo", LLMMT="0", VOXCPM="0",
                               STACK_CONSOLE="/dev/null", **more))
    else:
        pod(STACK_FILL="1", **more).wait(timeout=60)
    assert read(pod.volume / "transfer") == "prepare-mt.sh 0\nprepare-live-stt.sh 0\n"


def test_gemma_at_8_bits_takes_hymts_place(pod):
    """HYMT=auto: with FP8 chosen, Hy-MT2 is neither copied nor given to the server; a broken copy does not matter."""
    import model_lock
    vllm = pod.repo / "venv/bin/vllm"
    vllm.parent.mkdir(parents=True)
    vllm.touch(mode=0o755)
    run = pod.repo / "scripts/run.sh"
    run.write_text(run.read_text().replace("touch ", 'echo "hymt=$HYMT"\ntouch ', 1))
    d = model_lock.read()["hymt"].dir
    (pod.volume / d / "config.json").write_bytes(b"wrong")
    pod(STACK_TOKEN="t", LLMMT="auto", GEMMA_QUANT="auto", LLMMT_GPUS_GB="95", LLMMT_DRY_RUN="1",
        VLLM_VENV=str(pod.repo / "venv"))
    assert until(lambda: "ready after" in pod.console()), pod.log()
    assert "without Hy-MT2" in pod.log() and "hymt=0\n" in pod.log() and not (pod.own / d).exists()
