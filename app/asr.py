"""Transcription with AssemblyAI, and conversion of its transcript to caption-doc blocks.

API facts checked against AssemblyAI's official docs on 2026-12-21:
  https://www.assemblyai.com/docs/api-reference/files/upload
      POST /v2/upload, raw bytes (application/octet-stream) -> {"upload_url"}
  https://www.assemblyai.com/docs/api-reference/transcripts/submit
      POST /v2/transcript {"audio_url", "speech_models", "language_codes",
      "speaker_labels", "disfluencies", "punctuate", "format_text", "prompt"} -> {"id", ...}
  https://www.assemblyai.com/docs/api-reference/transcripts/get
      GET /v2/transcript/{id}; status queued | processing | completed | error ("error" holds
      the reason); audio_duration in seconds; words[] = {text, start, end (ms), confidence,
      speaker, channel}. Words carry NO per-word language field; utterances[] (speaker
      turns, with their words) are returned when speaker_labels is on. 60 GETs/min/transcript.
  https://www.assemblyai.com/docs/api-reference/transcripts/delete
      DELETE /v2/transcript/{id}: removes the transcript AND the file sent to /v2/upload.
  https://www.assemblyai.com/docs/pre-recorded-audio/assemblyai-stt-3-7-migration-guide.md
  https://www.assemblyai.com/docs/pre-recorded-audio/code-switching.md
  https://www.assemblyai.com/llms/models.md
      "assemblyai-stt-3-7" is the recommended model (Italian supported). It handles code
      switching natively. Restrict languages with "language_codes" (replaces
      language_detection_options.expected_languages; can't be combined with language_code or
      language_detection). The code_switching options only apply to universal-2. STT-3.7
      keeps disfluencies, repetitions and false starts by default; we also send
      disfluencies=true explicitly.
  https://www.assemblyai.com/llms/pricing.md
      STT-3.7 $0.21/h + speaker diarization $0.02/h, billed on audio duration.

Never log the API key or any transcript text: log ids, statuses and HTTP codes only.
"""

from __future__ import annotations

import logging
import secrets
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self

import httpx

from subtitler_core import _plain, chunk_words, tag_languages

log = logging.getLogger("app.asr")

API_BASE = "https://api.assemblyai.com/v2"
SPEECH_MODEL = "assemblyai-stt-3-7"
RETRY_STATUS = {429, 500, 502, 503, 504}


class AssemblyAIError(RuntimeError):
    """An AssemblyAI request failed (message never contains the key or transcript text)."""


class TranscriptFailed(AssemblyAIError):
    """The transcript finished with status "error"."""


class TranscriptTimeout(AssemblyAIError):
    """The transcript didn't finish within the wait timeout."""


class AssemblyAI:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = API_BASE,
        timeout: float = 30.0,
        upload_timeout: float = 180.0,
        retries: int = 4,
        backoff: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not api_key:
            raise AssemblyAIError("ASSEMBLYAI_API_KEY is not set")
        self._client = httpx.Client(
            base_url=base_url,
            headers={"authorization": api_key},
            timeout=httpx.Timeout(timeout, connect=10.0),
            transport=transport,
        )
        self._upload_timeout = httpx.Timeout(upload_timeout, connect=10.0)
        self._retries = retries
        self._backoff = backoff
        self._sleep = sleep

    def __repr__(self) -> str:  # keep the key out of any repr
        return "AssemblyAI()"

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ HTTP
    def _request(self, method: str, path: str, *, what: str, safe_retry: bool,
                 **kw: Any) -> dict:
        """Send with retries on 429/5xx (and on network errors when safe_retry).
        `what` names the call in errors and logs, without ids of uploads or any text."""
        attempt = 0
        while True:
            try:
                r = self._client.request(method, path, **kw)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                err: Exception | None = e  # the request never reached the server
            except httpx.TransportError as e:
                if not safe_retry:
                    raise AssemblyAIError(f"{what}: network error ({type(e).__name__})") from None
                err = e
            else:
                err = None
                if r.status_code < 400:
                    try:
                        return r.json()
                    except ValueError:
                        raise AssemblyAIError(f"{what}: invalid JSON response") from None
                if r.status_code not in RETRY_STATUS:
                    raise AssemblyAIError(f"{what}: HTTP {r.status_code}{_api_error(r)}")
            if attempt >= self._retries:
                why = type(err).__name__ if err else f"HTTP {r.status_code}"
                raise AssemblyAIError(f"{what}: gave up after {attempt + 1} tries ({why})")
            delay = self._backoff * 2 ** attempt
            if err is None:
                delay = max(delay, _retry_after(r))
            log.warning("assemblyai %s: retry %d in %.1fs (%s)", what, attempt + 1, delay,
                        type(err).__name__ if err else f"HTTP {r.status_code}")
            self._sleep(delay)
            attempt += 1

    # ------------------------------------------------------------------ API
    def upload(self, path: Path | str) -> str:
        """Upload an audio file; returns the private upload_url for create()."""
        data = Path(path).read_bytes()
        out = self._request("POST", "/upload", what="upload", safe_retry=True, content=data,
                            headers={"content-type": "application/octet-stream"},
                            timeout=self._upload_timeout)
        url = out.get("upload_url")
        if not url:
            raise AssemblyAIError("upload: no upload_url in response")
        return url

    def create(self, audio_url: str, *, language_codes: tuple[str, ...] = ("en", "it"),
               speaker_labels: bool = True, prompt: str | None = None) -> str:
        """Start a transcript; returns its id. English + Italian with code switching,
        verbatim (disfluencies kept), speaker diarization, word timestamps."""
        body: dict[str, Any] = {
            "audio_url": audio_url,
            "speech_models": [SPEECH_MODEL],
            "language_codes": list(language_codes),
            "speaker_labels": speaker_labels,
            "disfluencies": True,
            "punctuate": True,  # required by speaker_labels
            "format_text": True,
        }
        if prompt:
            body["prompt"] = prompt
        # Not retried on network errors after sending: that could start (and bill) twice.
        out = self._request("POST", "/transcript", what="create", safe_retry=False, json=body)
        tid = out.get("id")
        if not tid:
            raise AssemblyAIError("create: no transcript id in response")
        log.info("assemblyai transcript %s created (%s)", tid, out.get("status"))
        return tid

    def get(self, transcript_id: str) -> dict:
        return self._request("GET", f"/transcript/{transcript_id}", what="get", safe_retry=True)

    def wait(self, transcript_id: str, timeout: float = 600.0, poll_interval: float = 3.0,
             clock: Callable[[], float] = time.monotonic) -> dict:
        """Poll until completed (returns the transcript) or error (raises TranscriptFailed)."""
        deadline = clock() + timeout
        while True:
            t = self.get(transcript_id)
            status = t.get("status")
            if status == "completed":
                log.info("assemblyai transcript %s completed (%ss audio)", transcript_id,
                         t.get("audio_duration"))
                return t
            if status == "error":
                reason = str(t.get("error") or "unknown error")[:200]
                log.warning("assemblyai transcript %s failed", transcript_id)
                raise TranscriptFailed(f"transcription failed: {reason}")
            if status not in ("queued", "processing"):
                raise AssemblyAIError(f"get: unexpected status {status!r}")
            if clock() + poll_interval > deadline:
                raise TranscriptTimeout(f"transcript not done after {timeout:.0f}s")
            self._sleep(poll_interval)

    def delete(self, transcript_id: str) -> None:
        """Delete the transcript and its uploaded audio at AssemblyAI."""
        self._request("DELETE", f"/transcript/{transcript_id}", what="delete", safe_retry=True)
        log.info("assemblyai transcript %s deleted", transcript_id)


def _retry_after(r: httpx.Response) -> float:
    try:
        return min(float(r.headers.get("retry-after", 0)), 60.0)
    except ValueError:
        return 0.0


def _api_error(r: httpx.Response) -> str:
    """The API's short error message (about the request, not the audio), if any."""
    try:
        msg = r.json().get("error")
    except (ValueError, AttributeError):
        return ""
    return f": {str(msg)[:200]}" if msg else ""


# ---------------------------------------------------------------------- conversion
def _lang(code: Any) -> str | None:
    code = str(code or "").lower()
    return "it" if code.startswith("it") else "en" if code.startswith("en") else None


def words_from_transcript(t: dict) -> list[dict]:
    """AssemblyAI transcript JSON -> chunk_words() input, times in seconds.

    seg = utterance (speaker turn) index when utterances are present, else 0. "lang" is
    read from a per-word language code if AssemblyAI ever sends one (it doesn't today)."""
    utts = [u.get("words") or [] for u in t.get("utterances") or []]
    groups = utts if any(utts) else [t.get("words") or []]
    out = []
    for seg, ws in enumerate(groups):
        for w in ws:
            text = str(w.get("text") or "").strip()
            if not text:
                continue
            out.append({
                "start": round(w["start"] / 1000, 3),
                "end": round(w["end"] / 1000, 3),
                "word": " " + text,
                "seg": seg,
                "spk": w.get("speaker") or None,
                "lang": _lang(w.get("language_code") or w.get("language")),
            })
    out.sort(key=lambda w: w["start"])  # stable: keeps order within equal starts
    return out


def _new_id(taken: set[str]) -> str:
    while True:
        bid = secrets.token_hex(3)
        if bid not in taken:
            taken.add(bid)
            return bid


def blocks_from_words(words: list[dict], detected: str = "it") -> tuple[list[dict], list[str]]:
    """Words -> (caption-doc blocks, detected speaker labels in order of appearance).

    Every block gets speaker "A" (single-speaker default); the diarized label is kept in
    "detected_speaker". The speech goes on the line of its language; the other line is ""
    until translation fills it. `detected` is the fallback language when nothing tells."""
    chunks = tag_languages(chunk_words(words), "auto", detected)
    blocks, taken, i = [], set(), 0
    for c in chunks:
        acc: list[dict] = []
        while i < len(words):  # chunks are contiguous runs of words, in order
            acc.append(words[i])
            i += 1
            if "".join(w["word"] for w in acc).strip() == c["text"]:
                break
        votes = Counter(w["lang"] for w in acc if w.get("lang"))
        top = votes.most_common(2)
        lang = top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else c["lang"]
        spk = Counter(w["spk"] for w in acc if w.get("spk")).most_common(1)
        text = c["text"]
        it = " ".join(p["t"] for p in _plain(text)) if lang == "it" else ""
        blocks.append({
            "id": _new_id(taken),
            "start": c["start"],
            "end": c["end"],
            "speaker": "A",
            "detected_speaker": spk[0][0] if spk else None,
            "lang": lang,
            "it": it,
            "en": text if lang == "en" else "",
            "words": [[w["start"], w["end"], w["word"].strip()] for w in acc],
        })
    speakers = list(dict.fromkeys(w["spk"] for w in words if w.get("spk")))
    return blocks, speakers


def transcription_cost_usd(audio_duration_s: float | None, rate_per_hour: float) -> float:
    """Cost of one transcript: AssemblyAI bills per hour of audio (rate includes add-ons)."""
    return round(max(float(audio_duration_s or 0), 0.0) / 3600 * rate_per_hour, 6)
