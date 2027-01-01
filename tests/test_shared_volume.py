"""Several pods on one network volume (scripts/volume.sh, scripts/runpod/runpod-start.sh): each with its own
logs, old ones deleted, one-time work done by one pod while the others wait. Two "pods" here are two processes
with one STACK_HOME and different RUNPOD_POD_IDs; what they would run (python3's servers, vLLM, curl, pip) is
stood in for by small scripts on PATH. No GPU, no network.

    python -m pytest tests/test_shared_volume.py
"""
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

from support import ROOT

SCRIPTS = os.path.join(ROOT, "scripts")
# Pinned by deployed launchers: it must keep working exactly as it is, but for where the volume is.
START = ("bash {repo}/scripts/runpod/runpod-start.sh > {volume}/stack.log 2>&1 & exec sleep 0")


def env(volume, pod=None, path=None, **more):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("STACK_", "RUNPOD_", "VLOCK_", "LLMMT", "VOXCPM", "HF_")) and k != "LOG_DIR"}
    e.update(STACK_HOME=str(volume), VLOCK_BEAT_S="0.2", VLOCK_STALE_S="3")
    e.update(more)
    if pod:
        e["RUNPOD_POD_ID"] = pod
    if path:
        e["PATH"] = f"{path}:{e['PATH']}"
    return e


def sh(code, e, **kw):
    return subprocess.Popen(["bash", "-c", code], env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)


def until(what, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if what():
            return True
        time.sleep(0.05)
    return False


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


LOCK = f'set -euo pipefail; . "{SCRIPTS}/volume.sh"; '


# ---------------------------------------------------------------- the lock

def test_one_pod_at_a_time(tmp_path):
    """Five pods want the same lock: no two are ever inside together, and each gets its turn."""
    work = ('vlock build; [ ! -e "$W/inside" ] || echo OVERLAP; touch "$W/inside"; sleep 0.3; rm "$W/inside"; '
            'echo done >> "$W/turns"')
    pods = [sh(LOCK + work, env(tmp_path, f"pod{i}")) for i in range(5)]
    outs = [p.communicate(timeout=60)[0] for p in pods]
    assert all(p.returncode == 0 for p in pods), outs
    assert "OVERLAP" not in "".join(outs)
    assert read(tmp_path / "turns").count("done") == 5
    assert until(lambda: os.listdir(tmp_path / ".locks") == [])


def test_one_pod_at_a_time_whatever_mkdir_says(tmp_path):
    """The mkdir of Ubuntu 26.04 (uutils) succeeds when another process makes the directory first."""
    path = tmp_path / "bin"
    path.mkdir()
    (path / "mkdir").write_text('#!/bin/sh\nexec /bin/mkdir -p "$@"\n')
    (path / "mkdir").chmod(0o755)
    work = ('vlock build; [ ! -e "$W/inside" ] || echo OVERLAP; touch "$W/inside"; sleep 0.3; rm "$W/inside"; '
            'echo done >> "$W/turns"')
    pods = [sh(LOCK + work, env(tmp_path, f"pod{i}", path)) for i in range(5)]
    outs = [p.communicate(timeout=60)[0] for p in pods]
    assert all(p.returncode == 0 for p in pods) and "OVERLAP" not in "".join(outs), outs
    assert read(tmp_path / "turns").count("done") == 5


def test_a_long_job_keeps_its_lock_and_a_dead_pods_is_taken_over(tmp_path):
    a = sh(LOCK + 'vlock build; echo in; sleep 6; echo out', env(tmp_path, "a"))
    assert a.stdout.readline() == "in\n"
    t = time.time()
    b = sh(LOCK + 'vlock build; echo mine', env(tmp_path, "b"))
    out = b.communicate(timeout=60)[0]
    assert time.time() - t > 4.5 and "taking it over" not in out     # twice VLOCK_STALE_S, and it waited
    a.communicate(timeout=10)
    # A pod that was stopped leaves its lock, and nobody beats.
    lock = tmp_path / ".locks" / "build"
    assert until(lambda: not lock.exists())
    lock.mkdir()
    (lock / "owner").write_text("gone 1 2\n")
    (lock / "beat").write_text("7\n")
    pods = [sh(LOCK + 'vlock build; [ ! -e "$W/in" ] || echo OVERLAP; touch "$W/in"; sleep 0.2; rm "$W/in"; echo mine',
               env(tmp_path, f"p{i}")) for i in range(3)]
    out = "".join(p.communicate(timeout=60)[0] for p in pods)
    assert out.count("mine") == 3 and out.count("taking it over") == 1 and "OVERLAP" not in out, out


def test_a_failing_ps_does_not_drop_a_lock_in_use(tmp_path):
    """ps can fail on a busy machine, or be missing from the image: that says nothing about the holder."""
    path = tmp_path / "bin"
    path.mkdir()
    (path / "ps").write_text("#!/bin/sh\nexit 1\n")
    (path / "ps").chmod(0o755)
    a = sh(LOCK + 'vlock build; echo in; sleep 2; touch "$W/done"', env(tmp_path, "a", path))
    assert a.stdout.readline() == "in\n"
    b = sh(LOCK + 'vlock build; [ -e "$W/done" ] || echo OVERLAP; echo mine', env(tmp_path, "b", path))
    out = b.communicate(timeout=60)[0]
    a.communicate(timeout=10)
    assert out.endswith("mine\n") and "OVERLAP" not in out, out
    assert until(lambda: not (tmp_path / ".locks" / "build").exists(), 10)      # and a holder that ended lets go


def test_a_killed_holder_lets_go(tmp_path):
    a = sh(LOCK + "vlock build; echo in; while :; do sleep 0.1; done", env(tmp_path, "a"))
    assert a.stdout.readline() == "in\n"
    a.kill()
    a.wait()
    assert until(lambda: not (tmp_path / ".locks" / "build").exists(), 10)
    a.stdout.close()


def test_the_lock_outlives_exec_and_other_locks(tmp_path):
    """runpod-start.sh takes the first-start lock, then becomes the server."""
    a = sh(LOCK + 'vlock first; vlock other; vunlock other; exec bash -c "echo in; sleep 2"', env(tmp_path, "a"))
    assert a.stdout.readline() == "in\n"
    assert not (tmp_path / ".locks" / "other").exists()
    time.sleep(1)
    assert (tmp_path / ".locks" / "first" / "beat").exists()
    a.communicate(timeout=10)
    assert until(lambda: not (tmp_path / ".locks" / "first").exists(), 10)


def test_no_volume_no_lock(tmp_path):
    p = sh(LOCK + "vlock build; echo on", env(tmp_path / "none"))
    assert p.communicate(timeout=10)[0] == "on\n" and p.returncode == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_read_only_volume_warns_and_goes_on(tmp_path):
    tmp_path.chmod(0o500)
    try:
        p = sh(LOCK + "vlock build; echo on", env(tmp_path))
        out = p.communicate(timeout=10)[0]
    finally:
        tmp_path.chmod(0o700)
    assert "going on without" in out and out.endswith("on\n") and p.returncode == 0


# ---------------------------------------------------------------- the logs

def test_logs_per_pod_only_on_runpod(tmp_path):
    where = LOCK + 'echo "$LOG_DIR"'
    assert sh(where, env(tmp_path)).communicate()[0] == f"{tmp_path}\n"
    assert sh(where, env(tmp_path, "abc123")).communicate()[0] == f"{tmp_path}/logs/abc123\n"
    assert sh(where, env(tmp_path, "../x y")).communicate()[0] == f"{tmp_path}/logs/___x_y\n"


def test_old_logs_are_deleted_and_nothing_else(tmp_path):
    def make(path, days):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        os.utime(path, (time.time() - days * 86400,) * 2)
    for pod, days in (("old", 30), ("recent", 2), ("me", 30)):
        make(tmp_path / "logs" / pod / "stack.log", 30)
        make(tmp_path / "logs" / pod / ".alive", days)
    make(tmp_path / "logs" / "somebody-elses" / "notes.log", 90)
    make(tmp_path / "logs" / "setup.log", 90)
    make(tmp_path / "llmmt-gemma.log", 30)
    make(tmp_path / "voxcpm.log", 1)
    make(tmp_path / "mine.log", 90)
    p = sh(LOCK + "prune_logs", env(tmp_path, "me"))
    assert p.communicate()[0] == "" and p.returncode == 0
    assert sorted(os.listdir(tmp_path / "logs")) == ["me", "recent", "setup.log", "somebody-elses"]
    assert sorted(f for f in os.listdir(tmp_path) if f.endswith(".log")) == ["mine.log", "voxcpm.log"]


# ---------------------------------------------------------------- the pod's start

@pytest.fixture
def pods(tmp_path):
    """A copy of scripts/ whose heavy steps are stand-ins, and a volume: what a pod's start command runs."""
    repo, volume, path = tmp_path / "repo", tmp_path / "volume", tmp_path / "bin"
    for d in (repo, volume, path):
        d.mkdir()
    shutil.copytree(SCRIPTS, repo / "scripts")
    shutil.copytree(os.path.join(ROOT, "server"), repo / "server", ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("languages.toml", "models.lock", "constraints-vllm.txt"):
        shutil.copy(os.path.join(ROOT, f), repo)

    def stub(p, code):
        p.write_text("#!/usr/bin/env bash\n" + code)
        p.chmod(0o755)
    for name in ("fetch-voices.sh", "prepare-mt.sh", "prepare-voices.sh", "prepare-live-stt.sh",
                 "prepare-fatiman.sh", "idle-stop.sh"):
        stub(repo / "scripts" / name, f'echo "{name} ran"\n')
    # The server: says it starts, serves (curl below) once its models are "downloaded".
    stub(repo / "scripts" / "run.sh", '''
echo "server of $RUNPOD_POD_ID, token $STACK_TOKEN"
[ ! -e "$STACK_HOME/downloading" ] || echo OVERLAP
if [ ! -e "$STACK_HOME/models" ]; then touch "$STACK_HOME/downloading"; sleep 3; touch "$STACK_HOME/models"; rm "$STACK_HOME/downloading"; fi
touch "$STACK_HOME/up-$RUNPOD_POD_ID"
echo ready
sleep 5
''')
    stub(path / "curl", '[ -e "$STACK_HOME/up-$RUNPOD_POD_ID" ]\n')
    stub(path / "pgrep", "exit 0\n")
    stub(path / "sleep", 'case "$1" in 10) exec /bin/sleep 0.5 ;; *) exec /bin/sleep "$@" ;; esac\n')
    stub(path / "nvidia-smi", "exit 1\n")
    # The packages check passes; anything else is this Python.
    stub(path / "python3", f'case "$*" in *"import hf_transfer"*|*"import faster_whisper"*) exit 0 ;; esac\n'
                           f'exec {sys.executable} "$@"\n')
    return repo, volume, path


def start(pods, pod, **more):
    repo, volume, path = pods
    # No pod stops here, so no lock may go stale, however slow this machine is.
    return subprocess.Popen(["bash", "-c", START.format(repo=repo, volume=volume)],
                            env=env(volume, pod, path, **{"VLOCK_STALE_S": "60", **more}), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_two_pods_start_together_with_the_start_command_unchanged(pods):
    _, volume, _ = pods
    for p in (start(pods, "pod-x"), start(pods, "pod-y")):
        p.wait(10)
    logs = {p: volume / "logs" / p / "stack.log" for p in ("pod-x", "pod-y")}
    assert until(lambda: all("ready" in read(f) for f in logs.values()), 60), {p: read(f) for p, f in logs.items()}
    text = {p: read(f) for p, f in logs.items()}
    for me, other in (("pod-x", "pod-y"), ("pod-y", "pod-x")):       # each has its own whole log, and only its own
        assert f"server of {me}" in text[me] and other not in text[me].replace(f"({other} ", ""), text[me]
        assert "prepare-mt.sh ran" in text[me]
    assert "OVERLAP" not in "".join(text.values())            # one first start at a time
    assert sum("waiting for another pod on this volume: first-start" in t for t in text.values()) == 1
    # One token, made once, which both use.
    token = read(volume / ".stack-token").strip()
    assert re.fullmatch(r"[0-9a-f]{64}", token), token
    assert all(f"token {token}" in t for t in text.values()), (token, text)
    assert sum("made one" in t for t in text.values()) == 1
    assert (volume / ".stack-token").stat().st_mode & 0o077 == 0
    # The shared file only says where.
    assert set(re.findall(r"logs to (\S+)", read(volume / "stack.log"))) <= {str(f) for f in logs.values()}
    assert "server of" not in read(volume / "stack.log")
    # Later starts of the same models do not wait.
    assert until(lambda: not (volume / ".locks" / "first-start").exists(), 20)
    assert [f for f in os.listdir(volume / ".locks") if f.startswith("started-")]
    start(pods, "pod-z", STACK_TOKEN="t").wait(10)
    log = volume / "logs" / "pod-z" / "stack.log"
    assert until(lambda: "ready" in read(log), 20), read(log)
    assert "waiting" not in read(log)
    assert until(lambda: "ready" in read(log))


def test_one_token_even_without_the_lock(pods):
    """Both pods find no token, and no lock keeps them apart: the first one saved is the one both use."""
    repo, volume, path = pods
    with open(repo / "scripts" / "volume.sh", "a") as f:
        f.write("vlock() { :; }\nvunlock() { :; }\n")
    # Each makes its token only when the other is about to as well.
    (path / "python3").write_text(f'''#!/usr/bin/env bash
case "$*" in
  *"import hf_transfer"*|*"import faster_whisper"*) exit 0 ;;
  *token_hex*) touch "$STACK_HOME/making-$RUNPOD_POD_ID"
    for _ in $(seq 200); do [ "$(ls "$STACK_HOME" | grep -c making-)" = 2 ] && break; /bin/sleep 0.05; done ;;
esac
exec {sys.executable} "$@"
''')
    for p in [start(pods, "pod-x"), start(pods, "pod-y")]:
        p.wait(10)
    logs = [volume / "logs" / p / "stack.log" for p in ("pod-x", "pod-y")]
    assert until(lambda: all("server of" in read(f) for f in logs), 60), [read(f) for f in logs]
    token, text = read(volume / ".stack-token").strip(), [read(f) for f in logs]
    assert re.fullmatch(r"[0-9a-f]{64}", token) and all(f"token {token}" in t for t in text), (token, text)
    assert sum("made one" in t for t in text) == 1
    assert (volume / ".stack-token").stat().st_mode & 0o077 == 0
    assert not [f for f in os.listdir(volume) if f.endswith(".tmp")]


def test_without_a_pod_id_the_log_stays_where_it_was(pods):
    _, volume, _ = pods
    start(pods, None, STACK_TOKEN="t").wait(10)
    assert until(lambda: "ready" in read(volume / "stack.log"), 30), read(volume / "stack.log")
    assert not (volume / "logs").exists()


# ---------------------------------------------------------------- vLLM

def test_vllm_keeps_nothing_and_is_installed_once(pods):
    """Two pods start Gemma at once: one installs vLLM, one at a time makes the first start; prompts and
    outputs are switched off by name, whatever the pod's environment says."""
    repo, volume, path = pods
    (path / "python3").write_text(f'''#!/usr/bin/env bash
if [ "$1 $2" = "-m venv" ]; then
  echo "installed by $RUNPOD_POD_ID" >> "$STACK_HOME/installs"
  /bin/sleep 1
  mkdir -p "$3/bin"
  printf '#!/bin/sh\\nexit 0\\n' > "$3/bin/python"; cp "$3/bin/python" "$3/bin/pip"
  printf '#!/usr/bin/env bash\\necho "$@"; env | grep VLLM_; echo "core $(ulimit -c)"; [ ! -e "$STACK_HOME/compiling" ] || echo OVERLAP
touch "$STACK_HOME/compiling"; /bin/sleep 2; rm "$STACK_HOME/compiling"; touch "$STACK_HOME/up-$RUNPOD_POD_ID"; /bin/sleep 4\\n' > "$3/bin/vllm"
  chmod +x "$3"/bin/*
  exit 0
fi
exec {sys.executable} "$@"
''')
    for pod in ("pod-x", "pod-y"):
        subprocess.run(["bash", str(repo / "scripts" / "start-llmmt.sh")], check=True, stdout=subprocess.DEVNULL,
                       env=env(volume, pod, path, LLMMT="gemma", LLMMT_GPUS_GB="96", LLMMT_POLL_S="0.2",
                               VLLM_DEBUG_LOG_API_SERVER_RESPONSE="True", VLLM_LOGGING_LEVEL="DEBUG"))
    logs = [volume / "logs" / p / "llmmt-gemma.log" for p in ("pod-x", "pod-y")]
    assert until(lambda: all("core" in read(f) for f in logs), 40), [read(f.parent / "llmmt.log") for f in logs]
    for f in logs:
        out = read(f)
        for flag in ("--no-enable-log-requests", "--no-enable-log-outputs", "--no-log-error-stack",
                     "VLLM_DEBUG_LOG_API_SERVER_RESPONSE=False", "VLLM_LOGGING_LEVEL=INFO", "VLLM_NO_USAGE_STATS=1",
                     "core 0", "--revision 52f3f65bc7a02d555763bc923bd1d9094898219d"):
            assert flag in out, out
        assert "OVERLAP" not in out
    assert read(volume / "installs").count("installed") == 1
    assert until(lambda: not [d for d in os.listdir(volume / ".locks") if not d.startswith("started-")], 20)


def test_every_one_time_build_takes_a_lock():
    for name in ("prepare-mt.sh", "prepare-voices.sh", "prepare-fatiman.sh", "prepare-live-stt.sh", "fetch-voices.sh",
                 "start-llmmt.sh", "runpod/runpod-start.sh", "runpod/provision-runpod.sh"):
        text = read(os.path.join(SCRIPTS, name))
        assert re.search(r"^\s*(\[.*\] \|\| |if .*; then )?vlock ", text, re.M), name
