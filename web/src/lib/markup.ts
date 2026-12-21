// TypeScript port of the learner-correction markup in subtitler_core.py
// (parse_it / format_it). Token shapes and error messages match the Python
// exactly; tests/fixtures/markup_cases.json is the shared reference.
//
//   whole word:  +word   -word   wrong>fix      (_ = space inside a mark: +a_me)
//   part word:   {+gl}i{-l}   bell{o>a}

export type MarkKind = 'added' | 'extra' | 'wrong';

export interface Part {
  t: string;
  kind?: MarkKind;
  fix?: string;
}

export interface PartsToken {
  parts: Part[];
}

export type Token = Part | PartsToken;

export class MarkupError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'MarkupError';
  }
}

export const LEAD_PUNCT = '«"“\'¿¡([';
export const TRAIL_PUNCT = '.,;:!?…»"”)]';
// Python's Unicode \w: letters, numbers, underscore.
const HAS_WORD = /[\p{L}\p{N}_]/u;

const unspace = (s: string): string => s.replaceAll('_', ' ');
const respace = (s: string): string => s.replaceAll(' ', '_');

/** Python repr() of a str, as used in the Python error messages. */
function pyRepr(s: string): string {
  const q = s.includes("'") && !s.includes('"') ? '"' : "'";
  let out = '';
  for (const ch of s) {
    if (ch === '\\') out += '\\\\';
    else if (ch === q) out += '\\' + q;
    else if (ch === '\n') out += '\\n';
    else if (ch === '\r') out += '\\r';
    else if (ch === '\t') out += '\\t';
    else if (/[\p{Cc}]/u.test(ch)) {
      const c = ch.codePointAt(0)!;
      out += '\\x' + c.toString(16).padStart(2, '0');
    } else out += ch;
  }
  return q + out + q;
}

/** Split once on `sep`, like Python's str.split(sep, 1). */
function split1(s: string, sep: string): [string, string] {
  const i = s.indexOf(sep);
  return [s.slice(0, i), s.slice(i + sep.length)];
}

function parseMark(body: string, where: string): Part {
  if (body.startsWith('+') && body.length > 1) return { t: unspace(body.slice(1)), kind: 'added' };
  if (body.startsWith('-') && body.length > 1) return { t: unspace(body.slice(1)), kind: 'extra' };
  if (body.includes('>')) {
    const [a, b] = split1(body, '>');
    if (a && b && !b.includes('>')) return { t: unspace(a), kind: 'wrong', fix: unspace(b) };
  }
  throw new MarkupError(`${where}: bad mark {${body}} (use {+x}, {-x} or {a>b})`);
}

function parseBraced(word: string, where: string): Part[] {
  const parts: Part[] = [];
  let i = 0;
  while (i < word.length) {
    const j = word.indexOf('{', i);
    let k = word.indexOf('}', i);
    if (k !== -1 && (j === -1 || k < j)) {
      throw new MarkupError(`${where}: '}' without '{' in ${pyRepr(word)}`);
    }
    if (j === -1) {
      parts.push({ t: word.slice(i) });
      break;
    }
    if (j > i) parts.push({ t: word.slice(i, j) });
    k = word.indexOf('}', j);
    if (k === -1) throw new MarkupError(`${where}: unclosed '{' in ${pyRepr(word)}`);
    if (word.slice(j + 1, k).includes('{')) {
      throw new MarkupError(`${where}: nested '{' in ${pyRepr(word)}`);
    }
    parts.push(parseMark(word.slice(j + 1, k), where));
    i = k + 1;
  }
  return parts;
}

function splitPunct(word: string): [string, string, string] {
  let a = 0;
  while (a < word.length && LEAD_PUNCT.includes(word[a])) a++;
  let b = word.length;
  while (b > a && TRAIL_PUNCT.includes(word[b - 1])) b--;
  return [word.slice(0, a), word.slice(a, b), word.slice(b)];
}

/** +word / -word / a>b, with surrounding punctuation kept plain. null if not markup. */
function parseWhole(word: string): Part[] | null {
  const [lead, core, trail] = splitPunct(word);
  let part: Part | null = null;
  const c0 = core.slice(0, 1);
  if ((c0 === '+' || c0 === '-') && HAS_WORD.test(core.slice(1))) {
    part = { t: unspace(core.slice(1)), kind: c0 === '+' ? 'added' : 'extra' };
  } else if (core.includes('>')) {
    const [a, b] = split1(core, '>');
    if (HAS_WORD.test(a) && HAS_WORD.test(b) && !b.includes('>')) {
      part = { t: unspace(a), kind: 'wrong', fix: unspace(b) };
    }
  }
  if (part === null) return null;
  return [...(lead ? [{ t: lead }] : []), part, ...(trail ? [{ t: trail }] : [])];
}

export function parseToken(word: string, where = '?'): Token {
  const parts =
    word.includes('{') || word.includes('}') ? parseBraced(word, where) : (parseWhole(word) ?? [{ t: word }]);
  return parts.length === 1 ? parts[0] : { parts };
}

/** Python str.split() with no argument: split on whitespace runs, drop empties. */
function pySplit(text: string): string[] {
  return text.split(/\s+/u).filter((w) => w !== '');
}

export function parseIt(text: string, where = '?'): Token[] {
  return pySplit(text).map((w) => parseToken(w, where));
}

export function tokenParts(tok: Token): Part[] {
  return 'parts' in tok && tok.parts.length ? tok.parts : [tok as Part];
}

export function isMarked(part: Part): boolean {
  return (part.kind ?? 'ok') !== 'ok';
}

function fmtMark(p: Part): string {
  if (p.kind === 'added') return '+' + respace(p.t);
  if (p.kind === 'extra') return '-' + respace(p.t);
  if (p.kind === 'wrong') return respace(p.t) + '>' + respace(p.fix ?? '');
  return p.t;
}

const allIn = (s: string, set: string): boolean => [...s].every((c) => set.includes(c));

export function formatToken(tok: Token): string {
  const parts = tokenParts(tok);
  const marked = parts.flatMap((p, i) => (isMarked(p) ? [i] : []));
  if (!marked.length) return parts.map((p) => p.t).join('');
  // one mark with only punctuation around it -> whole-word form
  if (marked.length === 1) {
    const m = marked[0];
    const before = parts.slice(0, m).map((p) => p.t).join('');
    const after = parts.slice(m + 1).map((p) => p.t).join('');
    if (allIn(before, LEAD_PUNCT) && allIn(after, TRAIL_PUNCT)) return before + fmtMark(parts[m]) + after;
  }
  return parts.map((p) => (isMarked(p) ? '{' + fmtMark(p) + '}' : p.t)).join('');
}

export function formatIt(tokens: Token[]): string {
  return tokens.map(formatToken).join(' ');
}

/** Error message for malformed markup, or null if `text` parses. */
export function validateIt(text: string, where = '?'): string | null {
  try {
    parseIt(text, where);
    return null;
  } catch (e) {
    if (e instanceof MarkupError) return e.message;
    throw e;
  }
}

// ------------------------------------------------------------------ overlay

/** One run of text in a caption word. `kind` 'ok' is plain (white). */
export interface Segment {
  text: string;
  kind: 'ok' | MarkKind;
  /** For kind 'wrong': the correction, drawn above in green. */
  fix?: string;
}

/**
 * Overlay data for a parsed IT line: one array of segments per word (words are
 * separated by a space). Components create text nodes from `text`/`fix`; no HTML.
 * As in the burn: added → green, wrong → red strike + green fix above,
 * extra → red strike.
 */
export function renderTokens(tokens: Token[]): Segment[][] {
  return tokens.map((tok) =>
    tokenParts(tok).map((p): Segment => {
      const kind = p.kind ?? 'ok';
      return kind === 'wrong' ? { text: p.t, kind, fix: p.fix ?? '' } : { text: p.t, kind };
    }),
  );
}

