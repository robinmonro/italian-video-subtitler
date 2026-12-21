"""Burn captions into the source video (export renders) and draw single preview frames.

Reuses ``subtitler_core``: the Pillow ``Renderer`` draws each caption, ``caption_track`` turns
the timeline into an ffconcat PNG sequence and ``encode_cmd`` / ``overlay_graph`` build the
ffmpeg overlay. This module adds the web parts: caption doc -> core lines, export framing
(aspect, blur/colour fill, fps, HDR -> SDR) and the web encoding profile. ffmpeg always runs
through ``app.media.run`` (whitelisted inputs, rlimits, timeout, cancel).

The job runner calls ``run_render(project_id, render_id, cancel, progress)``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import subtitler_core as core
from app import db, media

RENDER_TIMEOUT_S = 600.0
PREVIEW_TIMEOUT_S = 60.0
PROGRESS_POLL_S = 0.5
RENDERS_SUBDIR = "renders"
SOURCE_NAME = "source"  # the assembled upload in the project dir (app/api/projects.py)

# aspect -> output size (None: keep the source's aspect)
ASPECTS: dict[str, tuple[int, int] | None] = {
    "source": None,
    "9:16": (1080, 1920),  # Reels
    "4:5": (1080, 1350),  # Feed
    "1:1": (1080, 1080),  # Square
    "16:9": (1920, 1080),  # YouTube
}
CAPTION_MODES = ("both", "it", "en")
FILLS = ("blur", "color")
FPS_CHOICES = (24, 25, 30, 50, 60)
POSITIONS = {"bottom": None, "middle": 0.5, "top": 0.16}
LONG_EDGE, WHATSAPP_LONG_EDGE = 1920, 1280

DEFAULT_EXPORT = {
    "captions": "both",
    "aspect": "source",
    "fill": "blur",
    "fill_color": "#000000",
    "fps": "source",
    "whatsapp": False,
}
DEFAULT_STYLE = {"size": 1.0, "position": "bottom", "y": None}
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")


class RenderError(Exception):
    """A render problem; the message is safe to show."""


# --------------------------------------------------------------------------- settings


def normalize_export(raw: object) -> dict:
    """Defaults filled in, values checked; raises ValueError/TypeError if anything is off."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise TypeError("export must be an object")
    unknown = set(raw) - set(DEFAULT_EXPORT)
    if unknown:
        raise ValueError(f"unknown export keys: {sorted(unknown)}")
    e = {**DEFAULT_EXPORT, **raw}
    if e["captions"] not in CAPTION_MODES:
        raise ValueError("captions")
    if e["aspect"] not in ASPECTS:
        raise ValueError("aspect")
    if e["fill"] not in FILLS:
        raise ValueError("fill")
    if not isinstance(e["fill_color"], str) or not _HEX.fullmatch(e["fill_color"]):
        raise ValueError("fill_color")
    e["fill_color"] = e["fill_color"].upper()
    fps = e["fps"]
    if fps != "source":
        try:
            fps = int(fps)
        except (TypeError, ValueError):
            raise ValueError("fps") from None
        if fps not in FPS_CHOICES:
            raise ValueError("fps")
    e["fps"] = fps
    if not isinstance(e["whatsapp"], bool):
        raise TypeError("whatsapp")
    return e


def normalize_style(raw: object) -> dict:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise TypeError("style must be an object")
    unknown = set(raw) - set(DEFAULT_STYLE)
    if unknown:
        raise ValueError(f"unknown style keys: {sorted(unknown)}")
    s = {**DEFAULT_STYLE, **raw}
    size = s["size"]
    if (
        isinstance(size, bool)
        or not isinstance(size, (int, float))
        or not 0.5 <= size <= 2.0
    ):
        raise ValueError("size")
    s["size"] = float(size)
    if s["position"] not in POSITIONS:
        raise ValueError("position")
    y = s["y"]
    if y is not None:
        if (
            isinstance(y, bool)
            or not isinstance(y, (int, float))
            or not 0.0 <= y <= 1.0
        ):
            raise ValueError("y")
        s["y"] = float(y)
    return s


def settings_hash(export: dict, style: dict, doc_version: int) -> str:
    """sha256 of the canonical JSON of the (normalised) settings and the doc version."""
    canon = json.dumps(
        {"export": export, "style": style, "doc_version": doc_version},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canon.encode()).hexdigest()


# --------------------------------------------------------------------------- doc -> core


def _rgba(color: object) -> tuple[int, int, int, int] | None:
    if not isinstance(color, str) or not _HEX.fullmatch(color):
        return None
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16), 255


def speaker_colors(doc: dict) -> dict[str, tuple[int, int, int, int]]:
    out = {}
    for sp in doc.get("speakers") or []:
        rgba = _rgba(sp.get("color"))
        if rgba and isinstance(sp.get("id"), str):
            out[sp["id"]] = rgba
    return out


def doc_lines(doc: dict) -> list[dict]:
    """Caption blocks -> subtitler_core lines ({start, end, speaker, tokens, en})."""
    lines = []
    for b in doc.get("blocks") or []:
        it = b.get("it") or ""
        try:
            tokens = core.parse_it(it, where=str(b.get("id", "?"))) if it else []
        except core.MarkupError:  # validated on save; never fail a render over it
            tokens = [{"t": w} for w in it.split()]
        lines.append(
            {
                "start": float(b["start"]),
                "end": float(b["end"]),
                "speaker": b.get("speaker"),
                "tokens": tokens,
                "en": b.get("en") or "",
            }
        )
    return lines


def make_renderer(
    w: int, h: int, doc: dict, export: dict, style: dict
) -> core.Renderer:
    """Renderer for a w x h output. Text size follows the short side (the Renderer sizes
    text from the width), so landscape frames don't get oversized captions."""
    y = style["y"] if style["y"] is not None else POSITIONS[style["position"]]
    return core.Renderer(
        w, h, core.DEFAULT_FONT,
        scale=style["size"] * min(w, h) / w,
        y=y,
        colors=speaker_colors(doc),
        show_it=export["captions"] in ("both", "it"),
        show_en=export["captions"] in ("both", "en"),
    )  # fmt: skip


# --------------------------------------------------------------------------- framing


def _even(v: float) -> int:
    return max(2, int(v / 2 + 0.5) * 2)


@dataclass(frozen=True)
class Frame:
    w: int
    h: int
    vf_pre: str  # filter chain: source -> framed, SDR BT.709 yuv420p, constant fps
    fps: str


def output_size(src_w: int, src_h: int, aspect: str, whatsapp: bool) -> tuple[int, int]:
    cap = WHATSAPP_LONG_EDGE if whatsapp else LONG_EDGE
    target = ASPECTS[aspect]
    if target is None:
        k = min(1.0, cap / max(src_w, src_h, 1))
        return _even(src_w * k), _even(src_h * k)
    w, h = target
    k = min(1.0, cap / max(w, h))
    return _even(w * k), _even(h * k)


def frame_rate(info: media.MediaInfo, fps: int | str) -> str:
    if fps == "source":
        if info.fps <= 0:
            return "30"
        return str(Fraction(info.fps).limit_denominator(1001))
    return str(int(fps))


def framing(info: media.MediaInfo, export: dict) -> Frame:
    w, h = output_size(info.width, info.height, export["aspect"], export["whatsapp"])
    rate = frame_rate(info, export["fps"])
    if export["aspect"] == "source":
        vf = media.sdr_scale_filter(info.hdr, w, h)
    else:
        k = min(w / info.width, h / info.height)
        fw, fh = min(w, _even(info.width * k)), min(h, _even(info.height * k))
        fg = media.sdr_scale_filter(info.hdr, fw, fh)
        x, y = (w - fw) // 2, (h - fh) // 2
        if export["fill"] == "color":
            color = "0x" + export["fill_color"][1:]
            vf = f"{fg},pad={w}:{h}:{x}:{y}:color={color}"
        else:  # blurred, zoomed copy of the video behind it (blurred small = cheap)
            bw, bh = _even(w / 8), _even(h / 8)
            vf = (
                f"{fg},split=2[fg][bg0];"
                f"[bg0]scale={bw}:{bh}:force_original_aspect_ratio=increase,"
                f"crop={bw}:{bh},gblur=sigma=4,scale={w}:{h}:flags=bilinear[bg];"
                f"[bg][fg]overlay={x}:{y}:format=auto,format=yuv420p"
            )
        vf += f",setsar=1,{media.SDR_PARAMS}"
    return Frame(w, h, f"{vf},fps={rate}", rate)


# --------------------------------------------------------------------------- encoding


def _whitelist() -> list[str]:
    """Input options for the (untrusted) source: plain files in allowed containers only."""
    return [
        "-protocol_whitelist", "file", "-format_whitelist", media.FORMAT_WHITELIST,
    ]  # fmt: skip


def encode_profile(whatsapp: bool) -> tuple[list[str], list[str]]:
    """(video args, audio args): H.264 High yuv420p BT.709, CRF 19 / 12M (WhatsApp 23 / 5M)."""
    crf, maxrate = ("23", 5) if whatsapp else ("19", 12)
    venc = [
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high",
        "-crf", crf, "-maxrate", f"{maxrate}M", "-bufsize", f"{maxrate * 2}M",
        "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-color_range", "tv", "-threads", str(media.ENCODE_THREADS),
    ]  # fmt: skip
    aenc = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    return venc, aenc


def render_argv(
    src: Path,
    concat_list: Path,
    out: Path,
    frame: Frame,
    whatsapp: bool,
    progress_file: Path | None = None,
) -> list[str]:
    venc, aenc = encode_profile(whatsapp)
    out_args = ["-progress", f"file:{progress_file}"] if progress_file else []
    return core.encode_cmd(
        f"file:{src.resolve()}", concat_list, f"file:{out.resolve()}",
        vf_pre=frame.vf_pre, in_args=_whitelist(), venc=venc, aenc=aenc,
        fps_mode="cfr", out_args=[*out_args, "-f", "mp4"],
    )  # fmt: skip


class _ProgressWatcher(threading.Thread):
    """Tails ffmpeg's -progress file and reports out_time / duration (0..1)."""

    def __init__(self, path: Path, duration: float, report: Callable[[float], None]):
        super().__init__(daemon=True)
        self.path, self.duration, self.report = path, max(duration, 0.01), report
        self.stop = threading.Event()

    def poll(self) -> None:
        try:
            text = self.path.read_text("utf-8", "replace")
        except OSError:
            return
        found = re.findall(r"^out_time_us=(\d+)", text, re.MULTILINE)
        if found:
            self.report(min(0.99, int(found[-1]) / 1e6 / self.duration))

    def run(self) -> None:
        while not self.stop.wait(PROGRESS_POLL_S):
            self.poll()


# --------------------------------------------------------------------------- project data


def source_path(project_id: str) -> Path:
    path = db.project_dir(project_id) / SOURCE_NAME
    if not path.is_file():
        raise RenderError("The original video is missing.")
    return path


def current_doc(project_id: str) -> tuple[dict, int]:
    row = (
        db.connect()
        .execute(
            "SELECT doc, version FROM captions WHERE project_id = ?", (project_id,)
        )
        .fetchone()
    )
    if row is None:
        raise RenderError("The captions aren't ready yet.")
    return json.loads(row["doc"]), int(row["version"])


def renders_dir(project_id: str) -> Path:
    return db.project_dir(project_id) / RENDERS_SUBDIR


def snapshot_path(project_id: str, render_id: str) -> Path:
    """The caption doc as it was when the render was requested (so later edits don't leak in)."""
    return renders_dir(project_id) / f"{render_id}.doc.json"


def save_snapshot(project_id: str, render_id: str, doc: dict) -> None:
    path = snapshot_path(project_id, render_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), "utf-8")


def _set_render(render_id: str, **cols: object) -> None:
    sets = ", ".join(f"{k} = ?" for k in cols)
    with db.tx() as conn:
        conn.execute(
            f"UPDATE renders SET {sets} WHERE id = ?", (*cols.values(), render_id)
        )


# --------------------------------------------------------------------------- render / preview


def run_render(
    project_id: str,
    render_id: str,
    cancel: threading.Event,
    progress: Callable[[float], None],
) -> None:
    """Render ``renders/{render_id}.mp4``; mark the row done (or failed, then re-raise)."""
    row = (
        db.connect()
        .execute(
            "SELECT settings, doc_version, state, path FROM renders WHERE id = ? AND project_id = ?",
            (render_id, project_id),
        )
        .fetchone()
    )
    if row is None:
        raise RenderError("This export no longer exists.")
    pdir = db.project_dir(project_id)
    if row["state"] == "done" and row["path"] and (pdir / row["path"]).is_file():
        progress(1.0)
        return
    settings = json.loads(row["settings"] or "{}")
    export = normalize_export(settings.get("export"))
    style = normalize_style(settings.get("style"))
    snap = snapshot_path(project_id, render_id)
    doc = (
        json.loads(snap.read_text("utf-8"))
        if snap.is_file()
        else current_doc(project_id)[0]
    )

    out_dir = renders_dir(project_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{render_id}.mp4"
    part = out_dir / f"{render_id}.part.mp4"
    _set_render(render_id, state="rendering", error=None)
    progress(0.0)
    try:
        src = source_path(project_id)
        info = media.probe(src)
        frame = framing(info, export)
        rend = make_renderer(frame.w, frame.h, doc, export, style)
        with tempfile.TemporaryDirectory(prefix="render_", dir=out_dir) as tmp:
            tmp_path = Path(tmp)
            lst, _ = core.caption_track(doc_lines(doc), rend, info.duration, tmp_path)
            prog = tmp_path / "progress.txt"
            watcher = _ProgressWatcher(prog, info.duration, progress)
            watcher.start()
            try:
                argv = render_argv(src, lst, part, frame, export["whatsapp"], prog)
                media.run(argv, RENDER_TIMEOUT_S, cancel=cancel)
            finally:
                watcher.stop.set()
                watcher.join()
        os.replace(part, final)
    except BaseException as exc:
        part.unlink(missing_ok=True)
        if isinstance(exc, media.MediaError):
            msg = exc.user_message
        elif isinstance(exc, RenderError):
            msg = str(exc)
        else:
            msg = "Sorry, the export failed."
        _set_render(render_id, state="failed", error=msg)
        raise
    _set_render(
        render_id,
        state="done",
        path=f"{RENDERS_SUBDIR}/{final.name}",
        bytes=final.stat().st_size,
        error=None,
    )
    progress(1.0)


def preview(
    project_id: str, t: float, export: object = None, style: object = None
) -> bytes:
    """JPEG of the frame at ``t`` exactly as the export would draw it (same framing + caption).

    ``export`` / ``style`` override the doc's saved values (partial dicts are fine).
    """
    doc, _ = current_doc(project_id)
    exp = normalize_export({**(doc.get("export") or {}), **(export or {})})  # type: ignore[dict-item]
    sty = normalize_style({**(doc.get("style") or {}), **(style or {})})  # type: ignore[dict-item]
    src = source_path(project_id)
    info = media.probe(src)
    frame = framing(info, exp)
    rend = make_renderer(frame.w, frame.h, doc, exp, sty)
    lines = doc_lines(doc)
    last = max(0.0, info.duration - 2.0 / max(info.fps, 1.0))
    t = min(max(0.0, float(t)), last)
    shown = next(
        (i for s, e, i in core.build_timeline(lines, info.duration) if s <= t < e), None
    )
    with tempfile.TemporaryDirectory(prefix="preview_") as tmp:
        png = Path(tmp) / "cap.png"
        if shown is None:
            from PIL import Image

            Image.new("RGBA", (frame.w, frame.h), (0, 0, 0, 0)).save(png)
        else:
            rend.render(lines[shown], png)
        # fmt: off
        argv = [
            media.FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-ss", f"{t:.3f}", *_whitelist(), "-i", f"file:{src.resolve()}",
            "-i", f"file:{png}",
            "-filter_complex", core.overlay_graph(frame.vf_pre),
            "-map", "[v]", "-frames:v", "1", "-an",
            "-c:v", "mjpeg", "-q:v", "3", "-f", "image2pipe", "pipe:1",
        ]
        # fmt: on
        out = media.run(argv, PREVIEW_TIMEOUT_S).stdout
    if not out.startswith(b"\xff\xd8"):
        raise RenderError("Couldn't draw a preview of this frame.")
    return out
