import type { FeedScope, MarketSort, NewsSort } from './api';

const SORTS: MarketSort[] = ['recommended', 'hot', 'new', 'soon'];
const NEWS_SORTS: NewsSort[] = ['recommended', 'fresh', 'soon'];

export function readFeedFilters(params: URLSearchParams) {
  const value = params.get('sort') as MarketSort;
  const rawScope = params.get('scope');
  const scope: FeedScope = rawScope === 'chats' ? 'chats' : rawScope === 'news' ? 'news' : 'public';
  return {
    scope,
    sort: scope === 'chats' ? ('new' as MarketSort) : SORTS.includes(value) ? value : ('recommended' as MarketSort),
    category: scope === 'chats' ? '' : params.get('category') ?? '',
    query: params.get('q') ?? '',
  };
}

export function readNewsSort(params: URLSearchParams): NewsSort {
  const value = params.get('news_sort') as NewsSort;
  return NEWS_SORTS.includes(value) ? value : 'recommended';
}

export function updateFeedFilter(
  params: URLSearchParams,
  key: 'sort' | 'news_sort' | 'category' | 'q' | 'scope',
  value: string,
) {
  const next = new URLSearchParams(params);
  if (key === 'scope') {
    if (value === 'chats' || value === 'news') next.set('scope', value);
    else next.delete('scope');
    return next;
  }
  if (key === 'news_sort') {
    if (!value || value === 'recommended') next.delete('news_sort');
    else next.set('news_sort', value);
    return next;
  }
  // In the news scope, category chips filter news; otherwise they belong to the public market feed.
  if (key === 'category' && next.get('scope') !== 'news') next.delete('scope');
  if (!value || (key === 'sort' && value === 'recommended')) next.delete(key);
  else next.set(key, value);
  return next;
}
