#!/usr/bin/env python3
"""
burn.py VIDEO  ->  output/VIDEO_subtitled.mp4

Reads work/VIDEO/subs.txt (made by prepare.py, edited by you) and burns the captions in.
  --stills       only render a few captions over real frames into work/VIDEO/stills/
  --preview 30   only encode the first 30 seconds
"""

import argparse
import shutil
import sys
from pathlib import Path

import subtitler_core as core


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--subs", type=Path, help="subtitle file (default work/VIDEO/subs.txt)")
    ap.add_argument("--stills", action="store_true", help="render stills instead of a video")
    ap.add_argument("--count", type=int, default=6, help="--stills: how many")
    ap.add_argument("--preview", type=float, help="only encode the first N seconds")
    ap.add_argument("--font", type=Path, default=core.DEFAULT_FONT)
    ap.add_argument("--size", type=float, default=1.0, help="text size multiplier")
    ap.add_argument("--bottom", type=float, default=2.0,
                    help="gap below the captions, in line heights (default 2)")
    ap.add_argument("--y", type=float,
                    help="centre captions at this height instead (0=top, 1=bottom)")
    ap.add_argument("--encoder", choices=["x264", "videotoolbox"], default="x264",
                    help="videotoolbox = fast hardware encoding on a Mac")
    ap.add_argument("-o", "--output", type=Path)
    args = ap.parse_args()

    video = args.video
    if not video.exists():
        sys.exit(f"Video not found: {video}")
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg not found (brew install ffmpeg)")
    p = core.paths_for(video)
    subs = args.subs or p["subs"]
    if not subs.exists():
        sys.exit(f"{subs} not found. Run prepare.py first.")
    try:
        lines = core.parse_subs(subs.read_text(), subs.name)
    except core.MarkupError as e:
        sys.exit(f"Errors in {subs}:\n{e}")

    W, H, dur = core.probe(video)
    rend = core.Renderer(W, H, args.font, scale=args.size, y=args.y, bottom=args.bottom)
    if args.stills:
        core.stills(video, lines, p["stills"], rend, args.count)
    else:
        out = args.output or (p["preview"](args.preview) if args.preview else p["out"])
        core.burn(video, lines, out, rend, dur,
                  encoder=args.encoder, preview=args.preview)


if __name__ == "__main__":
    main()
