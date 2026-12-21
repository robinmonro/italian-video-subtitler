import { describe, expect, it } from 'vitest';
import cases from '../../../tests/fixtures/markup_cases.json';
import { MarkupError, formatIt, parseIt, renderTokens, validateIt, type Token } from './markup';

interface Case {
  input: string;
  tokens?: Token[];
  formatted?: string;
  error?: string;
}

const WHERE = 'line 1';

describe('markup matches subtitler_core (tests/fixtures/markup_cases.json)', () => {
  it('has the shared cases', () => {
    expect((cases as Case[]).length).toBeGreaterThanOrEqual(40);
  });

  for (const c of cases as Case[]) {
    it(JSON.stringify(c.input), () => {
      if (c.error !== undefined) {
        expect(() => parseIt(c.input, WHERE)).toThrow(MarkupError);
        expect(() => parseIt(c.input, WHERE)).toThrow(c.error);
        expect(validateIt(c.input, WHERE)).toBe(c.error);
      } else {
        const tokens = parseIt(c.input, WHERE);
        expect(tokens).toEqual(c.tokens);
        expect(formatIt(tokens)).toBe(c.formatted);
        expect(parseIt(formatIt(tokens))).toEqual(tokens);
        expect(validateIt(c.input)).toBeNull();
      }
    });
  }
});

describe('renderTokens', () => {
  it('gives one segment list per word, with kinds and fixes', () => {
    expect(renderTokens(parseIt('ho {+gl}i bell{o>a} -ehm'))).toEqual([
      [{ text: 'ho', kind: 'ok' }],
      [
        { text: 'gl', kind: 'added' },
        { text: 'i', kind: 'ok' },
      ],
      [
        { text: 'bell', kind: 'ok' },
        { text: 'o', kind: 'wrong', fix: 'a' },
      ],
      [{ text: 'ehm', kind: 'extra' }],
    ]);
  });

  it('keeps punctuation around a whole-word mark plain', () => {
    expect(renderTokens(parseIt('«+va.»'))).toEqual([
      [
        { text: '«', kind: 'ok' },
        { text: 'va', kind: 'added' },
        { text: '.»', kind: 'ok' },
      ],
    ]);
  });
});
