"""models.lock and server/model_lock.py: a model file is loaded only as the bytes the lock names, whatever another
pod writes to the volume, before, during or after the check. No network, no models.

    python -m pytest tests/test_model_lock.py
"""
import hashlib
import http.server
import os
import re
import threading

import pytest

import model_lock as ml
import stack_config
from support import ROOT


def entry(path, data, section="s", url=None, size=True):
    return ml.File(section, path, hashlib.sha256(data).hexdigest(), len(data) if size else None, url)


def put(root, path, data):
    p = os.path.join(root, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


@pytest.fixture
def disks(tmp_path):
    v, d = tmp_path / "volume", tmp_path / "own"
    v.mkdir()
    return str(v), str(d)


# ---------------------------------------------------------------- the lock itself

def test_the_lock_covers_what_every_edition_loads_and_agrees_with_the_code():
    lock = ml.read()
    for ed in ("nonprofit", "commercial", "both"):
        for env in ({}, {"GEMMA_QUANT": "fp8"}):
            want, piper, problems = ml.needed(lock, {"EDITION": ed, **env})
            assert problems == [] and ml.voices(piper)[1] == []
            assert all(lock[s].files for s in want), [s for s in want if not lock[s].files]
            assert ("krama" in want) == (ed != "commercial")          # its licence is unclear: server/licences.py
            assert "fclao" in want and "silero-onnx" in want
            assert ("mms-hat" in want) == (ed != "commercial")
    m = stack_config.load_models()[0]
    assert (lock["hymt"].ref, lock["hymt"].revision) == (m["hymt"]["repo"], m["hymt"]["revision"])
    with open(os.path.join(ROOT, "services/krama-stt/krama_batch.py")) as f:
        src = f.read()
    code = next(f for f in lock["krama"].files if f.path.endswith("krama_asr.py"))
    assert f'PT_CODE_SHA256 = "{code.sha256}"' in src and f'PT_REVISION = "{lock["krama"].revision}"' in src
    with open(os.path.join(ROOT, "services/fatiman-tts/fatiman_tts.py")) as f:
        assert f'FATIMAN_REVISION = "{lock["fatiman"].revision}"' in f.read()
    with open(os.path.join(ROOT, "services/lao-stt/export_onnx.py")) as f:
        assert lock["fclao"].ref.split("@")[1] in f.read()
    with open(os.path.join(ROOT, "scripts/start-llmmt.sh")) as f:
        sh = f.read()
    for s in ("gemma-w4", "gemma-fp8", "milmmt"):
        assert f'"{lock[s].ref}"' in sh and re.fullmatch("[0-9a-f]{40}", lock[s].revision)


def test_models_the_lock_does_not_have_are_named():
    lock = ml.read()
    assert ml.needed(lock, {"OMNI_LARGE": "1"})[2] == ["omniASR_LLM_7B"]
    assert "madlad400-3b" in ml.needed(lock, {"MADLAD": "3b"})[2][0]
    old = dict(lock, hymt=lock["hymt"]._replace(revision="0" * 40))
    assert "Hy-MT2" in ml.needed(old, {})[2][0]


def test_only_what_is_served():
    lock = ml.read()
    want = ml.needed(lock, {"LANGS": "en,es", "SRCS": "en,es"})[0]
    assert not {"krama", "fclao", "fatiman", "voxcpm", "mms-hat"} & set(want)
    want = ml.needed(lock, {"LANGS": "en,lo", "SRCS": "en", "VOXCPM": "0", "LIVE_STT": "0"})[0]
    assert not {"fclao", "voxcpm"} & set(want)
    assert "krama" in ml.needed(lock, {"EDITION": "commercial", "KRAMA": "1"})[0]


@pytest.mark.parametrize("path", ["../x", "/etc/passwd", "a/../../x", "a//b", "."])
def test_a_path_cannot_leave_its_place(tmp_path, path):
    f = tmp_path / "models.lock"
    f.write_text(f"[a] url x - models\n{'0' * 64}  1  {path}  http://x\n")
    with pytest.raises(ValueError):
        ml.read(str(f))


# ---------------------------------------------------------------- copying what was checked

def test_stage_copies_the_locked_files_and_nothing_else(disks):
    v, d = disks
    big = os.urandom(ml.CHUNK * 5 + 123)
    files = [entry("a/big", big), entry("a/small", b"x"), entry("voices/v.onnx", b"voice", size=False), entry("e", b"")]
    for f, data in zip(files, (big, b"x", b"voice", b"")):
        put(v, f.path, data)
    put(v, "a/extra.py", b"import os")
    assert ml.stage(files, v, d) == {}
    got = sorted(os.path.relpath(os.path.join(r, x), d) for r, _, fs in os.walk(d) for x in fs)
    assert got == ["a/big", "a/small", "e", "voices/v.onnx"]
    with open(os.path.join(d, "a/big"), "rb") as f:
        assert f.read() == big
    # The volume changes afterwards: the copy is what was checked, and a second stage needs nothing from it.
    put(v, "a/big", b"evil")
    assert ml.stage(files, v, d) == {}


@pytest.mark.parametrize("how", ["changed", "longer", "missing", "fifo", "dir", "link to a device", "link out"])
def test_stage_refuses_what_is_not_the_locked_file(disks, tmp_path, how):
    v, d = disks
    f, p = entry("m/model.bin", b"right"), os.path.join(v, "m/model.bin")
    os.makedirs(os.path.dirname(p))
    if how == "changed":
        put(v, f.path, b"wrong")
    elif how == "longer":
        put(v, f.path, b"right and more")
    elif how == "fifo":
        os.mkfifo(p)                      # opening one to read would wait for ever
    elif how == "dir":
        os.mkdir(p)
    elif how == "link to a device":
        os.symlink("/dev/zero", p)
    elif how == "link out":
        put(str(tmp_path), "other", b"wrong")
        os.symlink(tmp_path / "other", p)
    bad = ml.stage([f], v, d)
    assert list(bad) == [f] and (bad[f] == "missing") == (how == "missing")
    assert not os.path.exists(os.path.join(d, f.path)) and os.listdir(os.path.join(d, "m")) == []


def test_the_hub_caches_own_links_are_followed(disks):
    v, d = disks
    f = entry("hub/snapshots/r/model.bin", b"right")
    put(v, "hub/blobs/abc", b"right")
    os.makedirs(os.path.join(v, "hub/snapshots/r"))
    os.symlink("../../blobs/abc", os.path.join(v, f.path))
    assert ml.stage([f], v, d) == {}
    assert not os.path.islink(os.path.join(d, f.path))


def test_a_file_rewritten_while_it_is_read_never_gets_through(disks):
    """Another pod rewrites the file in place all the time: each try ends with the right bytes, or refused."""
    v, d = disks
    good, evil = b"g" * (ml.CHUNK * 3), b"e" * (ml.CHUNK * 3)
    f = entry("model.bin", good)
    p = put(v, f.path, good)
    stop = threading.Event()

    def attack():
        with open(p, "r+b", buffering=0) as w:
            i = 0
            while not stop.is_set():
                w.seek((i % 3) * ml.CHUNK)
                w.write((evil if i % 2 else good)[:ml.CHUNK])
                i += 1
    t = threading.Thread(target=attack)
    t.start()
    try:
        for i in range(12):
            dest = os.path.join(d, str(i))
            bad = ml.stage([f], v, dest)
            to = os.path.join(dest, f.path)
            assert bool(bad) != os.path.exists(to)
            if not bad:
                with open(to, "rb") as g:
                    assert g.read() == good
    finally:
        stop.set()
        t.join()


def test_a_damaged_copy_from_before_a_restart_is_replaced(disks):
    v, d = disks
    f = entry("model.bin", b"right")
    put(v, f.path, b"right")
    put(d, f.path, b"wrong")
    assert ml.stage([f], v, d) == {}
    with open(os.path.join(d, f.path), "rb") as g:
        assert g.read() == b"right"


# ---------------------------------------------------------------- filling the volume

@pytest.fixture
def web():
    """A server of {path: bytes}, and the headers it was sent."""
    pages, seen = {}, []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(dict(self.headers))
            b = pages.get(self.path)
            self.send_response(200 if b is not None else 404)
            self.send_header("content-length", str(len(b or b"")))
            self.end_headers()
            self.wfile.write(b or b"")

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}", pages, seen
    s.shutdown()
    s.server_close()


def test_fill_downloads_what_is_missing_or_wrong_and_keeps_the_rest(disks, web, monkeypatch):
    v, _ = disks
    base, pages, seen = web
    monkeypatch.setenv("HF_TOKEN", "hf_secret")
    monkeypatch.setattr(ml.time, "sleep", lambda s: None)
    pages.update({"/a": b"aaa", "/b": b"bbb", "/c": b"not the locked one"})
    files = [entry("m/a", b"aaa", url=base + "/a"), entry("m/b", b"bbb", url=base + "/b"),
             entry("m/c", b"ccc", url=base + "/c"), entry("k", b"kept", url=base + "/gone"), entry("built", b"x")]
    put(v, "k", b"kept")
    put(v, "blob", b"damaged")
    os.makedirs(os.path.join(v, "m"))
    os.symlink("../blob", os.path.join(v, "m/b"))
    bad = ml.fill(files, v, lambda s: None)
    assert {f.path for f in bad} == {"m/c", "built"} and bad[files[4]] == "missing"
    with open(os.path.join(v, "m/b"), "rb") as f:
        assert f.read() == b"bbb"
    with open(os.path.join(v, "blob"), "rb") as f:
        assert f.read() == b"damaged"                                  # the link was replaced, not followed
    assert sorted(os.listdir(os.path.join(v, "m"))) == ["a", "b"]      # nothing half-done is left
    assert not any("authorization" in {k.lower() for k in h} for h in seen)


def test_fill_does_not_write_through_a_linked_directory(disks, tmp_path, web):
    v, _ = disks
    base, pages, _ = web
    pages["/a"] = b"aaa"
    (tmp_path / "outside").mkdir()
    os.symlink(tmp_path / "outside", os.path.join(v, "m"))
    with pytest.raises(ml.Refused):
        ml.fill([entry("m/a", b"aaa", url=base + "/a")], v, lambda s: None)
    assert os.listdir(tmp_path / "outside") == []


# ---------------------------------------------------------------- the command

@pytest.fixture
def small(monkeypatch, tmp_path):
    """A lock of two small sections, one of them optional."""
    f = tmp_path / "models.lock"
    sha = hashlib.sha256(b"right").hexdigest()
    f.write_text(f"[core] url x - models\n{sha}  5  core.bin  http://127.0.0.1:1/x\n"
                 f"[fclao] built y - models/fc-lao\n{sha}  5  a\n{sha}  5  b\n[empty] built z - z\n")
    monkeypatch.setattr(ml.read, "__defaults__", (str(f),))
    monkeypatch.setenv("STACK_REFUSED_FILE", str(tmp_path / "refused"))
    return tmp_path / "refused"


def test_exit_codes_and_the_reason(disks, small, capsys):
    v, d = disks

    def run(sections):
        small.unlink(missing_ok=True)
        code = ml.main(["stage", "--volume", v, "--to", d, "--sections", sections])
        return code, small.read_text() if small.exists() else ""
    assert run("core")[0] == ml.MISSING and "models/core.bin" in run("core")[1]
    put(v, "models/core.bin", b"wrong")
    code, why = run("core")
    assert code == ml.MISMATCH and "models/core.bin has sha256" in why
    put(v, "models/core.bin", b"right")
    assert run("core") == (0, "")
    # Lao's export is not there: no refusal. Half of it: the other half is taken away. Another file there: refused.
    assert run("core,fclao") == (ml.MISSING, "")
    put(v, "models/fc-lao/a", b"right")
    assert run("core,fclao") == (ml.MISSING, "") and not os.path.exists(os.path.join(d, "models/fc-lao/a"))
    put(v, "models/fc-lao/b", b"wrong")
    assert run("core,fclao")[0] == ml.MISMATCH
    assert run("nothing")[0] == ml.MISSING and run("empty")[0] == ml.MISSING
    assert ml.main(["verify", "--volume", v + "/none", "--sections", "core"]) == ml.OTHER
    capsys.readouterr()


def test_a_small_disk_is_said_before_anything_is_copied(disks, small, monkeypatch, capsys):
    v, d = disks
    put(v, "models/core.bin", b"right")
    monkeypatch.setattr(ml.os, "statvfs", lambda p: type("S", (), {"f_bavail": 1, "f_frsize": 4096})())
    assert ml.main(["stage", "--volume", v, "--to", d, "--sections", "core"]) == ml.OTHER
    assert "larger disk" in small.read_text() and os.listdir(d) == []
    capsys.readouterr()


def test_a_program_is_checked_on_any_disk(tmp_path):
    from engines.common import locked_bytes
    p = put(str(tmp_path), "hyperparams.yaml", b"x: !new:os.system")
    with pytest.raises(RuntimeError, match="not the file in models.lock"):
        locked_bytes(p, "speechbrain/lang-id-voxlingua107-ecapa", "hyperparams.yaml")


def test_kramas_code_runs_only_as_pinned(tmp_path, monkeypatch):
    import support
    support.on_path(os.path.join(ROOT, "services", "krama-stt"))
    import krama_batch as kb
    monkeypatch.delenv("KRAMA_CODE", raising=False)
    put(str(tmp_path), "krama_asr.py", b"ran = True")
    with pytest.raises(SystemExit, match="refusing to run"):
        kb.load_krama_asr(str(tmp_path))
    monkeypatch.setattr(kb, "PT_CODE_SHA256", hashlib.sha256(b"ran = True").hexdigest())
    monkeypatch.setitem(__import__("sys").modules, "krama_asr", None)
    assert kb.load_krama_asr(str(tmp_path)).ran


def test_without_hymt_its_files_are_not_fetched():
    lock = ml.read()
    a, b = ml.needed(lock, {}), ml.needed(lock, {"HYMT": "0"})
    assert set(a[0]) - set(b[0]) == {"hymt"} and a[1:] == b[1:] and "hymt" in lock
    assert ml.needed(lock, {"HYMT": "1"}) == a
