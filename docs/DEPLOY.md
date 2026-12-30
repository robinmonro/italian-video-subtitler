# Deploying to Railway (checklist)

Steps D3 and D4 of `docs/WEBSITE_PLAN.md`. Secrets go straight into Railway; never paste them into chats, issues or commits.

## 0. Before you start

- [ ] **Anthropic:** create a dedicated workspace (e.g. "subtitler") with a **$10/month spend limit**, then create an API key in that workspace.
- [ ] **AssemblyAI:** sign up, add a small prepaid balance, and make sure **auto-recharge is off**. Copy the API key.
- [ ] **Locally:**
  - [ ] Generate the site password hash: `.venv-web/bin/python scripts/hash_password.py`. It prompts for the shared password and prints `APP_PASSWORD_HASH`.
  - [ ] Generate the session secret: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
- [ ] **Optional, so the monthly cap counts real hosting spend:** create a Railway API token (Account → Tokens).

## 1. Railway project (dashboard)

1. **New Project → Deploy from GitHub repo →** `robinmonro/italian-video-subtitler`, branch `main`.
   - Railway's config-as-code is deprecated: a service created after 2026-08-28 does **not** read `railway.json`. Set its values by hand below (it stays in the repo as the reference).
2. **Service → Settings:**
   - [ ] **Builder:** Dockerfile (default path `/Dockerfile`), not Railpack.
   - [ ] **Healthcheck:** HTTP `/healthz`. Restart policy: On Failure.
   - [ ] **Region:** Southeast Asia (Singapore), closest to Australia. Pick it before adding the volume.
   - [ ] **Wait for CI:** on, so a deploy happens only after green GitHub checks. Accept Railway's updated GitHub app permissions if the dashboard asks.
   - [ ] **Serverless / App sleeping:** off. Sleeping stops the janitor and causes cold-start 502s.
   - [ ] **Replicas:** 1. The app uses one SQLite file and runs jobs in-process.
   - [ ] **Resource limits:** 2 vCPU / 2 GB RAM.
   - [ ] **Networking → Generate domain:** target port **8080** (Railway sets `PORT=8080`; the entrypoint listens on `$PORT`). You get `*.up.railway.app` with HTTPS.
3. **Volume:** add a volume to the service, mount path **`/data`**, 5 GB.
4. **Variables:**

| Variable | Value | Notes |
|---|---|---|
| `APP_PASSWORD_HASH` | output of `scripts/hash_password.py` | the shared password |
| `SESSION_SECRET` | 48+ random chars | changing it logs everyone out |
| `ANTHROPIC_API_KEY` | from the dedicated workspace | |
| `ASSEMBLYAI_API_KEY` | from AssemblyAI | |
| `DATA_DIR` | `/data` | must match the volume mount |
| `MONTHLY_CAP_AUD` | `50` | the app refuses new work (402) at the cap |
| `CLAUDE_MODEL` | `claude-sonnet-5-5` | optional; must be in the price table |
| `RAILWAY_API_TOKEN` | optional | real hosting spend for the cap; falls back to `HOSTING_USD_MONTH` |
| `RETENTION_HOURS` | `168` (1 week) | `0.05` briefly for the purge test below |
| `MAX_UPLOAD_MB` / `MAX_DURATION_S` | `500` / `180` | defaults; optional |

- Do **not** set `FAKE_PROVIDERS`; the app refuses to start with it on Railway.
- Railway sets `RAILWAY_ENVIRONMENT` and `RAILWAY_PROJECT_ID` itself.

5. **Workspace → Usage limits:**
   - [ ] Hard limit **US$20**.
   - [ ] Email alerts at **$8** and **$12**.

## 2. First deploy and smoke test (D4)

Do this on a phone and a laptop:

- [ ] `https://<app>.up.railway.app/healthz` returns 200.
- [ ] `http://` redirects to `https://`.
- [ ] Response headers include the CSP, HSTS and `X-Content-Type-Options`.
- [ ] A wrong password is rejected. The 6th quick wrong try gets "too many attempts".
- [ ] Log in, set a name, and upload a 10 s clip. It goes through Transcribing → Translating to the editor.
- [ ] Edit a line. Use Export → Both → 9:16 → Render, then download it.
  - Check locally: `ffprobe -v error -show_entries stream=codec_name,width,height,pix_fmt,color_primaries -of compact <file>.mp4` should show h264 1080x1920 yuv420p bt709, plus aac.
- [ ] The AssemblyAI and Anthropic dashboards show the clip's usage (about A$0.02 in total).
- [ ] Purge check:
  - Set `RETENTION_HOURS=0.05` and `JANITOR_INTERVAL_S=60`, then redeploy.
  - After about 4 minutes, the test video is gone from My videos (its cost rows stay).
  - Remove both variables again.
- [ ] Real-phone check: upload from the iPhone camera roll (HEVC/HDR), play it in the editor, render it, and Share to Instagram/WhatsApp.

## 3. Afterwards

- Rotate a key:
  - Replace it in Railway Variables. The service redeploys.
  - Revoke the old key with the provider.
- Log everyone out: bump `SESSION_EPOCH`.
- Costs: there is no in-app spend display. The app still enforces `MONTHLY_CAP_AUD`; provider dashboards are the source of truth.
