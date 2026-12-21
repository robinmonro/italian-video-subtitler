"""Offline stand-ins for AssemblyAI and Anthropic, used when ``FAKE_PROVIDERS=1``.

For local dev (scripts/dev_server.sh), integration tests and the Playwright E2E: the real
pipeline runs end to end with no network and no keys. ``config.load_settings`` refuses
``FAKE_PROVIDERS`` on Railway. The only injection point is ``jobs.make_asr`` /
``jobs.make_claude``.

- ``FakeAssemblyAI`` returns the recorded transcript ``tests/web/fixtures/
  assemblyai_transcript.json`` whatever the audio.
- ``FakeAnthropic`` answers translate requests with ``"[en] " + text`` (or ``"[it] "``)
  and corrections requests with the text unchanged, with fixed token usage so cost rows are
  recorded. It goes through the real ``app.translate`` request/reply code.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.config import ROOT

TRANSCRIPT = ROOT / "tests" / "web" / "fixtures" / "assemblyai_transcript.json"
USAGE = {"input_tokens": 1200, "output_tokens": 300}


@lru_cache(maxsize=1)
def _transcript() -> str:
    return TRANSCRIPT.read_text(encoding="utf-8")


class FakeAssemblyAI:
    """Same surface as ``asr.AssemblyAI`` as used by ``jobs.handle_transcribe``."""

    def upload(self, path: Path | str) -> str:
        return "https://fake.assemblyai.invalid/upload"

    def create(self, audio_url: str, **_: Any) -> str:
        return "fake-transcript"

    def wait(self, transcript_id: str, timeout: float = 600.0, **_: Any) -> dict:
        return json.loads(_transcript())

    def delete(self, transcript_id: str) -> None:
        pass

    def close(self) -> None:
        pass


def _reply(user: str) -> dict:
    payload = json.loads(user)
    if "chunks" in payload:  # corrections: keep the Italian as said, fill the English
        return {
            "lines": [
                {"id": c["id"], "it": c["text"], "en": f"[en] {c['text']}"}
                for c in payload["chunks"]
            ]
        }
    return {
        "lines": [
            {"id": ln["id"], "tr": f"[{'it' if ln['lang'] == 'en' else 'en'}] {ln['text']}"}
            for ln in payload.get("lines", [])
            if ln.get("translate")
        ]
    }


class _Messages:
    def create(self, *, messages: list[dict], **_: Any) -> SimpleNamespace:
        text = json.dumps(_reply(messages[-1]["content"]), ensure_ascii=False)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            stop_reason="end_turn",
            usage=SimpleNamespace(**USAGE),
        )


class FakeAnthropic:
    """Enough of ``anthropic.Anthropic`` for ``app.translate._ask``."""

    def __init__(self) -> None:
        self.messages = _Messages()
        self.beta = SimpleNamespace(messages=self.messages)
