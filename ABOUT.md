# ABOUT: Italian Video Subtitler

Overview for AI sessions (injected at session start by `.claude/settings.json`). Keep it current:
update this file when you add, remove or repurpose a file.

## What it does

Burns bilingual Italian + English subtitles into short vertical videos for social media
(Instagram Reels, TikTok, Shorts, WhatsApp). Speech can be English, Italian or both (code-switching).
Optional "learner corrections" mark Italian mistakes TikTok-style: green for added letters, red ✗
on wrong letters, the fix in green above.

## Pipeline (CLI, macOS / Apple Silicon)

```
prepare.py VIDEO  ->  work/VIDEO/transcript.json + work/VIDEO/subs.txt   (human edits subs.txt)
burn.py VIDEO     ->  output/VIDEO_subtitled.mp4
```

1. **Transcribe:** faster-whisper large-v3 (CPU, int8, word timestamps, VAD). `--language auto`
   (default) uses `multilingual=True` so Whisper follows EN<->IT switches. Words are grouped into
   caption chunks (≤ 8 words, ≤ ~4 s, split at pauses/punctuation) by `chunk_words()`, and each
   chunk gets a language tag (`tag_languages()`, a stop-word heuristic).
2. **Translate (default):** a local LLM via mlx-lm (`mlx-community/Qwen3.5-9B-4bit`) translates each
   chunk into the other language, with neighbouring lines as context. The speech stays verbatim on
   the line of its own language.
3. **Corrections (`--corrections`, `--full`):** Claude API (`ANTHROPIC_API_KEY`, plain urllib)
   marks Italian mistakes and translates. Without a key it writes `prompt.txt` for pasting into
   Claude chat; the reply comes back with `--reply`.
4. **Burn:** Pillow renders each caption as a transparent PNG (Poppins Bold, speaker-coloured
   outline, correction marks). ffmpeg overlays them (concat list) and encodes x264 CRF 20 or
   VideoToolbox. Homebrew ffmpeg has no libass, which is why rendering is done in Pillow.

## subs.txt format (the editable file)

```
[00:02.00 --> 00:06.00] Speaker 2
IT: ho visto {+gl}i{-l} amici, la casa è bell{o>a}
EN: I saw the friends, the house is beautiful
```
Markup: `+word` missing · `wrong>fix` · `-word` extra · `{+x}` `{-x}` `{a>b}` inside a word ·
`_` = space inside a mark. Speakers 1–6 set the border colour (1 = dark blue = Robin).
No speaker + empty IT = plain white note for viewers. Full spec: `SUBS_HEADER` in subtitler_core.py.

## File index

| Path | Purpose |
|---|---|
| `ABOUT.md` | This overview + index |
| `README.md` | User-facing setup, usage, flags, markup table |
| `subtitler_core.py` | All shared logic: paths, markup parse/format, subs.txt read/write, transcribe, chunking, language tagging, local translation, Claude prompts/merge, Renderer (Pillow), timeline, ffmpeg burn, stills |
| `prepare.py` | CLI step 1: transcribe + translate (+ corrections) -> subs.txt |
| `burn.py` | CLI step 2: subs.txt -> burned-in video (`--stills`, `--preview N`, `--encoder`, `--size`, `--bottom`, `--y`) |
| `reel.py` | Extra: cut a highlight reel from the subtitled video using `work/VIDEO/reel.txt` |
| `stitch.py` | Extra: join clips, scaled/padded to 1080x1920 at 30 fps, loudness-levelled to -16 LUFS |
| `fonts/` | Poppins Bold + OFL licence |
| `requirements.txt` | faster-whisper, Pillow, numpy, mlx-lm (Apple Silicon only) |
| `app/` | **Web backend** (FastAPI, one process): `main.py` app factory + security headers + SPA mount, `config.py` env settings + price table, `db.py` SQLite (WAL) + migrations, `janitor.py` 1-week purge, `auth.py` password/session/CSRF, `ratelimit.py`, `media.py` ffprobe/ffmpeg (validate, proxy, audio, peaks), `asr.py` AssemblyAI, `translate.py` Claude, `captions.py` doc validation, `costs.py` ledger + cap + Railway/FX, `render.py` burn for the web, `jobs.py` job runner + provider factories + retry, `fakes.py` offline AssemblyAI/Claude for `FAKE_PROVIDERS=1` |
| `app/api/` | `/api` routers (all get the CSRF check via `__init__.py`): auth, projects + uploads, captions, renders |
| `web/` | **Web frontend**: Svelte 5 + Vite + TS SPA (`src/views`, `src/components`, `src/lib`: router, api, editor store, autosave, markup port), `mock/` mock API for dev/E2E (`MOCK_API=1`), `e2e/` Playwright (iPhone/WebKit + Pixel/Chromium; Desktop Chrome for `shortcuts.spec.ts` + axe `a11y.spec.ts`), desktop shortcuts in `src/lib/shortcuts.ts`, `e2e-real/` + `playwright.real.config.ts` real-backend smoke (FastAPI `FAKE_PROVIDERS=1`, Chromium on localhost), `scripts/check-budgets.mjs` (gzip budgets) and `scripts/lighthouse.mjs` (LHCI mobile ≥ 95, mock API), `DESIGN.md` (design context: product, principles, tokens, constraints, audit; read before UI work), `e2e-shots/` + `playwright.shots.config.ts` (`npm run shots`: PNGs of every screen, light/dark, iPhone + desktop → `web/screenshots/`) |
| `tests/` | `test_core.py` (CLI core + golden PNGs), `test_markup_cases.py` + `fixtures/markup_cases.json` (shared IT markup cases for Python and TS), `web/` backend API tests |
| `scripts/hash_password.py` | Make `APP_PASSWORD_HASH` for the shared site password |
| `scripts/dev_server.sh` | Local uvicorn with `FAKE_PROVIDERS=1`, temp `DATA_DIR`, password `devpassword` (refuses on Railway) |
| `Dockerfile`, `docker-entrypoint.sh`, `railway.json`, `requirements-web.txt`, `requirements-dev.txt` | Railway image (builds `web/`, runs uvicorn as uid 1000 on the `/data` volume) |
| `.github/` | CI (ruff, pytest, svelte-check, vitest, build, Docker + healthz), CodeQL, Dependabot |
| `docs/archive/` | Superseded: `HANDOFF.md` (original brief), `RESEARCH_BRIEF.xml` + `RESEARCH_FINDINGS.md` (Dec 2026 benchmarks/ideas, mostly unbuilt) |
| `docs/` | `WEBSITE_PLAN.md` (the build plan), `DEPLOY.md` (Railway + provider checklist, smoke test), `FRONTEND_GUIDE.md` (researched UI craft rules, AI-look tells, platform support, sources), `FRONTEND_POLISH_PLAN.md` (phased UI polish roadmap + open design decisions) |
| `work/`, `inputs/`, `output/` | Per-video working files, source videos, rendered videos (git-ignored) |
| `.claude/rules/frontend.md` | Auto-loaded when touching `web/src`: front-end working loop + hard rules |
| `.wolf/`, `.claude/rules`, `.claude/skills`, `.claude/commands`, `.codex/`, `AGENTS.md`, `CLAUDE.md` | OpenWolf context tooling (not app code) |

## Decisions and measured facts (keep)

- **ASR:** faster-whisper large-v3 keeps learner mistakes best (14% WER on 120 s learner Italian;
  mlx-turbo 41%, whisper.cpp 48%, Parakeet 34%). Parakeet v3 dropped the Italian half of an
  EN->IT code-switched clip completely. Large-v3 int8 on an M1 Pro: ~40 s for 64 s of audio.
- **Translation:** tested on an EN/IT clip (2026-12-21). Qwen 3.5 9B (4-bit MLX) beat Gemma 4 12B
  (rewrote the source text) and TranslateGemma 4B (can't keep one output line per caption). Whisper
  `task=translate` only goes into English and its segments don't line up with the captions.
- **Caption timing:** each caption shows until end + 0.5 s, for at least 1.2 s, never overlapping the next.
- **Privacy:** members of the public appear in the videos. The original brief said no video, audio
  or faces should go to third parties (this matters for any hosted version).
- Claude cost per video: Sonnet ~ $0.06, Haiku ~ $0.003.

## Status

Working CLI. Website on Railway (upload ≤ 3 min video -> review/edit captions -> download burned-in
video) is being built step by step per `docs/WEBSITE_PLAN.md` §9; not deployed yet. Local checks:
`.venv-web/bin/python -m pytest tests/web -q`, `.venv-web/bin/ruff check .`, and in `web/`:
`npm run check && npm run test:unit && npm run build && npm run budgets && npm run test:e2e`,
plus `npm run lighthouse` and `npm run test:e2e-real` (all run in CI).
