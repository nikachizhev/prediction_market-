import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api, type NewsItem, type NewsView, type Side } from '../api';
import { BalancePill } from '../components/BalancePill';
import { useToast } from '../components/Toast';
import { useTradeSheet } from '../components/TradeSheet';
import { dayLabel, formatTime } from '../format';
import { newsAge, remaining, resultLabel, selectNews, sorts, topics, views, type NewsSort } from '../news';
import { chooseCovers, type Cover } from '../newsCovers';
import { isTelegram, tg } from '../telegram';
import { useImpression } from '../useImpression';
import './news.css';

function onImpression(market: number) {
  void api.event('feed_impression', { market, sort: 'news' }).catch(() => {});
}

function sourceLink(url: string) {
  const link = { href: url, target: '_blank', rel: 'noreferrer' };
  if (!isTelegram() || !/^https:\/\/t\.me\/[a-z][a-z0-9_]{3,31}\/[1-9]\d*$/i.test(url)) return link;
  return {
    ...link,
    onClick(event: MouseEvent<HTMLAnchorElement>) {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
      try {
        tg.openTelegramLink(url);
        event.preventDefault();
      } catch {
        // Keep the ordinary HTTPS link on clients without native link handling.
      }
    },
  };
}

type CardProps = { item: NewsItem; cover: Cover; lead: boolean; now: number };

function StoryArt({ cover, lead }: Pick<CardProps, 'cover' | 'lead'>) {
  const art = useRef<HTMLDivElement>(null);
  // Native lazy loading may fetch several screens of 3×3 sheets at once.
  const [nearby, setNearby] = useState(false);
  const loadArt = lead || nearby || typeof IntersectionObserver === 'undefined';
  useEffect(() => {
    if (loadArt || !art.current) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) setNearby(true);
    }, { root: art.current.closest('main'), rootMargin: '240px 0px' });
    observer.observe(art.current);
    return () => observer.disconnect();
  }, [loadArt]);

  return (
    <div ref={art} className="story-art" aria-hidden="true">
      {loadArt && <div>
        <img alt="" src={cover.src} decoding="async"
             style={{ left: -100 * cover.x + '%', top: -100 * cover.y + '%' }} />
      </div>}
    </div>
  );
}

function Poster({ item, cover, lead, now, pending, onTrade, onHide }: CardProps & {
  pending: boolean;
  onTrade: (side: Side) => void;
  onHide: () => void;
}) {
  const article = useImpression(item.id, onImpression);
  return (
    <article ref={article} className="story" aria-busy={pending}>
      <StoryArt cover={cover} lead={lead} />
      <div className="story-bar">
        <a className="story-source" {...sourceLink(item.url)}
           aria-label={'Открыть источник ' + item.publisher} title={item.headline || item.publisher}>
          <span>{item.publisher}</span>
          {item.headline && <time dateTime={item.published_at}>· {newsAge(item.published_at, now)}</time>}
          <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 12l8-8M4 4h8v8" />
          </svg>
        </a>
        <button type="button" className="story-hide" aria-label="Скрыть из ленты" onClick={onHide}>
          <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
            <path d="M5 5l10 10M5 15 15 5" />
          </svg>
        </button>
      </div>
      <div className="story-body">
        <div className="story-meta">
          <span>{topics[item.category as keyof typeof topics] ?? item.category}</span>
          <time dateTime={item.closes_at} title={dayLabel(item.closes_at) + ' в ' + formatTime(item.closes_at)}>
            <svg width="15" height="15" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
              <circle cx="9" cy="9" r="7" /><path d="M9 5v4l2.5 1.5" />
            </svg>
            Ещё {remaining(item.closes_at, now)}
          </time>
        </div>
        <h2>
          <Link to={'/market/' + item.id} onClick={() => void api.event('market_open', { market: item.id, sort: 'news' }).catch(() => {})}>
            {item.title}
          </Link>
        </h2>
        {item.headline && <a className="story-context" {...sourceLink(item.url)}>{item.headline}</a>}
        <div className="story-actions">
          <button type="button" disabled={pending} onClick={() => onTrade('yes')}>Да</button>
          <button type="button" disabled={pending} onClick={() => onTrade('no')}>Нет</button>
        </div>
      </div>
    </article>
  );
}

function Result({ item, cover, lead, now }: CardProps) {
  const correct = item.status === 'resolved' && item.my_side && item.my_side === item.outcome;
  return (
    <article className="news-result">
      <div className="news-result-cover">
        <StoryArt cover={cover} lead={lead} />
        <div className="news-result-meta">
          <a className="story-source" {...sourceLink(item.url)}
             aria-label={'Открыть источник ' + item.publisher}>
            <span>{item.publisher}</span> ↗
          </a>
          <time dateTime={item.closes_at}>{dayLabel(item.closes_at)}, {formatTime(item.closes_at)}</time>
        </div>
        <h2><Link to={'/market/' + item.id}>{item.title}</Link></h2>
      </div>
      <div className="news-result-details">
        {item.status === 'resolved' && item.yes_percent !== null && (
          <div className="news-split">
            <div aria-hidden="true"><div style={{ width: item.yes_percent + '%' }} /></div>
            <span>За «Да» — {item.yes_percent}%</span><span>За «Нет» — {100 - item.yes_percent}%</span>
          </div>
        )}
        <div className="news-result-bottom">
          {item.my_side && <span>Твой прогноз — {item.my_side === 'yes' ? 'Да' : 'Нет'}</span>}
          <strong className={correct ? 'is-correct' : ''}>{resultLabel(item, now)}</strong>
        </div>
      </div>
    </article>
  );
}

export function NewsCards({ items, view, now, pendingId, onTrade, onHide }: {
  items: NewsItem[];
  view: NewsView;
  now: number;
  pendingId: number | null;
  onTrade: (item: NewsItem, side: Side) => void;
  onHide: (id: number) => void;
}) {
  const covers = chooseCovers(items);
  return (
    <div className={view === 'active' ? 'news-grid' : 'news-list'}>
      {items.map((item, index) => {
        const card = { item, cover: covers[index], lead: index === 0, now };
        return view === 'active'
          ? <Poster key={item.id} {...card} pending={pendingId === item.id}
                    onTrade={side => onTrade(item, side)} onHide={() => onHide(item.id)} />
          : <Result key={item.id} {...card} />;
      })}
    </div>
  );
}

export function NewsScreen() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const current = views.find(v => v.key === params.get('view')) ?? views[0];
  const sort = (Object.keys(sorts) as NewsSort[]).find(s => s === params.get('sort')) ?? 'recommended';
  const topic = current.key === 'active' ? Object.keys(topics).find(key => key === params.get('topic')) || '' : '';
  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (!value) next.delete(key);
    else next.set(key, value);
    if (key === 'view') next.delete('topic');
    setParams(next, { replace: true });
  };

  return (
    <div className="news-screen">
      <header className="news-header">
        <button type="button" className="news-back" aria-label="Вернуться к рынкам"
                onClick={() => window.history.state?.idx > 0 ? navigate(-1) : navigate('/', { replace: true })}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M20 12H4m7-7-7 7 7 7" />
          </svg>
        </button>
        <h1>Новости</h1>
        {import.meta.env.VITE_NEWS_DEMO === '1' && <small className="sub">Демо</small>}
        <BalancePill />
      </header>
      <nav className="news-tabs" aria-label="Прогнозы по новостям">
        {views.map(v => (
          <button type="button" key={v.key} aria-pressed={current.key === v.key}
                  onClick={() => update('view', v.key)}>{v.label}</button>
        ))}
      </nav>
      <Edition key={current.key} view={current.key} empty={current.empty} sort={sort} topic={topic} update={update} />
    </div>
  );
}

function Edition({ view, empty, sort, topic, update }: {
  view: NewsView;
  empty: string;
  sort: NewsSort;
  topic: string;
  update: (key: string, value: string) => void;
}) {
  const [items, setItems] = useState<NewsItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [now, setNow] = useState(Date.now);
  const [hidden, setHidden] = useState<number | null>(null);
  const [limit, setLimit] = useState(12);
  const toast = useToast();
  const { open, pendingId, sheet } = useTradeSheet({
    onCommit: ({ market }) => {
      setItems(prev => prev?.filter(i => i.id !== market.id) ?? null);
      setRefresh(n => n + 1);
    },
  });
  useEffect(() => {
    let live = true;
    setFailed(false);
    api.news(view).then(data => {
      if (live) {
        setItems(data.items);
        setNow(Date.now());
      }
    }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [view, refresh]);

  useEffect(() => {
    const tick = window.setInterval(() => setNow(Date.now()), 15000);
    const reload = () => {
      if (!document.hidden) setRefresh(n => n + 1);
    };
    const timer = window.setInterval(reload, 5 * 60000);
    document.addEventListener('visibilitychange', reload);
    return () => {
      window.clearInterval(tick);
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', reload);
    };
  }, []);

  const hide = async (id: number, dismissed: boolean) => {
    try {
      await api.dismissMarket(id, dismissed);
      setHidden(dismissed ? id : null);
      if (dismissed) setItems(prev => prev?.filter(i => i.id !== id) ?? null);
      setRefresh(n => n + 1);
    } catch {
      toast('Не удалось изменить ленту. Попробуй ещё раз.', 'error');
    }
  };

  const cards = selectNews(items ?? [], topic, sort, view, now);
  const options = Object.entries(topics).filter(([key]) => items?.some(i => i.category === key) || key === topic);
  return (
    <>
      {view === 'active' && (
        <div className="news-tools">
          <label className="news-select">
            <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
              <path d="M3 5h14M3 10h10M3 15h6" />
            </svg>
            <select aria-label="Порядок новостей" value={sort} onChange={e => update('sort', e.target.value)}>
              {Object.entries(sorts).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select>
          </label>
          <label className="news-select">
            <select aria-label="Тема новостей" value={topic} onChange={e => update('topic', e.target.value)}>
              <option value="">Все темы</option>
              {options.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select>
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
              <path d="M3 6l5 5 5-5" />
            </svg>
          </label>
        </div>
      )}
      {hidden !== null && <div role="status" className="news-feedback news-restore">
        Скрыто из ленты <button type="button" onClick={() => void hide(hidden, false)}>Вернуть</button>
      </div>}
      {failed && <div role="alert" className="news-feedback">
        Не удалось обновить новости. <button type="button" onClick={() => setRefresh(n => n + 1)}>Повторить</button>
      </div>}
      {!items && !failed && <div className="news-loading" role="status">Загружаем прогнозы…</div>}
      {items && !failed && !cards.length && <div className="news-empty">
        <p>{topic ? 'По этой теме прогнозов пока нет.' : empty}</p>
        {topic || view !== 'active'
          ? <button type="button" onClick={() => update(topic ? 'topic' : 'view', '')}>Все доступные</button>
          : <div className="news-empty-actions">
              <button type="button" onClick={() => { setItems(null); setRefresh(n => n + 1); }}>Обновить</button>
              <Link to="/">К рынкам</Link>
            </div>}
      </div>}
      <NewsCards items={cards.slice(0, limit)} view={view} now={now} pendingId={pendingId}
                 onTrade={open} onHide={id => void hide(id, true)} />
      {cards.length > limit && <button className="news-more" type="button" onClick={() => setLimit(n => n + 12)}>Показать ещё</button>}
      {sheet}
    </>
  );
}
