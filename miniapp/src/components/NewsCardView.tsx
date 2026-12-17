// Atmospheric Zen Predictions card (inspired by m.dzen.ru/predictions):
// moody CSS mesh backdrop, top-left frosted «Новость» pill with AI summary drawer,
// bold white prediction question and crisp Да / Нет buttons at the bottom.
import { memo, useState } from 'react';
import { Link } from 'react-router-dom';
import type { MarketCard, NewsItem, NewsReaction, Side } from '../api';
import { formatEnds } from '../format';
import { splitPercents } from '../trade';
import { tg } from '../telegram';
import './news.css';

interface NewsCardViewProps {
  item: NewsItem;
  categoryLabel: string;
  pendingMarketId?: number | null;
  onReact: (item: NewsItem, reaction: NewsReaction) => void;
  onOpenSource: (item: NewsItem) => void;
  onDismiss: (item: NewsItem, muteSource?: boolean) => void;
  onTrade: (market: MarketCard, side: Side) => void;
}

const VIBE_COUNT = 6;

function vibeClass(item: NewsItem): string {
  const idx = Math.abs(item.id) % VIBE_COUNT;
  return `zen-vibe-${idx}`;
}

export const NewsCardView = memo(function NewsCardView({
  item,
  categoryLabel,
  pendingMarketId = null,
  onReact,
  onOpenSource,
  onDismiss,
  onTrade,
}: NewsCardViewProps) {
  const [briefOpen, setBriefOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  const liked = item.reaction === 'like';
  const disliked = item.reaction === 'dislike';
  const market = item.market;
  const pct = market ? splitPercents(market.prob) : null;
  const marketBusy = market !== null && pendingMarketId === market.id;
  const bodyText = item.ai_summary || item.summary;

  const openExternal = () => {
    onOpenSource(item);
    tg.openLink(item.url);
  };

  const toggleBrief = () => {
    if (!briefOpen) onOpenSource(item);
    setBriefOpen((v) => !v);
    setMenuOpen(false);
  };

  const ends = market ? formatEnds(market.closes_at) : '';
  const countdown = ends
    ? ends.startsWith('ещё ')
      ? `На прогноз осталось ${ends.slice(4)}`
      : ends
    : '';

  return (
    <article className={`zen-poster ${vibeClass(item)} ${disliked ? 'is-disliked' : ''}`}>
      <div className="zen-poster-glow" aria-hidden="true" />
      <div className="zen-poster-shade" aria-hidden="true" />

      <div className="zen-poster-inner">
        <div className="zen-poster-top">
          <button
            type="button"
            className={`zen-glass-pill ${briefOpen ? 'is-open' : ''}`}
            aria-expanded={briefOpen}
            onClick={toggleBrief}
          >
            <span>Новость</span>
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M14 4h6v6M20 4L10 14M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4" />
            </svg>
          </button>

          <div className="zen-poster-controls">
            <button
              type="button"
              className={`zen-glass-icon ${liked ? 'is-liked' : ''}`}
              aria-pressed={liked}
              aria-label="Интересно"
              onClick={() => onReact(item, liked ? null : 'like')}
            >
              👍
            </button>
            <button
              type="button"
              className={`zen-glass-icon ${disliked ? 'is-disliked' : ''}`}
              aria-pressed={disliked}
              aria-label="Меньше такого"
              onClick={() => onReact(item, disliked ? null : 'dislike')}
            >
              👎
            </button>
            <button
              type="button"
              className="zen-glass-icon"
              aria-label="Ещё действия"
              onClick={() => {
                setMenuOpen((v) => !v);
                setBriefOpen(false);
              }}
            >
              ⋯
            </button>
          </div>
        </div>

        {menuOpen && (
          <div className="zen-poster-popover" role="menu">
            <button
              type="button"
              className="zen-pop-btn"
              role="menuitem"
              onClick={() => {
                setMenuOpen(false);
                onDismiss(item, false);
              }}
            >
              Скрыть этот прогноз
            </button>
            {item.source_host && (
              <button
                type="button"
                className="zen-pop-btn is-danger"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  onDismiss(item, true);
                }}
              >
                Скрыть источник {item.source_name}
              </button>
            )}
          </div>
        )}

        {briefOpen && (
          <div className="zen-brief-drawer">
            <div className="zen-brief-head">
              <span className="zen-brief-source">
                {item.source_name} · {categoryLabel}
              </span>
              {item.ai_summary && <span className="zen-brief-ai">✦ ИИ</span>}
            </div>
            <div className="zen-brief-title">{item.title}</div>
            {bodyText && <p className="zen-brief-text">{bodyText}</p>}
            {item.tags.length > 0 && (
              <div className="zen-brief-tags">
                {item.tags.map((tag) => (
                  <span key={tag}>#{tag}</span>
                ))}
              </div>
            )}
            <button type="button" className="zen-brief-link" onClick={openExternal}>
              Читать новость в {item.source_name} ↗
            </button>
          </div>
        )}

        <div className="zen-poster-bottom">
          {item.reason && (
            <div className="zen-poster-reason">
              <span aria-hidden="true">✦</span> {item.reason} · {item.source_name}
            </div>
          )}

          {market ? (
            <>
              <h2 className="zen-poster-question">
                <Link to={`/market/${market.id}`} className="zen-poster-link">
                  {market.title}
                </Link>
              </h2>

              <div className="zen-poster-meta">
                {countdown}
                {countdown && pct ? ' · ' : ''}
                {pct ? `сейчас ДА ${pct.yes}%` : ''}
              </div>

              {market.status === 'open' && pct && (!market.submarkets || market.submarkets.length === 0) ? (
                <div className="zen-poster-actions">
                  <button
                    type="button"
                    className="zen-vote-btn"
                    disabled={marketBusy}
                    onClick={() => onTrade(market, 'yes')}
                  >
                    Да · {pct.yes}%
                  </button>
                  <button
                    type="button"
                    className="zen-vote-btn"
                    disabled={marketBusy}
                    onClick={() => onTrade(market, 'no')}
                  >
                    Нет · {pct.no}%
                  </button>
                </div>
              ) : (
                <Link to={`/market/${market.id}`} className="zen-vote-btn zen-vote-single">
                  Открыть прогноз →
                </Link>
              )}
            </>
          ) : (
            <>
              <h2 className="zen-poster-question">{item.title}</h2>
              <Link to={`/create?topic=${encodeURIComponent(item.title)}`} className="zen-vote-btn zen-vote-single">
                Создать прогноз →
              </Link>
            </>
          )}
        </div>
      </div>
    </article>
  );
});
