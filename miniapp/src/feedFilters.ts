import type { MarketSort } from './api';

const SORTS: MarketSort[] = ['recommended', 'hot', 'new', 'soon', 'friends', 'archive'];

/**
 * The feed's switch (docs/spec.md, E2): few segments while the feed is small. «Горячие» and «Скоро итог»
 * still open from old links; «Архив» is a link at the end of the list; «Новости» is a link next to them.
 */
export const FEED_SEGMENTS: { key: MarketSort; label: string }[] = [
  { key: 'recommended', label: 'Для тебя' },
  { key: 'new', label: 'Новые' },
  { key: 'friends', label: 'Друзья' },
];

/** Search and topics come back once the feed holds this many markets: below it they filter nothing. */
export const FEED_FILTERS_FROM = 100;

export const showFeedFilters = (total: number | null) => total !== null && total >= FEED_FILTERS_FROM;

/** Sorts that list the whole open feed, so their total is the size of the feed. */
export const countsWholeFeed = (sort: MarketSort) => sort !== 'friends' && sort !== 'archive';

export function readFeedFilters(params: URLSearchParams) {
  const value = params.get('sort') as MarketSort;
  return {
    sort: SORTS.includes(value) ? value : 'recommended' as MarketSort,
    category: params.get('category') ?? '',
    query: params.get('q') ?? '',
  };
}

export function updateFeedFilter(params: URLSearchParams, key: 'sort' | 'category' | 'q', value: string) {
  const next = new URLSearchParams(params);
  if (!value || (key === 'sort' && value === 'recommended')) next.delete(key);
  else next.set(key, value);
  return next;
}
