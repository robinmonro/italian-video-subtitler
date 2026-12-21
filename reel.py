#!/usr/bin/env python3
"""
reel.py VIDEO  ->  output/VIDEO_reel.mp4

Cuts a highlight reel out of the subtitled video (output/VIDEO_subtitled.mp4) using
work/VIDEO/reel.txt: one clip per line, played in the order listed:

    02:47.11 --> 03:02.83   # anything after # is a comment
    09:55.87 --> 10:03.75

Times are positions in the subtitled video (same as in subs.txt).
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

import subtitler_core as core

_LINE = re.compile(r"^\s*(\S+)\s*-->\s*(\S+)\s*$")


def parse_reel(text, name):
    clips, errors = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.split("#", 1)[0].strip()
        if not s:
            continue
        m = _LINE.match(s)
        try:
            if not m:
                raise core.MarkupError(f"{name}:{n}: want 'mm:ss.cc --> mm:ss.cc', got {s!r}")
            a = core.parse_time(m.group(1), f"{name}:{n}")
            b = core.parse_time(m.group(2), f"{name}:{n}")
            if b <= a:
                raise core.MarkupError(f"{name}:{n}: end is not after start")
            clips.append((a, b))
        except core.MarkupError as e:
            errors.append(str(e))
    if errors:
        raise core.MarkupError("\n".join(errors))
    if not clips:
        raise core.MarkupError(f"{name}: no clips")
    return clips


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path, help="the source video (as given to prepare/burn)")
    ap.add_argument("--reel", type=Path, help="clip list (default work/VIDEO/reel.txt)")
    ap.add_argument("--input", type=Path, help="video to cut (default output/VIDEO_subtitled.mp4)")
    ap.add_argument("--encoder", choices=["x264", "videotoolbox"], default="videotoolbox")
    ap.add_argument("-o", "--output", type=Path)
    args = ap.parse_args()

    p = core.paths_for(args.video)
    src = args.input or p["out"]
    reel = args.reel or p["work"] / "reel.txt"
    out = args.output or p["out"].with_name(f"{args.video.stem}_reel.mp4")
    if not src.exists():
        sys.exit(f"{src} not found. Run burn.py first.")
    if not reel.exists():
        sys.exit(f"{reel} not found.")
    try:
        clips = parse_reel(reel.read_text(), reel.name)
    except core.MarkupError as e:
        sys.exit(f"Errors in {reel}:\n{e}")

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-stats", "-y"]
    for a, b in clips:
        cmd += ["-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", str(src)]
    fade = 0.06  # tiny audio fades so the cuts don't click
    parts = []
    for i, (a, b) in enumerate(clips):
        d = b - a
        parts.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}];"
                     f"[{i}:a]asetpts=PTS-STARTPTS,afade=t=in:d={fade},"
                     f"afade=t=out:st={max(0, d - fade):.3f}:d={fade}[a{i}];")
    graph = "".join(parts) + "".join(f"[v{i}][a{i}]" for i in range(len(clips))) + \
        f"concat=n={len(clips)}:v=1:a=1[cv][a];[cv]fps=30,format=yuv420p[v]"
    if args.encoder == "videotoolbox":
        venc = ["-c:v", "h264_videotoolbox", "-b:v", "10M"]
    else:
        venc = ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast"]
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", *venc,
            "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-movflags", "+faststart", str(out)]
    total = sum(b - a for a, b in clips)
    print(f"[reel] {len(clips)} clips, {total:.1f} s, encoding …")
    subprocess.run(cmd, check=True)
    print(f"[reel] -> {out}")


if __name__ == "__main__":
    main()
