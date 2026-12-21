"""ffmpeg/ffprobe helpers for untrusted uploads: probe, validate, audio, proxy, poster, peaks.

Pure functions (no routes, no DB). Every call:
- runs with an argument list (never a shell), stdin closed, a wall-clock timeout and rlimits;
- restricts inputs with ``-protocol_whitelist file`` + ``-format_whitelist`` and ``file:`` paths,
  so playlists (HLS, concat, ...) cannot pull in other files or URLs;
- gets a minimal environment (no app secrets).
"""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
import threading
import time
from array import array
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

# Demuxers allowed to open an input (ffmpeg's names; each group is one demuxer).
MOV_FORMATS = frozenset({"mov", "mp4", "m4a", "3gp", "3g2", "mj2"})
MKV_FORMATS = frozenset({"matroska", "webm"})
FORMAT_WHITELIST = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"
VIDEO_CODECS = frozenset({"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "prores"})
HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})
HDR_PRIMARIES = frozenset({"bt2020"})

MIN_DIM, MAX_DIM, MAX_FPS = 16, 4096, 120.0
DURATION_SLACK_S = 0.5
PROXY_SHORT_SIDE = 720
PEAKS_SAMPLE_RATE = 8000

# RLIMIT_AS caps *virtual* address space (thread stacks, arenas, mmaps), which runs far
# above real use: 1.5 GB broke 1080x1920 blur renders on Linux. 4 GB still stops runaways.
MEMORY_LIMIT_BYTES = 4096 * 1024 * 1024
ENCODE_THREADS = 4  # bounds CPU time and address space on many-core hosts
PROBE_TIMEOUT_S = 30.0
AUDIO_TIMEOUT_S = 120.0
PROXY_TIMEOUT_S = 600.0
POSTER_TIMEOUT_S = 30.0
PEAKS_TIMEOUT_S = 120.0
STDERR_TAIL_CHARS = 2000
CANCEL_POLL_S = 0.2  # how often a cancellable run() checks its cancel event

GENERIC_ERROR = "We couldn’t process this video. Try exporting it again as MP4."


class MediaError(Exception):
    """A media problem. ``user_message`` is safe to show; ``detail`` is for logs only."""

    def __init__(self, user_message: str, detail: str = "") -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.detail = detail


class Cancelled(MediaError):
    """run() killed its subprocess because the cancel event was set (job cancelled/timed out)."""

    def __init__(self) -> None:
        super().__init__("Cancelled.", "cancelled")


@dataclass(frozen=True)
class MediaInfo:
    format_name: str
    duration: float
    has_video: bool
    width: int  # display size, after rotation
    height: int
    rotation: int
    fps: float
    codec: str
    pix_fmt: str
    color_transfer: str
    color_primaries: str
    hdr: bool
    has_audio: bool


# --------------------------------------------------------------------------- subprocess


def _limits(cpu_seconds: int, memory_bytes: int | None) -> None:
    """Runs in the child before exec: cap CPU time and (where supported) address space."""
    import resource

    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 5))
    except (ValueError, OSError):
        pass
    if memory_bytes and sys.platform != "darwin":  # macOS rejects/ignores RLIMIT_AS
        try:
            resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        except (ValueError, OSError):
            pass


def _env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": "C",
        "LC_ALL": "C",
        "MALLOC_ARENA_MAX": "2",  # glibc: keep per-thread arenas from eating the AS limit
    }


_cancel_local = threading.local()


@contextmanager
def cancel_on(event: threading.Event | None) -> Iterator[None]:
    """Within this block, every run() on this thread is killed when ``event`` is set.

    Used by the job runner so handlers need not pass a cancel event to each helper."""
    prev = getattr(_cancel_local, "event", None)
    _cancel_local.event = event
    try:
        yield
    finally:
        _cancel_local.event = prev


def _run_cancellable(
    args: list[str], timeout: float, cpu_seconds: int, memory_bytes: int | None,
    cancel: threading.Event,
) -> subprocess.CompletedProcess[bytes]:
    if cancel.is_set():
        raise Cancelled()
    try:
        proc = subprocess.Popen(  # argument list, never a shell
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_env(),
            close_fds=True,
            preexec_fn=functools.partial(_limits, cpu_seconds, memory_bytes),  # noqa: PLW1509 - as in run()
        )
    except OSError as exc:
        raise MediaError(GENERIC_ERROR, f"{args[0]}: {exc}") from None
    deadline = time.monotonic() + timeout
    with proc:
        while True:
            left = deadline - time.monotonic()
            try:
                out, err = proc.communicate(timeout=max(min(CANCEL_POLL_S, left), 0.0))
                break
            except subprocess.TimeoutExpired:
                if cancel.is_set():
                    proc.kill()
                    proc.communicate()
                    raise Cancelled() from None
                if time.monotonic() >= deadline:
                    proc.kill()
                    _, err = proc.communicate()
                    tail = (err or b"").decode("utf-8", "replace")[-STDERR_TAIL_CHARS:]
                    raise MediaError("Processing this video took too long. Try again.", tail) from None
    return subprocess.CompletedProcess(args, proc.returncode, out, err)


def run(
    argv: Sequence[str | os.PathLike[str]],
    timeout: float,
    *,
    memory_bytes: int | None = MEMORY_LIMIT_BYTES,
    cancel: threading.Event | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run ffmpeg/ffprobe safely; return the completed process (stdout as bytes).

    Raises MediaError (generic user message, stderr tail in ``detail``) on failure or timeout,
    and Cancelled once ``cancel`` (default: the event of an enclosing ``cancel_on``) is set.
    """
    args = [os.fspath(a) for a in argv]
    if not args:
        raise ValueError("empty argv")
    if Path(args[0]).name == FFMPEG and "-nostdin" not in args:
        args.insert(1, "-nostdin")
    threads = ENCODE_THREADS + 2
    cpu_seconds = int(timeout * threads) + 5
    cancel = cancel if cancel is not None else getattr(_cancel_local, "event", None)
    if cancel is not None:
        proc = _run_cancellable(args, timeout, cpu_seconds, memory_bytes, cancel)
        if proc.returncode != 0:
            tail = proc.stderr.decode("utf-8", "replace")[-STDERR_TAIL_CHARS:]
            raise MediaError(GENERIC_ERROR, f"exit {proc.returncode}: {tail}")
        return proc
    try:
        proc = subprocess.run(  # argument list, never a shell
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            env=_env(),
            close_fds=True,
            preexec_fn=functools.partial(_limits, cpu_seconds, memory_bytes),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        tail = (exc.stderr or b"").decode("utf-8", "replace")[-STDERR_TAIL_CHARS:]
        raise MediaError("Processing this video took too long. Try again.", tail) from None
    except OSError as exc:
        raise MediaError(GENERIC_ERROR, f"{args[0]}: {exc}") from None
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace")[-STDERR_TAIL_CHARS:]
        raise MediaError(GENERIC_ERROR, f"exit {proc.returncode}: {tail}")
    return proc


def _in(path: str | os.PathLike[str]) -> str:
    return "file:" + str(Path(path).resolve())


def _input_args(path: str | os.PathLike[str]) -> list[str]:
    return [
        "-protocol_whitelist", "file",
        "-format_whitelist", FORMAT_WHITELIST,
        "-i", _in(path),
    ]  # fmt: skip


def _ffmpeg(*args: str) -> list[str]:
    return [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", *args]


@functools.lru_cache(maxsize=1)
def _filters() -> frozenset[str]:
    """Names of the filters this ffmpeg build has (checked once per process)."""
    try:
        out = run([FFMPEG, "-hide_banner", "-filters"], PROBE_TIMEOUT_S).stdout.decode(
            "utf-8", "replace"
        )
    except MediaError:
        return frozenset()
    names = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and "->" in parts[2]:
            names.add(parts[1])
    return frozenset(names)


def has_filter(name: str) -> bool:
    return name in _filters()


# --------------------------------------------------------------------------- probe/validate


def _rate(value: object) -> float:
    try:
        frac = Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        return 0.0
    return float(frac) if frac > 0 else 0.0


def _float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _rotation(stream: dict) -> int:
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            return round(_float(side["rotation"]))
    return round(_float((stream.get("tags") or {}).get("rotate", 0)))


def probe(path: str | os.PathLike[str]) -> MediaInfo:
    """ffprobe a file (allowed containers only). Raises MediaError if it can't be read."""
    # fmt: off
    argv = [
        FFPROBE, "-hide_banner", "-loglevel", "error",
        "-print_format", "json", "-show_format", "-show_streams",
        *_input_args(path),
    ]
    # fmt: on
    proc = run(argv, PROBE_TIMEOUT_S)
    try:
        data = json.loads(proc.stdout or b"{}")
    except ValueError:
        raise MediaError(GENERIC_ERROR, "ffprobe returned invalid JSON") from None
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    duration = _float(fmt.get("duration")) or (
        _float(video.get("duration")) if video else 0.0
    )
    if video is None:
        return MediaInfo(
            str(fmt.get("format_name", "")), duration, False, 0, 0, 0, 0.0,
            "", "", "", "", False, has_audio,
        )  # fmt: skip
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    rotation = _rotation(video)
    if abs(rotation) % 180 == 90:
        width, height = height, width
    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))
    transfer = str(video.get("color_transfer") or "")
    primaries = str(video.get("color_primaries") or "")
    return MediaInfo(
        format_name=str(fmt.get("format_name", "")),
        duration=duration,
        has_video=True,
        width=width,
        height=height,
        rotation=rotation,
        fps=fps,
        codec=str(video.get("codec_name") or ""),
        pix_fmt=str(video.get("pix_fmt") or ""),
        color_transfer=transfer,
        color_primaries=primaries,
        hdr=transfer in HDR_TRANSFERS or primaries in HDR_PRIMARIES,
        has_audio=has_audio,
    )


def validate(info: MediaInfo, max_duration_s: float) -> None:
    """Raise MediaError with a friendly message unless the file is an acceptable video."""
    names = {n.strip() for n in info.format_name.split(",") if n.strip()}
    if not names or not (names <= MOV_FORMATS or names <= MKV_FORMATS):
        raise MediaError(
            "This file type isn’t supported. Upload an MP4, MOV, MKV or WebM video."
        )
    if not info.has_video:
        raise MediaError("This file has no video in it. Upload a video file instead.")
    if info.codec not in VIDEO_CODECS:
        raise MediaError(
            "This video uses a format we can’t read. Try exporting it as MP4 (H.264)."
        )
    if not (MIN_DIM <= info.width <= MAX_DIM and MIN_DIM <= info.height <= MAX_DIM):
        raise MediaError(
            f"The video must be {MIN_DIM}–{MAX_DIM} pixels wide and tall. Try exporting it again."
        )
    if info.fps > MAX_FPS:
        raise MediaError(
            f"The frame rate is too high. Export it at {int(MAX_FPS)} fps or less."
        )
    if info.duration <= 0:
        raise MediaError(
            "We couldn’t read how long this video is. Try exporting it again as MP4."
        )
    if info.duration > max_duration_s + DURATION_SLACK_S:
        limit = int(max_duration_s)
        pretty = f"{limit // 60} min" if limit % 60 == 0 else f"{limit} s"
        raise MediaError(
            f"This video is too long. Trim it to {pretty} or less, then upload it again."
        )


# --------------------------------------------------------------------------- transforms


def extract_audio(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
    """Write the first audio track as mono 16 kHz AAC (m4a) for speech recognition."""
    # fmt: off
    argv = _ffmpeg(
        *_input_args(src),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-map_metadata", "-1", "-map_chapters", "-1",
        "-ac", "1", "-ar", "16000", "-c:a", "aac", "-b:a", "64k",
        "-movflags", "+faststart", "-f", "mp4", "-y", _in(dst),
    )
    # fmt: on
    run(argv, AUDIO_TIMEOUT_S)


def proxy_size(
    width: int, height: int, short_side: int = PROXY_SHORT_SIDE
) -> tuple[int, int]:
    """Scale so the short side is ≤ short_side, keep aspect, round to even dims (≥ 2)."""
    scale = min(1.0, short_side / max(1, min(width, height)))

    def even(v: float) -> int:
        return max(2, int(v / 2 + 0.5) * 2)

    return even(width * scale), even(height * scale)


SDR_PARAMS = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"


def _proxy_filter(info: MediaInfo) -> str:
    return sdr_scale_filter(info.hdr, *proxy_size(info.width, info.height))


def sdr_scale_filter(hdr: bool, w: int, h: int) -> str:
    """Scale to w x h and convert to SDR BT.709 yuv420p (tone-mapping HDR when possible)."""
    if hdr and has_filter("zscale") and has_filter("tonemap"):
        return (
            f"scale={w}:{h}:flags=bicubic,"
            "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
            f"format=yuv420p,setsar=1,{SDR_PARAMS}"
        )
    if hdr:  # no zimg in this ffmpeg: plain matrix conversion (looks flatter)
        return (
            f"scale={w}:{h}:flags=bicubic:in_color_matrix=bt2020:out_color_matrix=bt709"
            f":out_range=tv,format=yuv420p,setsar=1,{SDR_PARAMS}"
        )
    return f"scale={w}:{h}:flags=bicubic,format=yuv420p,setsar=1,{SDR_PARAMS}"


def make_proxy(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    poster_dst: str | os.PathLike[str],
    info: MediaInfo | None = None,
) -> None:
    """720p (short side) H.264 editor proxy with faststart, SDR, plus a JPEG poster."""
    info = info or probe(src)
    # fmt: off
    argv = _ffmpeg(
        *_input_args(src),
        "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
        "-map_metadata", "-1", "-map_chapters", "-1",
        "-vf", _proxy_filter(info),
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "main",
        "-crf", "28", "-pix_fmt", "yuv420p", "-g", "48",
        "-threads", str(ENCODE_THREADS),
        "-c:a", "aac", "-b:a", "96k", "-ac", "2",
        "-movflags", "+faststart", "-f", "mp4", "-y", _in(dst),
    )
    # fmt: on
    run(argv, PROXY_TIMEOUT_S)
    at = "1" if info.duration > 1.0 else "0"
    # fmt: off
    argv = _ffmpeg(
        "-ss", at, *_input_args(dst),
        "-map", "0:v:0", "-frames:v", "1", "-q:v", "4",
        "-f", "image2", "-c:v", "mjpeg", "-update", "1", "-y", _in(poster_dst),
    )
    # fmt: on
    run(argv, POSTER_TIMEOUT_S)


def peaks(src: str | os.PathLike[str], buckets_per_sec: int = 50) -> dict:
    """Waveform peaks: max |sample| per bucket, normalised to 0..255.

    Returns {"rate": buckets_per_sec, "peaks": [...]} (empty peaks if there is no audio).
    """
    if buckets_per_sec <= 0 or PEAKS_SAMPLE_RATE % buckets_per_sec:
        raise ValueError("buckets_per_sec must divide the peaks sample rate")
    info = probe(src)
    if not info.has_audio:
        return {"rate": buckets_per_sec, "peaks": []}
    # fmt: off
    argv = _ffmpeg(
        *_input_args(src),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-ac", "1", "-ar", str(PEAKS_SAMPLE_RATE),
        "-f", "s16le", "-c:a", "pcm_s16le", "pipe:1",
    )
    # fmt: on
    proc = run(argv, PEAKS_TIMEOUT_S)
    raw = proc.stdout
    samples = array("h")
    samples.frombytes(raw[: len(raw) - len(raw) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    step = PEAKS_SAMPLE_RATE // buckets_per_sec
    values: list[int] = []
    for i in range(0, len(samples), step):
        chunk = samples[i : i + step]
        values.append(max(max(chunk), -min(chunk)))
    top = max(values, default=0)
    out = [v * 255 // top for v in values] if top else [0] * len(values)
    return {"rate": buckets_per_sec, "peaks": out}
