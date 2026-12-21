"""Caption document validation (build step B10). Pure functions, no I/O.

``validate_doc(doc, duration)`` returns a normalised copy of a caption document
(docs/WEBSITE_PLAN.md §3) or raises ``DocError`` whose ``payload`` is the JSON error body:
``{"error": "invalid_doc", "detail": ...}`` or
``{"error": "bad_markup", "block_id": ..., "message": ...}``.
Unknown keys are dropped; missing style/export keys get defaults. ``version`` is not part of
the stored doc (the server owns it).
"""

from __future__ import annotations

import math
import re
from typing import Any

import subtitler_core as core

SCHEMA = 1
MAX_BLOCKS = 2000
MAX_SPEAKERS = 6
MAX_ID = 32
MAX_NAME = 30
MAX_LINE = 300
MAX_WORDS = 300  # per block; words arrays are passed through untouched otherwise
DURATION_SLACK = 1.0
OVERLAP_EPS = 1e-6
COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
SIZE_MIN, SIZE_MAX = 0.6, 1.6

STYLE_ENUMS = {"position": ("bottom", "top", "custom")}
EXPORT_ENUMS = {
    "captions": ("both", "it", "en"),
    "aspect": ("source", "9:16", "4:5", "1:1", "16:9"),
    "fill": ("blur", "color"),
    "fps": ("source", "30"),
}
STYLE_DEFAULT = {"size": 1.0, "position": "bottom", "y": None}
EXPORT_DEFAULT = {
    "captions": "both",
    "aspect": "source",
    "fill": "blur",
    "fill_color": "#000000",
    "fps": "source",
    "whatsapp": False,
}


class DocError(ValueError):
    def __init__(self, payload: dict[str, Any]):
        super().__init__(payload.get("detail") or payload.get("message") or "")
        self.payload = payload


def _bad(detail: str) -> DocError:
    return DocError({"error": "invalid_doc", "detail": detail})


def _num(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(f"{where} must be a number")
    if not math.isfinite(value):
        raise _bad(f"{where} must be finite")
    return float(value)


def _short_id(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_ID:
        raise _bad(f"{where} must be a string of 1-{MAX_ID} chars")
    return value


def _color(value: Any, where: str) -> str:
    color = value.lower() if isinstance(value, str) else value
    if not isinstance(color, str) or not COLOR_RE.match(color):
        raise _bad(f"{where} must be #rrggbb")
    return color


def _text(value: Any, where: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _bad(f"{where} must be a string")
    if len(value) > MAX_LINE:
        raise _bad(f"{where} longer than {MAX_LINE} chars")
    return value


def _obj(value: Any, where: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _bad(f"{where} must be an object")
    return value


def _enum(value: Any, allowed: tuple[str, ...], where: str) -> str:
    if value not in allowed:
        raise _bad(f"{where} must be one of {', '.join(allowed)}")
    return value


def _speakers(raw: Any) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _bad("speakers must be a list")
    if len(raw) > MAX_SPEAKERS:
        raise _bad(f"at most {MAX_SPEAKERS} speakers")
    out, seen = [], set()
    for n, sp in enumerate(raw):
        where = f"speakers[{n}]"
        sp = _obj(sp, where)
        sid = _short_id(sp.get("id"), f"{where}.id")
        if sid in seen:
            raise _bad(f"duplicate speaker id {sid}")
        seen.add(sid)
        name = sp.get("name", "")
        if not isinstance(name, str) or len(name) > MAX_NAME:
            raise _bad(f"{where}.name must be a string of at most {MAX_NAME} chars")
        out.append({"id": sid, "name": name, "color": _color(sp.get("color"), f"{where}.color")})
    return out


def _block(raw: Any, n: int, speaker_ids: set[str], duration: float | None) -> dict:
    where = f"blocks[{n}]"
    b = _obj(raw, where)
    bid = _short_id(b.get("id"), f"{where}.id")
    where = f"block {bid}"
    start = _num(b.get("start"), f"{where} start")
    end = _num(b.get("end"), f"{where} end")
    if not 0 <= start < end:
        raise _bad(f"{where}: need 0 <= start < end")
    if duration is not None and end > duration + DURATION_SLACK:
        raise _bad(f"{where}: ends after the video")
    speaker = b.get("speaker")
    if speaker is not None and speaker not in speaker_ids:
        raise _bad(f"{where}: unknown speaker")
    lang = b.get("lang", "it")
    _enum(lang, ("it", "en"), f"{where} lang")
    it = _text(b.get("it"), f"{where} it")
    en = _text(b.get("en"), f"{where} en")
    try:
        core.parse_it(it, bid)
    except core.MarkupError as exc:
        raise DocError(
            {"error": "bad_markup", "block_id": bid, "message": str(exc)}
        ) from None
    out = {
        "id": bid,
        "start": start,
        "end": end,
        "speaker": speaker,
        "lang": lang,
        "it": it,
        "en": en,
    }
    words = b.get("words")
    if words is not None:
        if not isinstance(words, list):
            raise _bad(f"{where} words must be a list")
        out["words"] = words[:MAX_WORDS]
    return out


def _blocks(raw: Any, speaker_ids: set[str], duration: float | None) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _bad("blocks must be a list")
    if len(raw) > MAX_BLOCKS:
        raise _bad(f"at most {MAX_BLOCKS} blocks")
    out: list[dict] = []
    seen: set[str] = set()
    for n, item in enumerate(raw):
        b = _block(item, n, speaker_ids, duration)
        if b["id"] in seen:
            raise _bad(f"duplicate block id {b['id']}")
        seen.add(b["id"])
        if out:
            prev = out[-1]
            if b["start"] < prev["start"]:
                raise _bad(f"block {b['id']}: blocks not sorted by start")
            if b["start"] < prev["end"] - OVERLAP_EPS:
                raise _bad(f"block {b['id']} overlaps block {prev['id']}")
        out.append(b)
    return out


def _style(raw: Any) -> dict:
    s = {**STYLE_DEFAULT, **_obj(raw, "style")}
    size = _num(s["size"], "style.size")
    if not SIZE_MIN <= size <= SIZE_MAX:
        raise _bad(f"style.size must be {SIZE_MIN}-{SIZE_MAX}")
    y = s["y"]
    if y is not None:
        y = _num(y, "style.y")
        if not 0 <= y <= 1:
            raise _bad("style.y must be null or 0-1")
    return {
        "size": size,
        "position": _enum(s["position"], STYLE_ENUMS["position"], "style.position"),
        "y": y,
    }


def _export(raw: Any) -> dict:
    e = {**EXPORT_DEFAULT, **_obj(raw, "export")}
    out = {k: _enum(e[k], allowed, f"export.{k}") for k, allowed in EXPORT_ENUMS.items()}
    out["fill_color"] = _color(e["fill_color"], "export.fill_color")
    if not isinstance(e["whatsapp"], bool):
        raise _bad("export.whatsapp must be true or false")
    out["whatsapp"] = e["whatsapp"]
    return out


def validate_doc(doc: Any, duration: float | None = None) -> dict:
    """Normalised copy of ``doc`` or ``DocError``. ``duration`` (seconds) bounds block ends."""
    if not isinstance(doc, dict):
        raise _bad("document must be an object")
    if doc.get("schema") != SCHEMA or isinstance(doc.get("schema"), bool):
        raise _bad(f"schema must be {SCHEMA}")
    detected = doc.get("detected_speakers", False)
    if not isinstance(detected, bool):
        raise _bad("detected_speakers must be true or false")
    speakers = _speakers(doc.get("speakers"))
    blocks = _blocks(doc.get("blocks"), {s["id"] for s in speakers}, duration)
    return {
        "schema": SCHEMA,
        "speakers": speakers,
        "detected_speakers": detected,
        "blocks": blocks,
        "style": _style(doc.get("style")),
        "export": _export(doc.get("export")),
    }
