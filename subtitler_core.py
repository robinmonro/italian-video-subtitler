"""
Shared code for prepare.py and burn.py.

Data model (what the Renderer draws)
------------------------------------
lines: [{"start": s, "end": e, "tokens": [...], "en": "english"}]

A token is one on-screen word:
  {"t": "calcio?"}                              plain (white)
  {"t": "va", "kind": "added"}                  missing word -> green
  {"t": "lo", "kind": "wrong", "fix": "il"}     red X, green fix above
  {"t": "ehm", "kind": "extra"}                 red X, no fix
or a word built from sub-word parts, each part shaped like a token:
  {"parts": [{"t": "gl", "kind": "added"}, {"t": "i"}, {"t": "l", "kind": "extra"}]}

Text markup (the .subs.txt IT lines)
------------------------------------
whole word:  +word   wrong>fix   -word      (_ = space inside a mark: +a_me)
inside word: {+gl}i{-l}   bell{o>a}         ({+x} green, {-x} red X, {a>b} swap)
"""

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_FONT = HERE / "fonts" / "Poppins-Bold.ttf"

WHITE = (255, 255, 255, 255)
GREEN = (120, 225, 95, 255)
RED = (235, 35, 35, 255)
OUTLINE = (0, 0, 0, 150)
# Border colour of white text, per speaker (Speaker 1 = you)
SPEAKERS = {
    1: (20, 45, 120, 255),    # dark blue
    2: (140, 10, 20, 255),    # deep red
    3: (106, 27, 154, 255),   # purple
    4: (194, 94, 0, 255),     # burnt orange
    5: (0, 121, 107, 255),    # teal
    6: (173, 20, 87, 255),    # magenta
}


# --------------------------------------------------------------------------- paths
def paths_for(video: Path):
    """Working files go in work/<video name>/, rendered videos in output/."""
    name = video.stem
    work = HERE / "work" / name
    out = HERE / "output"
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(exist_ok=True)
    return {
        "work": work,
        "transcript": work / "transcript.json",
        "subs": work / "subs.txt",
        "prompt": work / "prompt.txt",
        "stills": work / "stills",
        "out": out / f"{name}_subtitled.mp4",
        "preview": lambda n: out / f"{name}_preview{n:g}.mp4",
    }


# --------------------------------------------------------------------------- markup
class MarkupError(ValueError):
    pass


LEAD_PUNCT = "«\"“'¿¡(["
TRAIL_PUNCT = ".,;:!?…»\"”)]"
_HAS_WORD = re.compile(r"\w")


def _unspace(s):
    return s.replace("_", " ")


def _respace(s):
    return s.replace(" ", "_")


def _parse_mark(body, where):
    """Body of a {...} mark -> part dict."""
    if body.startswith("+") and len(body) > 1:
        return {"t": _unspace(body[1:]), "kind": "added"}
    if body.startswith("-") and len(body) > 1:
        return {"t": _unspace(body[1:]), "kind": "extra"}
    if ">" in body:
        a, b = body.split(">", 1)
        if a and b and ">" not in b:
            return {"t": _unspace(a), "kind": "wrong", "fix": _unspace(b)}
    raise MarkupError(f"{where}: bad mark {{{body}}} (use {{+x}}, {{-x}} or {{a>b}})")


def _parse_braced(word, where):
    parts, i = [], 0
    while i < len(word):
        j = word.find("{", i)
        k = word.find("}", i)
        if k != -1 and (j == -1 or k < j):
            raise MarkupError(f"{where}: '}}' without '{{' in {word!r}")
        if j == -1:
            parts.append({"t": word[i:]})
            break
        if j > i:
            parts.append({"t": word[i:j]})
        k = word.find("}", j)
        if k == -1:
            raise MarkupError(f"{where}: unclosed '{{' in {word!r}")
        if "{" in word[j + 1:k]:
            raise MarkupError(f"{where}: nested '{{' in {word!r}")
        parts.append(_parse_mark(word[j + 1:k], where))
        i = k + 1
    return parts


def _split_punct(word):
    a = 0
    while a < len(word) and word[a] in LEAD_PUNCT:
        a += 1
    b = len(word)
    while b > a and word[b - 1] in TRAIL_PUNCT:
        b -= 1
    return word[:a], word[a:b], word[b:]


def _parse_whole(word):
    """+word / -word / a>b, with surrounding punctuation kept plain. None if not markup."""
    lead, core, trail = _split_punct(word)
    part = None
    if core[:1] in "+-" and _HAS_WORD.search(core[1:]):
        part = {"t": _unspace(core[1:]), "kind": "added" if core[0] == "+" else "extra"}
    elif ">" in core:
        a, b = core.split(">", 1)
        if _HAS_WORD.search(a) and _HAS_WORD.search(b) and ">" not in b:
            part = {"t": _unspace(a), "kind": "wrong", "fix": _unspace(b)}
    if part is None:
        return None
    return ([{"t": lead}] if lead else []) + [part] + ([{"t": trail}] if trail else [])


def parse_token(word, where="?"):
    if "{" in word or "}" in word:
        parts = _parse_braced(word, where)
    else:
        parts = _parse_whole(word) or [{"t": word}]
    return parts[0] if len(parts) == 1 else {"parts": parts}


def parse_it(text, where="?"):
    return [parse_token(w, where) for w in text.split()]


def token_parts(tok):
    return tok.get("parts") or [tok]


def is_marked(part):
    return part.get("kind", "ok") != "ok"


def _fmt_mark(p):
    k = p.get("kind", "ok")
    if k == "added":
        return "+" + _respace(p["t"])
    if k == "extra":
        return "-" + _respace(p["t"])
    if k == "wrong":
        return _respace(p["t"]) + ">" + _respace(p["fix"])
    return p["t"]


def format_token(tok):
    parts = token_parts(tok)
    marked = [i for i, p in enumerate(parts) if is_marked(p)]
    if not marked:
        return "".join(p["t"] for p in parts)
    # one mark with only punctuation around it -> whole-word form
    if len(marked) == 1:
        m = marked[0]
        before = "".join(p["t"] for p in parts[:m])
        after = "".join(p["t"] for p in parts[m + 1:])
        if all(c in LEAD_PUNCT for c in before) and all(c in TRAIL_PUNCT for c in after):
            return before + _fmt_mark(parts[m]) + after
    return "".join("{" + _fmt_mark(p) + "}" if is_marked(p) else p["t"] for p in parts)


def format_it(tokens):
    return " ".join(format_token(t) for t in tokens)


# --------------------------------------------------------------------------- subs.txt
SUBS_HEADER = """\
# Markup in IT lines:
#   +word        missing word you should have said (green)
#   wrong>fix    you said "wrong", should be "fix" (red X + green fix above)
#   -word        extra word, shouldn't be there (red X)
#   multi-word:  use _ for spaces, e.g. +a_me   ho_fatto>facevo
# Inside a word (only part of it is wrong):
#   {+gl}i{-l}   said "il", should be "gli": green "gl", red X on "l"
#   bell{o>a}    said "bello", should be "bella": red X on "o", green "a" above
#   {+x} green letters, {-x} crossed-out letters, {a>b} swap letters
# Speakers: "Speaker N" after the time gives white text a coloured border:
#   1 dark blue (you)  2 deep red  3 purple  4 orange  5 teal  6 magenta
#   no Speaker = plain white text (e.g. notes for viewers: leave IT: empty, write in EN:)
# Delete a whole block to drop a caption. Times are mm:ss.cc
"""


def fmt_time(t):
    m, s = divmod(round(t * 100) / 100, 60)
    return f"{int(m):02d}:{s:05.2f}"


_TIME = re.compile(r"^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$")


def parse_time(s, where):
    m = _TIME.match(s.strip())
    if not m:
        raise MarkupError(f"{where}: bad timestamp {s.strip()!r} (want mm:ss.cc)")
    h, mi, se = m.groups()
    if float(se) >= 60:
        raise MarkupError(f"{where}: seconds >= 60 in {s.strip()!r}")
    return int(h or 0) * 3600 + int(mi) * 60 + float(se)


def write_subs(lines, path: Path):
    out = [SUBS_HEADER]
    for l in lines:
        spk = f" Speaker {l['speaker']}" if l.get("speaker") else ""
        out.append(f"[{fmt_time(l['start'])} --> {fmt_time(l['end'])}]{spk}")
        out.append(f"IT: {format_it(l['tokens'])}")
        out.append(f"EN: {l.get('en', '')}")
        out.append("")
    path.write_text("\n".join(out))


_HEAD = re.compile(r"^\[(.+?)-->(.+?)\]\s*(.*)$")
_SPEAKER = re.compile(r"^speaker\s*(\d+)$", re.IGNORECASE)


def parse_subs(text, name="subs.txt"):
    """Parse a .subs.txt. Raises MarkupError listing every problem with line numbers."""
    lines, errors, cur = [], [], None

    def close(n):
        nonlocal cur
        if cur is None or cur.get("_broken") or cur.get("_err"):
            cur = None
            return
        where = f"{name}:{cur['_line']}"
        cur.setdefault("tokens", [])
        cur.setdefault("en", "")
        if not cur["tokens"] and not cur["en"]:
            errors.append(f"{where}: block has no text (IT: and EN: both empty)")
        else:
            del cur["_line"]
            lines.append(cur)
        cur = None

    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        where = f"{name}:{n}"
        if not s or s.startswith("#"):
            continue
        try:
            if s.startswith("["):
                close(n)
                m = _HEAD.match(s)
                if not m:
                    raise MarkupError(f"{where}: bad block header {s!r} (want [mm:ss.cc --> mm:ss.cc] Speaker N)")
                a, b = parse_time(m.group(1), where), parse_time(m.group(2), where)
                if b <= a:
                    raise MarkupError(f"{where}: end time is not after start time")
                spk = None
                if m.group(3):
                    sm = _SPEAKER.match(m.group(3).strip())
                    if not sm or int(sm.group(1)) not in SPEAKERS:
                        raise MarkupError(f"{where}: bad speaker {m.group(3).strip()!r} "
                                          f"(want Speaker 1-{len(SPEAKERS)})")
                    spk = int(sm.group(1))
                cur = {"start": a, "end": b, "speaker": spk, "_line": n}
            elif s[:3].upper() in ("IT:", "EN:"):
                if cur is not None and cur.get("_broken"):
                    continue
                if cur is None:
                    raise MarkupError(f"{where}: {s[:3]} line outside a block (missing [time --> time] header?)")
                key = "tokens" if s[:3].upper() == "IT:" else "en"
                if key in cur:
                    raise MarkupError(f"{where}: second {s[:3]} line in the same block")
                body = s[3:].strip()
                cur[key] = parse_it(body, where) if key == "tokens" else body
            else:
                raise MarkupError(f"{where}: unexpected line {s!r} (lines must start with [, IT:, EN: or #)")
        except MarkupError as e:
            errors.append(str(e))
            if s.startswith("["):
                cur = {"_broken": True}  # skip the rest of this block quietly
            elif cur is not None:
                cur["_err"] = True
    close(None)
    if errors:
        errors.sort(key=lambda e: int(re.search(r":(\d+):", e).group(1)))
        raise MarkupError("\n".join(errors))
    return lines


# --------------------------------------------------------------------------- transcribe
_NO_END = set("il lo la i gli le l' un uno una un' di a da in con su per tra fra "
               "del dello della dei degli delle al allo alla ai agli alle "
               "nel nello nella nei negli nelle e o ma che se non mi ti si ci vi "
               "ce me te se ne più".split())


def chunk_words(words, max_words=8, max_gap=0.7, max_dur=4.0, max_word=1.2):
    """Group whisper words into caption-sized chunks.

    words: [{"start", "end", "word", "seg", "spk"?}] (word keeps whisper's leading space;
    "spk" is an optional diarization speaker label).
    A chunk never crosses a whisper segment, a speaker change, a pause > max_gap or a
    sentence end.
    Longer runs are split into balanced pieces, preferring to cut after a comma.
    """
    words = [dict(w, end=min(w["end"], w["start"] + max_word)) for w in words]
    runs, cur = [], []
    for w in words:
        if cur:
            prev = cur[-1]
            if (w.get("seg") != prev.get("seg") or w.get("spk") != prev.get("spk")
                    or w["start"] - prev["end"] > max_gap
                    or prev["word"].rstrip().endswith((".", "?", "!"))):
                runs.append(cur); cur = []
        cur.append(w)
    if cur:
        runs.append(cur)

    def split(run):
        n = len(run)
        dur = run[-1]["end"] - run[0]["start"]
        k = max(-(-n // max_words), -(-dur // (max_dur * 1.6)) if n > 1 else 1)
        k = int(min(k, n))
        if k <= 1:
            return [run]
        cut = round(n / k)
        # nudge the cut to just after a comma nearby, else away from an article/preposition
        near = [cut + d for d in (0, 1, -1, 2, -2) if 0 < cut + d < n]
        commas = [c for c in near if run[c - 1]["word"].rstrip().endswith((",", ";", ":"))]
        loose = [c for c in near if run[c - 1]["word"].strip().lower() not in _NO_END]
        cut = (commas or loose or [cut])[0]
        return [run[:cut]] + split(run[cut:])

    chunks = [c for r in runs for c in split(r)]
    return [{"id": i,
             "start": round(c[0]["start"], 2),
             "end": round(max(c[-1]["end"], c[0]["start"] + 0.3), 2),  # whisper can give 0-length words
             "text": "".join(w["word"] for w in c).strip()}
            for i, c in enumerate(chunks)]


def load_audio(video: Path, sr=16000):
    """Decode audio with ffmpeg (avoids faster-whisper's PyAV dependency quirks)."""
    import numpy as np
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(video), "-vn",
         "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
        capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def transcribe(video: Path, model_name: str, out: Path, language="auto"):
    """language: "auto" detects per 30 s window and lets whisper follow switches between
    languages (e.g. English then Italian); "it"/"en" forces one language."""
    from faster_whisper import WhisperModel

    auto = language == "auto"
    print(f"[transcribe] loading whisper model '{model_name}' …")
    model = WhisperModel(model_name, device="auto", compute_type="int8")
    segments, info = model.transcribe(
        load_audio(video),
        language=None if auto else language,
        multilingual=auto,
        word_timestamps=True,
        vad_filter=True,
        condition_on_previous_text=False,
        beam_size=5,
        # Nudges whisper to keep the learner's mistakes instead of "fixing" them.
        initial_prompt=("Trascrizione letterale, parola per parola, con errori "
                        "grammaticali, esitazioni e ripetizioni così come pronunciati.")
        if language == "it" else None,
    )
    words = []
    for si, seg in enumerate(segments):
        for w in seg.words or []:
            words.append({"start": w.start, "end": w.end, "word": w.word, "seg": si})
        print(f"  {seg.start:7.1f}s  {seg.text.strip()}")
    chunks = tag_languages(chunk_words(words), language, info.language)
    out.write_text(json.dumps({"language": language, "detected": info.language,
                               "chunks": chunks, "words": words},
                              ensure_ascii=False, indent=1))
    langs = ", ".join(f"{sum(c['lang'] == l for c in chunks)} {l}" for l in ("it", "en"))
    print(f"[transcribe] {len(chunks)} chunks ({langs}) -> {out}")
    return chunks


# Words that only one of the two languages uses (no "a", "in", "i", "me", "so", "come").
_IT_ONLY = set("il lo la gli le di del della dei che e è non per un una uno sono ho hai ha "
               "questo questa queste questi quello quella ma più anche mi ti si ci con da "
               "sto molto perché poi però anche allora ciao cosa sei siamo io tu lui lei noi "
               "voi loro mio mia miei mie suo sua bene dove quando nel nella alla al".split())
_EN_ONLY = set("the an and is are you it it's this that to of my was were be let these those "
               "have has not with for what but we they he she his her i'm i've you've don't "
               "can will would there their our your from at on about because".split())


def chunk_lang(text):
    """'it', 'en' or None (can't tell) from the words of a chunk."""
    ws = [w.strip(".,;:!?…«»\"“”()").lower() for w in text.split()]
    it = sum(w in _IT_ONLY for w in ws)
    en = sum(w in _EN_ONLY for w in ws)
    return "it" if it > en else "en" if en > it else None


def tag_languages(chunks, language="auto", detected="it"):
    """Set chunk["lang"] to "it" or "en". Forced language: every chunk. Auto: by its words;
    a chunk that can't be told apart takes its neighbour's language."""
    if language != "auto":
        for c in chunks:
            c["lang"] = "it" if language == "it" else "en"
        return chunks
    guess = [chunk_lang(c["text"]) for c in chunks]
    for i, c in enumerate(chunks):
        near = [guess[j] for j in (i - 1, i + 1, i - 2, i + 2) if 0 <= j < len(chunks)]
        lang = guess[i] or next((g for g in near if g), None) or detected
        c["lang"] = "it" if lang == "it" else "en"
    return chunks


def _plain(text):
    """Text for an IT line with no corrections: drop anything that would read as markup."""
    out = []
    for w in text.replace("{", "").replace("}", "").replace(">", " ").split():
        lead, core, trail = _split_punct(w)
        out.append(lead + core.lstrip("+-") + trail if core[:1] in "+-" else w)
    return [{"t": w} for w in out if w]


def plain_lines(chunks, translations=None):
    """Captions without corrections. Each chunk's speech goes on the line of its language
    (IT: or EN:); its translation, if any, on the other line."""
    translations = translations or {}
    lines = []
    for c in chunks:
        tr = translations.get(c["id"], "")
        it, en = (c["text"], tr) if c["lang"] == "it" else (tr, c["text"])
        tokens = _plain(it)
        lines.append({"start": c["start"], "end": c["end"], "speaker": 1 if tokens else None,
                      "tokens": tokens, "en": en})
    return lines


# --------------------------------------------------------------------------- translate (local)
TRANSLATE_PROMPT = """You are subtitling a social-media video for viewers who speak only English or \
only Italian. The speaker switches between English and Italian, and may speak either one \
non-natively, with mistakes.

Below are the caption lines (JSON), in order, each with its spoken language. Translate EVERY \
line into the other language (it -> English, en -> Italian).
- Lines are fragments of longer sentences: read the surrounding lines for the meaning, but \
translate only what is in each line, so each translation fits its own caption.
- Translate what the speaker meant, naturally and concisely, as a subtitle. Don't copy their \
mistakes into the translation, don't add anything.
- Keep names as they are.
{context}
Return ONLY a JSON array of {{"id": same id, "tr": translation}}, one per line, same order. \
No commentary, no code fences.

Lines:
{lines}"""


def translate_local(chunks, model_name, batch=30, context=4):
    """Translate every chunk into the other language with a local LLM (mlx-lm, Apple Silicon).
    Returns {chunk id: translation}."""
    try:
        from mlx_lm import generate, load
        from mlx_lm.sample_utils import make_sampler
    except ImportError:
        raise SystemExit("Translating needs mlx-lm (pip install mlx-lm), "
                         "or use --no-translate / --corrections")
    print(f"[translate] loading {model_name} … (first run downloads it)")
    model, tok = load(model_name)
    sampler = make_sampler(temp=0.0)

    def ask(items, before, after):
        ctx = ""
        if before or after:
            ctx = ("- For context only (do not translate): "
                   + (f"before these lines: {' '.join(before)!r}. " if before else "")
                   + (f"after them: {' '.join(after)!r}." if after else "") + "\n")
        prompt = TRANSLATE_PROMPT.format(context=ctx, lines=json.dumps(
            [{"id": c["id"], "lang": c["lang"], "text": c["text"]} for c in items],
            ensure_ascii=False, indent=0))
        msgs = [{"role": "user", "content": prompt}]
        try:  # Qwen-style models: no thinking block
            p = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False,
                                        enable_thinking=False)
        except TypeError:
            p = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
        out = generate(model, tok, prompt=p, sampler=sampler,
                       max_tokens=60 * len(items) + 200)
        try:
            return {r["id"]: str(r.get("tr", "")).strip() for r in parse_json_array(out)
                    if isinstance(r, dict) and "id" in r}
        except (ValueError, json.JSONDecodeError):
            return {}

    texts = [c["text"] for c in chunks]
    result = {}
    for s in range(0, len(chunks), batch):
        items = chunks[s:s + batch]
        got = ask(items, texts[max(0, s - context):s], texts[s + batch:s + batch + context])
        missing = [c for c in items if not got.get(c["id"])]
        for c in missing:  # retry one line at a time, with its neighbours as context
            i = c["id"]
            got.update(ask([c], texts[max(0, i - context):i], texts[i + 1:i + 1 + context]))
        result.update(got)
        print(f"  {min(s + batch, len(chunks))}/{len(chunks)} lines")
    for c in chunks:
        if not result.get(c["id"]):
            print(f"  warning: no translation for chunk {c['id']}: {c['text']!r}")
    return result


# --------------------------------------------------------------------------- correct
PROMPT = """You are an Italian teacher making subtitles for a learner's video.
Below is a verbatim transcription (JSON) of the learner speaking Italian, split into
caption chunks. It may contain the learner's grammar/vocabulary mistakes (keep those
visible!) and occasionally speech-recognition errors (silently fix those).

For EVERY chunk, return {"id": same id, "it": marked-up Italian, "en": English}.

"it" is the learner's words in order, with this markup for real mistakes only
(grammar, gender/article, conjugation, prepositions, wrong word):
  +word        a word the learner left out, inserted where it belongs
  wrong>fix    the learner said "wrong" but should have said "fix"
  -word        a word the learner should not have said
  Use _ for spaces inside one mark: +a_me   ho_fatto>facevo
When only PART of a word is wrong (a wrong ending, an article like il/gli, a
missing or wrong letter), mark just those letters inside the word:
  {+x}         letters to add (green)      {-x}  letters to cross out
  {a>b}        letters said "a" that should be "b"
  e.g. said "il" for "gli" -> {+gl}i{-l}     said "bello" for "bella" -> bell{o>a}
       said "parlo" for "parla" -> parl{o>a}  said "lo" for "il" -> lo>il
  Only do this when most of the word stays; otherwise mark the whole word.
Keep punctuation outside marks (lo>il, not lo,>il,). Don't restyle
correct-but-informal speech. Drop filler sounds (ehm, uhm) and false starts.
"en": a natural English translation of the corrected sentence.

ENGLISH_RULE
Return ONLY a JSON array, no commentary, no code fences.

Chunks:
"""


PROMPT_PARTS = """You are an Italian teacher making subtitles for a beginner's video.
Below is a verbatim transcription (JSON) of the learner speaking Italian, split into
caption chunks. It may contain the learner's mistakes and occasionally
speech-recognition errors (silently fix those).

For EVERY chunk, return {"id": same id, "it": marked-up Italian, "en": English}.

"it" is the learner's words in order, exactly as said. The learner is a beginner,
so do NOT correct whole sentences, missing words, extra words or wrong word
choices: leave all of those as said. Mark ONLY mistakes inside a word where most
of the word stays: a wrong verb ending or form, a wrong gender/number ending,
a wrong article form, a missing or wrong letter. Mark just those letters:
  {+x}         letters to add (green)      {-x}  letters to cross out
  {a>b}        letters said "a" that should be "b"
  e.g. said "il" for "gli" -> {+gl}i{-l}     said "bello" for "bella" -> bell{o>a}
       said "parlo" for "parla" -> parl{o>a}  said "puoi" for "può" -> pu{oi>ò}
  Never put a whole word inside a mark. If fixing it would replace the whole
  word (e.g. "lo" for "il", "sono" for "ho"), leave it unmarked.
Keep punctuation outside marks. Don't restyle correct-but-informal speech.
Drop filler sounds (ehm, uhm) and false starts.
"en": a natural English translation of what the learner meant.

ENGLISH_RULE
Return ONLY a JSON array, no commentary, no code fences.

Chunks:
"""


ENGLISH_RULE = """\
Each chunk has "lang", the language it was spoken in. Chunks with "lang": "en" are
English: don't mark them. For those, "en" is the English as said (fix only
speech-recognition errors) and "it" is a natural Italian translation (no markup)."""


def build_prompt(chunks, full=False):
    payload = json.dumps([{"id": c["id"], "lang": c.get("lang", "it"), "text": c["text"]}
                          for c in chunks], ensure_ascii=False, indent=0)
    return (PROMPT if full else PROMPT_PARTS).replace("ENGLISH_RULE", ENGLISH_RULE) + payload


def only_part_word_marks(tokens):
    """Drop whole-word marks, keeping the learner's words as said.

    +word (missing) is removed, -word stays as plain text, wrong>fix keeps "wrong".
    A token is kept marked only if some unmarked letters remain in it.
    """
    out = []
    for tok in tokens:
        parts = token_parts(tok)
        has_plain_letters = any(not is_marked(p) and _HAS_WORD.search(p["t"]) for p in parts)
        if has_plain_letters or not any(is_marked(p) for p in parts):
            out.append(tok)
            continue
        said = "".join(p["t"] for p in parts if p.get("kind") != "added")
        if _HAS_WORD.search(said):
            out.append({"t": said})
            continue
        # only punctuation left (e.g. "+va."): keep trailing punctuation on the previous word
        trail = said.lstrip(LEAD_PUNCT)
        if trail and out:
            prev = out[-1]
            if "parts" in prev:
                prev["parts"].append({"t": trail})
            elif not is_marked(prev):
                prev["t"] += trail
            else:
                out[-1] = {"parts": [prev, {"t": trail}]}
    return out


def call_claude(prompt: str, model: str) -> str:
    key = os.environ["ANTHROPIC_API_KEY"]
    body = json.dumps({
        "model": model,
        "max_tokens": 32000,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.loads(r.read())
    return "".join(b.get("text", "") for b in data["content"])


def parse_json_array(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("["), text.rfind("]")
    return json.loads(text[start:end + 1])


def merge_corrections(chunks, corrected, full=False, translate=True):
    """Combine transcript chunks with Claude's reply. Bad markup falls back to the raw text.
    English chunks get no marks; translate=False drops the line in the other language."""
    by_id = {c["id"]: c for c in corrected}
    lines = []
    for ch in chunks:
        c = by_id.get(ch["id"])
        if ch.get("lang", "it") == "en":
            if c is None:
                print(f"  warning: chunk {ch['id']} missing from reply; keeping raw text")
            tokens = _plain((c or {}).get("it", "")) if translate else []
            lines.append({"start": ch["start"], "end": ch["end"],
                          "speaker": 1 if tokens else None, "tokens": tokens,
                          "en": (c or {}).get("en") or ch["text"]})
            continue
        tokens = None
        if c and c.get("it"):
            try:
                tokens = parse_it(c["it"], f"chunk {ch['id']}")
                if not full:
                    tokens = only_part_word_marks(tokens)
            except MarkupError as e:
                print(f"  warning: {e}; keeping raw text")
        if tokens is None:
            if c is None:
                print(f"  warning: chunk {ch['id']} missing from reply; keeping raw text")
            tokens = [{"t": w} for w in ch["text"].split()]
        lines.append({"start": ch["start"], "end": ch["end"], "speaker": 1,
                      "tokens": tokens, "en": (c or {}).get("en", "") if translate else ""})
    return lines


# --------------------------------------------------------------------------- render
def probe(video: Path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_side_data=rotation:stream_tags=rotate",
         "-show_entries", "format=duration", "-of", "json", str(video)],
        capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    s = d["streams"][0]
    w, h = s["width"], s["height"]
    rot = 0
    for sd in s.get("side_data_list", []) or []:
        rot = int(sd.get("rotation", 0) or 0)
    rot = rot or int((s.get("tags") or {}).get("rotate", 0) or 0)
    if abs(rot) % 180 == 90:
        w, h = h, w
    return w, h, float(d["format"]["duration"])


class Renderer:
    """Draws one caption (IT line(s) above EN line(s)) as a transparent W x H PNG.

    colors: {speaker key: RGBA} border colours; keys may be ints (CLI) or strings (web,
            e.g. "A"). Missing keys fall back to SPEAKERS; unknown speakers get the plain
            dark outline.
    show_it / show_en: False hides that line entirely (both hidden -> blank image).
    scale / y / bottom: text size and position (see burn.py --size/--y/--bottom).
    """

    def __init__(self, W, H, font_path, scale=1.0, y=None, bottom=2.0,
                 colors=None, show_it=True, show_en=True):
        from PIL import ImageFont
        self.W, self.H, self.y, self.bottom = W, H, y, bottom
        self.colors = {**SPEAKERS, **(colors or {})}
        self.show_it, self.show_en = show_it, show_en
        base = W * 0.066 * scale
        self.it = ImageFont.truetype(str(font_path), int(base))
        self.en = ImageFont.truetype(str(font_path), int(base * 0.95))
        self.fx = ImageFont.truetype(str(font_path), int(base * 0.85))
        self.base = base
        self.maxw = W * 0.88

    def _layout_token(self, tok):
        """-> (width, [(part, x_offset, slot_width)])."""
        parts = token_parts(tok)
        whole = len(parts) == 1
        out, x = [], 0.0
        for p in parts:
            pw = self.it.getlength(p["t"])
            if p.get("kind") in ("wrong", "extra"):
                # room for the X: a full-size X on whole words, a smaller one inside words
                pw = max(pw, self.base * (0.9 if whole else 0.62))
            out.append((p, x, pw))
            x += pw
        return x, out

    def _wrap_tokens(self, tokens):
        sp = self.it.getlength(" ")
        rows, cur, curw = [], [], 0
        for t in tokens:
            tw, lay = self._layout_token(t)  # fix words may overhang neighbours
            add = tw + (sp if cur else 0)
            if cur and curw + add > self.maxw:
                rows.append(cur); cur, curw = [], 0; add = tw
            cur.append((t, tw, lay)); curw += add
        if cur:
            rows.append(cur)
        return rows

    def _wrap_text(self, text, font):
        rows, cur = [], ""
        for w in text.split():
            cand = (cur + " " + w).strip()
            if cur and font.getlength(cand) > self.maxw:
                rows.append(cur); cur = w
            else:
                cur = cand
        if cur:
            rows.append(cur)
        return rows

    def render(self, line, out_path):
        from PIL import Image, ImageDraw, ImageFilter
        W, H, b = self.W, self.H, self.base
        it_rows = self._wrap_tokens(line["tokens"]) if self.show_it else []
        en_rows = self._wrap_text(line.get("en", ""), self.en) if self.show_en else []
        if not it_rows and not en_rows:
            Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(out_path)
            return

        row_h, fix_h, en_h = b * 1.25, b * 1.05, b * 1.2
        gap = b * 0.55

        def has_fix(r):
            return any(p.get("fix") for _, _, lay in r for p, _, _ in lay)

        heights = [(fix_h if has_fix(r) else 0) + row_h for r in it_rows]
        if not it_rows:
            gap = 0
        total = sum(heights) + (gap + en_h * len(en_rows) if en_rows else 0)
        if self.y is None:  # bottom of the block sits `bottom` line heights above the frame edge
            top = H - self.bottom * row_h - total
        else:
            top = H * self.y - total / 2

        ops = []  # text ops drawn twice (shadow + main), then X ops on top
        sp = self.it.getlength(" ")
        yy = top
        for r, rh in zip(it_rows, heights):
            base_y = yy + (rh - row_h) + b * 0.95
            roww = sum(w for _, w, _ in r) + sp * (len(r) - 1)
            x = (W - roww) / 2
            for _, tw, lay in r:
                whole = len(lay) == 1
                for p, px, pw in lay:
                    kind = p.get("kind", "ok")
                    sx = x + px
                    tx = sx + (pw - self.it.getlength(p["t"])) / 2
                    col = GREEN if kind == "added" else WHITE
                    ops.append(("text", (tx, base_y), p["t"], self.it, col))
                    if kind in ("wrong", "extra"):
                        l, tp, rr, bt = self.it.getbbox(p["t"], anchor="ls")
                        cx = tx + (l + rr) / 2
                        cy = base_y + (tp + bt) / 2
                        if whole:
                            hx = max((rr - l) / 2 + b * 0.05, (bt - tp) * 0.5)
                            hy = (bt - tp) * 0.6
                        else:  # roughly square X, so a tall letter like "l" doesn't read as "X"
                            hx = max((rr - l) / 2, pw / 2 - b * 0.02)
                            hy = min((bt - tp) * 0.6, hx * 1.1)
                        ops.append(("x", cx, cy, hx, hy, whole))
                        if kind == "wrong" and p.get("fix"):
                            fx = sx + (pw - self.fx.getlength(p["fix"])) / 2
                            ops.append(("text", (fx, base_y - b * 1.15), p["fix"], self.fx, GREEN))
                x += tw + sp
            yy += rh
        if en_rows:
            yy += gap
            for row in en_rows:
                x = (W - self.en.getlength(row)) / 2
                ops.append(("text", (x, yy + b * 0.95), row, self.en, WHITE))
                yy += en_h

        # shadow pass (soft, like the reference style)
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        off = b * 0.05
        for op in ops:
            if op[0] == "text":
                (x, y), s, f = op[1], op[2], op[3]
                sd.text((x + off, y + off), s, font=f, fill=(0, 0, 0, 200), anchor="ls")
        shadow = shadow.filter(ImageFilter.GaussianBlur(b * 0.12))

        img = shadow
        d = ImageDraw.Draw(img)
        sw = max(1, int(b * 0.03))
        spk_col = self.colors.get(line.get("speaker"))  # None -> plain dark outline
        spk_w = max(2, round(b * 0.06))  # ~4 px at 1080 wide
        for op in ops:
            if op[0] == "text":
                (x, y), s, f, col = op[1], op[2], op[3], op[4]
                if col == WHITE and spk_col:  # white text gets the speaker's border, green keeps the dark one
                    d.text((x, y), s, font=f, fill=col, anchor="ls",
                           stroke_width=spk_w, stroke_fill=spk_col)
                else:
                    d.text((x, y), s, font=f, fill=col, anchor="ls",
                           stroke_width=sw, stroke_fill=OUTLINE)
        for op in ops:
            if op[0] == "x":
                _, cx, cy, hx, hy, whole = op
                k = 1.0 if whole else 0.75  # thinner strokes for letter-level X
                lw = max(3, int(b * 0.12 * k))
                strokes = ((cx - hx, cy - hy, cx + hx, cy + hy),
                           (cx - hx, cy + hy, cx + hx, cy - hy))
                for s in strokes:
                    d.line(s, fill=WHITE, width=lw + max(3, int(b * 0.07 * k)))
                for s in strokes:
                    d.line(s, fill=RED, width=lw)
        img.save(out_path)


def build_timeline(lines, duration, min_dur=1.2, hold=0.5):
    """Return [(start, end, line_index)] without overlaps."""
    lines = sorted(enumerate(lines), key=lambda x: x[1]["start"])
    spans = []
    for k, (i, l) in enumerate(lines):
        s = max(0.0, l["start"])
        e = max(l["end"] + hold, s + min_dur)
        if k + 1 < len(lines):
            e = min(e, lines[k + 1][1]["start"])
        e = min(e, duration)
        if spans and s < spans[-1][1]:
            s = spans[-1][1]
        if e > s + 0.05:
            spans.append((s, e, i))
    return spans


def overlay_graph(vf_pre=None, main="[0:v]", caps="[1:v]"):
    """filter_complex that overlays the caption stream `caps` on `main` -> [v] (yuv420p).

    vf_pre: optional filter chain applied to the main video before the overlay (e.g.
    crop/scale/pad for framing); its output size must match the caption PNGs.
    """
    src, pre = main, ""
    if vf_pre:
        pre, src = f"{main}{vf_pre}[b];", "[b]"
    return (f"{pre}{caps}format=rgba[s];{src}[s]overlay=0:0:eof_action=repeat:format=auto,"
            "format=yuv420p[v]")


def encode_cmd(video, concat_list, out, encoder="x264", preview=None, vf_pre=None, *,
               in_args=(), venc=None, aenc=None, fps_mode="vfr", out_args=()):
    """ffmpeg argv that overlays the caption PNG sequence (an ffconcat list) on the video.

    vf_pre: see overlay_graph(). Keyword hooks (the web app's encoding profile; the
    defaults keep the CLI argv unchanged): in_args go before the video's -i; venc / aenc
    replace the video / audio encoder args; out_args go just before the output path.
    """
    if venc is None:
        if encoder == "videotoolbox":
            venc = ["-c:v", "h264_videotoolbox", "-b:v", "12M"]
        else:
            venc = ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast"]
    if aenc is None:
        aenc = ["-c:a", "aac", "-b:a", "192k"]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-stats", "-y",
           *in_args, "-i", str(video), "-f", "concat", "-safe", "0", "-i", str(concat_list),
           "-filter_complex", overlay_graph(vf_pre),
           "-map", "[v]", "-map", "0:a?", *venc, *aenc,
           "-fps_mode", fps_mode, "-map_metadata", "-1", "-movflags", "+faststart"]
    if preview:
        cmd += ["-t", str(preview)]
    cmd += [*out_args, str(out)]
    return cmd


def caption_track(lines, rend: Renderer, duration, tmp: Path, preview=None):
    """Draw each caption once (PNG) into `tmp` and write an ffconcat list that shows them
    at their timeline spans (blank in between). Returns (list path, captions drawn)."""
    from PIL import Image
    W, H = rend.W, rend.H
    spans = build_timeline(lines, duration)
    blank = tmp / "blank.png"
    Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(blank)
    entries, t = [], 0.0
    for n, (s, e, i) in enumerate(spans):
        if preview and s >= preview:
            break
        if s > t:
            entries.append((blank, s - t))
        png = tmp / f"l{n:05d}.png"
        rend.render(lines[i], png)
        entries.append((png, e - s))
        t = e
    entries.append((blank, max(0.1, duration - t)))
    lst = tmp / "list.txt"
    with lst.open("w") as fh:
        fh.write("ffconcat version 1.0\n")
        for f, d in entries:
            fh.write(f"file '{f}'\nduration {d:.3f}\n")
        fh.write(f"file '{blank}'\n")
    return lst, sum(1 for f, _ in entries if f != blank)


def burn(video: Path, lines, out: Path, rend: Renderer, duration, encoder="x264", preview=None):
    import tempfile

    with tempfile.TemporaryDirectory(prefix="itsubs_") as tmp:
        lst, n = caption_track(lines, rend, duration, Path(tmp), preview)
        print(f"[burn] {n} captions drawn, encoding …")
        subprocess.run(encode_cmd(video, lst, out, encoder, preview), check=True)
    print(f"[burn] -> {out}")


def stills(video: Path, lines, outdir: Path, rend: Renderer, count=6):
    """Render a few captions over real frames, for a quick look without encoding."""
    from PIL import Image
    outdir.mkdir(exist_ok=True)
    marked = [i for i, l in enumerate(lines)
              if any(is_marked(p) for t in l["tokens"] for p in token_parts(t))]
    # prefer lines with sub-word marks, then other marked lines, then anything
    sub = [i for i in marked if any("parts" in t and any(is_marked(p) for p in t["parts"])
                                    for t in lines[i]["tokens"])]
    idx = list(dict.fromkeys(sub + marked))[:count] or list(range(min(count, len(lines))))
    for i in idx:
        l = lines[i]
        t = (l["start"] + l["end"]) / 2
        frame = outdir / f"frame_{i:04d}.png"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video),
                        "-frames:v", "1", str(frame)], check=True)
        cap = outdir / f"cap_{i:04d}.png"
        rend.render(l, cap)
        bg = Image.open(frame).convert("RGBA").resize((rend.W, rend.H))
        bg.alpha_composite(Image.open(cap))
        bg.convert("RGB").save(outdir / f"still_{i:04d}.jpg", quality=88)
        frame.unlink(); cap.unlink()
    print(f"[stills] {len(idx)} stills -> {outdir}")
