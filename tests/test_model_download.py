"""STACK_DOWNLOAD=1 (server/model_lock.py stage --download): the locked files from a mirror, else from their own
address, whatever either of them does. Real HTTP on this machine; no network, no models.

    python -m pytest tests/test_model_download.py
"""
import hashlib
import http.server
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import model_lock as ml

TOKEN = "mirror-secret"


class Host:
    """A file server with ranges. `say(path, n, headers)` may answer instead: a status; ("cut", bytes), which stops
    after so many; ("stall",); ("to", url), a redirect; ("whole",), which ignores ranges."""
    def __init__(self):
        self.files, self.seen, self.say, self.lock = {}, [], lambda *a: None, threading.Lock()
        host = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                with host.lock:
                    host.seen.append((self.path, dict(self.headers.items())))
                    n = sum(p == self.path for p, _ in host.seen)
                act = host.say(self.path, n, self.headers) or ()
                body = host.files.get(self.path)
                status = act if isinstance(act, int) else 302 if act[:1] == ("to",) else 404 if body is None else 200
                if status != 200:
                    self.send_response(status)
                    if status == 302:
                        self.send_header("location", act[1])
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                r = self.headers.get("range")
                if r and act != ("whole",):
                    a, b = r.split("=")[1].split("-")
                    a, b = int(a), int(b) + 1 if b else len(body)
                    self.send_response(206)
                    self.send_header("content-range", f"bytes {a}-{b - 1}/{len(body)}")
                    body = body[a:b]
                else:
                    self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                if act[:1] == ("stall",):
                    time.sleep(1)
                    self.close_connection = True
                elif act[:1] == ("cut",):
                    self.wfile.write(body[:act[1]])
                    self.close_connection = True
                else:
                    self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tokens(self):
        return {h.get("Authorization") for _, h in self.seen}


@pytest.fixture
def hosts(monkeypatch):
    monkeypatch.setattr(ml, "RANGE", 1000)
    monkeypatch.setattr(ml, "STALL_S", 0.3)
    monkeypatch.setattr(threading.Event, "wait", _quick(threading.Event.wait))
    a, b = Host(), Host()
    yield a, b
    for h in (a, b):
        h.server.shutdown()
        h.server.server_close()


def _quick(wait):
    """The pauses between tries, shortened (not the 15 s between two progress lines)."""
    return lambda self, timeout=None: wait(self, timeout if timeout in (None, 15) else min(timeout, 0.01))


def locked(hosts, data, name="m/a", origin=True, size=True, section="s", mirrored=None):
    mirror, own = hosts
    sha = hashlib.sha256(data).hexdigest()
    mirror.files[f"/m/{sha}"] = data if mirrored is None else mirrored
    own.files[f"/{name}"] = data
    return ml.File(section, name, sha, len(data) if size else None, f"{own.url}/{name}" if origin else None)


def stage(hosts, files, dest, volume=None):
    return ml.stage_from_network(files, volume, str(dest), ml.Mirror(hosts[0].url + "/m", TOKEN))


BIG = os.urandom(5500)


def test_from_the_mirror_in_parts_with_the_token(hosts, tmp_path, capfd):
    files = [locked(hosts, BIG), locked(hosts, b"small", "m/b"), locked(hosts, b"voice", "v/c", size=False)]
    assert stage(hosts, files, tmp_path) == {}
    assert (tmp_path / "m/a").read_bytes() == BIG and (tmp_path / "v/c").read_bytes() == b"voice"
    assert sorted(os.listdir(tmp_path / "m")) == ["a", "b"]                 # nothing half-done
    assert hosts[0].tokens() == {f"Bearer {TOKEN}"} and hosts[1].seen == []
    assert len([p for p, _ in hosts[0].seen if p.endswith(files[0].sha256)]) == 6
    assert TOKEN not in "".join(capfd.readouterr())


@pytest.mark.parametrize("act", [401, 403, 404, 500, ("stall",), ("whole",)])
def test_what_the_mirror_does_not_give_comes_from_its_own_address_without_the_token(hosts, tmp_path, act, capfd):
    hosts[0].say = lambda *a: act
    files = [locked(hosts, BIG), locked(hosts, b"voice", "v/c", size=False)]
    assert stage(hosts, files, tmp_path) == {}
    assert (tmp_path / "m/a").read_bytes() == BIG and (tmp_path / "v/c").read_bytes() == b"voice"
    assert hosts[1].tokens() == {None}
    assert TOKEN not in "".join(capfd.readouterr())


def test_a_redirect_does_not_take_the_token_along(hosts, tmp_path):
    hosts[0].say = lambda path, *a: ("to", hosts[1].url + "/elsewhere")
    hosts[1].files["/elsewhere"] = BIG
    assert stage(hosts, [locked(hosts, BIG)], tmp_path) == {}
    assert hosts[1].tokens() == {None} and "/elsewhere" not in [p for p, _ in hosts[1].seen]


def test_a_broken_connection_goes_on_where_it_stopped(hosts, tmp_path):
    f = locked(hosts, BIG, origin=False)
    hosts[0].say = lambda path, n, h: ("cut", 300) if n <= 12 else None
    assert stage(hosts, [f], tmp_path) == {}
    assert (tmp_path / "m/a").read_bytes() == BIG
    assert any(int(h["Range"].split("=")[1].split("-")[0]) % 1000 == 300 for _, h in hosts[0].seen if "Range" in h)


def test_wrong_bytes_from_the_mirror_are_not_used(hosts, tmp_path, capfd):
    files = [locked(hosts, BIG, mirrored=bytes(5500)), locked(hosts, b"only here", "m/b", origin=False, mirrored=b"other one")]
    bad = stage(hosts, files, tmp_path)
    assert list(bad) == files[1:] and "not the locked ones" in bad[files[1]]
    assert (tmp_path / "m/a").read_bytes() == BIG and os.listdir(tmp_path / "m") == ["a"]


def test_a_file_only_the_mirror_has_is_asked_for_longer(hosts, tmp_path):
    f = locked(hosts, b"madlad", origin=False)
    hosts[0].say = lambda path, n, h: 503 if n <= ml.TRIES - 1 else None
    assert stage(hosts, [f], tmp_path) == {}
    hosts[0].say = lambda *a: 404
    bad = stage(hosts, [f], tmp_path / "again")
    assert bad[f].endswith("the mirror: HTTP 404")


def test_a_mirror_that_is_down_is_left_alone_after_a_while(hosts, tmp_path):
    files = [locked(hosts, b"%d" % i, f"m/{i}") for i in range(200)]
    hosts[0].say = lambda *a: 500
    assert stage(hosts, files, tmp_path) == {}
    assert len(hosts[0].seen) < 200


def test_right_files_on_a_volume_are_used_and_wrong_ones_are_not(hosts, tmp_path):
    files = [locked(hosts, b"here", "m/a"), locked(hosts, b"wrong there", "m/b")]
    v = tmp_path / "volume"
    (v / "m").mkdir(parents=True)
    (v / "m/a").write_bytes(b"here")
    (v / "m/b").write_bytes(b"WRONG there")
    assert stage(hosts, files, tmp_path / "own", str(v)) == {}
    assert (tmp_path / "own/m/b").read_bytes() == b"wrong there"
    assert [p for p, _ in hosts[0].seen] == [f"/m/{files[1].sha256}"] and (v / "m/b").read_bytes() == b"WRONG there"


@pytest.mark.parametrize("url", ["http://example.org/m", "ftp://x/m", "https://user:pw@x/m", "nonsense"])
def test_the_token_is_only_sent_over_https(url):
    with pytest.raises(ml.Refused) as e:
        ml.Mirror(url, TOKEN)
    assert TOKEN not in str(e.value) and "pw" not in str(e.value)


def test_the_command(hosts, tmp_path, monkeypatch, capsys):
    """No volume at all. Lao missing: left out. MADLAD missing: refused, with why."""
    sha = {n: hashlib.sha256(n.encode()).hexdigest() for n in ("core", "madlad", "lao")}
    lock = tmp_path / "models.lock"
    lock.write_text(f"[core] url x - models\n{sha['core']}  4  core  {hosts[1].url}/core\n"
                    f"[madlad] built y - mt\n{sha['madlad']}  6  model.bin\n"
                    f"[fclao] built z - lao\n{sha['lao']}  3  a\n")
    hosts[1].files["/core"] = b"core"
    hosts[0].files[f"/m/{sha['madlad']}"] = b"madlad"
    monkeypatch.setattr(ml.read, "__defaults__", (str(lock),))
    monkeypatch.setenv("STACK_REFUSED_FILE", str(tmp_path / "refused"))
    monkeypatch.setenv("STACK_MODELS_URL", hosts[0].url + "/m/")
    run = ["stage", "--download", "--volume", str(tmp_path / "none"), "--to", str(tmp_path / "own"), "--sections", "core,madlad,fclao"]
    monkeypatch.setenv("STACK_MODELS_TOKEN", TOKEN)
    assert ml.main(run) == ml.MISSING and not (tmp_path / "refused").exists()     # named sections: one is left out
    assert (tmp_path / "own/mt/model.bin").read_bytes() == b"madlad" and "STACK_MODELS_TOKEN" not in os.environ
    assert "fclao could not be downloaded: the mirror: HTTP 404: going on without it" in capsys.readouterr().out
    monkeypatch.setenv("STACK_MODELS_URL", "")
    os.unlink(tmp_path / "own/mt/model.bin")
    assert ml.main(run) == ml.MISSING
    assert "mt/model.bin (no address for it)" in (tmp_path / "refused").read_text()
