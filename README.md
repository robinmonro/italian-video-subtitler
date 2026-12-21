# ItalianSubtitler

Burns Italian + English subtitles into a video, with your mistakes marked the
"language-learner TikTok" way: missing words in green, wrong words crossed out
with a red ✗ and the correct word in green above. Works inside words too
(say "il" for "gli" → green **gl**, white i, ✗ on l).

## Setup (once)

```bash
brew install ffmpeg
cd ~/Documents/Code/ItalianSubtitler
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...   # optional, see below
```

## Use

```bash
source .venv/bin/activate
python prepare.py VIDEO          # -> work/VIDEO/subs.txt   (transcribe + translate, EN and/or IT)
python prepare.py VIDEO --corrections   # also mark Italian mistakes (Claude)
#   ...edit work/VIDEO/subs.txt in any text editor...
python burn.py VIDEO --stills    # -> work/VIDEO/stills/*.jpg  quick look, no encoding
python burn.py VIDEO --preview 30 --encoder videotoolbox
python burn.py VIDEO --encoder videotoolbox   # -> output/VIDEO_subtitled.mp4
```

### work/VIDEO/subs.txt

```
[00:02.00 --> 00:06.00] Speaker 1
IT: e come +va lo>il calcio?
EN: and how is soccer?

[00:07.00 --> 00:11.00] Speaker 2
IT: ho visto {+gl}i{-l} amici, la casa è bell{o>a}
EN: I saw the friends, the house is beautiful
```

| Markup | Meaning |
|---|---|
| `+word` | missing word (green) |
| `wrong>fix` | red ✗ on wrong, green fix above |
| `-word` | extra word (red ✗) |
| `+a_me`, `ho_fatto>facevo` | `_` = space inside a mark |
| `{+gl}i{-l}` | inside a word: `{+x}` green letters, `{-x}` ✗ letters |
| `bell{o>a}` | inside a word: ✗ on "o", green "a" above |

**Speakers:** put `Speaker N` after the time, e.g. `[02:47.11 --> 02:51.79] Speaker 2`.
White text gets a border in that speaker's colour: 1 dark blue (you), 2 deep red,
3 purple, 4 orange, 5 teal, 6 magenta. Colours live in `SPEAKERS` in
`subtitler_core.py`. No tag = plain white with a dark outline.

**Notes for viewers:** a block with no `Speaker`, an empty `IT:` and text in
`EN:` shows just that English text, e.g.

```
[00:00.50 --> 00:04.00]
IT:
EN: (At a button shop in Florence)
```

Delete a block to drop a caption. Times are `mm:ss.cc`. `burn.py` reports any
mistakes in the file with line numbers.

### What prepare.py does

By default the speech can be English, Italian or both (Whisper follows the switches).
Each caption's speech goes on the line of its language, as said, and a local model
(Qwen 3.5 9B via mlx-lm, ~6 GB, downloaded on first run, no API key) translates it for
the other line. No correction marks.

`--corrections` asks Claude to mark mistakes in the Italian (and translate). By default
only mistakes **inside** words (verb endings, gender endings, article letters:
`parl{o>a}`, `{+gl}i{-l}`); `--full` (implies `--corrections`) marks missing, extra
and wrong whole words too. English captions never get marks. You can still use any
markup when hand-editing.

`--no-translate` only transcribes: Italian speech on `IT:`, English on `EN:`, other line empty.

The old behaviour: `--language it --corrections` (Italian video, marked + translated),
`--language en --no-translate` (English speech on the EN line only).

`prepare.py` won't overwrite an existing `subs.txt` (your edits) without `--force`.
`--skip-transcribe` reuses `work/VIDEO/transcript.json` and only redoes the later steps.

**`--corrections` without an API key:** `prepare.py` writes `work/VIDEO/prompt.txt`. Paste it
into Claude, save the JSON reply as `reply.json`, then
`python prepare.py VIDEO --corrections --skip-transcribe --reply reply.json`.

## Folders

- `work/<video name>/`: transcript.json, subs.txt (edit this), prompt.txt, stills/
- `output/`: rendered videos (`_subtitled.mp4`, `_previewN.mp4`)
- `test_clips/`: short test clips
- Source videos stay where they are; VIDEO can be any path.

## Options

- prepare: `--language auto|it|en` (default auto) · `--corrections` · `--full` · `--no-translate` ·
  `--whisper-model small|medium|large-v3` (default `large-v3`) · `--translate-model` (any mlx-lm chat model)
- burn: `--size 1.2` bigger text · `--bottom 3` raise captions (gap below, in line heights; default 2) · `--y 0.5` centre at a height instead (0 = top, 1 = bottom) ·
  `--preview 30` · `--encoder videotoolbox` · `--count 10` stills · `-o out.mp4`

Font: Poppins Bold (SIL Open Font License).
