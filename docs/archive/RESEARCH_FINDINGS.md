# ItalianSubtitler: research findings and recommendations

Date: 2026-12-11. Scope: make the workflow faster, easier and cheaper in Claude tokens.
Nothing has been implemented. The benchmarks were run in a scratch folder that has since been deleted.

---

## 1. Summary: top 5 changes, ranked by (time saved + tokens saved) / effort

1. **Stop using the chat agent as the worker.** Use the API with a key, through the `anthropic` SDK
   with structured outputs: one call per video, about $0.05–0.10. Add a `CLAUDE.md` and short
   `status`/`lint` scripts, so that an agent (when Robin uses one) reads 20-line summaries instead of
   transcripts and images. *Saves about 95% of tokens. Effort: about 0.5 day.*
2. **Use Parakeet-TDT v3 (MLX) for the English intro and outro, and cut fluff from its word gaps.** It
   transcribes 2 min of audio in 3.6 s and returns capitals, punctuation and word times. A small
   `trim.py` then cuts long gaps between words, which also removes the "um"s, because the ASR leaves
   them out. Replaces steps 6 and 7. *Effort: about 0.5 day.*
3. **Find faces with Apple Vision (pyobjc) instead of an LLM looking at contact sheets.** On the
   body cam Robin is usually in frame, so any other face is someone else: no recognition is needed. Takes
   under 1 min per 10 min of video. Replaces step 5. *Effort: about 0.5 day.*
4. **Tag speakers automatically, with Robin enrolled from the intro and outro.** SpeechBrain ECAPA
   voice embeddings (Apache-2.0, no account), plus loudness, because the body-cam wearer is the
   loudest voice. Chunks are split where the speaker changes. Replaces step 2 and most of step 3.
   *Effort: about 1 day.*
5. **Add `propose_reel.py` and a one-command `make.py`.** A scoring script, with one optional cheap
   LLM call for the story arc, writes a draft `reel.txt`. `make.py` runs every step with caching and
   stops only at the two checkpoints. Replaces step 4 and the manual chaining. *Effort: about 1 day.*

Keep: faster-whisper large-v3 on the CPU for the Italian. In my test it kept Robin's mistakes best,
and the faster engines dropped or "fixed" learner words (§2, Q1). Keep the Pillow renderer as well:
Homebrew's ffmpeg has no libass (Q9).

---

## 2. Per research question

### Q1. Transcription speed and accuracy on the M1 Pro

**Local benchmark:** 120 s of the Florence shop clip (02:45–04:45), M1 Pro. WER is measured against
the reviewed `subs.txt`, rebuilt "as said" (the speaker's own words, without the green fixes).

| Engine / model | Time for 120 s | Real-time factor | WER vs reviewed | Notes |
|---|---|---|---|---|
| faster-whisper large-v3, CPU int8 (current) | 132 s | 0.9x | **14%** | Kept "giacchi", "di più grande" |
| faster-whisper large-v3, ctranslate2 **MPS** fp16 | 46–50 s | 2.6x | 24% | Experimental backend; varied between runs; 15% fewer words |
| faster-whisper large-v3, MPS int8_float16 | 46 s | 2.6x | 32% | |
| mlx-whisper large-v3-**turbo** | 10 s (warm) | 12x | 41% | Dropped the start; "vorrei dare il bottone" |
| whisper.cpp large-v3-turbo (Metal, `whisper-cli`) | 9.5 s | 12.6x | 48% | Missed the first ~20 s entirely |
| Parakeet-TDT-0.6b-v3 (parakeet-mlx) | 3.6 s | 33x | 34% | Very fast; normalises learner Italian ("vorrei questo giacchi") |

**Caveat:** the reference was reviewed starting from the faster-whisper output, so it favours that
engine. The gap is still large: the turbo and Parakeet models drop or smooth over exactly the learner
errors the videos are about. Note also that the full 10 min run took 5.5 min, about 2x real time,
which is better than this short clip suggests, because VAD skips silence.

**Recommendation:**
- **Italian body:** keep faster-whisper **large-v3 on the CPU (int8)**. Run it first and
  unattended; `make.py` runs the faces and speakers steps in parallel. Also save
  `w.probability` per word (the code throws it away today) so that the review can flag doubtful
  words.
- **One experiment worth doing:** mlx-whisper with **large-v3 (not turbo)** might give the same
  accuracy at 3–5x the speed. It needs a download of about 3 GB, so this is an open question for
  Robin.
- **English intro and outro:** use **Parakeet-TDT v3** (CC-BY-4.0): capitals, punctuation, word
  timestamps, 33x real time. This removes the hand-punctuation of step 7.
- **ctranslate2 MPS** (the warning in the logs): faster, but noticeably less accurate and labelled
  experimental. Don't use it.

Python 3.14: `mlx` 0.32.5 and `parakeet-mlx` 0.8.0 installed cleanly from cp314 wheels; I tested this.
`mlx-whisper` is 0.4.3, unchanged since Aug 2025, which is stale but works.

Sources: [mac-whisper-speedtest](https://github.com/anvanvan/mac-whisper-speedtest) ·
[Bill Mill, mlx vs whisper.cpp 2026](https://notes.billmill.org/dev_blog/2026/01/updated_my_mlx_whisper_vs._whisper.cpp_benchmark.html) ·
[Simon Willison, mlx-whisper on M1 Pro](https://simonwillison.net/2024/Aug/13/mlx-whisper) ·
[CTranslate2 README (MPS experimental, `device="mps"`, auto = CPU)](https://github.com/opennmt/ctranslate2) ·
[parakeet-tdt-0.6b-v3](https://huggingface.co/OpenASR/parakeet-tdt-0.6b-v3) ·
[parakeet-mlx](https://pypi.org/project/parakeet-mlx/) ·
[mlx-whisper 0.4.3](https://simple-repository.app.cern.ch/project/mlx-whisper) ·
[CrisperWhisper (verbatim Whisper)](https://github.com/nyrahealth/CrisperWhisper)

### Q2. Word timing quality

| Option | How | Accuracy (from the literature) | Python 3.14 | Notes |
|---|---|---|---|---|
| Whisper word timestamps (current) | Cross-attention | Biased early, about 100–150 ms; ends absorb gaps | yes | The cause of the RMS workarounds |
| stable-ts 2.19 | Whisper attention plus silence snapping | About 97 ms mean error on TIMIT | yes | Better ends, same basis |
| WhisperX 3.8.6 | wav2vec2 forced alignment | Much better than Whisper | **no (<3.14)** | Needs a separate 3.13 venv; brings pyannote |
| ctc-forced-aligner 1.0.2 | CTC forced alignment (MMS or any HF CTC model) | About 20 ms (MMS-class aligners) | probably (torch 2.15 has cp314) | The default MMS model is **CC-BY-NC**; use an Apache wav2vec2 model instead |
| Parakeet TDT timestamps | Built in | About 83 ms start, 95 ms end (English) | yes | Good enough for intro/outro cuts |

**Recommendation:** don't add WhisperX. Two steps:
1. **English:** use Parakeet's token times. Cut at the *middle of the gap* between two words, with
   a margin of 80–120 ms, instead of at a word's end. That makes the end-time bias harmless.
2. **Italian (caption splits):** only if splits still land badly after S4, add **ctc-forced-aligner**
   with `jonatasgrosman/wav2vec2-large-xlsr-53-italian` (Apache-2.0) to refine the faster-whisper
   word times. Keep a small 50 ms RMS snap as a final guard (the existing idea, but automatic).

Risks: ctc-forced-aligner's own licence metadata is blank on PyPI, so check the repo. Avoid MMS
models if the videos are monetised (NC licence).

Sources: [FA-Bench / "Where Words Begin and End" (2026)](https://arxiv.org/pdf/2610.17782) ·
[WhisperX paper](https://arxiv.org/abs/2303.00747v1) ·
[Modern ASR for forced alignment](https://arxiv.org/pdf/2406.19363) ·
[Voz (Parakeet timing error)](https://huggingface.co/desert-ant-labs/voz) ·
WhisperX `requires_python <3.14,>=3.10` (PyPI JSON, checked today)

### Q3. Speaker diarization and Robin enrolment

| Option | Account / licence | Mac | Enrolment | Notes |
|---|---|---|---|---|
| pyannote.audio 4.2 + community-1 | **HF account and token; gated model**, CC-BY-4.0 | CPU/MPS (torch) | Manual: compare cluster embeddings with Robin's | Best quality, handles overlap |
| WhisperX diarize | Same as pyannote | 3.13 venv | Same | Just wraps pyannote |
| NVIDIA NeMo / Sortformer | Heavy install | Poor on Mac | No | Skip |
| FluidAudio (Swift/CoreML) | Apache-2.0 | Native, fast | Per-recording only | Means writing a Swift helper |
| **SpeechBrain ECAPA (spkrec-ecapa-voxceleb)** + own clustering | Apache-2.0, **no token** | CPU, fast | **Yes: cosine to an enrolment embedding** | Simple; no overlap handling |

**Recommendation:** `speakers.py` built on **SpeechBrain ECAPA**, no account needed.
1. **Enrolment:** the intro and outro are Robin alone. Embed them and store
   `~/.italiansubtitler/robin.npy`, which can be reused for every video.
2. Embed sliding windows of 1.5 s every 0.25 s over the voiced parts. Label each window as
   Robin if its cosine similarity to the enrolment is at least a threshold *and* it is loud. The body
   cam's mic is on Robin, so Robin is about 6–10 dB louder, and level is a strong second cue.
   Cluster the remaining windows (agglomerative clustering, cosine) into Speakers 2..6.
3. Give each word the label of its window, smooth the labels, and make `chunk_words` also break
   **at a speaker change**. This removes the mixed-speaker captions that took manual splitting.
4. Write a confidence per block. Low-confidence blocks get a `# ?speaker` comment that the review
   lists.

Upgrade path: if quality falls short, swap in pyannote community-1 (needs Robin's HF account) and
keep the same enrolment matching. Acceptance target: at least 90% of blocks agree with the
hand-tagged fixture (69 blocks for Speaker 1, 66 for Speaker 2).

Sources: [pyannote community-1 (gated, CC-BY-4.0)](https://huggingface.co/pyannote/speaker-diarization-community-1) ·
[pyannote.audio 4.x](https://pypi.org/project/pyannote-audio/4.0.4/) ·
[FluidAudio](https://github.com/FluidInference/FluidAudio) ·
[ECAPA enrolment + cosine scoring](https://www.mathworks.com/help/audio/ref/speakerembeddings.html) ·
[speaker-embedding tracking with enrolment](https://arxiv.org/pdf/2506.19875) ·
pyannote.audio 4.2.0 needs Python ≥3.11; torch 2.15.0 ships a cp314 macOS arm64 wheel (PyPI, checked today)

### Q4. Automatic fluff cutting

| Option | Basis | Fit |
|---|---|---|
| auto-editor 31.12 (now written in Nim; `brew install auto-editor`) | Audio loudness / motion | Good for blunt jump cuts. Blind to words, so it can't remove repeats or false starts |
| Descript-style tools | Transcript | Paid and cloud-based: ruled out |
| **Custom `trim.py` using word times** | Parakeet words plus gaps | Exactly the "light" cut Robin wants |

**Recommendation:** `trim.py CLIP --level light|tight`. Rules:
- Cut any gap between words longer than `max_gap` (light 0.6 s → keep 0.25 s; tight 0.35 s → keep
  0.12 s). The cut is centred in the gap, and each edge is snapped to the quietest 20 ms.
- Remove filler tokens (um, uh, ehm, er) when the ASR keeps them. When it leaves them out, the gap
  rule removes them.
- Detect repeats: an n-gram of 1–3 words said again within 1.5 s drops the first copy.
- Detect false starts: a word fragment (prefix of the next word, or a token ending in "-") drops.
- Write `work/NAME/cuts.txt` (human-readable, one span per line, with the words removed) **before**
  rendering. Robin can comment lines out. Then render with the existing ffmpeg trim/concat approach
  and 60 ms afades, and shift the caption times automatically.
- Self-check: re-run Parakeet on the result and diff the words. Any word lost that was not meant to
  be cut means a failure, and the script reports it.

Sources: [auto-editor version history](https://www.videohelp.com/software/Auto-Editor/version-history)

### Q5. Face-based exclusion

| Option | Licence | Py 3.14 | Speed | Recognition |
|---|---|---|---|---|
| **Apple Vision (`VNDetectFaceRectanglesRequest`) via pyobjc-framework-Vision 13.1** | Apple framework, MIT bindings | yes (pyobjc 13) | Fast; Neural Engine/GPU | No identity (not needed) |
| OpenCV YuNet (+ SFace) via opencv-python-headless 5.1 | MIT (YuNet); check SFace | yes | Fast on CPU | SFace embeddings, if ever needed |
| MediaPipe | Apache-2.0 | Wheels lag new Pythons | Fast | No |
| InsightFace | Code MIT, **models non-commercial** | Hard on 3.14 | | Yes |

**Recommendation:** `faces.py`. ffmpeg decodes at 2 fps, scaled to 540×960, piped as raw frames.
Apple Vision detects faces. Write `work/NAME/faces.json`, the spans with a face larger than about
4% of the frame width, merged with 0.5 s padding. Because the body cam never shows Robin, no
recognition is needed. For phone clips where Robin is on camera (the intro and outro), skip this
step, or add YuNet+SFace enrolment later only if a use appears.

Also write **one** small contact sheet of flagged spans, for Robin to look at, not the agent. If an
agent must confirm, it reads `faces.json` as text.

Acceptance: on the fixture, it flags the 06:58–07:08 span that was cut by hand (see
`work/FadCam_20261208_162513/reel.txt`).

Sources: [Apple Vision face rectangles](https://developer.apple.com/documentation/vision/detectfacerectanglesrequest.md) ·
[Vision on the Neural Engine (forum)](https://developer.apple.com/forums/thread/807600) ·
[YuNet (MIT)](https://huggingface.co/opencv/face_detection_yunet) ·
[opencv-python 5.x, cp314](https://simple-repository.app.cern.ch/project/opencv_python)

### Q6. LLM token cost

**Where the tokens went:** the actual correction prompt is small: `prompt.txt` is 10.6 KB (about
3–4k tokens) and `reply.json` 14.7 KB (about 5k tokens). The cost came from **the agent doing the
work inside Claude Code**: reading `transcript.json` (79 KB, about 25k tokens) and `subs.txt` (12 KB)
over and over, looking at contact sheets and frames as images, and replaying a growing context on
every turn.

**Current prices** (per million tokens, input / output; from the claude-api reference, cached 2026-11-03, which matches third-party price lists):

| Model | Input | Output | Cache read | Batch (−50%) | Minimum cacheable prompt |
|---|---|---|---|---|---|
| Claude Haiku 5.5 (`claude-haiku-5-5`) | $0.10 | $0.50 | $0.01 | $0.05 / $0.25 | 512 |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | $2 | $10 | $0.10 | $1 / $5 | 512 |
| Claude Opus 5.5 (`claude-opus-5-5`) | $4 | $20 | $0.20 | $2 / $10 | 512 |

**Recommendations:**
- **Use the API, via the official `anthropic` SDK** (2.20; replace the hand-written urllib call), with
  **structured outputs** (`output_config.format` with a JSON schema). Then there are no fence or JSON
  parse failures, and no prefill (prefill is not allowed on current models anyway).
- **Model per task:**
  - corrections (part-word marking needs judgement): **Sonnet 5.5, effort `low`/`medium`**
  - English punctuation: not needed with Parakeet; Haiku 5.5 as a fallback
  - reel story arc: Haiku 5.5, or Sonnet at low effort

  Then run the **fixture eval** (S1), and step corrections down to Haiku 5.5 if it scores within
  about 5% of Sonnet. At these sizes Sonnet costs about **$0.06 per video** and Haiku about $0.003.
- **Send less:** use compact lines, `id|speaker|text`, not indented JSON. That is about 40% fewer
  input tokens. Ask for corrections **only on Speaker 1** lines. Other speakers get translation only,
  in a shorter output schema. Return only `id`, `it` (only if it differs from the input) and `en`.
- **Ask for review flags in the same call:** an optional `doubt` field ("probably an ASR error: 'dargli'
  → 'degli'?"). This replaces the agent's rounds of multiple-choice review.
- **Prompt caching:** only matters on re-runs within 5 min, or when one long video is split into
  several requests. Put the fixed instructions first and add `cache_control`: it costs nothing.
- **Batch API:** 50% off, but asynchronous (usually minutes, up to 24 h). Not worth it while Robin is
  waiting. Offer it as `--batch` for overnight runs.
- **Claude Code itself:** add a project `CLAUDE.md` (the workflow, the commands, and "never read
  transcript.json, never look at frames; run `status.py`/`lint.py`"). Add `status.py NAME`, which
  prints about 20 lines: steps done, counts, flagged lines, reel length, faces. Make every script
  print compact summaries. No subagents: the steps are deterministic scripts.

### Q7. Highlight-reel selection

**Recommendation:** `propose_reel.py VIDEO [--target 105] [--llm]`.
- **Units:** runs of consecutive captions (2–8 s of video) that start and end at caption display
  spans (the snapping that the existing `build_timeline` already does).
- **Score each run:**
  - +Robin speaking (from S4)
  - +marked mistakes (part-word marks)
  - +"moments": regexes for price and money (`euro`, numbers, `quanto costa`), decisions
    (`prendo`, `va bene`, `dovrei`), language-learning meta (`italiano`, `imparando`, `parlare`)
  - +laughter or reactions: an audio-level spike without words, or the ASR's "ah/haha"
  - −any overlap with a face span (hard exclusion)
  - −long silences
- **Greedy selection to the target length,** keeping chronological order, then a fixed arc:
  1. cold open: the highest-scoring price or decision run, moved to the front
  2. setup: the first run where Robin speaks Italian
  3. beats
  4. punchline: price
  5. hand-off: the last thanks
- **Output:** `reel.txt` in the existing format, with `# score, reason` comments. It never overwrites
  an existing file without `--force`.
- **`--llm`:** one call (Haiku 5.5 or Sonnet low) with about 4k tokens of compact lines plus the
  heuristic candidates, which picks the order and the cold open. Cost about $0.001–0.02.

Acceptance: on the fixture, total 90–120 s, no overlap with face spans, and at least 60% of the
seconds overlap Robin's hand-made `reel.txt`.

### Q8. Review UX

| Option | Markup round trip | Speakers | Effort | Fits the plain-text preference |
|---|---|---|---|---|
| Plain `subs.txt` + a `lint.py` flag list (recommended baseline) | native | native | small | yes |
| **Tiny local web page `review.py`** (stdlib `http.server`, no deps) | native: reads and writes `subs.txt` | dropdown | about 1 day | yes: the file stays the source of truth |
| Aegisub | No (ASS only; markup is just text) | "Actor" field | none, but converters needed | partly |
| Subtitle Edit | No | Actor | Windows-first; on Mac via Mono or Wine | no |

**Recommendation:** first **`lint.py`**: a compact, numbered list of what to check, with time links:
- low-probability words (from Q1)
- `doubt` notes from the LLM
- low-confidence speakers
- remaining mixed-speaker chunks
- captions over 2 lines or 42 characters per line

This replaces the agent's review rounds. Then, **if Robin wants it**, `review.py`: a video player, a
caption list (click to seek), editable IT/EN fields, a speaker dropdown and a "split at playhead"
button (using word times). Save writes `subs.txt` after a `.bak` backup. Robin can keep using a text
editor for everything.

### Q9. Rendering: Pillow + overlay vs ASS/libass

Checked locally: **Homebrew `ffmpeg` 8.1.1 has no `ass` or `subtitles` filter.** Homebrew slimmed
the core formula, and libass is now only in `ffmpeg-full`. ASS can do coloured outlines (`\3c`,
`\bord`), placed fix text (`\pos`) and ✗ marks (`\p1` drawings). But placing a ✗ on part of a
word needs font metrics, so Pillow would still do the measuring. The complexity would move, not
disappear. The current burn already takes under 2 min.

**Recommendation:** **keep Pillow.** Two cheap improvements:
- Cache each caption PNG by a hash of (line, style), so a re-burn after edits only redraws what
  changed.
- **Burn only the reel:** cut first, then burn with remapped times. This saves the full 10 min
  encode. `burn.py --spans reel.txt`.

Optional: an `--srt` export for platforms.

Sources: [Homebrew ffmpeg slimming, PR #261303](https://github.com/Homebrew/homebrew-core/pull/261303) ·
[ffmpeg-full formula](https://formulae.brew.sh/formula/ffmpeg-full) ·
[libass performance notes](https://gist.github.com/arch1t3cht/8cb1793beb72d30e334c7c46ff8c1080)

### Q10. Orchestration

**Recommendation:** `make.py VIDEO --intro A --outro B [--force STEP]`. Each step has inputs, outputs
and a cache key (a hash of the input files' size+mtime and the step's options), stored in
`work/NAME/state.json`. Re-running skips finished steps. Steps that are independent run in parallel:
transcribe IT ∥ faces ∥ transcribe EN intro/outro. Checkpoints:
- **CP1:** after `subs.txt` is written. It stops and prints the `lint.py` summary.
- **CP2:** after `reel.txt` is proposed. It stops.

A checkpoint counts as passed when Robin re-runs `make.py` (or `--go`). User files (`subs.txt`,
`reel.txt`, `cuts.txt`) are never overwritten without `--force`, as today.

---

## 3. Target workflow

```bash
source .venv/bin/activate
python make.py ~/Videos/FadCam_X.mp4 --intro PXL_a.mp4 --outro PXL_b.mp4
#  transcribe IT (5.5 min, CPU) ∥ faces (<1 min) ∥ EN intro/outro (Parakeet, seconds)
#  speakers (1–2 min) → corrections+translation (API, ~30–60 s) → trim intro/outro → subs.txt
#  ► CHECKPOINT 1: edit work/X/subs.txt (or `python review.py X`); `python lint.py X` lists ~10–20 items
python make.py ~/Videos/FadCam_X.mp4 ...
#  propose_reel (seconds) → reel.txt
#  ► CHECKPOINT 2: approve/edit work/X/reel.txt (and cuts.txt for the intro/outro if wanted)
python make.py ~/Videos/FadCam_X.mp4 ...
#  burn reel spans (<1 min) → stitch intro+reel+outro, −16 LUFS (~1 min) → output/X_final.mp4
```

Expected time per 10 min video:
- machine: about 9 min, unattended
- Robin: about 15–25 min (subtitle review, reel approval)

The first run took many hours of agent work and several rounds of questions.

---

## 4. Implementation plan (each step ships on its own)

Fixture: `work/FadCam_20261208_162513/` (`subs.txt` is the reviewed truth for text and speakers;
`reel.txt` for the reel), plus the `_intro`/`_outro` work folders and `output/` videos. Tests must
not modify the fixture: copy it into a temporary folder.

| # | Step | Files | New dependencies | Acceptance test | Effort |
|---|---|---|---|---|---|
| S0 | Agent hygiene | `CLAUDE.md`, `status.py` | none | `status.py FadCam_…` prints ≤25 lines; CLAUDE.md lists commands and the "don't read" rules | 1–2 h |
| S1 | API via SDK, structured output, compact prompt, `doubt` flags, speaker-aware | `subtitler_core.py` (call_claude, build_prompt, merge), `prepare.py` (`--claude-model`, `--batch`), `eval_corrections.py` | `pip install anthropic` | `eval_corrections.py` on the fixture transcript: mark-level precision and recall vs the reviewed `subs.txt`; schema-valid on 100% of chunks; logs tokens and cost; compares Sonnet low and Haiku | 3–4 h |
| S2 | Keep word probabilities; English via Parakeet | `subtitler_core.transcribe` (save `prob`), new `transcribe_en()` | `pip install parakeet-mlx` (pulls mlx, torch; cp314 OK; model about 2.3 GB) | Intro: captions capitalised and punctuated; WER vs `work/…_intro/subs.txt` ≤ 8% | 2–3 h |
| S3 | Faces | `faces.py` | `pip install pyobjc-framework-Vision pyobjc-framework-Quartz` | Fixture: a face span covers 06:58–07:08; whole 10:52 run takes under 90 s | 2–3 h |
| S4 | Speakers + enrolment + speaker-change chunking | `speakers.py`, `chunk_words(…, spk=)` | `pip install speechbrain` (torch, torchaudio) | ≥90% block agreement with the fixture's Speaker tags; no block mixes two speakers in more than 3 cases | 1 day |
| S5 | Fluff trim | `trim.py`, `cuts.txt` format | none beyond S2 | On the raw intro: no word lost (Parakeet re-transcription diff); output length within ±15% of the hand-cut `output/…_intro.mp4` | 3–4 h |
| S6 | Reel proposal | `propose_reel.py` | none (+ SDK for `--llm`) | 90–120 s; no overlap with face spans; ≥60% of seconds overlap the fixture `reel.txt`; refuses to overwrite without `--force` | 3–4 h |
| S7 | Orchestrator | `make.py`, `state.json` | none | Second run with no changes does nothing in under 5 s; touching `subs.txt` re-runs only the steps after it; stops at both checkpoints | 3–4 h |
| S8 | Render speed-ups | `burn.py --spans`, PNG cache | none | Reel output frame-identical to the cut-after-burn path (spot-check with SSIM at 5 timestamps); re-burn after a 1-line edit redraws 1 PNG | 2–3 h |
| S9 | `lint.py` (+ optional `review.py` web UI) | `lint.py`, `review.py`, `review.html` | none (stdlib) | lint: ≤30 lines on the fixture, and it includes the "dargli/degli" doubt; review: edit, save and reload round-trips `subs.txt` byte-identically when nothing changes | lint 2 h; UI 1 day |

Order: S0 → S1 → S2 → S5 → S3 → S4 → S6 → S7 → S9 → S8. The first four bring the biggest savings.
No step needs a separate venv. Only if WhisperX is ever wanted: `brew install uv; uv venv -p 3.13
.venv-align`, called as a subprocess.

---

## 5. Token budget per video

**Assumptions:** these are estimates, not measured. Robin can check the real figures with `/cost` or
the Console usage page. Claude Code re-sends its context on every turn, mostly as cheap cache reads.

| | Now (first run, agent does the work) | After S0–S7 |
|---|---|---|
| Agent turns | about 150 | 0–10 (optional, for help) |
| Input tokens processed | **about 5–10 M** (mostly cache reads of a 40–80k context; plus about 25k transcript, about 30k from repeated reads of `subs.txt`, about 30–60k of images) | about 0.1–0.3 M if an agent is used; **0** otherwise |
| Output tokens | about 50–80k (reply.json written by hand, questions, scripts) | a few k |
| API calls | 0 | corrections: about 3k in / 5–7k out (Sonnet 5.5 low); reel `--llm`: about 4k in / 0.5k out |
| API cost | n/a | **about $0.06–0.08** (Sonnet) or **about $0.004** (Haiku) |

Net: about 95–99% fewer Claude tokens per video, and no image tokens.

---

## 6. Open questions for Robin

1. **API key:** OK to create one (or use `ant auth login`, a separate Console account) and spend about
   $0.10 per video? Sonnet 5.5 by default, or Haiku 5.5 if it passes the eval?
2. **Hugging Face account:** not needed for the recommended path (SpeechBrain, Parakeet and MLX
   models are ungated). Only needed if you want the higher-quality pyannote diarization later.
   Interested?
3. **Web UI:** do you want `review.py` (video + caption list + speaker dropdown + split button), or
   is plain `subs.txt` plus a `lint.py` checklist enough?
4. **mlx-whisper large-v3 test:** OK to download about 3 GB to test whether it matches faster-whisper's
   accuracy at 3–5x the speed?
5. **Monetisation:** will the videos earn money? That rules out non-commercial models, such as the MMS
   aligners and InsightFace. The plan avoids them already.
6. **Body cam:** are you ever visible in the body-cam footage (mirrors, selfie moments)? If yes, face
   recognition is needed (YuNet+SFace with your enrolment) instead of "any face = someone else".
7. **Trim defaults:** is "light" (gaps > 0.6 s, fillers, repeats) the right default for intros and
   outros?
