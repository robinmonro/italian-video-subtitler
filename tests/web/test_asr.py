"""B8: AssemblyAI client (mock transport only) and transcript -> caption-doc blocks."""

import json
from pathlib import Path

import httpx
import pytest

from app import asr
from app.asr import (
    AssemblyAI,
    AssemblyAIError,
    TranscriptFailed,
    TranscriptTimeout,
    blocks_from_words,
    transcription_cost_usd,
    words_from_transcript,
)
from app.config import load_settings
from subtitler_core import is_marked, parse_it, token_parts

FIXTURE = Path(__file__).parent / "fixtures" / "assemblyai_transcript.json"
KEY = "test-key-not-real"


@pytest.fixture
def transcript():
    return json.loads(FIXTURE.read_text())


# ------------------------------------------------------------------ conversion
def test_words_from_transcript(transcript):
    words = words_from_transcript(transcript)
    assert len(words) == len(transcript["words"]) == 25
    first = words[0]
    assert first == {"start": 0.32, "end": 0.56, "word": " Hi", "seg": 0, "spk": "A",
                     "lang": None}
    assert all(w["word"].startswith(" ") and w["word"].strip() for w in words)
    assert [w["seg"] for w in words][::6] == [0, 0, 1, 1, 2]
    assert {w["spk"] for w in words} == {"A", "B"}
    assert words == sorted(words, key=lambda w: w["start"])


def test_words_without_utterances_use_top_level_words(transcript):
    transcript.pop("utterances")
    words = words_from_transcript(transcript)
    assert len(words) == 25 and {w["seg"] for w in words} == {0}


def test_per_word_language_is_used_when_present(transcript):
    for w in transcript["utterances"][0]["words"]:
        w["language_code"] = "it"  # pretend AssemblyAI said Italian
    words = words_from_transcript(transcript)
    assert words[0]["lang"] == "it"
    blocks, _ = blocks_from_words(words)
    assert blocks[0]["lang"] == "it" and blocks[0]["it"] and blocks[0]["en"] == ""


def test_blocks_split_at_speaker_change_and_tag_language(transcript):
    blocks, speakers = blocks_from_words(words_from_transcript(transcript))
    assert speakers == ["A", "B"]
    assert [b["detected_speaker"] for b in blocks] == ["A", "A", "B", "B", "A"]
    assert [b["lang"] for b in blocks] == ["en", "en", "it", "it", "it"]
    # no block mixes the two speakers' words
    b1, b2 = blocks[1], blocks[2]
    assert b1["en"].endswith("my trip.") and b2["it"].startswith("Ciao")
    assert b1["end"] <= b2["start"]


def test_block_schema_and_text_placement(transcript):
    blocks, _ = blocks_from_words(words_from_transcript(transcript))
    keys = {"id", "start", "end", "speaker", "detected_speaker", "lang", "it", "en", "words"}
    for b in blocks:
        assert set(b) == keys
        assert b["speaker"] == "A"  # single-speaker default
        spoken = " ".join(w[2] for w in b["words"])
        if b["lang"] == "it":
            assert b["it"] == spoken and b["en"] == ""
            assert not any(is_marked(p) for t in parse_it(b["it"]) for p in token_parts(t))
        else:
            assert b["en"] == spoken and b["it"] == ""
        assert b["start"] < b["end"]
        assert b["words"][0][0] == b["start"]
    assert len({b["id"] for b in blocks}) == len(blocks)
    assert all(len(b["id"]) == 6 for b in blocks)
    # every word lands in exactly one block, in order
    flat = [w[2] for b in blocks for w in b["words"]]
    assert flat == [w["text"] for w in transcript["words"]]


def test_it_line_drops_markup_like_characters():
    words = [{"start": 0.0, "end": 0.4, "word": " -ciao", "seg": 0, "spk": "A", "lang": "it"},
             {"start": 0.5, "end": 0.9, "word": " a>b", "seg": 0, "spk": "A", "lang": "it"}]
    blocks, _ = blocks_from_words(words)
    assert blocks[0]["it"] == "ciao a b"
    assert not any(is_marked(p) for t in parse_it(blocks[0]["it"]) for p in token_parts(t))


def test_blocks_from_no_words():
    assert blocks_from_words([]) == ([], [])


def test_cost_maths():
    assert transcription_cost_usd(3600, 0.23) == pytest.approx(0.23)
    assert transcription_cost_usd(180, 0.23) == pytest.approx(0.0115)
    assert transcription_cost_usd(None, 0.23) == 0
    assert transcription_cost_usd(-5, 0.23) == 0


def test_rate_from_config():
    assert load_settings({}).assemblyai_usd_per_hour == pytest.approx(0.23)
    s = load_settings({"ASSEMBLYAI_USD_PER_HOUR": "0.5"})
    assert s.assemblyai_usd_per_hour == 0.5


# ------------------------------------------------------------------ client
def make_client(handler, **kw):
    sleeps = []
    c = AssemblyAI(KEY, transport=httpx.MockTransport(handler), sleep=sleeps.append, **kw)
    return c, sleeps


def test_full_flow(tmp_path, transcript, caplog):
    audio = tmp_path / "a.m4a"
    audio.write_bytes(b"\x00fake-audio")
    polls = iter(["queued", "processing", "completed"])
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == KEY
        seen.append((req.method, req.url.path))
        if req.url.path == "/v2/upload":
            assert req.content == b"\x00fake-audio"
            assert req.headers["content-type"] == "application/octet-stream"
            return httpx.Response(200, json={"upload_url": "https://cdn.example/u/1"})
        if req.method == "POST" and req.url.path == "/v2/transcript":
            body = json.loads(req.content)
            assert body == {
                "audio_url": "https://cdn.example/u/1",
                "speech_models": ["assemblyai-stt-3-7"],
                "language_codes": ["en", "it"],
                "speaker_labels": True,
                "disfluencies": True,
                "punctuate": True,
                "format_text": True,
            }
            return httpx.Response(200, json={"id": "t1", "status": "queued"})
        if req.method == "GET" and req.url.path == "/v2/transcript/t1":
            status = next(polls)
            return httpx.Response(200, json=dict(transcript, status=status) if status ==
                                  "completed" else {"id": "t1", "status": status})
        if req.method == "DELETE" and req.url.path == "/v2/transcript/t1":
            return httpx.Response(200, json={"id": "t1", "status": "completed"})
        return httpx.Response(404)

    caplog.set_level("DEBUG")
    client, sleeps = make_client(handler)
    with client:
        url = client.upload(audio)
        tid = client.create(url)
        t = client.wait(tid, timeout=60, poll_interval=2)
        client.delete(tid)
    assert t["status"] == "completed" and t["audio_duration"] == 10
    assert seen == [("POST", "/v2/upload"), ("POST", "/v2/transcript"),
                    ("GET", "/v2/transcript/t1"), ("GET", "/v2/transcript/t1"),
                    ("GET", "/v2/transcript/t1"), ("DELETE", "/v2/transcript/t1")]
    assert sleeps == [2, 2]
    assert KEY not in caplog.text and "Ciao" not in caplog.text and "trip" not in caplog.text
    assert KEY not in repr(client)


def test_create_sends_prompt_when_given():
    def handler(req):
        assert json.loads(req.content)["prompt"] == "Casual EN/IT chat"
        return httpx.Response(200, json={"id": "t9"})

    client, _ = make_client(handler)
    assert client.create("u", prompt="Casual EN/IT chat") == "t9"


def test_retries_5xx_then_succeeds():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(500)
        if len(calls) == 2:
            return httpx.Response(429, headers={"retry-after": "3"})
        return httpx.Response(200, json={"id": "t1", "status": "processing"})

    client, sleeps = make_client(handler, backoff=0.5)
    assert client.get("t1")["status"] == "processing"
    assert len(calls) == 3
    assert sleeps == [0.5, 3.0]  # backoff, then Retry-After wins over 1.0


def test_gives_up_after_retries():
    client, sleeps = make_client(lambda req: httpx.Response(503), retries=2)
    with pytest.raises(AssemblyAIError, match="gave up after 3 tries"):
        client.get("t1")
    assert sleeps == [1.0, 2.0]


def test_network_error_retried_on_get():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(200, json={"status": "queued"})

    client, _ = make_client(handler)
    assert client.get("t1")["status"] == "queued"


def test_create_not_retried_after_read_timeout():
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=req)

    client, _ = make_client(handler)
    with pytest.raises(AssemblyAIError, match="create: network error"):
        client.create("u")
    assert len(calls) == 1


def test_4xx_raises_without_retry_and_without_key():
    def handler(req):
        return httpx.Response(401, json={"error": "Authentication error, API token missing"})

    client, sleeps = make_client(handler)
    with pytest.raises(AssemblyAIError) as e:
        client.get("t1")
    assert "HTTP 401" in str(e.value) and KEY not in str(e.value)
    assert sleeps == []


def test_error_state_raises():
    def handler(req):
        return httpx.Response(200, json={"id": "t1", "status": "error",
                                         "error": "File does not appear to contain audio."})

    client, _ = make_client(handler)
    with pytest.raises(TranscriptFailed, match="does not appear to contain audio"):
        client.wait("t1")


def test_wait_times_out():
    now = [0.0]

    def handler(req):
        return httpx.Response(200, json={"status": "processing"})

    client = AssemblyAI(KEY, transport=httpx.MockTransport(handler),
                        sleep=lambda s: now.__setitem__(0, now[0] + s))
    with pytest.raises(TranscriptTimeout):
        client.wait("t1", timeout=10, poll_interval=3, clock=lambda: now[0])


def test_missing_key_refused():
    with pytest.raises(AssemblyAIError):
        AssemblyAI("")


def test_module_constants():
    assert asr.SPEECH_MODEL == "assemblyai-stt-3-7"
    assert asr.API_BASE == "https://api.assemblyai.com/v2"
