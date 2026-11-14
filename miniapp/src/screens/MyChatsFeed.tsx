import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, ApiError, type Category, type ChatSpace, type MarketCard, type Position, type Side } from '../api';
import { BalancePill } from '../components/BalancePill';
import { ChatTag, LockIcon } from '../components/ChatTag';
import { CardSkeleton } from '../components/Skeleton';
import { useToast } from '../components/Toast';
import { useTradeSheet } from '../components/TradeSheet';
import { MarketCardView } from '../components/MarketCardView';
import { NotificationBell } from '../components/NotificationBell';
import { readFeedFilters, updateFeedFilter } from '../feedFilters';
import { applyProbability, mergeMarket, replaceCard } from '../trade';
import { tg } from '../telegram';
import { pluralize } from '../format';

const SEARCH_DEBOUNCE_MS = 300;
let cachedChats: ChatSpace[] = [];
type LoadState = 'loading' | 'ready' | 'error';

export function MyChatsFeed() {
  const toast = useToast();
  const [categories, setCategories] = useState<Category[]>([]);
  const [chats, setChats] = useState<ChatSpace[]>(cachedChats);
  const [params, setParams] = useSearchParams();
  const { category, query } = readFeedFilters(params);
  const setFilter = (key: 'category' | 'q', value: string) =>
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

  useEffect(() => { api.categories().then(setCategories).catch(() => {}); }, []);
  useEffect(() => {
    api.chats().then((res) => {
      const list = Array.isArray(res?.items) ? res.items : [];
      cachedChats = list;
      setChats(list);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => setSearch(query.trim()), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(id);
  }, [query]);

  useEffect(() => {
    const gen = ++generation.current;
    setState('loading');
    setMoreFailed(false);
    setLoadingMore(false);
    api.markets({ scope: 'chats', category, q: search, page: 1 })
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
  }, [category, search, attempt]);

  const loadMore = useCallback(() => {
    if (state !== 'ready' || nextPage === null || loadingMore) return;
    const gen = generation.current;
    setLoadingMore(true);
    setMoreFailed(false);
    api.markets({ scope: 'chats', category, q: search, page: nextPage })
      .then((res) => {
        if (gen !== generation.current) return;
        setItems((prev) => {
          const seen = new Set(prev.map((m) => m.id));
          return [...prev, ...res.items.filter((m) => !seen.has(m.id))];
        });
        setNextPage(res.next_page);
      })
      .catch(() => { if (gen === generation.current) setMoreFailed(true); })
      .finally(() => { if (gen === generation.current) setLoadingMore(false); });
  }, [state, nextPage, loadingMore, category, search]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el || nextPage === null || moreFailed || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver(
      (entries) => entries.some((e) => e.isIntersecting) && loadMore(),
      { rootMargin: '400px 0px' },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [loadMore, nextPage, moreFailed]);

  const { open, sheet, pendingId } = useTradeSheet({
    onOptimistic: (id, prob) => setItems((prev) => {
      const card = prev.find((m) => m.id === id);
      if (!card) return prev;
      if (!snapshots.current.has(id)) snapshots.current.set(id, card);
      return replaceCard(prev, applyProbability(card, prob));
    }),
    onCommit: ({ market }) => {
      snapshots.current.delete(market.id);
      setItems((prev) => {
        const card = prev.find((m) => m.id === market.id);
        return card ? replaceCard(prev, mergeMarket(card, market)) : prev;
      });
      if (market.my_position) setPositions((prev) => ({ ...prev, [market.id]: market.my_position! }));
    },
    onRollback: (id) => {
      const before = snapshots.current.get(id);
      snapshots.current.delete(id);
      if (before) setItems((prev) => replaceCard(prev, before));
    },
  });

  const onTrade = useCallback((market: MarketCard, side: Side) => void open(market, side), [open]);
  const onStar = useCallback((market: MarketCard) => {
    const starred = !market.starred;
    tg.HapticFeedback.selection();
    const flip = (value: boolean) => setItems((prev) => prev.map((m) => (m.id === market.id ? { ...m, starred: value } : m)));
    flip(starred);
    api.star(market.id, starred).catch((err: unknown) => {
      flip(!starred);
      toast(err instanceof ApiError ? err.message : 'Не получилось. Попробуйте ещё раз.', 'error');
    });
  }, [toast]);

  const labels = useMemo(() => new Map(categories.map((c) => [c.slug, c.label])), [categories]);
  const chips = [{ slug: '', label: 'Все' }, ...categories];

  return (
    <div className="screen feed">
      <header className="screen-header">
        <BalancePill />
        <NotificationBell />
      </header>

      {/* ВКЛАДКИ */}
      <nav aria-label="Разделы лент" className="feed-chats">
        <Link to="/" className="chat-tag is-on-bg">
          <span className="chat-tag-title">Общее</span>
        </Link>
        <Link to="/my-chats" className="chat-tag is-on-bg is-active" aria-current="page">
          <LockIcon size={14} />
          <span className="chat-tag-title">Мои рынки</span>
        </Link>
        {chats.map((c) => <ChatTag key={c.code} chat={c} className="is-on-bg" />)}
      </nav>

      <div className="feed-search">
        <label htmlFor="mychats-search" className="visually-hidden">Поиск рынков</label>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--sub)" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <circle cx="11" cy="11" r="6.5" /><path d="M20 20l-4.2-4.2" />
        </svg>
        <input id="mychats-search" type="search" placeholder="Поиск рынков" value={query} onChange={(e) => setFilter('q', e.target.value)} enterKeyHint="search" autoComplete="off" />
      </div>

      <nav aria-label="Категории" className="chips-row">
        {chips.map((c) => (
          <button key={c.slug || 'all'} type="button" className={`chip ${c.slug === category ? 'is-active' : ''}`} aria-pressed={c.slug === category} onClick={() => {
            if (c.slug === category) return;
            tg.HapticFeedback.selection();
            setFilter('category', c.slug);
          }}>
            {c.label}
          </button>
        ))}
      </nav>

      <div className="sort-row">
        <span className="sub sort-count">
          {state === 'ready' && nextPage === null && items.length > 0 && pluralize(items.length, 'рынок', 'рынка', 'рынков')}
        </span>
      </div>

      <div className="screen-body">
        {state === 'loading' && [0, 1, 2].map((i) => <CardSkeleton key={i} />)}
        {state === 'error' && (
          <div className="feed-message" role="alert">
            <p>Не удалось загрузить рынки. {error}</p>
            <button type="button" className="button-secondary" onClick={() => setAttempt((n) => n + 1)}>Повторить</button>
          </div>
        )}
        {state === 'ready' && items.length === 0 && (
          <div className="feed-message sub">Здесь появятся рынки всех твоих чатов. Пока ты не в одном закрытом чате — добавь бота администратором в чат.</div>
        )}
        {state === 'ready' && items.map((m) => (
          <MarketCardView key={m.id} market={m} categoryLabel={labels.get(m.category) ?? m.category} position={positions[m.id]} pending={pendingId === m.id} onTrade={onTrade} onStar={onStar} />
        ))}
        {state === 'ready' && nextPage !== null && (
          <div ref={sentinel}>
            {moreFailed ? (
              <div className="feed-message"><p className="sub">Не удалось загрузить ещё.</p><button type="button" className="button-secondary" onClick={loadMore}>Повторить</button></div>
            ) : <CardSkeleton />}
          </div>
        )}
      </div>
      {sheet}
    </div>
  );
}