"""Generate tests/fixtures/markup_cases.json: the shared markup fixture.

Runs subtitler_core.parse_it + format_it over varied inputs so the TypeScript
port (web/src/lib/markup.ts) can be checked against the Python reference.

    .venv/bin/python tests/gen_markup_cases.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from subtitler_core import MarkupError, format_it, parse_it

OUT = ROOT / "tests" / "fixtures" / "markup_cases.json"
WHERE = "line 1"

INPUTS = [
    # plain text and punctuation
    "",
    "   ",
    "Ciao a tutti",
    "Ciao, come stai?",
    "«Va bene», ha detto.",
    "Che bello!!! Davvero…",
    "(parentesi) e [quadre]",
    "¿Qué? ¡Sì!",
    "l'amico dell'anno",
    "  spazi   multipli\tcon\ttab  ",
    "3 > 2 ma non sempre",
    "a-b e c+d",
    "- trattino solo",
    "+ più solo",
    # whole-word marks
    "ho visto +gli amici",
    "sono -molto stanco",
    "io sono andato>andata via",
    "+a_me piace",
    "ho_fatto>facevo ogni giorno",
    "«+va.»",
    "(-proprio),",
    "detto>dette!",
    "+gli, -lo e il>lo.",
    "a>b>c",
    ">fix",
    "wrong>",
    "+.",
    "-!",
    # braced marks
    "{+gl}i{-l} amici",
    "bell{o>a} ragazza",
    "{+a_me}",
    "{-di_più}",
    "pre{+x}post{-y}fine",
    "«{+va}.»",
    "{a>b}{c>d}",
    "x{+y}",
    # malformed
    "{+x",
    "a}b",
    "{+}",
    "{-}",
    "{>}",
    "{a>}",
    "{plain}",
    "{a{b}}",
    "ok {a>b>c} no",
    "}{",
    "l'{+a",
    "dell'{x} ok",
    "it's \"{+x",
    "l'\"{+a",
    "a\\b}",
]


def case(text):
    try:
        tokens = parse_it(text, WHERE)
    except MarkupError as e:
        return {"input": text, "error": str(e)}
    return {"input": text, "tokens": tokens, "formatted": format_it(tokens)}


def build():
    return [case(t) for t in INPUTS]


def dump(cases):
    return json.dumps(cases, ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(dump(build()), encoding="utf-8")
    print(f"wrote {len(INPUTS)} cases to {OUT.relative_to(ROOT)}")
