#!/usr/bin/env python3
"""
stitch.py OUT IN1 IN2 [IN3 ...]  ->  one video, the inputs played in order

Each part is scaled/padded to 1080x1920 at 30 fps, and its audio is levelled to the same
loudness (default -16 LUFS), so the volume doesn't jump between e.g. a phone intro
and a body-cam clip.
"""

import argparse
import subprocess
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("output", type=Path)
    ap.add_argument("inputs", type=Path, nargs="+")
    ap.add_argument("--lufs", type=float, default=-16.0, help="target loudness (default -16)")
    ap.add_argument("--encoder", choices=["x264", "videotoolbox"], default="videotoolbox")
    args = ap.parse_args()

    for f in args.inputs:
        if not f.exists():
            raise SystemExit(f"Not found: {f}")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-stats", "-y"]
    for f in args.inputs:
        cmd += ["-i", str(f)]
    parts = []
    for i in range(len(args.inputs)):
        parts.append(
            f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
            f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS[v{i}];"
            f"[{i}:a]loudnorm=I={args.lufs}:TP=-1.5:LRA=11,aresample=48000,"
            f"aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}];")
    n = len(args.inputs)
    graph = "".join(parts) + "".join(f"[v{i}][a{i}]" for i in range(n)) + \
        f"concat=n={n}:v=1:a=1[v][a]"
    if args.encoder == "videotoolbox":
        venc = ["-c:v", "h264_videotoolbox", "-b:v", "10M"]
    else:
        venc = ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast"]
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", *venc,
            "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-movflags", "+faststart", str(args.output)]
    print(f"[stitch] {n} parts, encoding …")
    subprocess.run(cmd, check=True)
    print(f"[stitch] -> {args.output}")


if __name__ == "__main__":
    main()
