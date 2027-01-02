#!/usr/bin/env python3
"""Write models.lock (server/model_lock.py): the sha256 and size of every model file the stack may load.

    python3 scripts/lock-models.py                                 # refresh, same revisions as the config names
    python3 scripts/lock-models.py --built madlad=/path/to/dir     # also record a built model's files
    python3 scripts/lock-models.py --file omniASR-LLM-300M.pt=/path    # hash a local copy, not a download

The shared models' revisions are languages.toml's [models]; the others are REVISIONS below. Change one deliberately,
run this, and review the diff. For large files (Git LFS) the sha256 is the one Hugging Face records for that
revision; small files are downloaded and hashed, and those at a plain URL too. What is there for a built section
(made by scripts/fill-volume.sh from a pinned release) is kept until --built names a new build. Needs no token:
nothing here is gated. Standard library only.
"""
import argparse
import fnmatch
import hashlib
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import model_lock  # noqa: E402

# Repositories languages.toml names without a revision, and the ones a service or vLLM loads.
REVISIONS = {
    "google/gemma-4-31B-it-qat-w4a16-ct": "52f3f65bc7a02d555763bc923bd1d9094898219d",
    "RedHatAI/gemma-4-31B-it-FP8-dynamic": "260f2143947c491ee6c2885706df5564d80473b7",
    "xiaomi-research/MiLMMT-46-12B-v1.0": "a27dbbb37142ff076990820a1c9f0827beb5d6ea",
    "multilingual-tts/VITS-OpenBible-Haitian-Creole": "0fdf90dcab40543c928a77ca5d283bec2c1e498b",
    "facebook/mms-tts-hat": "0ea3b8deddbce7014e3b830517c36b538c33df12",
    "facebook/mms-tts-khm": "d10bc04c97208d31fa61cf46074c02f12f887534",
    "facebook/mms-tts-lao": "6b43d7f355b5d185b1dbc8f2b804a720dbe28417",
    "facebook/mms-tts-tgl": "79182edde3d60484a9e7a666240917f454138a0b",
    "Nukthean/krama-asr-khmer": "1813eb4dbf20fb5f800aa99a1ea9523dd592b13a",        # krama_batch.py PT_REVISION
    "nvidia/nemotron-speech-streaming-en-0.6b": "ebe59e5a817142986528bbbee5dba8db7b38ed50",    # nemotron-stt/hearing.py
    "jsbeaudry/Fatiman-TTS-v2": "e61a0a645cd616dc52fb70ff684640a1cb506bd0",        # fatiman_tts.py
}
META = "https://dl.fbaipublicfiles.com/mms/"
SILERO = "https://raw.githubusercontent.com/snakers4/silero-vad/v6.2/"
TEXT = ["*.json", "*.jinja", "LICENSE*", "*.model", "*.txt"]
HEADER = """\
# Every model file the stack may load, by sha256. Written by scripts/lock-models.py; read by server/model_lock.py,
# whose header says what the lines are. Refresh it deliberately and review the diff. Piper's voices: voices.lock.
# A program among them (krama_asr.py, VoxCPM2's tokenizer, language ID's hyperparams.yaml) or a pickled file
# (.pt, .pth, .ckpt) can run code when it is loaded: read it, or trust its author, before a new hash goes in here.
"""


def get(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(8 << 20), b""):
            h.update(b)
    return h.hexdigest(), os.path.getsize(path)


def hf_files(repo, rev, want):
    """[(sha256, bytes, file)] of the files of repo @ rev that match `want`."""
    out, url = [], f"https://huggingface.co/api/models/{repo}/tree/{rev}?recursive=true"
    for e in json.loads(get(url)):
        # "*" stops at a directory here: repositories keep training and evaluation files in theirs.
        if e["type"] != "file" or not any(fnmatch.fnmatch(e["path"], w) and e["path"].count("/") == w.count("/")
                                          for w in want):
            continue
        if e.get("lfs"):
            out.append((e["lfs"]["oid"], e["lfs"]["size"], e["path"]))
        else:
            b = get(f"https://huggingface.co/{repo}/resolve/{rev}/{e['path']}")
            if len(b) != e["size"]:
                sys.exit(f"{repo} {e['path']}: {len(b)} bytes, the Hub says {e['size']}")
            out.append((hashlib.sha256(b).hexdigest(), len(b), e["path"]))
    for w in want:
        if "*" not in w and w not in [f for _, _, f in out]:
            sys.exit(f"{repo} @ {rev}: no {w}")
    return sorted(out, key=lambda x: x[2])


def plan():
    """[(section, kind, ref, revision, directory, files wanted or [(file, url)])]"""
    import stack_config as c
    table, _ = c.load()
    m, _ = c.load_models()
    kokoro = sorted({f"voices/{e['kokoro'].split(':')[1]}.pt" for t in table.values()
                     for e in (t, t.get("commercial", {})) if e.get("kokoro")})
    omni = lambda f: (f"{hashlib.sha1((META + f).encode()).hexdigest()[:24]}/{f}", META + f)  # noqa: E731  (fairseq2's cache)
    out = [
        ("whisper", "hf", model_lock.WHISPER_REPOS[m["whisper"]["model"]], m["whisper"]["revision"], "hub",
         ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]),
        ("lid", "hf", m["lid"]["repo"], m["lid"]["revision"], "hub", ["hyperparams.yaml", "*.ckpt", "label_encoder.txt", "config.json"]),
        ("omnilingual", "url", m["omnilingual"]["card"], "-", "fairseq2-cache",
         [omni("omniASR-LLM-300M.pt"), omni("omniASR_tokenizer.model")]),
        ("hymt", "hf", m["hymt"]["repo"], m["hymt"]["revision"], "hub", ["*.safetensors", *TEXT]),
        ("madlad", "built", f"{m['madlad']['repo']}@{m['madlad']['revision']}", "-", "mt/madlad7b-ct2", None),
        ("kokoro", "hf", m["kokoro"]["repo"], m["kokoro"]["revision"], "hub", ["config.json", "kokoro-v1_0.pth", *kokoro]),
        ("voxcpm", "hf", m["voxcpm"]["repo"], m["voxcpm"]["revision"], "hub", ["*.safetensors", "*.pth", "*.py", *TEXT]),
        ("fatiman", "hf", "jsbeaudry/Fatiman-TTS-v2", None, "models/fatiman",
         ["model.safetensors", "tokenizer.json", "config.template.yaml", "voices/*"]),
        ("krama", "hf", "Nukthean/krama-asr-khmer", None, "models/krama-pt",
         ["model.safetensors", "config.json", "vocab.json", "krama_asr.py"]),
        ("nemotron", "hf", "nvidia/nemotron-speech-streaming-en-0.6b", None, "hub", ["model.safetensors", "*.json", "README.md"]),
        ("fclao", "built", "LuoYiSULIXAY/fastconformer-streaming-lao@588013019e5315d5fab95d6f1442ec0b57edd824", "-",
         "models/fc-lao", None),
        ("silero-onnx", "url", "silero-vad-v6.2", "-", "models",
         [("silero_vad.onnx", SILERO + "src/silero_vad/data/silero_vad.onnx")]),
        ("coqui-ht", "hf", "multilingual-tts/VITS-OpenBible-Haitian-Creole", None, "hub",
         ["config.json", "model_last.pth", "speakers.pth"]),
    ]
    out += [(f"mms-{x}", "hf", f"facebook/mms-tts-{x}", None, "hub", ["model.safetensors", "*.json"])
            for x in ("hat", "khm", "lao", "tgl")]
    out += [(n, "hf", r, None, "hub", ["*.safetensors", *TEXT]) for n, r in (
        ("gemma-w4", "google/gemma-4-31B-it-qat-w4a16-ct"), ("gemma-fp8", "RedHatAI/gemma-4-31B-it-FP8-dynamic"),
        ("milmmt", "xiaomi-research/MiLMMT-46-12B-v1.0"))]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--built", action="append", default=[], metavar="SECTION=DIR")
    ap.add_argument("--file", action="append", default=[], metavar="NAME=PATH")
    a = ap.parse_args()
    built, local = dict(x.split("=", 1) for x in a.built), dict(x.split("=", 1) for x in a.file)
    old = model_lock.read() if os.path.exists(model_lock.LOCK) else {}
    text = HEADER
    for name, kind, ref, rev, where, want in plan():
        if kind == "hf":
            rev = rev or REVISIONS[ref]
            files = hf_files(ref, rev, want)
        elif kind == "url":
            files = []
            for path, url in want:
                base = os.path.basename(path)
                if base in local:
                    sha, n = hash_file(local[base])
                else:
                    b = get(url)
                    sha, n = hashlib.sha256(b).hexdigest(), len(b)
                files.append((sha, n, f"{path}  {url}"))
        elif name in built:
            files = [(*hash_file(os.path.join(built[name], f)), f) for f in sorted(os.listdir(built[name]))
                     if f != "PROVENANCE.txt"]
        else:
            o = old.get(name)
            files = [(f.sha256, f.size, f.path[len(o.dir) + 1:]) for f in o.files] if o and o.ref == ref else []
            if not files:
                print(f"NOTE: [{name}] has no checksums: build it (scripts/fill-volume.sh), then --built {name}=<dir>")
        text += f"\n[{name}] {kind} {ref} {rev} {where}\n" + "".join(f"{s}  {n}  {f}\n" for s, n, f in files)
        print(f"{name:14} {len(files):3} files {sum(n for _, n, _ in files) / 1e9:7.2f} GB")
    with open(model_lock.LOCK, "w", encoding="utf-8") as f:
        f.write(text)
    model_lock.read()


if __name__ == "__main__":
    main()
