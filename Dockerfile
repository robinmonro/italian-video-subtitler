# syntax=docker/dockerfile:1
# Italian Video Subtitler web app. See docs/WEBSITE_PLAN.md §7.

# ---- 1. SPA build (skipped if web/package.json does not exist) ----
FROM node:26-alpine AS web
WORKDIR /src/web
# The "web*" wildcard may match nothing; package.json-less builds produce an empty dist.
COPY .dockerignore web* ./
RUN if [ -f package.json ]; then \
      if [ -f package-lock.json ]; then npm ci; else npm install; fi && npm run build; \
    else \
      mkdir -p dist; \
    fi

# ---- 2. Runtime ----
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fontconfig ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && ffmpeg -hide_banner -encoders 2>/dev/null | grep -q libx264 \
 || { echo "ffmpeg without libx264" >&2; exit 1; }

RUN groupadd --gid 1000 app && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY requirements-web.txt ./
RUN pip install -r requirements-web.txt

COPY fonts/ /usr/local/share/fonts/poppins/
RUN fc-cache -f && fc-list | grep -qi poppins

COPY subtitler_core.py ./
COPY fonts/ ./fonts/
COPY app/ ./app/
# Only read with FAKE_PROVIDERS=1 (app/fakes.py), which config refuses on Railway.
COPY tests/web/fixtures/assemblyai_transcript.json ./tests/web/fixtures/
COPY --from=web /src/web/dist ./web/dist
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh && mkdir -p /data && chown 1000:1000 /data

EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
