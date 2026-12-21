# Website plan: Italian Video Subtitler on Railway

Status: **draft for review** (2026-12-21). Nothing built yet. Each build step below is sized for one
sub-agent with one acceptance test.

## 1. Goal and decisions

A few friends open the site, enter a shared password and a display name, upload a video (≤ 3 min),
wait ~1–2 min, review/edit the captions on their phone, pick export settings and download the
video with captions burned in.

| Topic | Decision |
|---|---|
| Users / access | Friends only. One shared password, then a display name (saved on the device) → "My videos" list. Project links are unguessable (128-bit ids). |
| Budget | Hard monthly cap **A$50** (env-configurable). The header shows month-to-date cost (hosting + transcription + translation). Robin collects payments offline. |
| Retention | Everything (video, audio, transcript, renders) is deleted **24 h** after upload. The cost ledger is kept (no media or text in it). |
| Transcription | **AssemblyAI**: EN/IT code-switching, verbatim, word timestamps, speaker diarization. Only extracted audio is sent, and the transcript is deleted at AssemblyAI after it's fetched. |
| Translation | **Claude API** (Sonnet default, Haiku option): each caption into the other language, using neighbouring captions as context. |
| Corrections | Optional toggle (off by default) that marks Italian learner mistakes with the existing markup. |
| Captions | Export dropdown: **Both** (default) / Italian / English. |
| Framing | Default **Source** (aspect kept, short side scaled to ≥ 1080). Options under "More": 9:16 (Reels) · 4:5 (Feed) · 1:1 (Grid) · 16:9 (YouTube), blur or colour fill. Optional small 720p "WhatsApp" copy. |
| Encoding | H.264 High, yuv420p, BT.709 SDR (HDR tone-mapped), CRF 19, maxrate 12M, AAC-LC 48 kHz 192k, `+faststart`, constant frame rate. |
| Stack | **FastAPI** + **Svelte 5 SPA** (static build). No UI libraries. 5 Python runtime deps. npm: svelte, vite, typescript (+ dev test tools). |
| Hosting | **One Railway service** (Dockerfile) + **one volume** `/data` (SQLite in WAL mode + media). No Redis, Postgres or S3. Jobs run in-process. 1 replica, sleeping off. |
| Renderer | Keep the Pillow renderer from `subtitler_core` (it draws the correction marks; no libass/ASS). |

Why not Whisper on the server: Railway has no GPU, and large-v3 on a shared CPU takes ~2–5 min per
video with no diarization. (Locally, faster-whisper `multilingual=True` did handle the EN→IT switch
well, so the CLI keeps it.)

## 2. Architecture

```
Phone browser ──HTTPS──> Railway service (uvicorn, 1 worker)
   Svelte SPA              ├─ FastAPI API + static SPA + security headers
   chunked upload          ├─ job runner: io lane (AssemblyAI, Claude) ×3, cpu lane (ffmpeg/Pillow) ×1
   2 s polling             ├─ janitor (hourly purge, disk watermark), cost poller (Railway usage)
                           └─ /data volume: app.db (SQLite WAL) + p/{project_id}/...
                                   │ audio only           │ caption text only
                                   ▼                      ▼
                              AssemblyAI               Anthropic API
```

**Pipeline.**
1. Upload in chunks.
2. `ingest`: ffprobe validation, 720p editor proxy + poster image, HDR detection, extract mono audio.
3. `transcribe`: AssemblyAI. Words go to `chunk_words()` (split also at speaker changes), each chunk gets a language tag, and the result is the caption doc.
4. `translate`: Claude. Then `ready`, and the user edits.
5. `render` (on demand, cached by settings hash + doc version): Pillow PNGs, ffmpeg framing + overlay + encode.

**Status updates:** polling (every 2 s while the tab is visible, then 5 s, with ETag/304). No SSE: Railway closes long streams, iOS suspends background tabs, and polling needs no reconnect logic.

## 3. Backend

### Layout
```
subtitler_core.py   (stays; CLI keeps working) + small refactors:
                    chunk_words splits on speaker change; Renderer takes a colour map,
                    show_it/show_en and style; encode_cmd() split out of burn()
app/main.py         app factory, routers, SPA mount, security-header middleware
app/config.py       env settings (single source)
app/db.py           sqlite3 (WAL, FKs), migrations
app/auth.py         login, signed cookie, display name, CSRF/Origin check
app/ratelimit.py    in-memory token buckets
app/uploads.py      chunked upload, resume, assemble
app/media.py        ffprobe validation, audio extract, proxy/poster, HDR detect
app/asr.py          AssemblyAI client -> words -> blocks
app/translate.py    Claude: translate, corrections, per-block retranslate, cost rows
app/captions.py     doc schema (pydantic) <-> Renderer lines
app/render.py       framing filters, encode presets, preview frame
app/jobs.py         queue, lanes, retries, heartbeat, requeue on boot
app/costs.py        ledger, Railway usage cache, FX, cap + reservations
app/janitor.py      24 h purge, orphans, disk watermark
app/api/*.py        routers
```
The web image skips the CLI-only parts of `subtitler_core` (faster-whisper/numpy, mlx-lm,
VideoToolbox, stills). They are imported lazily.

### Data model (SQLite)
- `projects`: `id` (22-char base64url), `owner`, `title`, `status`, `created_at`, `expires_at`, `w`, `h`, `duration`, `fps`, `hdr`, `error`
- `uploads`: `id`, `project_id`, `size`, `chunk_size`, `n_chunks`, `received` (bitset), `created_at`
- `jobs`: `id`, `project_id`, `kind` (ingest / transcribe / translate / corrections / render), `lane`, `params` (holds the AssemblyAI transcript id), `state`, `attempts`, `run_after`, `heartbeat_at`, `progress`, `error`
- `captions`: `project_id`, `version`, `doc`, `auto_doc` (the machine original, for "reset"), `updated_at`
- `renders`: `id`, `project_id`, `settings_hash`, `doc_version`, `settings`, `state`, `path`, `bytes`
- `cost_events`: `id`, `ts`, `owner`, `project_id` (set to NULL on purge), `provider`, `units`, `usd`. Kept after the 24 h purge.
- `kv`: Railway usage snapshot, FX rate

Caption document (the editor edits this; `it` is the existing markup string, checked with `parse_it()` on save):
```json
{"schema":1,"version":7,
 "speakers":[{"id":"A","name":"Speaker 1","color":"#142D78"}],"detected_speakers":false,
 "blocks":[{"id":"b7f3","start":2.0,"end":6.0,"speaker":"A","lang":"it",
            "it":"ho visto {+gl}i{-l} amici","en":"I saw the friends",
            "words":[[2.0,2.3,"ho"]]}],
 "style":{"size":1.0,"position":"bottom","y":null},
 "export":{"captions":"both","aspect":"source","fill":"blur","fill_color":"#000000",
           "fps":"source","whatsapp":false}}
```
Autosave sends a `PUT` with `If-Match: version`. A mismatch returns `409` with the server copy; a match saves as `version+1`. A 3-minute doc is under ~60 KB.

### API
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/login`, `/api/logout` | password → session cookie |
| GET/PUT | `/api/me` | session; set display name |
| GET | `/api/projects` | My videos |
| POST | `/api/uploads` | `{size,type}` → `{upload_id, project_id, chunk_size}`; checks cap + disk |
| PUT | `/api/uploads/{id}/chunks/{n}` | raw body ≤ 8 MB, idempotent |
| GET | `/api/uploads/{id}` | received chunks (resume) |
| POST | `/api/uploads/{id}/complete` | assemble → queue ingest |
| GET | `/api/projects/{id}` | status + job progress (polled, ETag) |
| GET | `/api/projects/{id}/proxy.mp4`, `/poster.jpg`, `/peaks.json` | editor playback (Range), waveform |
| GET/PUT | `/api/projects/{id}/captions` | load / autosave |
| POST | `/api/projects/{id}/captions/reset` | back to `auto_doc` |
| POST | `/api/projects/{id}/retranslate` | `{block_ids}` (small, synchronous) |
| POST | `/api/projects/{id}/corrections` | queue corrections job |
| POST | `/api/projects/{id}/preview` | `{t, export, style}` → JPEG frame as rendered |
| POST | `/api/projects/{id}/renders` | start export (reuses an identical render) |
| GET | `/api/renders/{rid}`, `/api/renders/{rid}/download` | status; attachment |
| DELETE | `/api/projects/{id}` | delete + cancel jobs |
| GET | `/api/costs` | `{month, cap_aud, hosting, transcription, translation, total, pct, blocked, as_of}` |
| GET | `/healthz` | DB writable, disk free, ffmpeg present (no auth) |

### Jobs
- **Project states:** `uploading → queued → ingesting → transcribing → translating → ready`, or `failed` (marked retryable or not). **Render states:** `queued → rendering → done | failed`.
- **Idempotent steps:** each step writes its output before it is marked done. The AssemblyAI id is stored before polling starts, so a restart resumes instead of paying twice.
- **Retries:** transient errors (5xx/429/timeout) retry 3 times, at 10 s, 60 s and 5 min. Permanent errors fail with a plain-language message.
- **On boot:** jobs left `running` go back to `queued`. Heartbeat every 10 s.
- **Timeouts:** ingest 2 min, ASR 10 min, render 10 min.
- **Translation failure** still marks the project `ready`, with a "Retry translation" banner. Deleting a project kills its subprocess.

### Dependencies (runtime)
- fastapi
- uvicorn
- pillow
- anthropic
- httpx (AssemblyAI, Railway, FX; anthropic 2.x uses its own httpx2)
- argon2-cffi

Not used: python-multipart (chunks are raw bodies), SQLAlchemy (stdlib sqlite3), itsdangerous (stdlib hmac), numpy, redis. Install pins with `--require-hashes`.

## 4. Frontend (mobile-first)

**Screens** (hash router, about 40 lines). The header has the app name, the cost pill ("A$7 · 15%": amber at ≥ 80%, red at 100%, which disables Upload) and a name menu.
1. `#/login`: password.
2. `#/name`: display name (skipped once set).
3. `#/videos`: cards (thumbnail, status, "expires in 14 h") and a big **Upload** button. Duration is checked in the browser first; the upload is chunked and resumable, with progress.
4. `#/v/:id/processing`: stages Uploading → Transcribing → Translating, with ETA. Opens the editor automatically.
5. `#/v/:id`: editor.
6. `#/v/:id/export/:rid`: render progress → **Download** / **Share** (`navigator.share` with files).

On screens ≥ 768 px the layout has two columns (sticky video on the left, list on the right). On ≥ 1200 px the waveform is always shown.

**Editor (portrait phone)**
```
DEFAULT                              BLOCK TAPPED
┌──────────────────────────┐         ┌──────────────────────────┐
│ ‹ Videos   A$7·15%  [⤓]  │         │ ‹ Videos   A$7·15%  [⤓]  │
│ ┌──────────────────────┐ │         │ ┌──────────────────────┐ │
│ │ video (sticky)       │ │         │ │ video 30vh; hidden   │ │
│ │  ⟨IT caption⟩        │ │         │ │ while keyboard open  │ │
│ │  ⟨EN caption⟩        │ │         │ └──────────────────────┘ │
│ └──────────────────────┘ │         │ ▶ 0:12.3 ━━━●━━━  ˄     │
│ ▶ 0:12.3 ━━━●━━━ 0:48  ˄ │         ├──────────────────────────┤
├──────────────────────────┤         │ (A▾) 0:12.0 → 0:14.6     │
│ (A) 0:10.1 Ciao a tutti  │         │ ┌IT──────────────────┐   │
│     Hi everyone          │         │ │Sono qui per…       │   │
│▌(B) 0:12.0 Sono qui…     │◀ active │ └────────────────────┘   │
│     I'm here to…         │         │ ┌EN──────────────────┐   │
│ (A) 0:14.6 Perfetto      │         │ │I'm here to…        │   │
│        [Jump to now ↓]   │         │ └────────────────────┘   │
│                          │         │ Start [⇤ Set][−][+]      │
│                          │         │ End   [Set ⇥][−][+]      │
│ [Speakers]  [Export ▸]   │         │ [Split][Merge ↓][⋯ More] │
└──────────────────────────┘         │  ▸ Fine timing (waveform)│
                                     └──────────────────────────┘
```

**Visible by default vs hidden**
| Visible | Hidden behind |
|---|---|
| Video, caption overlay (matches the burn: Poppins Bold, speaker-colour outline), play/scrub, caption list that follows playback | Collapse-video chevron |
| Tap a block: IT/EN textareas, Set start/end to playhead, ±0.1 s (long-press repeats), speaker chip, Split, Merge ↓ | `⋯ More`: split at playhead, delete, insert after, duplicate, retranslate this line |
| | `▸ Fine timing`: canvas waveform with drag handles (each drag has a button alternative) |
| Speaker chip → choose a speaker | "Apply to following", "New speaker…" |
| **Speakers** button | Sheet: rename, preset swatches; "Custom" opens `<input type=color>` |
| Export: **Both / Italian / English** + Render | `More options`: aspect/fill, caption size, vertical position, corrections markup (re-runs), WhatsApp copy |
| Correction marks shown in IT | `?` popover with the markup legend |

**State.**
- **Editor store:** a Svelte 5 runes class (`$state` blocks/speakers/version). The active block is a `$derived` binary search over block times. The playhead comes from `requestVideoFrameCallback`.
- **Undo:** a stack of inverse patches (100 deep). Typing is merged into one entry per second. Split, merge, delete and apply-to-following show a 6 s undo toast.
- **Autosave:** 800 ms after the last edit, and at once on blur or `visibilitychange`.
  - Offline: the doc is saved to localStorage ("Saved on this phone") and sent when back online.
  - On 409: ask "keep mine / take theirs".
- **Desktop shortcuts** (optional layer):
  - Space/K: play.
  - J/L: ±1 s.
  - Alt+[ / Alt+]: set start/end.
  - Ctrl+Shift+S: split. Ctrl+Shift+M: merge.
  - Ctrl+Z: undo.
  - `?`: list of shortcuts.

**Accessibility and performance**
- WCAG 2.2: targets ≥ 24 px (44 px for primary controls); every drag has a tap alternative; visible focus that isn't hidden under the sticky video; `prefers-reduced-motion` respected; speaker chips show an initial, so colour is never the only cue.
- iOS: `playsinline`; times shown to 0.1 s.
- Budgets: first-load JS ≤ 35 KB gzipped; editor chunk ≤ 40 KB; CSS ≤ 10 KB. Poppins is self-hosted as a Latin subset woff2. Lighthouse mobile score ≥ 95.

## 5. Security
- **Login:** argon2id-hashed password. Cookie `__Host-sid`: HMAC-signed, HttpOnly, Secure, SameSite=Lax, 30 days, with a session epoch so all sessions can be revoked. Login is limited to 5 attempts per minute per IP.
- **CSRF:** every non-GET request needs `X-Req: 1`, JSON, and an exact Origin match.
- **Uploads:**
  - Chunks ≤ 8 MB, counted while streaming. Total ≤ 500 MB.
  - Accepted only if free disk ≥ 1 GB + 3 × the upload size (otherwise 507).
  - The user's filename is never used for storage; files live at `/data/p/{id}/…`. Ids are checked against a regex and resolved paths must stay under the data root.
- **ffmpeg/ffprobe on untrusted files:**
  - Flags: `-nostdin -protocol_whitelist file`, with `file:` paths.
  - Containers allowed: mov/mp4/m4a/3gp, matroska/webm.
  - Must have a real video stream: ≤ 4096 px, ≤ 120 fps, ≤ 180.5 s, codec on an allowlist.
  - Runs with argument lists (no shell), timeouts, rlimits, and as a non-root user.
- **Caption text:**
  - Goes only to Pillow, never to ffmpeg drawtext.
  - Pydantic rejects unknown fields. Limits: 600 blocks, 300 characters per text, names ≤ 30 characters, colours must match `^#[0-9a-f]{6}$`.
  - The SPA never uses `{@html}`.
- **Headers:**
  - CSP `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`
  - HSTS, nosniff, `Referrer-Policy: no-referrer`, Permissions-Policy.
- **Secrets:** env only and never logged. Logs contain no transcript text. Users see generic errors.
- **Display names are not a security boundary.** Anyone with the password and a project link can open that project. That is acceptable for friends.
- **Repo** (public):
  - Secret scanning with push protection, CodeQL, Dependabot.
  - Actions pinned to SHAs with `permissions: contents: read`.
  - No real friends' media or raw API responses in fixtures.

## 6. Cost control
- **Ledger.** Every paid call writes a row to `cost_events`:
  - AssemblyAI: audio seconds × rate.
  - Claude: input/output tokens × the per-model rate.
  - Rates live in config.
- **Hosting.** The Railway GraphQL usage estimate is polled every 15 min and cached; hosting = `max($5 Hobby base, usage MTD)`.
  - If the API can't be read with a project token, fall back to usage × unit prices, then to `HOSTING_USD_MONTH`.
  - Check query names against the live schema.
- **FX.** USD→AUD rate fetched daily (frankfurter.app, ECB), cached; falls back to `FX_USD_AUD_FALLBACK`.
- **Cap.** Each job's cost is estimated and *reserved* before it starts. If month-to-date + reservations + the estimate would reach 100%, the job is refused with 402.
  - Amber banner at 80%.
  - A re-render only counts compute.
- **Expected spend.** ≤ US$0.08 per 3-minute video. 30 videos a month ≈ US$6–7 ≈ **A$10–11 (about 20% of the cap)**.
- **Backstops** (they stop the whole site, so they sit above the app cap):
  - Railway usage hard limit US$20, with alerts at $8 and $12.
  - A dedicated Anthropic workspace with a $10/month limit.
  - AssemblyAI prepaid balance with auto-recharge off.

## 7. Deployment (Railway)
- **Dockerfile, multi-stage:**
  - `node:22-alpine` builds the SPA.
  - `python:3.12-slim-bookworm` with Debian `ffmpeg` (libx264, zscale for HDR) and fontconfig. Poppins is copied in.
  - Build fails unless `ffmpeg -encoders` lists libx264.
  - The entrypoint `chown`s `/data`, then drops to uid 1000 and runs `uvicorn --workers 1 --proxy-headers`.
  - Image ≤ 650 MB.
- **`railway.json`:** `healthcheckPath: /healthz`, 1 replica, volume at `/data` (5 GB), sleeping **off** (idle costs about $2.60/month, which the Hobby $5 already covers; sleeping would also cause cold-start 502s and stop the janitor). Limits 2 vCPU / 2 GB, ffmpeg `-threads 2`, one render at a time.
- **Env vars:** `APP_PASSWORD_HASH`, `SESSION_SECRET`, `ASSEMBLYAI_API_KEY`, `ANTHROPIC_API_KEY`, `CLAUDE_MODEL`, `RAILWAY_API_TOKEN`, `MONTHLY_CAP_AUD=50`, `FX_USD_AUD_FALLBACK`, `RETENTION_HOURS=24`, `MAX_UPLOAD_MB=500`, `MAX_DURATION_S=180`, `DATA_DIR=/data`.
- **Deploys:** auto-deploy from `main` with "Wait for CI". Uses the `*.up.railway.app` domain with HTTPS (a custom domain is optional).
- **Janitor:**
  - Runs hourly and at boot: purges expired projects and orphan files.
  - Deletes audio after ASR and intermediate files after render.
  - `VACUUM` weekly.
  - Warns in the header above 4 GB used.

## 8. Testing
- **Unit:** markup parser, chunking (speaker split), caption doc validation, cost maths (FX, base, reservations, thresholds, month rollover), retention selection, framing sizes.
- **Integration:** AssemblyAI and Claude replayed from recorded, scrubbed fixtures (`httpx.MockTransport`). Real ffmpeg on a synthetic 10 s clip, then ffprobe checks: H.264 High, yuv420p, BT.709, AAC 48k, moov before mdat, sizes per aspect, HDR input comes out SDR. Also tested: auth, rate limits, CSRF, upload limits, 402 at the cap.
- **E2E (Playwright):** iPhone 13 (WebKit) and Pixel 7 (Chromium) against the container with `FAKE_PROVIDERS=1` (refused when `RAILWAY_ENVIRONMENT` is set). Flow: login → name → upload → edit text/timing/speaker colour → Both + 9:16 → render → download → ffprobe.
- **Manual on real phones:** iPhone Safari and Android Chrome. Upload an HEVC/HDR clip from Photos over 4G (must finish within Railway's 5-minute limit), edit one-handed, share to WhatsApp and Instagram.

## 9. Build order (one sub-agent each)
| # | Step | Acceptance test |
|---|---|---|
| B1 | Refactor `subtitler_core`: speaker split, colour map, IT/EN switches, `encode_cmd()` | CLI output unchanged (golden PNG); split-at-speaker unit test |
| B2 | Skeleton: config, main, headers, SPA mount, `/healthz`, Dockerfile, `railway.json` | `docker build`; `curl -I` shows the headers; healthz returns 200 |
| B3 | db + migrations + janitor | expired project's rows/files gone, cost rows kept |
| B4 | auth + CSRF + rate limits | wrong password 401; 6th try 429; POST without header 403 |
| B5 | chunked uploads | out-of-order and duplicate chunks; resume; 413 for an oversize chunk |
| B6 | `media.py` validation, audio, proxy, peaks | 10 s clip passes; 200 s clip / audio-only / `.m3u8` rejected |
| B7 | job runner | kill and restart → requeued; 3 retries; delete cancels |
| B8 | `asr.py` (AssemblyAI; check parameter names against current docs) | fixture → blocks with speaker + language; live smoke test behind a flag |
| B9 | `translate.py` (translate, corrections, retranslate, cost rows) | mocked SDK: one translation per id; costs recorded |
| B10 | captions API | stale If-Match → 409; bad markup → 422 naming the block |
| B11 | `render.py` + preview | ffprobe checks per aspect; HDR → SDR; preview returns a JPEG |
| B12 | `costs.py` | mocked GraphQL; cap reached → upload refused (402) |
| F1 | SPA scaffold, router, tokens, `api.ts`, CSP | zero CSP violations; `npm ls` shows only the allowed deps |
| F2 | Login, Name, CostPill | errors; name persists; amber at 80% |
| F3 | Videos + Uploader | 3:10 file rejected with no network call; chunked upload resumes |
| F4 | Processing view (polling) | mocked stages advance; editor opens |
| F5 | Editor store + markup parser + undo | unit tests for split/merge/undo and markup cases |
| F6 | VideoPane, Transport, CaptionOverlay | overlay vs server preview frame ≤ 2% pixel difference; collapses when keyboard opens |
| F7 | CaptionList follow mode | active row follows playback; "Jump to now" |
| F8 | BlockEditor (text, timing) | tap seeks; Set start = playhead ±0.1 s; targets ≥ 44 px |
| F9 | Split / Merge / More + undo toast | split proportional (word-aligned); undo restores |
| F10 | SpeakerChip + SpeakersSheet | apply-to-following; custom colour updates overlay |
| F11 | Autosave / offline / conflict | offline banner; resync; 409 dialog |
| F12 | Fine-timing waveform | drag = nudge result |
| F13 | Export sheet + Export view + share | defaults `{captions:"both", aspect:"source"}`; options hidden; download works |
| F14 | Desktop layout, shortcuts, a11y pass | axe: no serious violations |
| F15 | Bundle + Lighthouse gate in CI | budgets enforced; Lighthouse ≥ 95 |
| D1 | CI: ruff, mypy, pytest, svelte-check, vitest, Docker build + healthz; Dependabot, CodeQL, branch protection | green CI on a PR |
| D2 | Recorded fixtures + integration tests; Playwright E2E in CI | green |
| D3 | Railway setup (service, volume, env, limits, sleeping off, hard limit, provider spend limits) | dashboard checklist done |
| D4 | First deploy + live smoke test | healthz; HTTPS redirect; wrong password rejected; 10 s clip → Both 9:16 → ffprobe OK; cost pill +~A$0.02; retention purge works with `RETENTION_HOURS=0.05`; real-phone check |

Parallelism: run B1–B2 first. B3–B12 and F1–F5 can then run in parallel (F uses a mock API in
`web/mock/`). Then F6–F15, D1–D2, and finally D3–D4.

## 10. Resolved questions (2026-12-21)
1. Aspect labels: Source (default) · 9:16 (Reels) · 4:5 (Feed) · 1:1 (Grid) · 16:9 (YouTube).
2. Claude model: **Sonnet** by default (`CLAUDE_MODEL` env var).
3. Speakers: **one speaker by default**. AssemblyAI diarization is still requested and stored per word. The Speakers sheet has a "Use detected speakers" toggle that assigns blocks to the detected voices (Speaker A/B…, palette in order). Captions are always split at speaker changes, so turning it on needs no re-timing.
4. Domain: Railway subdomain first; a custom domain is optional later.
5. Display names are a convenience, not access control.
