#!/usr/bin/env python3
"""
prepare.py VIDEO  ->  work/VIDEO/subs.txt  (edit it, then run burn.py VIDEO)

Transcribes the video (faster-whisper, -> work/VIDEO/transcript.json) and writes one editable
text file with an IT: and an EN: line per caption.

Default: the speech may be English, Italian or both (whisper follows the switches). Each
caption's speech goes on the line of its language and a local model (mlx-lm, Apple Silicon)
translates it for the other line. No API key needed.

--corrections: Claude also marks the mistakes in the Italian (and does the translating).
Without ANTHROPIC_API_KEY it writes work/VIDEO/prompt.txt instead: paste that into Claude,
save the JSON reply to a file, and run
    prepare.py VIDEO --corrections --skip-transcribe --reply reply.json

The old behaviour:  --language it --corrections   (Italian video, marked + translated)
                    --language en --no-translate  (English speech on the EN: line only)
"""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

import subtitler_core as core

DEFAULT_TRANSLATE_MODEL = "mlx-community/Qwen3.5-9B-4bit"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--language", default="auto", choices=["auto", "it", "en"],
                    help="spoken language. auto (default): English and/or Italian, detected. "
                         "it / en: force one language for the whole video")
    ap.add_argument("--corrections", action="store_true",
                    help="mark mistakes in the Italian with Claude (default: no marks)")
    ap.add_argument("--full", action="store_true",
                    help="with --corrections (implies it): also mark missing/extra/wrong whole "
                         "words (default: only mistakes inside words)")
    ap.add_argument("--no-translate", action="store_true",
                    help="only transcribe: Italian speech on IT:, English speech on EN:, "
                         "the other line left empty")
    ap.add_argument("--whisper-model", default="large-v3",
                    help="faster-whisper model: small | medium | large-v3 (default)")
    ap.add_argument("--translate-model", default=DEFAULT_TRANSLATE_MODEL,
                    help=f"local mlx-lm model for translating (default {DEFAULT_TRANSLATE_MODEL})")
    ap.add_argument("--claude-model", default="claude-sonnet-5-5",
                    help="model for --corrections")
    ap.add_argument("--skip-transcribe", action="store_true",
                    help="reuse work/VIDEO/transcript.json, only redo the later steps")
    ap.add_argument("--reply", type=Path, help="with --corrections: JSON reply pasted from Claude chat")
    ap.add_argument("--force", action="store_true", help="overwrite an existing work/VIDEO/subs.txt")
    args = ap.parse_args()
    args.corrections = args.corrections or args.full or bool(args.reply)
    translate = not args.no_translate

    video = args.video
    if not video.exists():
        sys.exit(f"Video not found: {video}")
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg not found (brew install ffmpeg)")
    p = core.paths_for(video)
    if p["subs"].exists() and not args.force:
        sys.exit(f"{p['subs']} already exists (your edits?). Use --force to overwrite.")

    if args.skip_transcribe:
        if not p["transcript"].exists():
            sys.exit(f"--skip-transcribe: {p['transcript']} not found")
        data = json.loads(p["transcript"].read_text())
        # re-chunk from the raw words when we have them (picks up chunking changes)
        chunks = core.chunk_words(data["words"]) if "words" in data else data["chunks"]
        # an old transcript.json (before auto) was transcribed as --language
        language = data.get("language", args.language)
        chunks = core.tag_languages(chunks, language, data.get("detected", "it"))
    else:
        chunks = core.transcribe(video, args.whisper_model, p["transcript"], args.language)

    if not args.corrections:
        tr = core.translate_local(chunks, args.translate_model) if translate else {}
        lines = core.plain_lines(chunks, tr)
        core.write_subs(lines, p["subs"])
        print(f"[prepare] {len(lines)} lines -> {p['subs']}")
        print(f"Edit it, then:  burn.py \"{video}\" --stills")
        return

    prompt = core.build_prompt(chunks, full=args.full)
    if args.reply:
        corrected = core.parse_json_array(args.reply.read_text())
    elif os.environ.get("ANTHROPIC_API_KEY"):
        print(f"[correct] asking {args.claude_model} …")
        corrected = core.parse_json_array(core.call_claude(prompt, args.claude_model))
    else:
        p["prompt"].write_text(prompt)
        flags = " ".join(f for f, on in (("--full", args.full), ("--no-translate", not translate)) if on)
        sys.exit(f"[correct] No ANTHROPIC_API_KEY set. Wrote the prompt to:\n  {p['prompt']}\n"
                 f"Paste it into Claude, save the JSON reply to a file, then run:\n"
                 f"  {sys.argv[0]} \"{video}\" --corrections {flags} --skip-transcribe "
                 f"--reply reply.json".replace("  --", " --"))

    lines = core.merge_corrections(chunks, corrected, full=args.full, translate=translate)
    core.write_subs(lines, p["subs"])
    n_fix = sum(1 for l in lines for t in l["tokens"]
                for q in core.token_parts(t) if core.is_marked(q))
    print(f"[prepare] {len(lines)} lines, {n_fix} marks -> {p['subs']}")
    print(f"Edit it, then:  burn.py \"{video}\" --stills")


if __name__ == "__main__":
    main()
