import { describe, expect, it } from 'vitest';
import { contestLeft } from './contest';
import { filtersFromParams, formatRatingValue } from './rating';

const END = '2026-12-20T23:59:59+03:00';
const at = (iso: string) => Date.parse(iso);

describe('contestLeft', () => {
  it('counts days and hours', () => {
    expect(contestLeft(END, at('2026-12-18T16:30:00+03:00'))).toBe('2 дня 7 часов');
    expect(contestLeft(END, at('2026-12-19T23:59:59+03:00'))).toBe('1 день');
  });

  it('counts hours and minutes on the last day', () => {
    expect(contestLeft(END, at('2026-12-20T18:47:59+03:00'))).toBe('5 часов 12 минут');
    expect(contestLeft(END, at('2026-12-20T21:59:59+03:00'))).toBe('2 часа');
    expect(contestLeft(END, at('2026-12-20T23:59:30+03:00'))).toBe('1 минута');
  });

  it('is null after the end and for a broken date', () => {
    expect(contestLeft(END, at(END))).toBeNull();
    expect(contestLeft('nope', 0)).toBeNull();
  });
});

describe('invites in the rating', () => {
  it('shows counted friends as a whole number', () => {
    expect(formatRatingValue('3', 'invites')).toBe('3');
  });

  it('takes filters from the banner link and ignores junk', () => {
    const base = { scope: 'all', by: 'profit', period: 'all' } as const;
    expect(filtersFromParams(new URLSearchParams('by=invites&period=week'), base)).toEqual({
      scope: 'all',
      by: 'invites',
      period: 'week',
    });
    expect(filtersFromParams(new URLSearchParams('by=money&scope=x'), base)).toEqual(base);
  });
});
