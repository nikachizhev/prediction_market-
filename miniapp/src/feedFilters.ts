import type { MarketScope, MarketSort } from './api';

const SORTS: MarketSort[] = ['recommended', 'hot', 'new', 'soon'];

export function readFeedFilters(params: URLSearchParams) {
  const value = params.get('sort') as MarketSort;
  const scope: MarketScope = params.get('scope') === 'chats' ? 'chats' : 'public';
  return {
    scope,
    sort: scope === 'chats' ? 'new' as MarketSort : SORTS.includes(value) ? value : 'recommended' as MarketSort,
    category: scope === 'chats' ? '' : params.get('category') ?? '',
    query: params.get('q') ?? '',
  };
}

export function updateFeedFilter(params: URLSearchParams, key: 'sort' | 'category' | 'q' | 'scope', value: string) {
  const next = new URLSearchParams(params);
  if (key === 'scope') {
    if (value === 'chats') next.set('scope', 'chats');
    else next.delete('scope');
    return next;
  }
  // The category chips belong to the public feed, including «Все».
  if (key === 'category') next.delete('scope');
  if (!value || (key === 'sort' && value === 'recommended')) next.delete(key);
  else next.set(key, value);
  return next;
}
