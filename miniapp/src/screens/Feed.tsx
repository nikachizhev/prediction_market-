// Feed screen from docs/mockups/Main.dc.html.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  ApiError,
  type Category,
  type ChatSpace,
  type MarketCard,
  type MarketSort,
  type NewsItem,
  type NewsReaction,
  type NewsSort,
  type Position,
  type Side,
} from '../api';
import { cascadeDelay } from '../chartMotion';
import { readFeedFilters, readNewsSort, updateFeedFilter } from '../feedFilters';
import { BalancePill } from '../components/BalancePill';
import { ChatTag, LockIcon } from '../components/ChatTag';
import { NotificationBell } from '../components/NotificationBell';
import { MarketCardView } from '../components/MarketCardView';
import { NewsCardView } from '../components/NewsCardView';
import { CardSkeleton } from '../components/Skeleton';
import { useToast } from '../components/Toast';
import { useTradeSheet } from '../components/TradeSheet';
import { pluralize } from '../format';
import { tg } from '../telegram';
import { applyProbability, mergeMarket, replaceCard } from '../trade';
import '../recommendations.css';

const SORTS: { key: MarketSort; label: string }[] = [
  { key: 'recommended', label: 'Для тебя' },
  { key: 'hot', label: 'Горячие' },
  { key: 'new', label: 'Новые' },
  { key: 'soon', label: 'Скоро итог' },
];

const NEWS_SORTS: { key: NewsSort; label: string }[] = [
  { key: 'recommended', label: 'Для тебя' },
  { key: 'fresh', label: 'Свежие' },
  { key: 'soon', label: 'Скоро итог' },
];

const SEARCH_DEBOUNCE_MS = 300;

// «Мои чаты» survive switching tabs: no jump while the list reloads.
let cachedChats: ChatSpace[] = [];

type LoadState = 'loading' | 'ready' | 'error';

export function FeedScreen() {
  const toast = useToast();
  const [categories, setCategories] = useState<Category[]>([]);
  const [chats, setChats] = useState<ChatSpace[]>(cachedChats);
  // Keep filters in the history entry: opening a market and Back restores them.
  const [params, setParams] = useSearchParams();
  const { scope, category, sort, query } = readFeedFilters(params);
  const newsSort = readNewsSort(params);
  const privateFeed = scope === 'chats';
  const newsFeed = scope === 'news';
  const setFilter = (key: 'sort' | 'news_sort' | 'category' | 'q' | 'scope', value: string) =>
    setParams((current) => updateFeedFilter(current, key, value), { replace: true });
  const [search, setSearch] = useState(() => query.trim());

  const [items, setItems] = useState<MarketCard[]>([]);
  const [newsItems, setNewsItems] = useState<NewsItem[]>([]);
  const [hiddenNewsCount, setHiddenNewsCount] = useState(0);
  const [mutedSources, setMutedSources] = useState<string[]>([]);
  const [nextPage, setNextPage] = useState<number | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  const [loadedScope, setLoadedScope] = useState(scope);
  const visibleState = loadedScope === scope ? state : 'loading';
  const [error, setError] = useState('');
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [positions, setPositions] = useState<Record<number, Position>>({});

  const generation = useRef(0);
  const snapshots = useRef(new Map<number, MarketCard>());
  const sentinel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api
      .categories()
      .then(setCategories)
      .catch(() => {});
  }, []);

  // Keep the individual chats available above the public and private feeds.
  useEffect(() => {
    api
      .chats()
      .then((res) => {
        const list = Array.isArray(res?.items) ? res.items : [];
        cachedChats = list;
        setChats(list);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => setSearch(query.trim()), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(id);
  }, [query]);

  // First page whenever filters change.
  useEffect(() => {
    const gen = ++generation.current;
    setState('loading');
    setMoreFailed(false);
    setLoadingMore(false);
    if (newsFeed) {
      api
        .news({ category, q: search, sort: newsSort, page: 1 })
        .then((res) => {
          if (gen !== generation.current) return;
          setNewsItems(res.items);
          setHiddenNewsCount(res.hidden_count);
          setMutedSources(res.muted_sources);
          setLoadedScope(scope);
          setNextPage(res.next_page);
          setState('ready');
        })
        .catch((err: unknown) => {
          if (gen !== generation.current) return;
          setLoadedScope(scope);
          setError(err instanceof ApiError ? err.message : 'Что-то пошло не так. Попробуйте ещё раз.');
          setState('error');
        });
      return () => { generation.current += 1; };
    }
    api
      .markets({ scope: privateFeed ? 'chats' : undefined, category, q: search, sort, page: 1 })
      .then((res) => {
        if (gen !== generation.current) return;
        setItems(res.items);
        setLoadedScope(scope);
        setNextPage(res.next_page);
        setState('ready');
      })
      .catch((err: unknown) => {
        if (gen !== generation.current) return;
        setLoadedScope(scope);
        setError(err instanceof ApiError ? err.message : 'Что-то пошло не так. Попробуйте ещё раз.');
        setState('error');
      });
    return () => { generation.current += 1; };
  }, [scope, privateFeed, newsFeed, category, search, sort, newsSort, attempt]);

  // On returning to the Mini App, refresh the private section to discover new markets.
  useEffect(() => {
    if (!privateFeed) return;
    const refresh = () => {
      if (document.visibilityState === 'visible') setAttempt((n) => n + 1);
    };
    document.addEventListener('visibilitychange', refresh);
    return () => document.removeEventListener('visibilitychange', refresh);
  }, [privateFeed]);

  const loadMore = useCallback(() => {
    if (visibleState !== 'ready' || nextPage === null || loadingMore) return;
    const gen = generation.current;
    setLoadingMore(true);
    setMoreFailed(false);
    if (newsFeed) {
      api
        .news({ category, q: search, sort: newsSort, page: nextPage })
        .then((res) => {
          if (gen !== generation.current) return;
          setNewsItems((prev) => {
            const seen = new Set(prev.map((n) => n.id));
            return [...prev, ...res.items.filter((n) => !seen.has(n.id))];
          });
          setHiddenNewsCount(res.hidden_count);
          setMutedSources(res.muted_sources);
          setNextPage(res.next_page);
        })
        .catch(() => {
          if (gen === generation.current) setMoreFailed(true);
        })
        .finally(() => {
          if (gen === generation.current) setLoadingMore(false);
        });
      return;
    }
    api
      .markets({ scope: privateFeed ? 'chats' : undefined, category, q: search, sort, page: nextPage })
      .then((res) => {
        if (gen !== generation.current) return;
        setItems((prev) => {
          const seen = new Set(prev.map((m) => m.id));
          return [...prev, ...res.items.filter((m) => !seen.has(m.id))];
        });
        setNextPage(res.next_page);
      })
      .catch(() => {
        if (gen === generation.current) setMoreFailed(true);
      })
      .finally(() => {
        if (gen === generation.current) setLoadingMore(false);
      });
  }, [visibleState, nextPage, loadingMore, privateFeed, newsFeed, category, search, sort, newsSort]);

  useEffect(() => {
    const el = sentinel.current;
    if (visibleState !== 'ready' || !el || nextPage === null || moreFailed || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && loadMore(), {
      rootMargin: '400px 0px',
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [loadMore, nextPage, moreFailed, visibleState]);

  const { open, sheet, pendingId } = useTradeSheet({
    onOptimistic: (id, prob) => {
      setItems((prev) => {
        const card = prev.find((m) => m.id === id);
        if (card) {
          if (!snapshots.current.has(id)) snapshots.current.set(id, card);
          return replaceCard(prev, applyProbability(card, prob));
        }
        return prev.map((m) =>
          m.submarkets?.some((s) => s.id === id)
            ? { ...m, submarkets: m.submarkets.map((s) => (s.id === id ? applyProbability(s, prob) : s)) }
            : m,
        );
      });
      setNewsItems((prev) =>
        prev.map((n) => {
          if (!n.market || n.market.id !== id) return n;
          if (!snapshots.current.has(id)) snapshots.current.set(id, n.market);
          return { ...n, market: applyProbability(n.market, prob) };
        }),
      );
    },
    onCommit: ({ market }) => {
      snapshots.current.delete(market.id);
      setItems((prev) => {
        const card = prev.find((m) => m.id === market.id);
        if (card) return replaceCard(prev, mergeMarket(card, market));
        return prev.map((m) =>
          m.submarkets?.some((s) => s.id === market.id)
            ? { ...m, submarkets: m.submarkets.map((s) => (s.id === market.id ? { ...s, prob: market.prob } : s)) }
            : m,
        );
      });
      setNewsItems((prev) =>
        prev.map((n) => (n.market && n.market.id === market.id ? { ...n, market: mergeMarket(n.market, market) } : n)),
      );
      if (market.my_position) setPositions((prev) => ({ ...prev, [market.id]: market.my_position! }));
      if (!newsFeed && sort === 'recommended') setAttempt((value) => value + 1);
    },
    onRollback: (id) => {
      const before = snapshots.current.get(id);
      snapshots.current.delete(id);
      if (before) {
        setItems((prev) => replaceCard(prev, before));
        setNewsItems((prev) => prev.map((n) => (n.market && n.market.id === id ? { ...n, market: before } : n)));
      }
    },
  });

  const onNewsReact = useCallback(
    (item: NewsItem, reaction: NewsReaction) => {
      tg.HapticFeedback.selection();
      const prevReaction = item.reaction;
      const prevLikes = item.likes_count;
      const delta = (reaction === 'like' ? 1 : 0) - (prevReaction === 'like' ? 1 : 0);
      setNewsItems((prev) =>
        prev.map((n) => (n.id === item.id ? { ...n, reaction, likes_count: Math.max(0, prevLikes + delta) } : n)),
      );
      api
        .reactNews(item.id, reaction)
        .then((res) => {
          setNewsItems((prev) =>
            prev.map((n) => (n.id === item.id ? { ...n, reaction: res.reaction, likes_count: res.likes_count } : n)),
          );
          if (reaction === 'like') toast('Будем показывать больше похожих новостей');
          else if (reaction === 'dislike') toast('Учли — похожих тем станет меньше');
        })
        .catch((err: unknown) => {
          setNewsItems((prev) =>
            prev.map((n) => (n.id === item.id ? { ...n, reaction: prevReaction, likes_count: prevLikes } : n)),
          );
          toast(err instanceof ApiError ? err.message : 'Не получилось сохранить реакцию.', 'error');
        });
    },
    [toast],
  );

  const onNewsOpen = useCallback((item: NewsItem) => {
    setNewsItems((prev) => prev.map((n) => (n.id === item.id ? { ...n, opened: true } : n)));
    api.openNews(item.id).catch(() => {});
  }, []);

  const onNewsDismiss = useCallback(
    (item: NewsItem, muteSource = false) => {
      tg.HapticFeedback.impact('light');
      const snapshot = newsItems;
      setNewsItems((prev) =>
        prev.filter((n) => (muteSource && item.source_host ? n.source_host !== item.source_host : n.id !== item.id)),
      );
      api
        .dismissNews(item.id, muteSource)
        .then((res) => {
          setHiddenNewsCount(res.hidden_count);
          setMutedSources(res.muted_sources);
          toast(muteSource ? `Источник «${item.source_name}» скрыт` : 'Новость скрыта из ленты');
        })
        .catch((err: unknown) => {
          setNewsItems(snapshot);
          toast(err instanceof ApiError ? err.message : 'Не получилось скрыть новость.', 'error');
        });
    },
    [newsItems, toast],
  );

  const onResetHiddenNews = useCallback(() => {
    api
      .resetHiddenNews()
      .then(() => {
        setHiddenNewsCount(0);
        setMutedSources([]);
        setAttempt((n) => n + 1);
        toast('Скрытые новости и источники возвращены');
      })
      .catch(() => toast('Не удалось вернуть скрытые новости.', 'error'));
  }, [toast]);

  const onTrade = useCallback((market: MarketCard, side: Side) => void open(market, side), [open]);
  const onImpression = useCallback((market: MarketCard) => {
    api.event('feed_impression', { market: market.id, sort }).catch(() => {});
  }, [sort]);
  const onOpen = useCallback((market: MarketCard) => {
    api.event('market_open', { market: market.id, sort }).catch(() => {});
  }, [sort]);

  const onStar = useCallback(
    (market: MarketCard) => {
      const starred = !market.starred;
      tg.HapticFeedback.selection();
      const flip = (value: boolean) =>
        setItems((prev) => prev.map((m) => (m.id === market.id ? { ...m, starred: value } : m)));
      flip(starred);
      api.star(market.id, starred).catch((err: unknown) => {
        flip(!starred);
        toast(err instanceof ApiError ? err.message : 'Не получилось. Попробуйте ещё раз.', 'error');
      });
    },
    [toast],
  );

  const labels = useMemo(() => new Map(categories.map((c) => [c.slug, c.label])), [categories]);
  const pickAllMarkets = () => {
    if (!privateFeed && !newsFeed && category === '') return;
    tg.HapticFeedback.selection();
    setParams((current) => {
      let next = updateFeedFilter(current, 'scope', 'public');
      next = updateFeedFilter(next, 'category', '');
      return next;
    }, { replace: true });
  };
  const pickNews = () => {
    if (newsFeed && category === '') return;
    tg.HapticFeedback.selection();
    setParams((current) => {
      let next = updateFeedFilter(current, 'scope', 'news');
      if (newsFeed) next = updateFeedFilter(next, 'category', '');
      return next;
    }, { replace: true });
  };
  const pickCategory = (slug: string) => {
    tg.HapticFeedback.selection();
    if (newsFeed) {
      setFilter('category', slug === category ? '' : slug);
      return;
    }
    if (!privateFeed && slug === category) return;
    setFilter('category', slug);
  };
  const pickSort = (key: MarketSort) => {
    if (key === sort) return;
    tg.HapticFeedback.selection();
    setFilter('sort', key);
  };
  const pickNewsSort = (key: NewsSort) => {
    if (key === newsSort) return;
    tg.HapticFeedback.selection();
    setFilter('news_sort', key);
  };

  const pickPrivate = () => {
    if (privateFeed) return;
    tg.HapticFeedback.selection();
    setFilter('scope', 'chats');
  };

  return (
    <div className="screen feed">
      <header className="screen-header">
        <BalancePill />
        <NotificationBell />
      </header>

      {chats.length > 0 && (
        <nav aria-label="Мои чаты" className="feed-chats">
          <span className="sub feed-chats-label">Мои чаты</span>
          {chats.map((c) => (
            <ChatTag key={c.code} chat={c} className="is-on-bg" />
          ))}
        </nav>
      )}

      <div className="feed-search">
        <label htmlFor="feed-search" className="visually-hidden">
          {newsFeed ? 'Поиск новостей' : 'Поиск рынков'}
        </label>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--sub)" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <circle cx="11" cy="11" r="6.5" />
          <path d="M20 20l-4.2-4.2" />
        </svg>
        <input
          id="feed-search"
          type="search"
          placeholder={newsFeed ? 'Поиск новостей' : 'Поиск рынков'}
          value={query}
          onChange={(e) => setFilter('q', e.target.value)}
          enterKeyHint="search"
          autoComplete="off"
        />
      </div>

      <nav aria-label="Разделы и категории" className="chips-row">
        <button
          type="button"
          className={`chip ${!privateFeed && !newsFeed && category === '' ? 'is-active' : ''}`}
          aria-pressed={!privateFeed && !newsFeed && category === ''}
          onClick={pickAllMarkets}
        >
          Все
        </button>
        <button
          type="button"
          className={`chip chip-news ${newsFeed ? 'is-active' : ''}`}
          aria-pressed={newsFeed}
          onClick={pickNews}
        >
          <span aria-hidden="true">✦</span> Новости
        </button>
        <button
          type="button"
          className={`chip chip-private ${privateFeed ? 'is-active' : ''}`}
          aria-pressed={privateFeed}
          onClick={pickPrivate}
        >
          <LockIcon size={15} /> Приватные
        </button>
        {categories.map((c) => (
          <button
            key={c.slug}
            type="button"
            className={`chip ${!privateFeed && c.slug === category ? 'is-active' : ''}`}
            aria-pressed={!privateFeed && c.slug === category}
            onClick={() => pickCategory(c.slug)}
          >
            {c.label}
          </button>
        ))}
      </nav>

      <div className="sort-row">
        <div className="sort-tabs">
          {privateFeed ? (
            <span className="sort-tab is-active private-sort-label">Новые</span>
          ) : newsFeed ? (
            NEWS_SORTS.map((o) => (
              <button
                key={o.key}
                type="button"
                className={`sort-tab ${o.key === newsSort ? 'is-active' : ''}`}
                aria-pressed={o.key === newsSort}
                onClick={() => pickNewsSort(o.key)}
              >
                {o.label}
              </button>
            ))
          ) : SORTS.map((o) => (
            <button
              key={o.key}
              type="button"
              className={`sort-tab ${o.key === sort ? 'is-active' : ''}`}
              aria-pressed={o.key === sort}
              onClick={() => pickSort(o.key)}
            >
              {o.label}
            </button>
          ))}
        </div>
        {visibleState === 'ready' && nextPage === null && (newsFeed ? newsItems.length > 0 : items.length > 0) && (
          <span className="sub sort-count">
            {newsFeed
              ? pluralize(newsItems.length, 'новость', 'новости', 'новостей')
              : pluralize(items.length, 'рынок', 'рынка', 'рынков')}
          </span>
        )}
      </div>

      <div className="screen-body">
        {!newsFeed && sort === 'recommended' && (
          <p className="sub recommendation-note">
            Выбери любимые темы в профиле. <Link to="/profile">Настроить интересы</Link>
          </p>
        )}
        {newsFeed && newsSort === 'recommended' && (
          <p className="sub recommendation-note">
            Персональная лента по твоим интересам, лайкам и прогнозам. <Link to="/profile">Интересы</Link>
          </p>
        )}
        {newsFeed && (hiddenNewsCount > 0 || mutedSources.length > 0) && (
          <div className="news-hidden-banner">
            <span>
              Скрыто: {hiddenNewsCount > 0 ? pluralize(hiddenNewsCount, 'новость', 'новости', 'новостей') : ''}
              {hiddenNewsCount > 0 && mutedSources.length > 0 ? ' · ' : ''}
              {mutedSources.length > 0 ? pluralize(mutedSources.length, 'источник', 'источника', 'источников') : ''}
            </span>
            <button type="button" className="news-hidden-reset" onClick={onResetHiddenNews}>
              Вернуть
            </button>
          </div>
        )}
        {visibleState === 'loading' && [0, 1, 2].map((i) => <CardSkeleton key={i} />)}

        {visibleState === 'error' && (
          <div className="feed-message" role="alert">
            <p>{newsFeed ? 'Не удалось загрузить новости.' : 'Не удалось загрузить рынки.'} {error}</p>
            <button type="button" className="button-secondary" onClick={() => setAttempt((n) => n + 1)}>
              Повторить
            </button>
          </div>
        )}

        {visibleState === 'ready' && !newsFeed && items.length === 0 && (
          <div className="feed-message sub">
            {privateFeed
              ? (search ? 'Ничего не нашли среди приватных рынков.' : 'В твоих чатах пока нет доступных рынков.')
              : 'Ничего не нашли. Попробуй другую категорию или запрос.'}
          </div>
        )}

        {visibleState === 'ready' && newsFeed && newsItems.length === 0 && (
          <div className="feed-message sub">
            {search || category || newsSort === 'soon'
              ? 'По этим фильтрам прогнозов по новостям пока нет. Попробуй другую категорию.'
              : 'Новостная лента прогнозов пока пуста — свежие события скоро появятся.'}
          </div>
        )}

        {visibleState === 'ready' && !newsFeed &&
          items.map((m, i) => (
            <MarketCardView
              key={m.id}
              market={m}
              categoryLabel={labels.get(m.category) ?? m.category}
              position={positions[m.id]}
              pending={pendingId === m.id}
              drawDelay={cascadeDelay(i)}
              onTrade={onTrade}
              onStar={onStar}
              onImpression={privateFeed ? undefined : onImpression}
              onOpen={privateFeed ? undefined : onOpen}
            />
          ))}

        {visibleState === 'ready' && newsFeed &&
          newsItems.map((n) => (
            <NewsCardView
              key={n.id}
              item={n}
              categoryLabel={labels.get(n.category) ?? n.category}
              pendingMarketId={pendingId}
              onReact={onNewsReact}
              onOpenSource={onNewsOpen}
              onDismiss={onNewsDismiss}
              onTrade={onTrade}
            />
          ))}

        {visibleState === 'ready' && nextPage !== null && (
          <div ref={sentinel}>
            {moreFailed ? (
              <div className="feed-message">
                <p className="sub">Не удалось загрузить ещё.</p>
                <button type="button" className="button-secondary" onClick={loadMore}>
                  Повторить
                </button>
              </div>
            ) : (
              <CardSkeleton />
            )}
          </div>
        )}
      </div>

      {sheet}
    </div>
  );
}
