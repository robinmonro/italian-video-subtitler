"""B9: Claude translation / corrections with a fake client (no network)."""

import json
from types import SimpleNamespace

import pytest

import subtitler_core as core
from app import translate as tr
from app.config import ConfigError, load_claude_prices, load_settings


class FakeMessages:
    def __init__(self, owner):
        self.owner = owner

    def create(self, **kwargs):
        return self.owner._create(kwargs)


class FakeClient:
    """Records requests; ``reply(payload, kwargs) -> list of line dicts`` builds the answer."""

    def __init__(self, reply, usage=None, stop_reason="end_turn", raw=None):
        self.reply = reply
        self.calls = []
        self.usage = usage or {
            "input_tokens": 100,
            "output_tokens": 50,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
        self.stop_reason = stop_reason
        self.raw = raw
        self.messages = FakeMessages(self)
        self.beta = SimpleNamespace(messages=FakeMessages(self))

    def _create(self, kwargs):
        payload = json.loads(kwargs["messages"][0]["content"])
        self.calls.append((kwargs, payload))
        text = (
            self.raw
            if self.raw is not None
            else json.dumps({"lines": self.reply(payload, kwargs)})
        )
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(**self.usage),
            stop_reason=self.stop_reason,
            model=kwargs["model"],
        )


def blk(i, lang="it", it="", en=""):
    return {
        "id": f"b{i}",
        "start": float(i),
        "end": i + 0.9,
        "speaker": "A",
        "lang": lang,
        "it": it,
        "en": en,
        "words": [],
    }


def echo_translate(payload, kwargs):
    return [
        {"id": x["id"], "tr": f"TR[{x['text']}]"}
        for x in payload["lines"]
        if x["translate"]
    ]


SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"


# --------------------------------------------------------------------------- translate
def test_one_translation_per_id_both_directions():
    blocks = [
        blk(0, "it", it="ciao a tutti"),
        blk(1, "en", en="I live in Tokyo"),
        blk(2, "it", it="la casa è bella"),
    ]
    fake = FakeClient(echo_translate)
    out, usage = tr.translate_blocks(blocks, SONNET, client=fake)
    assert [b["en"] for b in out] == [
        "TR[ciao a tutti]",
        "I live in Tokyo",
        "TR[la casa è bella]",
    ]
    assert out[1]["it"] == "TR[I live in Tokyo]"  # en -> it fills the it line
    assert out[0]["it"] == "ciao a tutti"  # spoken line untouched
    assert blocks[0]["en"] == ""  # input not mutated
    assert usage.missing == [] and usage.requests == 1
    sent = fake.calls[0][1]["lines"]
    assert [(x["id"], x["lang"]) for x in sent] == [
        ("b0", "it"),
        ("b1", "en"),
        ("b2", "it"),
    ]


def test_request_shape_caching_schema_and_fallback():
    fake = FakeClient(echo_translate)
    tr.translate_blocks([blk(0, it="ciao")], SONNET, client=fake)
    kwargs = fake.calls[0][0]
    assert kwargs["model"] == SONNET
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert kwargs["system"][0]["text"] == tr.TRANSLATE_SYSTEM  # fixed: cacheable prefix
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    assert kwargs["fallbacks"] == "default" and tr.FALLBACK_BETA in kwargs["betas"]
    assert "temperature" not in kwargs

    fake = FakeClient(echo_translate)
    fake.beta = None  # Haiku must use the plain endpoint (no server-side fallback)
    out, _ = tr.translate_blocks([blk(0, it="ciao")], HAIKU, client=fake)
    assert "fallbacks" not in fake.calls[0][0] and out[0]["en"] == "TR[ciao]"


def test_only_empty_lines_are_translated():
    blocks = [
        blk(0, it="uno", en="already"),
        blk(1, it="due"),
        blk(2, it="", en="note"),
    ]
    fake = FakeClient(echo_translate)
    out, _ = tr.translate_blocks(blocks, SONNET, client=fake)
    assert out[0]["en"] == "already" and out[1]["en"] == "TR[due]"
    todo = [x["id"] for x in fake.calls[0][1]["lines"] if x["translate"]]
    assert todo == ["b1"]


def test_batching_and_context():
    blocks = [blk(i, it=f"riga {i}") for i in range(90)]
    fake = FakeClient(echo_translate)
    out, usage = tr.translate_blocks(blocks, SONNET, client=fake)
    assert usage.requests == 3 and all(
        b["en"] == f"TR[riga {i}]" for i, b in enumerate(out)
    )
    batches = [p["lines"] for _, p in fake.calls]
    todo = [[x["id"] for x in b if x["translate"]] for b in batches]
    assert [len(t) for t in todo] == [40, 40, 10]
    # 4 context lines either side, not to be translated
    ctx = [[x["id"] for x in b if not x["translate"]] for b in batches]
    assert ctx[0] == [f"b{i}" for i in range(40, 44)]
    assert ctx[1] == [f"b{i}" for i in range(36, 40)] + [f"b{i}" for i in range(80, 84)]
    assert ctx[2] == [f"b{i}" for i in range(76, 80)]
    assert usage.input_tokens == 300 and usage.output_tokens == 150


def test_missing_and_duplicate_and_unknown_ids():
    def partial(payload, kwargs):
        return [
            {"id": "b0", "tr": "first"},
            {"id": "b0", "tr": "dup"},
            {"id": "zzz", "tr": "stray"},
            {"id": "b2", "tr": "  "},
        ]

    blocks = [blk(0, it="a"), blk(1, it="b"), blk(2, it="c")]
    out, usage = tr.translate_blocks(blocks, SONNET, client=FakeClient(partial))
    assert out[0]["en"] == "first"
    assert out[1]["en"] == "" and out[2]["en"] == ""
    assert usage.missing == ["b1", "b2"]


@pytest.mark.parametrize(
    "kw",
    [{"raw": "not json"}, {"stop_reason": "refusal"}, {"stop_reason": "max_tokens"}],
)
def test_unusable_reply_reports_all_missing(kw):
    out, usage = tr.translate_blocks(
        [blk(0, it="a"), blk(1, "en", en="b")],
        SONNET,
        client=FakeClient(echo_translate, **kw),
    )
    assert usage.missing == ["b0", "b1"] and out[0]["en"] == "" and out[1]["it"] == ""
    assert usage.requests == 1  # tokens still counted


def test_italian_translation_is_safe_markup():
    def risky(payload, kwargs):
        return [{"id": "b0", "tr": "ciao {amico} +tutti a>b"}]

    out, _ = tr.translate_blocks(
        [blk(0, "en", en="hi friend")], SONNET, client=FakeClient(risky)
    )
    it = out[0]["it"]
    assert core.format_it(core.parse_it(it)) == it
    assert not any(
        core.is_marked(p) for t in core.parse_it(it) for p in core.token_parts(t)
    )


def test_marked_up_italian_is_translated_as_meant():
    fake = FakeClient(echo_translate)
    tr.translate_blocks(
        [blk(0, it="ho visto {+gl}i{-l} amici, bell{o>a} -molto")], SONNET, client=fake
    )
    assert fake.calls[0][1]["lines"][0]["text"] == "ho visto gli amici, bella"


def test_retranslate_overwrites_only_given_ids():
    blocks = [blk(i, it=f"riga {i}", en=f"old {i}") for i in range(10)]
    fake = FakeClient(echo_translate)
    out, usage = tr.retranslate(blocks, ["b2", "b7", "nope"], SONNET, client=fake)
    assert out[2]["en"] == "TR[riga 2]" and out[7]["en"] == "TR[riga 7]"
    assert out[3]["en"] == "old 3"
    assert usage.missing == ["nope"] and usage.requests == 1
    sent = fake.calls[0][1]["lines"]
    assert sent[0]["id"] == "b0" and sent[-1]["id"] == "b9"  # 4 either side of 2..7


def test_nothing_to_do_makes_no_request():
    fake = FakeClient(echo_translate)
    _, usage = tr.translate_blocks([blk(0, it="a", en="b")], SONNET, client=fake)
    assert fake.calls == [] and usage.requests == 0 and tr.cost_usd(usage, SONNET) == 0


def test_unknown_model_rejected():
    with pytest.raises(ValueError):
        tr.translate_blocks(
            [blk(0, it="a")], "gpt-x", client=FakeClient(echo_translate)
        )


# --------------------------------------------------------------------------- corrections
def test_corrections_markup_validated_and_merged():
    replies = {
        "b0": {"it": "ho visto {+gl}i{-l} amici", "en": "I saw the friends"},
        "b1": {"it": "should be ignored", "en": "ignored"},
        "b2": {
            "it": "la casa è bell{o>a",
            "en": "the house is beautiful",
        },  # unclosed brace
        "b3": {"it": "lo>il gatto +va", "en": "the cat goes"},  # whole-word marks
    }

    def reply(payload, kwargs):
        return [{"id": x["id"], **replies[x["id"]]} for x in payload["chunks"]]

    blocks = [
        blk(0, it="ho visto il amici"),
        blk(1, "en", en="Hello everyone"),
        blk(2, it="la casa è bello", en="keep me"),
        blk(3, it="lo gatto"),
    ]
    fake = FakeClient(reply)
    out, usage = tr.corrections(blocks, SONNET, client=fake)
    assert (
        out[0]["it"] == "ho visto {+gl}i{-l} amici"
        and out[0]["en"] == "I saw the friends"
    )
    assert out[1] == blocks[1]  # English unchanged
    assert (
        out[2]["it"] == "la casa è bello" and out[2]["en"] == "keep me"
    )  # fallback, en kept
    assert out[3]["it"] == "lo gatto"  # parts mode drops whole-word marks
    for b in out:
        assert core.format_it(core.parse_it(b["it"])) == b["it"]
    assert usage.missing == []
    kwargs, payload = fake.calls[0]
    assert kwargs["system"][0]["text"] == tr.corrections_system(False)
    assert "Never put a whole word inside a mark" in kwargs["system"][0]["text"]
    assert [x["id"] for x in payload["chunks"]] == ["b0", "b1", "b2", "b3"]

    out_full, _ = tr.corrections(blocks, SONNET, full=True, client=FakeClient(reply))
    assert out_full[3]["it"] == "lo>il gatto +va"


def test_corrections_rerun_sends_said_text_and_missing_falls_back():
    fake = FakeClient(lambda payload, kwargs: [])
    out, usage = tr.corrections(
        [blk(0, it="ho visto {+gl}i{-l} amici +ieri")], SONNET, client=fake
    )
    assert fake.calls[0][1]["chunks"][0]["text"] == "ho visto il amici"
    assert out[0]["it"] == "ho visto il amici" and usage.missing == ["b0"]


def test_corrections_system_prompts():
    assert "ENGLISH_RULE" not in tr.corrections_system(True)
    assert '{"lines"' in tr.corrections_system(True)
    assert "JSON array" not in tr.corrections_system(False)


# --------------------------------------------------------------------------- cost
def test_cost_maths_and_event():
    u = tr.Usage(
        model=SONNET,
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_creation_input_tokens=200_000,
        cache_read_input_tokens=500_000,
    )
    # 1M*2 + 0.1M*10 + 0.2M*2.5 + 0.5M*0.1 = 2 + 1 + 0.5 + 0.05
    assert tr.cost_usd(u, SONNET) == pytest.approx(3.55)
    assert tr.cost_usd(u, HAIKU) == pytest.approx(0.1 + 0.05 + 0.025 + 0.005)
    ev = u.cost_event()
    assert ev["provider"] == "anthropic" and ev["usd"] == pytest.approx(3.55)
    assert (
        ev["units"]["model"] == SONNET
        and ev["units"]["cache_read_input_tokens"] == 500_000
    )
    with pytest.raises(ValueError):
        tr.cost_usd(u, "unknown-model")


def test_usage_sums_cache_fields_from_api():
    usage = {
        "input_tokens": 10,
        "output_tokens": 5,
        "cache_creation_input_tokens": 600,
        "cache_read_input_tokens": None,
    }
    _, u = tr.translate_blocks(
        [blk(0, it="a")], SONNET, client=FakeClient(echo_translate, usage=usage)
    )
    assert (
        u.input_tokens,
        u.output_tokens,
        u.cache_creation_input_tokens,
        u.cache_read_input_tokens,
    ) == (10, 5, 600, 0)


def test_price_override_from_env(monkeypatch):
    env = {"CLAUDE_PRICES_JSON": json.dumps({"claude-sonnet-5-5": {"output": 12}})}
    prices = load_claude_prices(env)
    assert prices[SONNET]["output"] == 12 and prices[SONNET]["input"] == 2
    u = tr.Usage(model=SONNET, output_tokens=1_000_000)
    assert tr.cost_usd(u, SONNET, prices) == pytest.approx(12)
    monkeypatch.setenv("CLAUDE_PRICES_JSON", env["CLAUDE_PRICES_JSON"])
    assert tr.cost_usd(u, SONNET) == pytest.approx(12)
    for bad in [
        "[1]",
        "nope",
        '{"m": {"input": 1}}',
        '{"claude-haiku-5-5": {"input": -1}}',
        '{"claude-haiku-5-5": {"foo": 1}}',
    ]:
        with pytest.raises(ConfigError):
            load_claude_prices({"CLAUDE_PRICES_JSON": bad})


def test_settings_reject_unpriced_model(tmp_path):
    base = {"DATA_DIR": str(tmp_path)}
    assert load_settings(base).claude_prices[SONNET]["input"] == 2
    with pytest.raises(ConfigError):
        load_settings({**base, "CLAUDE_MODEL": "claude-mystery-9"})
    s = load_settings(
        {
            **base,
            "CLAUDE_MODEL": "x-1",
            "CLAUDE_PRICES_JSON": json.dumps(
                {"x-1": {"input": 1, "output": 1, "cache_write": 1, "cache_read": 1}}
            ),
        }
    )
    assert s.claude_model == "x-1"
