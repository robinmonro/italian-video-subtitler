"""Claude translation and learner corrections for caption blocks (build step B9).

Blocks are caption-document blocks (docs/WEBSITE_PLAN.md §3): dicts with ``id``, ``lang``
("it"/"en"), ``it`` (markup string) and ``en``. The spoken line is the one matching ``lang``;
the other line is its translation.

Every public function returns ``(updated_blocks, usage)``. Input blocks are never mutated.
``usage.cost_event()`` gives the fields for a ``cost_events`` row.

Privacy: caption text and the API key are never logged; logs carry ids, counts and tokens.
"""

from __future__ import annotations

import copy
import json
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import subtitler_core as core
from app.config import load_claude_prices, load_settings

log = logging.getLogger(__name__)

BATCH = 40  # blocks per request
CONTEXT = 4  # neighbouring blocks sent either side, for meaning only
MAX_TOKENS = 16000  # non-streaming ceiling; includes adaptive-thinking tokens
TIMEOUT_S = 120.0
MAX_RETRIES = 3  # SDK retries 429/5xx/connection errors with backoff
TRANSLATE_EFFORT = "medium"
CORRECTIONS_EFFORT = "high"
# Models that accept server-side refusal fallbacks (beta). Haiku 5.5 has none.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = frozenset({"claude-sonnet-5-5", "claude-opus-5-5"})

TRANSLATE_SYSTEM = """You are subtitling a social-media video for viewers who speak only English or \
only Italian. The speaker switches between English and Italian, and may speak either one \
non-natively, with mistakes and a strong accent, so the transcript can contain \
speech-recognition errors.

You get the caption lines as JSON, in order. Each line has an id, its spoken language \
("lang") and the text as spoken. Lines with "translate": true need a translation into the \
other language (it -> English, en -> Italian). Lines with "translate": false are context only: \
never return them.

- Lines are fragments of longer sentences: read the surrounding lines for the meaning, but \
translate only what is in each line, so each translation fits its own caption.
- Translate what the speaker meant, naturally and concisely, as a subtitle someone reads in \
a couple of seconds. Don't copy the speaker's mistakes into the translation, and don't add \
anything. Where a word is plainly a speech-recognition error, translate the intended word.
- Keep names as they are. Keep the speaker's tone (casual stays casual).
- Plain text only: no quotes around the line, no notes, no markup characters such as \
{ } > or a leading + or -.

Return one entry per line to translate: {"id": the line's id, "tr": the translation}."""

_ARRAY_TAIL = "Return ONLY a JSON array, no commentary, no code fences.\n\nChunks:\n"
_OBJECT_TAIL = (
    'Return {"lines": [...]} with one entry per chunk in "chunks" (never for the chunks in '
    '"context_before" / "context_after", which are only there for meaning).\n'
)

_TRANSLATE_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "tr": {"type": "string"}},
                "required": ["id", "tr"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["lines"],
    "additionalProperties": False,
}

_CORRECTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "it": {"type": "string"},
                    "en": {"type": "string"},
                },
                "required": ["id", "it", "en"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["lines"],
    "additionalProperties": False,
}


def corrections_system(full: bool) -> str:
    """The CLI correction prompt (subtitler_core PROMPT / PROMPT_PARTS), with the reply
    shape switched to the structured-output object."""
    base = (core.PROMPT if full else core.PROMPT_PARTS).replace(
        "ENGLISH_RULE", core.ENGLISH_RULE
    )
    if _ARRAY_TAIL not in base:  # guard: the core prompt changed shape
        raise RuntimeError(
            "subtitler_core correction prompt no longer ends as expected"
        )
    return base.replace(_ARRAY_TAIL, _OBJECT_TAIL)


# --------------------------------------------------------------------------- usage + cost
@dataclass
class Usage:
    """Token usage summed over every request of one call. ``missing`` = block ids the reply
    left out (their line was left as it was)."""

    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    requests: int = 0
    missing: list[str] = field(default_factory=list)

    def add(self, api_usage: Any) -> None:
        self.requests += 1
        for name in (
            "input_tokens",
            "output_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
        ):
            setattr(
                self, name, getattr(self, name) + int(getattr(api_usage, name, 0) or 0)
            )

    def units(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "requests": self.requests,
        }

    def cost_event(self, prices: dict | None = None) -> dict[str, Any]:
        """provider / units / usd for a cost_events row (caller adds ts, owner, project)."""
        return {
            "provider": "anthropic",
            "units": self.units(),
            "usd": cost_usd(self, self.model, prices),
        }


def cost_usd(usage: Usage | Any, model: str, prices: dict | None = None) -> float:
    """USD for ``usage`` at ``model``'s per-million-token rates (config price table)."""
    table = prices if prices is not None else load_claude_prices()
    if model not in table:
        raise ValueError(f"no price for model {model!r}")
    rate = table[model]
    total = (
        int(getattr(usage, "input_tokens", 0) or 0) * rate["input"]
        + int(getattr(usage, "output_tokens", 0) or 0) * rate["output"]
        + int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        * rate["cache_write"]
        + int(getattr(usage, "cache_read_input_tokens", 0) or 0) * rate["cache_read"]
    )
    return round(total / 1_000_000, 6)


# --------------------------------------------------------------------------- text helpers
def plain_it(text: str) -> str:
    """Italian text that is safe as an ``it`` line: no markup, round-trips parse/format."""
    out = core.format_it(core._plain(text or ""))
    try:
        if core.format_it(core.parse_it(out)) == out:
            return out
    except core.MarkupError:
        pass
    return " ".join(w for w in out.replace("_", " ").split() if w.isalnum())


def said_text(it: str) -> str:
    """What the speaker actually said, from a (possibly marked-up) ``it`` line."""
    try:
        tokens = core.parse_it(it or "")
    except core.MarkupError:
        return " ".join(t["t"] for t in core._plain(it or ""))
    words = []
    for tok in tokens:
        w = "".join(p["t"] for p in core.token_parts(tok) if p.get("kind") != "added")
        if w:
            words.append(w)
    return " ".join(words)


def meant_text(it: str) -> str:
    """The corrected reading of a marked-up ``it`` line (what the speaker meant)."""
    try:
        tokens = core.parse_it(it or "")
    except core.MarkupError:
        return " ".join(t["t"] for t in core._plain(it or ""))
    words = []
    for tok in tokens:
        w = "".join(
            p["fix"] if p.get("kind") == "wrong" else p["t"]
            for p in core.token_parts(tok)
            if p.get("kind") != "extra"
        )
        if w:
            words.append(w)
    return " ".join(words)


def _lang(block: dict) -> str:
    return "en" if block.get("lang") == "en" else "it"


def _spoken(block: dict) -> str:
    """The spoken line, for translating: Italian is read as corrected."""
    if _lang(block) == "en":
        return (block.get("en") or "").strip()
    return meant_text(block.get("it") or "").strip()


def _target(block: dict) -> str:
    return "it" if _lang(block) == "en" else "en"


# --------------------------------------------------------------------------- API plumbing
def _client(client: Any) -> Any:
    if client is not None:
        return client
    import anthropic

    key = (
        load_settings().anthropic_api_key or None
    )  # None: SDK resolves credentials itself
    return anthropic.Anthropic(api_key=key, timeout=TIMEOUT_S, max_retries=MAX_RETRIES)


def _check_model(model: str) -> None:
    if model not in load_claude_prices():
        raise ValueError(f"unknown/unpriced Claude model {model!r}")


def _ask(
    client: Any,
    model: str,
    system: str,
    user: str,
    schema: dict,
    effort: str,
    usage: Usage,
) -> list[dict] | None:
    """One structured-output request. Returns the reply's ``lines`` or None if unusable."""
    kwargs: dict[str, Any] = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        # Fixed system prompt first, with a cache breakpoint: identical across batches/videos.
        "system": [
            {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
        ],
        "messages": [{"role": "user", "content": user}],
        "output_config": {
            "effort": effort,
            "format": {"type": "json_schema", "schema": schema},
        },
    }
    if model in FALLBACK_MODELS:
        resp = client.beta.messages.create(
            betas=[FALLBACK_BETA], fallbacks="default", **kwargs
        )
    else:
        resp = client.messages.create(**kwargs)
    usage.add(resp.usage)
    stop = getattr(resp, "stop_reason", None)
    if stop in ("refusal", "max_tokens"):
        log.warning("claude %s stopped: %s", model, stop)
        return None
    text = "".join(
        getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text"
    )
    try:
        data = json.loads(text)
    except ValueError:
        log.warning("claude %s reply was not JSON", model)
        return None
    lines = data.get("lines") if isinstance(data, dict) else None
    return (
        [x for x in lines if isinstance(x, dict)] if isinstance(lines, list) else None
    )


def _windows(
    n: int, targets: Sequence[int], batch: int, ctx: int
) -> Iterable[tuple[list[int], int, int]]:
    """Group target indices (sorted) into batches; each with its [lo, hi) context window."""
    for s in range(0, len(targets), batch):
        group = list(targets[s : s + batch])
        yield group, max(0, group[0] - ctx), min(n, group[-1] + ctx + 1)


def _by_id(reply: list[dict] | None, wanted: set[str], key: str) -> dict[str, dict]:
    """First reply entry per wanted id that has a non-empty ``key``."""
    out: dict[str, dict] = {}
    for item in reply or []:
        bid = str(item.get("id", ""))
        if bid in wanted and bid not in out and str(item.get(key, "")).strip():
            out[bid] = item
    return out


# --------------------------------------------------------------------------- translate
def _translate(
    blocks: list[dict],
    targets: list[int],
    model: str,
    client: Any,
    batch: int = BATCH,
    context: int = CONTEXT,
) -> tuple[list[dict], Usage]:
    _check_model(model)
    out = copy.deepcopy(blocks)
    usage = Usage(model=model)
    if not targets:
        return out, usage
    client = _client(client)
    spoken = [_spoken(b) for b in out]
    for group, lo, hi in _windows(len(out), targets, batch, context):
        todo = set(group)
        payload = {
            "lines": [
                {
                    "id": str(out[i]["id"]),
                    "lang": _lang(out[i]),
                    "text": spoken[i],
                    "translate": i in todo,
                }
                for i in range(lo, hi)
                if spoken[i] or i in todo
            ]
        }
        reply = _ask(
            client,
            model,
            TRANSLATE_SYSTEM,
            json.dumps(payload, ensure_ascii=False),
            _TRANSLATE_SCHEMA,
            TRANSLATE_EFFORT,
            usage,
        )
        got = _by_id(reply, {str(out[i]["id"]) for i in group}, "tr")
        for i in group:
            b = out[i]
            item = got.get(str(b["id"]))
            if item is None:
                usage.missing.append(str(b["id"]))
                continue
            tr = " ".join(str(item["tr"]).split())
            b[_target(b)] = plain_it(tr) if _target(b) == "it" else tr
    log.info(
        "translate %s: %d blocks, %d requests, %d missing, tokens in=%d out=%d",
        model,
        len(targets),
        usage.requests,
        len(usage.missing),
        usage.input_tokens,
        usage.output_tokens,
    )
    return out, usage


def translate_blocks(
    blocks: list[dict], model: str, client: Any = None
) -> tuple[list[dict], Usage]:
    """Fill each block's empty line in the other language (it -> en, en -> it) from its
    spoken line. Lines that already have text are left alone. Ids the reply leaves out stay
    empty and are listed in ``usage.missing``."""
    targets = [
        i
        for i, b in enumerate(blocks)
        if _spoken(b) and not (b.get(_target(b)) or "").strip()
    ]
    return _translate(blocks, targets, model, client)


def retranslate(
    blocks: list[dict], ids: Iterable[str], model: str, client: Any = None
) -> tuple[list[dict], Usage]:
    """Translate the given block ids again, overwriting their other-language line.
    Ids that don't exist, or have no spoken text, are reported in ``usage.missing``."""
    wanted = {str(i) for i in ids}
    targets = [
        i for i, b in enumerate(blocks) if str(b.get("id")) in wanted and _spoken(b)
    ]
    out, usage = _translate(blocks, targets, model, client)
    found = {str(blocks[i]["id"]) for i in targets}
    usage.missing.extend(sorted(wanted - found))
    return out, usage


# --------------------------------------------------------------------------- corrections
def _marked_it(reply_it: str, full: bool) -> str | None:
    """Reply markup -> a validated ``it`` string, or None if it is not valid markup."""
    try:
        tokens = core.parse_it(reply_it)
        if not full:
            tokens = core.only_part_word_marks(tokens)
        text = core.format_it(tokens)
        if not text or core.format_it(core.parse_it(text)) != text:
            return None
        return text
    except (core.MarkupError, KeyError, TypeError):
        return None


def corrections(
    blocks: list[dict], model: str, full: bool = False, client: Any = None
) -> tuple[list[dict], Usage]:
    """Mark Italian learner mistakes in each Italian block's ``it`` line (subtitler_core
    PROMPT_PARTS, or PROMPT when ``full``), merged with the merge_corrections rules:
    English blocks are unchanged; invalid or missing markup keeps the plain text; ``en`` is
    filled from the reply only where it is empty."""
    _check_model(model)
    out = copy.deepcopy(blocks)
    usage = Usage(model=model)
    said = [
        said_text(b.get("it") or "")
        if _lang(b) == "it"
        else (b.get("en") or "").strip()
        for b in out
    ]
    targets = [i for i, b in enumerate(out) if _lang(b) == "it" and said[i]]
    if not targets:
        return out, usage
    client = _client(client)
    system = corrections_system(full)
    for group, lo, hi in _windows(len(out), targets, BATCH, CONTEXT):
        todo = set(group)

        def item(i: int) -> dict:
            return {"id": str(out[i]["id"]), "lang": _lang(out[i]), "text": said[i]}

        payload = {
            "context_before": [item(i) for i in range(lo, group[0]) if said[i]],
            "chunks": [
                item(i) for i in range(group[0], group[-1] + 1) if i in todo or said[i]
            ],
            "context_after": [item(i) for i in range(group[-1] + 1, hi) if said[i]],
        }
        reply = _ask(
            client,
            model,
            system,
            json.dumps(payload, ensure_ascii=False),
            _CORRECTIONS_SCHEMA,
            CORRECTIONS_EFFORT,
            usage,
        )
        got = _by_id(reply, {str(out[i]["id"]) for i in group}, "it")
        for i in group:
            b = out[i]
            r = got.get(str(b["id"]))
            if r is None:
                usage.missing.append(str(b["id"]))
                b["it"] = plain_it(said[i])
                continue
            marked = _marked_it(str(r["it"]), full)
            if marked is None:
                log.warning(
                    "block %s: invalid correction markup; keeping plain text", b["id"]
                )
            b["it"] = marked or plain_it(said[i])
            en = " ".join(str(r.get("en", "")).split())
            if en and not (b.get("en") or "").strip():
                b["en"] = en
    log.info(
        "corrections %s (full=%s): %d blocks, %d requests, %d missing",
        model,
        full,
        len(targets),
        usage.requests,
        len(usage.missing),
    )
    return out, usage
