import { describe, expect, it } from 'vitest';
import { countsWholeFeed, FEED_SEGMENTS, readFeedFilters, showFeedFilters, updateFeedFilter } from './feedFilters';

describe('feed switch while the feed is small', () => {
  it('has at most five segments and keeps friends reachable', () => {
    expect(FEED_SEGMENTS.length + 1).toBeLessThanOrEqual(5); // + «Новости»
    expect(FEED_SEGMENTS.map((s) => s.key)).toEqual(['recommended', 'new', 'friends']);
  });

  it('shows search and topics only from 100 markets', () => {
    expect(showFeedFilters(null)).toBe(false);
    expect(showFeedFilters(4)).toBe(false);
    expect(showFeedFilters(99)).toBe(false);
    expect(showFeedFilters(100)).toBe(true);
  });

  it('takes the feed size only from sorts that list the whole feed', () => {
    for (const sort of ['recommended', 'hot', 'new', 'soon'] as const) expect(countsWholeFeed(sort)).toBe(true);
    expect(countsWholeFeed('friends')).toBe(false);
    expect(countsWholeFeed('archive')).toBe(false);
  });
});

describe('feed history filters', () => {
  it('restores New, category and search from the previous history URL', () => {
    let params = new URLSearchParams();
    params = updateFeedFilter(params, 'sort', 'new');
    params = updateFeedFilter(params, 'category', 'tech');
    params = updateFeedFilter(params, 'q', 'Новый релиз');
    const previousUrl = `/app/?${params}`;
    expect(readFeedFilters(new URL(previousUrl, 'https://example.test').searchParams)).toEqual({
      sort: 'new', category: 'tech', query: 'Новый релиз',
    });
  });

  it('changing one filter preserves the others and does not mutate history parameters', () => {
    const original = new URLSearchParams('sort=hot&category=games&q=финал');
    const next = updateFeedFilter(original, 'category', '');
    expect(readFeedFilters(next)).toEqual({ sort: 'hot', category: '', query: 'финал' });
    expect(original.get('category')).toBe('games');
  });

  it('uses For You only for a new feed or an unknown sort', () => {
    expect(readFeedFilters(new URLSearchParams()).sort).toBe('recommended');
    expect(readFeedFilters(new URLSearchParams('sort=unknown')).sort).toBe('recommended');
    for (const sort of ['hot', 'new', 'soon', 'friends', 'archive']) {
      expect(readFeedFilters(new URLSearchParams(`sort=${sort}`)).sort).toBe(sort);
    }
    expect(updateFeedFilter(new URLSearchParams('sort=new'), 'sort', 'recommended').has('sort')).toBe(false);
  });
});
