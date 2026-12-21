# ItalianSubtitler — Handoff for Claude Code

## Goal

Make Instagram/TikTok-style language-learner videos. Robin speaks Italian on camera, and the
video gets burned-in subtitles:

- **Italian line** (white). Robin's mistakes are marked:
  - a **missing word** → shown in **green**
  - a **wrong word** → stays white, with a **red ✗** over it and the **correct word in green above it**
  - an **extra word** (shouldn't be there) → red ✗, no fix
- **English translation** (white) underneath.

Reference look: `e come +va lo>il calcio?` / `and how is soccer?`
(the "va" is green, "lo" is crossed out with a red ✗, and "il" is green above it).

Videos are vertical 1080×1920 phone clips (FadCam, HEVC, variable frame rate, ~10+ min).

---

## Wanted workflow (what Robin asked for)

Two scripts with a hand-editing step between them:

1. **`prepare.py VIDEO`**: transcribes and corrects, then writes **one editable text file** with
   timestamps, the Italian line (with correction marks) and the English line.
2. **Robin edits that file** in any text editor (fixes transcription errors, changes or removes
   corrections, adjusts timings, rewords the English).
3. **`burn.py VIDEO`**: reads the edited file and burns the subtitles into the video.

---

## Done so far

Location: `~/Documents/Code/ItalianSubtitler/`

| File | What it is |
|---|---|
| `italian_subtitler.py` | Working single-script version: `transcribe`, `correct`, `stills`, `render`, `run` subcommands |
| `fonts/Poppins-Bold.ttf` | Caption font (SIL Open Font License) |
| `requirements.txt` | `faster-whisper`, `Pillow` |
| `README.md` | Usage for the current single script |

Test material in `~/Documents/Media/Videos/Florence/`:

- `FadCam_20261208_162513.mp4`: the full video (~10:52, 650 MB)
- `FadCam_20261208_162513_first2min.mp4`: 2-minute test clip (made with `ffmpeg -t 120 -c copy`)
- `FadCam_20261208_162513_first2min_SAMPLE_captions.mp4`: 22 s render using **made-up sample
  sentences**, for checking the look only

### How the current code works

- **Transcribe**: `faster-whisper` with `language="it"`, `word_timestamps=True`, `vad_filter=True`,
  `condition_on_previous_text=False`, and an Italian `initial_prompt` asking for a verbatim
  transcript (so Whisper keeps the learner's mistakes instead of "fixing" them). Words are grouped
  into caption-sized chunks by `chunk_words()`: a new chunk starts at a pause > 0.7 s, at sentence
  punctuation, or after 8 words, and a chunk is broken at a comma once it is longer than 4 s.
  Output: `VIDEO.transcript.json`.
- **Correct**: sends all chunks to the Claude API (`ANTHROPIC_API_KEY`, default model
  `claude-sonnet-5-5`, plain `urllib`, no SDK) with a teacher prompt. Claude returns, per chunk id,
  `tokens` with `kind` ∈ `ok | added | wrong(+fix) | extra`, plus `en`. With no key, the script
  writes `VIDEO.prompt.txt` instead, for pasting into Claude chat, and reads the reply back with
  `--reply reply.json`. Output: `VIDEO.subs.json`.
- **Render**: Pillow draws each caption as a full-frame transparent PNG. Layout:
  - wraps at 88% of the width; text is centred at `--y` (default 0.5)
  - base font size = 0.066 × width (`--size` multiplier)
  - fix words sit above the wrong word and may overhang their neighbours; one-letter wrong words
    get extra width so the ✗ fits
  - soft blurred drop shadow plus a thin dark stroke
  - the red ✗ has a white outline and spans the width of the word

  The PNGs go into an ffmpeg concat list (a blank PNG fills the gaps). They are composited with
  `overlay=eof_action=repeat`, encoded with libx264 CRF 20 veryfast (or `--encoder videotoolbox` on
  the Mac), audio is copied, and `-fps_mode vfr` is used. Timing: each caption shows from its start
  to `end + 0.5 s` (at least 1.2 s), never overlapping the next. `--preview N` encodes only the
  first N seconds.
- **Stills**: renders a few captions over real frames into `VIDEO_stills/`, for checking the look
  without encoding.

### Verified

- Caption rendering and burning: checked visually on frames from the real clip. Styling matches
  the reference. Encoding runs at ~0.9× real time on 2 CPU cores.
- `chunk_words`, `parse_json_array` (strips code fences) and `merge_corrections`: unit-checked.

### Not yet verified

- **Transcription has never run on real audio.** The cloud sandbox couldn't reach huggingface.co
  to download the Whisper model, and the Cowork VM refused `pip install`. Run it on the Mac.
- The Claude API `correct` step has not been run against the real API.
- The actual content of the clip is unknown. Check that it's mostly Robin speaking Italian.

---

## To do next

### 1. Set up and run transcription on the 2-min clip

```bash
cd ~/Documents/Code/ItalianSubtitler
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # also needs ffmpeg: brew install ffmpeg
python italian_subtitler.py transcribe ~/Documents/Media/Videos/Florence/FadCam_20261208_162513_first2min.mp4
```

- The default model is `medium`. On an M1 Pro, also try `large-v3` for accuracy.
  `faster-whisper` runs on the CPU on a Mac, so it's slower than real time with large models.
- Check whether Whisper silently corrected Robin's mistakes. If it does, consider
  `mlx-whisper` (Apple Silicon GPU) or tweak the prompt/temperature.

### 2. Split into two scripts plus an editable text format

Restructure into:

```
subtitler_core.py   # shared: transcribe, chunking, Claude call, Renderer, timeline, ffmpeg burn
prepare.py VIDEO    # transcribe + correct  ->  VIDEO.subs.txt
burn.py VIDEO       # parse VIDEO.subs.txt  ->  VIDEO_subtitled.mp4   (+ --stills, --preview)
```

The editable file should be **plain text, not JSON**. Proposed format (`VIDEO.subs.txt`):

```
# Markup in IT lines:
#   +word        missing word Robin should have said (green)
#   wrong>fix    Robin said "wrong", should be "fix" (red ✗ + green fix above)
#   -word        extra word, shouldn't be there (red ✗)
#   multi-word:  use _ for spaces, e.g. +a_me   ho_fatto>facevo
# Delete a whole block to drop a caption. Times are mm:ss.cc

[00:02.00 --> 00:06.00]
IT: e come +va lo>il calcio?
EN: and how is soccer?

[00:07.00 --> 00:11.00]
IT: ieri sono andato a>in centro con i>gli amici
EN: yesterday I went downtown with my friends
```

Requirements:

- The parser must round-trip: `prepare.py` writes the file, and `burn.py` parses it back into the
  same `lines/tokens/en` structure the Renderer already uses.
- Report parse errors clearly, with line numbers (e.g. an unclosed block, a bad timestamp).
- Handle Italian punctuation and apostrophes (`l'amico`, `c'è`, `po'`). Only treat `+`, `-` and
  `>` as markup at the start of, or inside, a whitespace-separated token. A lone `-` used as a dash
  is not markup.
- `prepare.py` must not overwrite an existing `.subs.txt` without `--force` (protects Robin's edits).
- Keep the API-key-free path: if there's no `ANTHROPIC_API_KEY`, write the prompt for pasting into
  Claude chat and accept the reply.
- Keep `transcript.json` as an intermediate file, so `prepare.py --skip-transcribe` can re-run only
  the correction step.

### 3. Test on the 2-min clip, then hand back for review

- Run `prepare.py` and show Robin the `.subs.txt`.
- Run `burn.py --stills` and `burn.py --preview 30` and share the results.
- **Do not run on the full video until Robin approves.**

### 4. Nice-to-haves (only if asked)

- Caption position/size presets; an optional word-by-word highlight.
- An SRT export for platforms that take subtitle files.
- Batch mode over a folder.

---

## Notes and constraints

- Robin prefers brief answers.
- The Mac is a 2021 MacBook Pro M1 Pro. `--encoder videotoolbox` makes encoding much faster.
- Don't modify or delete the original videos. Outputs go next to the source video.
