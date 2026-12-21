"""The shared markup fixture must match what subtitler_core produces now."""
from tests import gen_markup_cases as gen


def test_markup_fixture_up_to_date():
    assert gen.OUT.exists(), "run: .venv/bin/python tests/gen_markup_cases.py"
    assert gen.OUT.read_text(encoding="utf-8") == gen.dump(gen.build()), (
        "tests/fixtures/markup_cases.json is stale; run: .venv/bin/python tests/gen_markup_cases.py"
    )


def test_formatted_round_trips():
    for c in gen.build():
        if "tokens" in c:
            assert gen.parse_it(c["formatted"]) == c["tokens"], c["input"]
