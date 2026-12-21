"""Tests for subtitler_core (run: .venv/bin/python -m pytest tests -q).

Golden PNGs in tests/golden/ were rendered by the Renderer *before* the web-app refactor
(build step B1); default-arg output must stay pixel-identical. encode_argv.json holds the
ffmpeg argv burn() used before encode_cmd() was split out ("LIST" = the concat list path).
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import subtitler_core as core

GOLDEN = Path(__file__).resolve().parent / "golden"
W, H = 1080, 1920


def _line(it, en, speaker=1):
    return {"start": 0.0, "end": 2.0, "speaker": speaker,
            "tokens": core.parse_it(it) if it else [], "en": en}


CAPTIONS = {
    "plain": _line("ciao a tutti, come state?", "hi everyone, how are you?"),
    "marks": _line("ho visto {+gl}i{-l} amici, bell{o>a} lo>il cane +va -ehm bene",
                   "I saw the friends, beautiful, the dog is fine"),
    "speaker2": _line("e tu, cosa hai fatto ieri sera?", "and you, what did you do last night?",
                      speaker=2),
    "note": _line("", "(she's ordering coffee in Rome)", speaker=None),
}

# burn() cases whose argv was captured before the refactor: name -> (encoder, preview)
ENCODE_CASES = {"x264": ("x264", None), "vt": ("videotoolbox", None), "preview": ("x264", 5)}


def _render(line, path, **kw):
    core.Renderer(W, H, core.DEFAULT_FONT, **kw).render(line, path)
    return Image.open(path).convert("RGBA")


def _blank(img):
    return img.getbbox() is None


# --------------------------------------------------------------------------- golden
@pytest.mark.parametrize("name", list(CAPTIONS))
def test_golden_default_render(name, tmp_path):
    got = _render(CAPTIONS[name], tmp_path / "out.png")
    want = Image.open(GOLDEN / f"{name}.png").convert("RGBA")
    assert got.size == want.size
    assert ImageChops.difference(got, want).getbbox() is None, f"{name} differs from golden"


# --------------------------------------------------------------------------- chunking
def _words(spec):
    """spec: [(word, spk or None)], 0.3 s apart, all in one whisper segment."""
    out = []
    for i, (w, spk) in enumerate(spec):
        d = {"start": i * 0.3, "end": i * 0.3 + 0.25, "word": " " + w, "seg": 0}
        if spk is not None:
            d["spk"] = spk
        out.append(d)
    return out


def test_chunk_splits_at_speaker_change():
    words = _words([("ciao", "A"), ("come", "A"), ("stai", "A"), ("bene", "B"), ("grazie", "B")])
    chunks = core.chunk_words(words)
    assert [c["text"] for c in chunks] == ["ciao come stai", "bene grazie"]


def test_chunk_no_split_without_speaker():
    words = _words([("ciao", None), ("come", None), ("stai", None), ("bene", None), ("grazie", None)])
    chunks = core.chunk_words(words)
    assert [c["text"] for c in chunks] == ["ciao come stai bene grazie"]


# --------------------------------------------------------------------------- renderer options
def test_show_it_false_hides_italian(tmp_path):
    line = CAPTIONS["plain"]
    en_only = _render(line, tmp_path / "a.png", show_it=False)
    note = _render(dict(line, tokens=[]), tmp_path / "b.png")
    assert ImageChops.difference(en_only, note).getbbox() is None


def test_show_en_false_hides_english(tmp_path):
    line = CAPTIONS["plain"]
    it_only = _render(line, tmp_path / "a.png", show_en=False)
    no_en = _render(dict(line, en=""), tmp_path / "b.png")
    assert ImageChops.difference(it_only, no_en).getbbox() is None
    assert not _blank(it_only)


def test_both_hidden_draws_nothing(tmp_path):
    img = _render(CAPTIONS["marks"], tmp_path / "a.png", show_it=False, show_en=False)
    assert _blank(img)
    img = _render(CAPTIONS["note"], tmp_path / "b.png", show_en=False)
    assert _blank(img)


def test_colors_override_string_key(tmp_path):
    lime = (0, 255, 0, 255)
    line = dict(CAPTIONS["plain"], speaker="A")
    img = _render(line, tmp_path / "a.png", colors={"A": lime})
    assert lime in {c for _, c in img.getcolors(W * H)}, "speaker colour not used as the border"
    # unknown string key with no override -> plain dark outline, same as no speaker
    plain = _render(line, tmp_path / "b.png")
    none = _render(dict(line, speaker=None), tmp_path / "c.png")
    assert ImageChops.difference(plain, none).getbbox() is None


def test_colors_fall_back_to_palette(tmp_path):
    line = CAPTIONS["speaker2"]
    got = _render(line, tmp_path / "a.png", colors={"A": (0, 255, 0, 255)})
    want = Image.open(GOLDEN / "speaker2.png").convert("RGBA")
    assert ImageChops.difference(got, want).getbbox() is None


# --------------------------------------------------------------------------- encode
@pytest.mark.parametrize("name", list(ENCODE_CASES))
def test_encode_cmd_matches_old_burn(name):
    enc, preview = ENCODE_CASES[name]
    want = json.loads((GOLDEN / "encode_argv.json").read_text())[name]
    assert core.encode_cmd("in.mp4", "LIST", "out.mp4", enc, preview) == want


@pytest.mark.parametrize("name", list(ENCODE_CASES))
def test_burn_still_uses_same_argv(name, monkeypatch, tmp_path):
    enc, preview = ENCODE_CASES[name]
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)

    monkeypatch.setattr(core.subprocess, "run", fake_run)
    rend = core.Renderer(108, 192, core.DEFAULT_FONT)
    core.burn(Path("in.mp4"), [CAPTIONS["plain"]], Path("out.mp4"), rend, 10.0,
              encoder=enc, preview=preview)
    cmd = seen[0]
    lst = cmd[cmd.index("concat") + 4]
    cmd = [("LIST" if a == lst else a) for a in cmd]
    assert cmd == json.loads((GOLDEN / "encode_argv.json").read_text())[name]


def test_encode_cmd_vf_pre():
    cmd = core.encode_cmd("in.mp4", "LIST", "out.mp4", "x264", None, vf_pre="scale=720:-2")
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert fc.startswith("[0:v]scale=720:-2[b];[1:v]format=rgba[s];[b][s]overlay=")


def test_encode_cmd_hooks():
    cmd = core.encode_cmd("file:/in.mp4", "LIST", "out.mp4", vf_pre="fps=30",
                          in_args=["-protocol_whitelist", "file"], venc=["-c:v", "X"],
                          aenc=["-c:a", "Y"], fps_mode="cfr", out_args=["-f", "mp4"])
    assert cmd[cmd.index("-i") - 2:cmd.index("-i") + 2] == [
        "-protocol_whitelist", "file", "-i", "file:/in.mp4"]
    assert ["-c:v", "X", "-c:a", "Y"] == cmd[cmd.index("-c:v"):cmd.index("-c:v") + 4]
    assert cmd[cmd.index("-fps_mode") + 1] == "cfr"
    assert cmd[-3:] == ["-f", "mp4", "out.mp4"]
    assert "libx264" not in cmd


def test_encode_cmd_uses_overlay_graph():
    cmd = core.encode_cmd("a", "b", "c", vf_pre="scale=8:8")
    assert cmd[cmd.index("-filter_complex") + 1] == core.overlay_graph("scale=8:8")


def test_caption_track_list(tmp_path):
    rend = core.Renderer(108, 192, core.DEFAULT_FONT)
    line = dict(CAPTIONS["plain"], start=1.0, end=2.0)
    lst, n = core.caption_track([line], rend, 5.0, tmp_path)
    text = lst.read_text().splitlines()
    assert n == 1 and text[0] == "ffconcat version 1.0"
    durs = [float(x.split()[1]) for x in text if x.startswith("duration")]
    assert durs == [1.0, 1.5, 2.5]  # blank, caption (+0.5 s hold), blank to the end


# --------------------------------------------------------------------------- imports
def test_import_needs_only_pillow():
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r}); import subtitler_core; "
            "bad = [m for m in ('faster_whisper', 'numpy', 'mlx_lm', 'mlx', 'PIL') "
            "if m in sys.modules]; print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True).stdout.strip()
    assert out == "[]"
