"""Tests for app/media.py. Fixtures are generated with lavfi into a temp dir (no real media)."""

from __future__ import annotations

import json
import struct
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from app import media
from app.media import MediaError, MediaInfo

MAX_S = 180


def _ff(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
        stdin=subprocess.DEVNULL,
    )


def _x264(fps: int = 25) -> list[str]:
    return [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-g",
        str(fps),
    ]


@pytest.fixture(scope="session")
def fx(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("media")
    p = {
        "clip": d / "clip.mp4",
        "rotated": d / "rotated.mp4",
        "long": d / "long.mp4",
        "audio": d / "audio.m4a",
        "hdr": d / "hdr.mp4",
        "m3u8": d / "list.m3u8",
    }
    _ff(
        "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=3",
        "-f", "lavfi", "-i", "sine=f=440:r=44100:d=3",
        *_x264(), "-c:a", "aac", "-shortest", str(p["clip"]),
    )  # fmt: skip
    landscape = d / "landscape.mp4"
    _ff(
        "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=25:d=4",
        "-f", "lavfi", "-i", "sine=f=330:r=44100:d=4",
        *_x264(), "-c:a", "aac", "-shortest", str(landscape),
    )  # fmt: skip
    _ff(
        "-display_rotation:v:0",
        "90",
        "-i",
        str(landscape),
        "-c",
        "copy",
        str(p["rotated"]),
    )
    _ff(
        "-f", "lavfi", "-i", "testsrc2=s=64x64:r=1:d=200",
        "-f", "lavfi", "-i", "sine=f=220:r=8000:d=200",
        *_x264(1), "-c:a", "aac", "-shortest", str(p["long"]),
    )  # fmt: skip
    _ff("-f", "lavfi", "-i", "sine=f=440:r=44100:d=3", "-c:a", "aac", str(p["audio"]))
    _ff(
        "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=2", *_x264(),
        "-vf", "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc",
        str(p["hdr"]),
    )  # fmt: skip
    p["m3u8"].write_text(
        "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:3\n"
        "#EXTINF:3.0,\nclip.mp4\n#EXT-X-ENDLIST\n"
    )
    return p


def _streams(path: Path) -> list[dict]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
    ).stdout
    return json.loads(out)["streams"]


def _top_atoms(path: Path) -> list[str]:
    names, data, pos = [], path.read_bytes(), 0
    while pos + 8 <= len(data):
        size, kind = struct.unpack(">I4s", data[pos : pos + 8])
        if size == 1:
            size = struct.unpack(">Q", data[pos + 8 : pos + 16])[0]
        elif size == 0:
            size = len(data) - pos
        names.append(kind.decode("latin-1"))
        pos += size
    return names


# --------------------------------------------------------------------------- probe/validate


def test_valid_clip_passes(fx: dict[str, Path]) -> None:
    info = media.probe(fx["clip"])
    assert (info.width, info.height) == (640, 360)
    assert info.codec == "h264" and info.has_audio and not info.hdr
    assert info.fps == pytest.approx(25)
    assert info.duration == pytest.approx(3, abs=0.2)
    media.validate(info, MAX_S)


def test_rotation_applied(fx: dict[str, Path]) -> None:
    info = media.probe(fx["rotated"])
    assert abs(info.rotation) == 90
    assert (info.width, info.height) == (1080, 1920)
    media.validate(info, MAX_S)


def test_long_clip_rejected(fx: dict[str, Path]) -> None:
    info = media.probe(fx["long"])
    assert info.duration == pytest.approx(200, abs=1)
    with pytest.raises(MediaError, match="too long"):
        media.validate(info, MAX_S)


def test_audio_only_rejected(fx: dict[str, Path]) -> None:
    info = media.probe(fx["audio"])
    assert not info.has_video and info.has_audio
    with pytest.raises(MediaError, match="no video"):
        media.validate(info, MAX_S)


def test_m3u8_rejected(fx: dict[str, Path]) -> None:
    with pytest.raises(MediaError) as exc:
        media.validate(media.probe(fx["m3u8"]), MAX_S)
    assert exc.value.user_message == media.GENERIC_ERROR


def test_hdr_detected(fx: dict[str, Path]) -> None:
    info = media.probe(fx["hdr"])
    assert info.hdr and info.color_transfer == "smpte2084"


GOOD = MediaInfo(
    format_name="mov,mp4,m4a,3gp,3g2,mj2", duration=10.0, has_video=True, width=1080,
    height=1920, rotation=0, fps=30.0, codec="h264", pix_fmt="yuv420p",
    color_transfer="bt709", color_primaries="bt709", hdr=False, has_audio=True,
)  # fmt: skip


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"format_name": "hls"}, "MP4"),
        ({"format_name": "mov,mp4,m4a,3gp,3g2,mj2,avi"}, "MP4"),
        ({"codec": "mjpeg"}, "can’t read"),
        ({"width": 8}, "pixels"),
        ({"height": 5000}, "pixels"),
        ({"fps": 240.0}, "frame rate"),
        ({"duration": 0.0}, "how long"),
        ({"duration": 180.6}, "3 min"),
    ],
)
def test_validate_rejects(changes: dict, message: str) -> None:
    with pytest.raises(MediaError, match=message):
        media.validate(replace(GOOD, **changes), MAX_S)


def test_validate_accepts_edges() -> None:
    media.validate(replace(GOOD, duration=180.5, fps=120.0), MAX_S)
    media.validate(replace(GOOD, format_name="matroska,webm", codec="vp9"), MAX_S)


# --------------------------------------------------------------------------- transforms


def test_extract_audio_mono(fx: dict[str, Path], tmp_path: Path) -> None:
    dst = tmp_path / "audio.m4a"
    media.extract_audio(fx["clip"], dst)
    (audio,) = _streams(dst)
    assert audio["codec_name"] == "aac"
    assert audio["channels"] == 1 and audio["sample_rate"] == "16000"


@pytest.mark.parametrize(
    ("name", "size"),
    [("clip", (640, 360)), ("rotated", (720, 1280)), ("hdr", (320, 240))],
)
def test_proxy(
    fx: dict[str, Path], tmp_path: Path, name: str, size: tuple[int, int]
) -> None:
    dst, poster = tmp_path / "proxy.mp4", tmp_path / "poster.jpg"
    media.make_proxy(fx[name], dst, poster)
    video = next(s for s in _streams(dst) if s["codec_type"] == "video")
    w, h = video["width"], video["height"]
    assert (w, h) == size
    assert min(w, h) <= 720 and w % 2 == 0 and h % 2 == 0
    assert video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
    assert video.get("color_transfer") == "bt709"
    atoms = _top_atoms(dst)
    assert atoms.index("moov") < atoms.index("mdat")  # faststart
    assert poster.read_bytes()[:3] == b"\xff\xd8\xff"


def test_proxy_size() -> None:
    assert media.proxy_size(3840, 2160) == (1280, 720)
    assert media.proxy_size(352, 624) == (352, 624)
    assert media.proxy_size(1081, 1921) == (720, 1280)
    assert media.proxy_size(4096, 17) == (4096, 18)


def test_peaks(fx: dict[str, Path]) -> None:
    result = media.peaks(fx["clip"])
    assert result["rate"] == 50
    values = result["peaks"]
    assert abs(len(values) - 3 * 50) <= 5
    assert all(isinstance(v, int) and 0 <= v <= 255 for v in values)
    assert max(values) == 255


def test_peaks_no_audio(fx: dict[str, Path]) -> None:
    assert media.peaks(fx["hdr"]) == {"rate": 50, "peaks": []}


def test_run_timeout() -> None:
    argv = ["ffmpeg", "-f", "lavfi", "-i", "anullsrc", "-f", "null", "-"]
    with pytest.raises(MediaError, match="too long"):
        media.run(argv, timeout=0.5)


def test_run_failure_has_stderr_detail(tmp_path: Path) -> None:
    with pytest.raises(MediaError) as exc:
        media.probe(tmp_path / "missing.mp4")
    assert exc.value.user_message == media.GENERIC_ERROR
    assert exc.value.detail
