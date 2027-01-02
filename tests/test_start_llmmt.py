"""scripts/start-llmmt.sh's choice of whether, and where, to start Gemma 4 (and MiLMMT-46, never in commercial)
beside the stack: its dry run against stand-in GPU sizes. No GPU, no vLLM.

    python -m pytest tests/test_start_llmmt.py
"""
import os
import subprocess

from support import ROOT


def plan(gpus, *args, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("LLMMT", "EDITION", "OMNI_LARGE", "STACK_PROFILE", "HYMT")}
    e.update(LLMMT_DRY_RUN="1", LLMMT_GPUS_GB=gpus, **env)
    return subprocess.run(["bash", os.path.join(ROOT, "scripts", "start-llmmt.sh"), *args], env=e,
                          capture_output=True, text=True, check=True).stdout


def test_one_card_needs_room_beside_the_stack():
    """The stack 45 (37, krama 4, Fatiman 4), Gemma at 4 bits 32, and 2 to spare."""
    assert "gemma on GPU 0 (96 GB, vLLM share 0.33)" in plan("96")
    assert "gemma on GPU 0 (80 GB, vLLM share 0.40)" in plan("80")       # a real 80 GB card: 80 or 79, by make
    assert "gemma on GPU 0 (79 GB, vLLM share 0.41)" in plan("79")
    assert "no room" in plan("78") and "no room" in plan("48")
    # nvidia-smi's 97887 MiB on a 96 GB card is 95 here: with the 7B, 53 + 32 + 2 = 87.
    for edition in ("nonprofit", "commercial"):
        assert "gemma on GPU 0 (95 GB, vLLM share 0.34)" in plan("95", OMNI_LARGE="1", EDITION=edition)
    assert "no room" in plan("80", OMNI_LARGE="1") and "no room" in plan("86", OMNI_LARGE="1")
    assert "no room" in plan("")                          # no GPU seen


def test_several_cards_put_gemma_on_the_last():
    assert "gemma on GPU 1 (48 GB, vLLM share 0.85)" in plan("48 48")
    assert "no room" in plan("24 24")
    assert "no room" in plan("48 48", STACK_PROFILE="cuda-2gpu")   # recognition and voices are there
    assert "gemma on GPU 1 (80 GB, vLLM share 0.40)" in plan("80 80", STACK_PROFILE="cuda-2gpu")


def test_operator_choices():
    assert "off" in plan("96", LLMMT="0")
    assert "gemma milmmt on GPU 1 (48 GB, vLLM share 0.42)" in plan("48 48", LLMMT="gemma,milmmt")
    assert "gemma on GPU 0" in plan("48", LLMMT="gemma")      # forced: no room check


def test_commercial_starts_gemma_not_milmmt():
    """Gemma 4 is Apache-2.0; MiLMMT-46 (Gemma terms, restricted) stays out of commercial."""
    out = plan("96", EDITION="commercial")
    assert "gemma on GPU 0 (96 GB, vLLM share 0.33)" in out and "milmmt" not in out
    out = plan("48 48", EDITION="commercial", LLMMT="gemma,milmmt")
    assert "not starting milmmt (xiaomi-research/MiLMMT-46-12B-v1.0): EDITION=commercial leaves it out" in out
    assert "gemma on GPU 1 (48 GB, vLLM share 0.85)" in out     # one model: the single-model share
    out = plan("96", EDITION="commercial", LLMMT="milmmt")
    assert "not starting milmmt" in out and "nothing to start in commercial" in out and " on GPU " not in out
    assert "no room" in plan("48", EDITION="commercial")       # auto still checks the room



def test_gemma_fp8_needs_44_gb_of_room():
    """GEMMA_QUANT=fp8 (eval/2026-12-gemma-precision-domain): ~32 GB of weights, so 44 GB at least."""
    assert "gemma on GPU 0 (95 GB, vLLM share 0.51); Gemma weights fp8" in plan("95", GEMMA_QUANT="fp8", HYMT="1")   # 45+44+2
    assert "gemma on GPU 0 (93 GB, vLLM share 0.49); Gemma weights fp8" in plan("93", GEMMA_QUANT="fp8", HYMT="1")   # H100 NVL
    assert "no room" in plan("90", GEMMA_QUANT="fp8", HYMT="1")
    assert "no room" in plan("95", GEMMA_QUANT="fp8", OMNI_LARGE="1", HYMT="1")   # 53 + 44 + 2 = 99
    # In Hy-MT2's place (HYMT=auto), 8 less: 83, and 91 with the 7B. Never one 80 GB card.
    assert "Gemma weights fp8" in plan("83", GEMMA_QUANT="fp8") and "no room" in plan("82", GEMMA_QUANT="fp8")
    assert "Gemma weights fp8" in plan("93", GEMMA_QUANT="fp8", OMNI_LARGE="1")
    assert "no room" in plan("90", GEMMA_QUANT="fp8", OMNI_LARGE="1")
    assert "no room" in plan("47 47", GEMMA_QUANT="fp8")                # its own card needs 44 + 4
    assert "gemma on GPU 1 (80 GB, vLLM share 0.92); Gemma weights fp8" in plan("48 80", GEMMA_QUANT="fp8")
    assert "Gemma weights w4" in plan("96")


def test_fp8_takes_49_gb_where_the_card_has_them():
    """What it takes, the stack and 4 GB are never more than the card; and no card that had room at 44 loses it."""
    import re

    def fp8(total, stack, **env):
        out = plan(str(total), GEMMA_QUANT="auto", **env)
        gb = float(re.search(r"vLLM share ([\d.]+)\); Gemma weights fp8", out)[1]) * total
        assert gb + stack + 4 <= total + 0.5 and gb >= 43.5
        return round(gb)
    assert fp8(95, 37) == fp8(93, 37) == fp8(141, 37) == 49              # RTX PRO 6000, H100 NVL, H200
    assert fp8(95, 45, OMNI_LARGE="1") == 46 and fp8(93, 45, OMNI_LARGE="1") == 44 and fp8(85, 37) == 44
    assert "vLLM share 0.46)" in plan("95", GEMMA_QUANT="fp8", GEMMA_GB="44")          # as asked
    assert "gemma on GPU 1 (48 GB, vLLM share 0.92)" in plan("48 48", GEMMA_QUANT="fp8")
    assert "vLLM share 0.34); Gemma weights w4" in plan("95") and "vLLM share 0.85); Gemma weights w4" in plan("48 48")


def test_the_live_recognisers_are_counted():
    """krama (Khmer, 4 GB on the GPU) and Fatiman (Haitian Creole's voice, 4 GB) are in the stack's share when this
    start runs them; FastConformer Lao is on the CPU."""
    def stack(**env):
        return plan("10", **env).split("beside the stack's ")[1].split(" GB")[0]
    assert stack() == "45" and stack(EDITION="both") == "45"
    assert stack(EDITION="commercial") == "41" and stack(EDITION="commercial", KRAMA="1") == "45"
    assert stack(LANGS="en,lo", SRCS="en,lo") == "37"
    assert stack(LANGS="en", SRCS="km") == "41" and stack(LANGS="en,km", SRCS="en", LIVE_STT="0") == "37"
    assert stack(KRAMA_GPU_MEM_GB="5.5", FATIMAN="0") == "43"


def test_gemma_auto_takes_the_best_that_fits():
    for edition in ("nonprofit", "commercial", "both"):
        def auto(gpus, **env):
            return plan(gpus, GEMMA_QUANT="auto", EDITION=edition, **env)
        assert "gemma on GPU 0 (95 GB, vLLM share 0.52); Gemma weights fp8" in auto("95")
        # An 80 GB card: 4 bits, in commercial too, where 8 bits would fit with 2 to spare but not 4.
        assert "gemma on GPU 0 (80 GB, vLLM share 0.40); Gemma weights w4" in auto("80")
        assert "Gemma weights fp8" in auto("93", OMNI_LARGE="1")              # 45 + 44 + 4: an H100 NVL with the 7B
        least = 81 if edition == "commercial" else 85
        assert "Gemma weights fp8" in auto(str(least)) and "Gemma weights w4" in auto(str(least - 1))
        assert plan("80", "hymt", GEMMA_QUANT="auto", EDITION=edition).strip() == "1"
        assert "Gemma weights fp8" in auto("95", OMNI_LARGE="1")
        assert "Gemma weights w4" in auto("95", OMNI_LARGE="1", HYMT="1")
        assert "no room" in auto("74")             # w4 stands beside Hy-MT2, and counts it
        assert "no room" in auto("47")
        assert "gemma on GPU 1 (47 GB, vLLM share 0.85); Gemma weights w4" in auto("47 47")


def test_an_unattended_start_never_forces_gemma_in():
    assert "no room" in plan("48", LLMMT="gemma", STACK_UNTRUSTED_VOLUME="1")
    assert "gemma on GPU 0" in plan("80", LLMMT="gemma", STACK_UNTRUSTED_VOLUME="1")


def test_gemma_quant_is_checked():
    e = {k: v for k, v in os.environ.items() if k not in ("LLMMT", "EDITION", "OMNI_LARGE", "STACK_PROFILE")}
    e.update(LLMMT_DRY_RUN="1", LLMMT_GPUS_GB="96", GEMMA_QUANT="fp4")
    r = subprocess.run(["bash", os.path.join(ROOT, "scripts", "start-llmmt.sh")], env=e, capture_output=True, text=True)
    assert r.returncode == 1 and "GEMMA_QUANT must be w4 or fp8" in r.stdout


def test_hymt_is_left_out_only_for_gemma_at_8_bits(tmp_path):
    """`start-llmmt.sh hymt`: what the starts ask before they fetch or load a model. 1: load Hy-MT2."""
    def hymt(gpus, **env):
        return plan(gpus, "hymt", **env).strip()
    for quant in ("fp8", "auto"):
        assert hymt("95", GEMMA_QUANT=quant) == "0"
        assert hymt("95", GEMMA_QUANT=quant, HYMT="1") == "1"            # the way back
        assert hymt("80", GEMMA_QUANT=quant) == "1"                      # w4, or none
        assert hymt("95", GEMMA_QUANT=quant, LLMMT="0") == "1"
        assert hymt("95", GEMMA_QUANT=quant, LLMMT="milmmt") == "1"
        assert hymt("48 95", GEMMA_QUANT=quant, LLMMT="gemma,milmmt") == "0"
    assert hymt("95") == "1" and hymt("95", HYMT="0") == "0" and hymt("") == "1"
    # The start itself, once told, chooses the same.
    assert "Gemma weights fp8" in plan("85", GEMMA_QUANT="auto", HYMT="0")
    assert "Gemma weights w4" in plan("85", GEMMA_QUANT="auto", HYMT="1")
    # An unattended pod without vLLM installs none, so Gemma will not come.
    assert hymt("95", GEMMA_QUANT="fp8", STACK_UNTRUSTED_VOLUME="1", VLLM_VENV=str(tmp_path)) == "1"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/vllm").touch(mode=0o755)
    assert hymt("95", GEMMA_QUANT="fp8", STACK_UNTRUSTED_VOLUME="1", VLLM_VENV=str(tmp_path)) == "0"


def test_attention_is_asked_of_gemma_only_for_alignatt_at_8_bits_with_heads(tmp_path):
    heads = tmp_path / "heads.json"
    heads.write_text('{"pairs": {"en-es": {"heads": "33.17,31.5"}, "en-fr": {"heads": "31.5,9.2"}, "en-de": {"heads": "40.1", "pass": false}}}')
    told = "Gemma answers what its heads 9.2,31.5,33.17 read"
    on = {"LITHOS_ALIGNATT_HEADS": str(heads), "GEMMA_QUANT": "fp8", "LITHOS_STREAM_POLICY": "alignatt"}
    assert told in plan("95", **on) and told in plan("95", **{**on, "LITHOS_STREAM_POLICY": "agree", "GEMMA_ATTENTION": "1"})
    assert "attention" not in plan("95", **{**on, "LITHOS_STREAM_POLICY": "sentence"}) and told not in plan("95", **{
        **on, "LITHOS_STREAM_POLICY": "sentence"})
    for other in ({"GEMMA_QUANT": "w4"}, {"LITHOS_ALIGNATT_HEADS": str(tmp_path / "none.json")}):
        out = plan("95", **{**on, **other})
        assert "no attention from Gemma" in out and "gemma on GPU 0" in out
