// Feed screen from docs/mockups/Main.dc.html.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, ApiError, type Category, type ChatSpace, type MarketCard, type MarketSort, type Position, type Side } from '../api';
import { cascadeDelay } from '../chartMotion';
import { readFeedFilters, updateFeedFilter } from '../feedFilters';
import { BalancePill } from '../components/BalancePill';
import { ChatTag } from '../components/ChatTag';
import { ContestBanner } from '../components/ContestBanner';
import { GiveawayBanner } from '../components/GiveawayBanner';
import { NotificationBell } from '../components/NotificationBell';
import { MarketCardView } from '../components/MarketCardView';
import { CardSkeleton } from '../components/Skeleton';
import { useToast } from '../components/Toast';
import { useTradeSheet } from '../components/TradeSheet';
import { pluralize } from '../format';
import { useSession } from '../session';
import { tg } from '../telegram';
import { applyProbability, mergeMarket, replaceCard } from '../trade';
import '../recommendations.css';

const SORTS: { key: MarketSort; label: string }[] = [
  { key: 'recommended', label: 'Для тебя' },
  { key: 'hot', label: 'Горячие' },
  { key: 'new', label: 'Новые' },
  { key: 'soon', label: 'Скоро итог' },
  { key: 'friends', label: 'Друзья' },
  { key: 'archive', label: 'Архив' },
];

const SEARCH_DEBOUNCE_MS = 300;

// «Мои чаты» survive switching tabs: no jump while the list reloads.
let cachedChats: ChatSpace[] = [];

type LoadState = 'loading' | 'ready' | 'error';

export function FeedScreen() {
  const toast = useToast();
  const { me } = useSession();
  const [categories, setCategories] = useState<Category[]>([]);
  const [chats, setChats] = useState<ChatSpace[]>(cachedChats);
  // Keep filters in the history entry: opening a market and Back restores them.
  const [params, setParams] = useSearchParams();
  const { category, sort, query } = readFeedFilters(params);
  const setFilter = (key: 'sort' | 'category' | 'q', value: string) =>
    setParams((current) => updateFeedFilter(current, key, value), { replace: true });
  const [search, setSearch] = useState(() => query.trim());

  const [items, setItems] = useState<MarketCard[]>([]);
  const [nextPage, setNextPage] = useState<number | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  const [error, setError] = useState('');
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [positions, setPositions] = useState<Record<number, Position>>({});

  const generation = useRef(0);
  const snapshots = useRef(new Map<number, MarketCard>());
  const sentinel = useRef<HTMLDivElement>(null);
  const selectedTab = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const tab = selectedTab.current;
    const row = tab?.parentElement;
    if (tab && row && row.scrollWidth > row.clientWidth) {
      row.scrollLeft += tab.getBoundingClientRect().left - row.getBoundingClientRect().left
        - (row.clientWidth - tab.offsetWidth) / 2;
    }
  }, [sort]);

  useEffect(() => {
    api
      .categories()
      .then(setCategories)
      .catch(() => {});
  }, []);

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
    api
      .markets({ category, q: search, sort, page: 1 })
      .then((res) => {
        if (gen !== generation.current) return;
        setItems(res.items);
        setNextPage(res.next_page);
        setState('ready');
      })
      .catch((err: unknown) => {
        if (gen !== generation.current) return;
        setError(err instanceof ApiError ? err.message : 'Что-то пошло не так. Попробуйте ещё раз.');
        setState('error');
      });
  }, [category, search, sort, attempt]);

  // Refresh the server-side page boundaries when a visible market stops taking predictions.
  useEffect(() => {
    if (sort === 'archive' || state !== 'ready') return;
    const now = Date.now();
    const deadlines = items.map(m => Date.parse(m.closes_at)).filter(t => t > now);
    if (!deadlines.length) return;
    const delay = Math.min(...deadlines) - now;
    const timer = window.setTimeout(() => setAttempt(n => n + 1), Math.min(delay + 200, 2_147_483_647));
    return () => window.clearTimeout(timer);
  }, [items, sort, state]);

  const loadMore = useCallback(() => {
    if (state !== 'ready' || nextPage === null || loadingMore) return;
    const gen = generation.current;
    setLoadingMore(true);
    setMoreFailed(false);
    api
      .markets({ category, q: search, sort, page: nextPage })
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
  }, [state, nextPage, loadingMore, category, search, sort]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el || nextPage === null || moreFailed || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && loadMore(), {
      rootMargin: '400px 0px',
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [loadMore, nextPage, moreFailed]);

  const { open, sheet, pendingId } = useTradeSheet({
    onOptimistic: (id, prob) =>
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
      }),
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
      if (market.my_position) setPositions((prev) => ({ ...prev, [market.id]: market.my_position! }));
      if (sort === 'recommended') setAttempt((value) => value + 1);
    },
    onRollback: (id) => {
      const before = snapshots.current.get(id);
      snapshots.current.delete(id);
      if (before) setItems((prev) => replaceCard(prev, before));
    },
  });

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
  const pickCategory = (slug: string) => {
    if (slug === category) return;
    tg.HapticFeedback.selection();
    setFilter('category', slug);
  };
  const pickSort = (key: MarketSort) => {
    if (key === sort) return;
    tg.HapticFeedback.selection();
    setFilter('sort', key);
  };

  const chips = [{ slug: '', label: 'Все' }, ...categories];
  const emptyText = {
    friends: 'Здесь появятся доступные тебе рынки с прогнозами друзей.',
    archive: 'Здесь появятся рынки, когда приём прогнозов закончится.',
  };
  const empty = !category && !search && (sort === 'friends' || sort === 'archive')
    ? emptyText[sort] : 'Ничего не нашли. Попробуй другую категорию или запрос.';

  return (
    <div className="screen feed">
      <header className="screen-header">
        <BalancePill />
        <Link className="feed-news" to="/news">
          <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true">
            <path d="M5 20h14a2 2 0 0 0 2-2V8h-4M5 20a2 2 0 0 1-2-2V4h14v14a2 2 0 0 0 2 2M7 8h6M7 12h6M7 16h3" />
          </svg>
          Новости
        </Link>
        <NotificationBell />
      </header>

      {me?.giveaway && <GiveawayBanner giveaway={me.giveaway} referralLink={me.referral_link} />}
      {/* One banner at a time: while the giveaway runs, the contest stays on the rating screen. */}
      {me?.contest && !me.giveaway && <ContestBanner contest={me.contest} referralLink={me.referral_link} />}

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
          Поиск рынков
        </label>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--sub)" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <circle cx="11" cy="11" r="6.5" />
          <path d="M20 20l-4.2-4.2" />
        </svg>
        <input
          id="feed-search"
          type="search"
          placeholder="Поиск рынков"
          value={query}
          onChange={(e) => setFilter('q', e.target.value)}
          enterKeyHint="search"
          autoComplete="off"
        />
      </div>

      <nav aria-label="Категории" className="chips-row">
        {chips.map((c) => (
          <button
            key={c.slug || 'all'}
            type="button"
            className={`chip ${c.slug === category ? 'is-active' : ''}`}
            aria-pressed={c.slug === category}
            onClick={() => pickCategory(c.slug)}
          >
            {c.label}
          </button>
        ))}
      </nav>

      <div className="sort-row">
        <div className="sort-tabs">
          {SORTS.map((o) => (
            <button
              key={o.key}
              type="button"
              className={`sort-tab ${o.key === sort ? 'is-active' : ''}`}
              ref={o.key === sort ? selectedTab : undefined}
              aria-pressed={o.key === sort}
              onClick={() => pickSort(o.key)}
            >
              {o.label}
            </button>
          ))}
        </div>
        {state === 'ready' && nextPage === null && items.length > 0 && (
          <span className="sub sort-count">{pluralize(items.length, 'рынок', 'рынка', 'рынков')}</span>
        )}
      </div>

      <div className="screen-body">
        {sort === 'recommended' && <p className="sub recommendation-note">Выбери любимые темы в профиле. <Link to="/profile">Настроить интересы</Link></p>}
        {state === 'loading' && [0, 1, 2].map((i) => <CardSkeleton key={i} />)}

        {state === 'error' && (
          <div className="feed-message" role="alert">
            <p>Не удалось загрузить рынки. {error}</p>
            <button type="button" className="button-secondary" onClick={() => setAttempt((n) => n + 1)}>
              Повторить
            </button>
          </div>
        )}

        {state === 'ready' && items.length === 0 && (
          <div className="feed-message sub">{empty}</div>
        )}

        {state === 'ready' &&
          items.map((m, i) => (
            <MarketCardView
              key={m.id}
              market={m}
              marketOnly={sort === 'friends' || sort === 'archive'}
              categoryLabel={labels.get(m.category) ?? m.category}
              position={positions[m.id]}
              pending={pendingId === m.id}
              drawDelay={cascadeDelay(i)}
              onTrade={onTrade}
              onStar={onStar}
              onImpression={onImpression}
              onOpen={onOpen}
            />
          ))}

        {state === 'ready' && nextPage !== null && (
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
