import { MarketFriends } from "./Social";
// Market card from docs/mockups/Market.dc.html: open / waiting / review / finished states.
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api, ApiError, fetchMarketEvidence, type HistoryPeriod, type MarketCard, type MarketDetail, type Money, type NotifyLevel, type SettlementReceipt, type Side, type SubmarketCard } from '../api';
import { lineYAt } from '../chartMotion';
import { AnimatedNumber } from '../components/AnimatedNumber';
import { Avatar } from '../components/Avatar';
import { BottomSheet } from '../components/BottomSheet';
import { ChatTag } from '../components/ChatTag';
import { FrameCaption } from '../components/FrameCaption';
import { LiveLine } from '../components/LiveLine';
import { MarketCardView } from '../components/MarketCardView';
import { useSell } from '../components/SellSheet';
import { Skeleton } from '../components/Skeleton';
import { ProbabilityOrb } from '../components/ProbabilityOrb';
import { look } from '../look';
import { useToast } from '../components/Toast';
import { useTradeSheet } from '../components/TradeSheet';
import { formatCompact, formatDayMonth, formatEnds, formatMoney, formatPercent, formatSigned, plural } from '../format';
import {
  afterStar,
  authorLine,
  botChatLink,
  buildChart,
  canSell,
  changeLabel,
  CHART,
  chartY,
  datesLine,
  heldSides,
  NOTIFY_LEVELS,
  notifyLevelLabel,
  outcomeLabel,
  periodChange,
  periodWord,
  PERIODS,
  pointIndexAt,
  positionAfterSell,
  positionStats,
  resolutionView,
  settledResult,
  sharesLabel,
  sharesOf,
  statusView,
  timeAgo,
  timeLeft,
  topMovesView,
  untilResult,
  type HistoryPoint,
} from '../market';
import { shareBrag, shareMarket } from '../links';
import { useSession } from '../session';
import { isTelegram, tg } from '../telegram';
import { applyProbability, sideLabel, splitPercents } from '../trade';
import './market.css';

type LoadState = 'loading' | 'ready' | 'notfound' | 'error';

export function MarketScreen() {
  const { id } = useParams();
  const marketId = Number(id);
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const toast = useToast();
  const { me } = useSession();

  const [market, setMarket] = useState<MarketDetail | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [categoryLabel, setCategoryLabel] = useState('');
  const [categoryLabels, setCategoryLabels] = useState<Map<string, string>>(() => new Map());
  const [bragging, setBragging] = useState(false);
  const [period, setPeriod] = useState<HistoryPeriod>('w');
  const [history, setHistory] = useState<{ period: HistoryPeriod; points: HistoryPoint[] } | null>(null);
  const [historyKey, setHistoryKey] = useState(0);
  const [reportOpen, setReportOpen] = useState(false);
  const [bellOpen, setBellOpen] = useState(false);
  // Bumped by every star or bell change: only the latest answer may set the level.
  const levelRequest = useRef(0);

  const marketRef = useRef<MarketDetail | null>(null);
  marketRef.current = market;
  const snapshot = useRef<MarketDetail | null>(null);

  useEffect(() => {
    if (!Number.isInteger(marketId) || marketId <= 0) {
      setState('notfound');
      return;
    }
    let cancelled = false;
    setState('loading');
    api
      .market(marketId)
      .then((m) => {
        if (cancelled) return;
        if (m.parent_id) {
          navigate(`/market/${m.parent_id}`, { replace: true });
          return;
        }
        setMarket(m);
        setState('ready');
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) {
          setState('notfound');
        } else {
          setError(err instanceof ApiError ? err.message : 'Что-то пошло не так. Попробуйте ещё раз.');
          setState('error');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [marketId, attempt]);

  const hasSubmarkets = !!(market?.submarkets && market.submarkets.length > 0);

  useEffect(() => {
    if (state !== 'ready' || hasSubmarkets) return;
    let cancelled = false;
    api
      .history(marketId, period)
      .then((res) => !cancelled && setHistory({ period, points: res.points }))
      .catch(() => !cancelled && setHistory({ period, points: [] }));
    return () => {
      cancelled = true;
    };
  }, [marketId, period, historyKey, state, hasSubmarkets]);

  const category = market?.category;
  useEffect(() => {
    if (!category) return;
    let cancelled = false;
    api
      .categories()
      .then((list) => {
        if (cancelled) return;
        setCategoryLabel(list.find((c) => c.slug === category)?.label ?? '');
        setCategoryLabels(new Map(list.map((c) => [c.slug, c.label])));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [category]);

  const remember = () => {
    if (!snapshot.current) snapshot.current = marketRef.current;
  };
  const restore = () => {
    if (snapshot.current) setMarket(snapshot.current);
    snapshot.current = null;
  };
  const commit = (fresh: MarketDetail) => {
    snapshot.current = null;
    if (fresh.id === marketId) {
      setMarket(fresh);
    } else {
      setMarket((prev) =>
        prev && prev.submarkets
          ? {
              ...prev,
              submarkets: prev.submarkets.map((s) =>
                s.id === fresh.id
                  ? {
                      ...s,
                      prob: fresh.prob,
                      change_24h: fresh.change_24h,
                      spark: fresh.spark,
                      participants: fresh.participants,
                      volume: fresh.volume,
                      status: fresh.status,
                      outcome: fresh.outcome,
                      can_trade: fresh.can_trade,
                      trade_block: fresh.trade_block,
                      max_amount: fresh.max_amount,
                      my_position: fresh.my_position,
                      trades: fresh.trades,
                      top_moves: fresh.top_moves,
                      resolution: fresh.resolution,
                    }
                  : s,
              ),
            }
          : prev,
      );
      api
        .market(marketId)
        .then((parentFresh) => setMarket(parentFresh))
        .catch(() => {});
    }
    setHistoryKey((k) => k + 1);
  };

  const trade = useTradeSheet({
    onOptimistic: (id, prob) => {
      remember();
      setMarket((m) => {
        if (!m) return m;
        if (m.id === id) return applyProbability(m, prob);
        if (m.submarkets?.some((s) => s.id === id)) {
          return {
            ...m,
            submarkets: m.submarkets.map((s) => (s.id === id ? applyProbability(s, prob) : s)),
          };
        }
        return m;
      });
    },
    onCommit: (result) => commit(result.market),
    onRollback: restore,
  });

  const sell = useSell({
    onOptimistic: (id, side, proceeds) => {
      remember();
      setMarket((m) => {
        if (!m) return m;
        if (m.id === id && m.my_position) {
          return { ...m, my_position: positionAfterSell(m.my_position, side, proceeds) };
        }
        if (m.submarkets?.some((s) => s.id === id)) {
          return {
            ...m,
            submarkets: m.submarkets.map((s) =>
              s.id === id && s.my_position ? { ...s, my_position: positionAfterSell(s.my_position, side, proceeds) } : s,
            ),
          };
        }
        return m;
      });
    },
    onCommit: (result) => commit(result.market),
    onRollback: restore,
  });

  const toggleStar = useCallback(() => {
    const m = marketRef.current;
    if (!m) return;
    const starred = !m.starred;
    tg.HapticFeedback.selection();
    setMarket((prev) => (prev ? { ...prev, starred } : prev));
    const request = ++levelRequest.current;
    api
      .star(m.id, starred)
      .then((res) => {
        // The star sets «Всё», removing it brings back the default level.
        if (request === levelRequest.current) setMarket((prev) => (prev ? afterStar(prev, res) : prev));
      })
      .catch((err: unknown) => {
        setMarket((prev) => (prev ? { ...prev, starred: !starred } : prev));
        toast(err instanceof ApiError ? err.message : 'Не получилось. Попробуйте ещё раз.', 'error');
      });
  }, [toast]);

  const pickLevel = useCallback(
    (level: NotifyLevel) => {
      const m = marketRef.current;
      setBellOpen(false);
      if (!m || !m.notify_level || m.notify_level === level) return;
      const before = m.notify_level;
      tg.HapticFeedback.selection();
      setMarket((prev) => (prev ? { ...prev, notify_level: level } : prev));
      const request = ++levelRequest.current;
      api
        .setNotifyLevel(m.id, level)
        .then((res) => {
          if (request === levelRequest.current) setMarket((prev) => (prev ? { ...prev, notify_level: res.level } : prev));
        })
        .catch((err: unknown) => {
          if (request === levelRequest.current) setMarket((prev) => (prev ? { ...prev, notify_level: before } : prev));
          toast(err instanceof ApiError ? err.message : 'Не получилось. Попробуйте ещё раз.', 'error');
        });
    },
    [toast],
  );

  const share = useCallback(() => {
    const m = marketRef.current;
    if (!m || !me) return;
    void shareMarket(m, me.referral_link);
  }, [me]);

  // «Карточка-хвастовство» (T49): only my own tap shows my side to others.
  const brag = useCallback(() => {
    const m = marketRef.current;
    if (!m || !me || bragging) return;
    setBragging(true);
    shareBrag(m, me.referral_link)
      .catch((err: unknown) => {
        if (err instanceof ApiError) setMarket((prev) => (prev ? { ...prev, can_brag: false } : prev));
        toast(err instanceof ApiError ? err.message : 'Не получилось. Попробуйте ещё раз.', 'error');
      })
      .finally(() => setBragging(false));
  }, [me, bragging, toast]);

  // «Сейчас открыто»: a forecast on one of those markets updates its card in place.
  const openTrade = useTradeSheet({
    onCommit: (result) => setMarket((prev) => (prev ? withOpenCard(prev, result.market) : prev)),
  });
  const starOpen = useCallback(
    (card: MarketCard) => {
      const starred = !card.starred;
      tg.HapticFeedback.selection();
      const flip = (value: boolean) =>
        setMarket((prev) =>
          prev && prev.open_now
            ? { ...prev, open_now: prev.open_now.map((c) => (c.id === card.id ? { ...c, starred: value } : c)) }
            : prev,
        );
      flip(starred);
      api.star(card.id, starred).catch((err: unknown) => {
        flip(!starred);
        toast(err instanceof ApiError ? err.message : 'Не получилось. Попробуйте ещё раз.', 'error');
      });
    },
    [toast],
  );
  const tradeOpen = useCallback((card: MarketCard, side: Side) => void openTrade.open(card, side), [openTrade.open]);

  const openDispute = useCallback(() => {
    if (!marketRef.current) return;
    const link = botChatLink(me?.referral_link, `dispute_${marketRef.current.id}`);
    if (!link) return;
    tg.openTelegramLink(link);
    api.event('open_bot', { market: marketRef.current.id, reason: 'dispute' }).catch(() => {});
  }, [me]);

  const report = useCallback(() => {
    const m = marketRef.current;
    setReportOpen(false);
    if (!m) return;
    api
      .report(m.id)
      .then(() => toast('Жалоба отправлена. Спасибо, что сообщили!'))
      .catch((err: unknown) => toast(err instanceof ApiError ? err.message : 'Не получилось. Попробуйте ещё раз.', 'error'));
  }, [toast]);

  const back = () => {
    if (window.history.state && window.history.state.idx > 0) navigate(-1);
    else navigate('/', { replace: true });
  };

  const header = (
    <header className="mk-header">
      {isTelegram() ? (
        <span className="mk-header-side" />
      ) : (
        <button type="button" className="mk-icon-button" aria-label="Назад" onClick={back}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M15 5l-7 7 7 7" />
          </svg>
        </button>
      )}
      <span className="mk-header-title">Рынок</span>
      <div className="mk-header-side mk-header-actions">
        {market && (
          <>
            <button type="button" className="mk-icon-button" aria-label="Поделиться" onClick={share} disabled={!me}>
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M12 15V4M7.5 8.5L12 4l4.5 4.5" />
                <path d="M5 13v5.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V13" />
              </svg>
            </button>
            {market.notify_level && (
              <button
                type="button"
                className="mk-icon-button"
                aria-haspopup="dialog"
                aria-label={`Уведомления о рынке: ${notifyLevelLabel(market.notify_level)}`}
                onClick={() => {
                  tg.HapticFeedback.selection();
                  setBellOpen(true);
                }}
              >
                <BellIcon level={market.notify_level} />
              </button>
            )}
            <button
              type="button"
              className="mk-icon-button"
              aria-pressed={market.starred}
              aria-label={market.starred ? 'Не следить за рынком' : 'Следить за рынком'}
              onClick={toggleStar}
            >
              <StarIcon on={market.starred} />
            </button>
          </>
        )}
      </div>
    </header>
  );

  if (state === 'loading' || (state === 'ready' && !market)) {
    return (
      <div className="screen mk" aria-busy="true">
        {header}
        <MarketSkeleton />
      </div>
    );
  }

  if (state === 'notfound' || state === 'error') {
    return (
      <div className="screen mk">
        {header}
        <div className="mk-message" role="alert">
          <h1 className="screen-title">{state === 'notfound' ? 'Рынок не найден' : 'Не удалось загрузить рынок'}</h1>
          <p className="sub">
            {state === 'notfound' ? 'Возможно, его скрыли или ссылка устарела.' : error}
          </p>
          {state === 'error' ? (
            <button type="button" className="button-secondary" onClick={() => setAttempt((n) => n + 1)}>
              Повторить
            </button>
          ) : (
            <button type="button" className="button-secondary" onClick={() => navigate('/', { replace: true })}>
              К ленте
            </button>
          )}
        </div>
      </div>
    );
  }

  const m = market!;
  const isMulti = !!(m.submarkets && m.submarkets.length > 0);
  const view = statusView(m.status);
  const pct = splitPercents(m.prob);
  const stats = !isMulti && m.my_position ? positionStats(m.my_position) : null;
  const sides = !isMulti ? heldSides(m.my_position) : [];
  const showPosition = !isMulti && !!stats && sides.length > 0 && (view.phase === 'open' || view.phase === 'closed' || view.phase === 'review');
  const sellable = !isMulti && canSell(m);
  const until = untilResult(m.resolves_at);
  const blocked = !m.can_trade || view.phase !== 'open';
  const blockText = m.trade_block ?? (m.is_creator ? 'Создатель рынка не может делать прогнозы на свой рынок.' : 'Приём прогнозов закрыт.');

  const multiTrades = isMulti
    ? [...(m.submarkets ?? []).flatMap((s) => s.trades ?? [])]
        .sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime())
        .slice(0, 20)
    : m.trades;
  const multiTopMoves = isMulti
    ? [...(m.submarkets ?? []).flatMap((s) => s.top_moves ?? [])]
        .sort((a, b) => Math.abs(b.to - b.from) - Math.abs(a.to - a.from))
        .slice(0, 3)
    : m.top_moves;

  return (
    <div className="screen mk">
      {header}

      <div className="mk-body">
        <div className="mk-meta">
          <span>{[categoryLabel, formatEnds(m.closes_at)].filter(Boolean).join(' · ')}</span>
          {m.chat && <ChatTag chat={m.chat} />}
          <span className={`mk-status is-${view.tone}`}>{view.label}</span>
        </div>

        <h1 className="mk-title">{m.title}</h1>

        <div className="mk-author">
          {/* Last week's top-3 ring (spec E12.3). */}
          <Avatar name={m.author.display_name} photo={m.author.photo_url} size={32} frame={m.author.frame} />
          <div className="mk-author-text">
            <span className="mk-author-name">{m.author.display_name}</span>
            <FrameCaption frame={m.author.frame} />
            <span className="sub small">{authorLine(m.author)}</span>
          </div>
        </div>

        {view.phase === 'closed' && (
          <section className="card mk-section" aria-label="Ждём итог">
            <span className="mk-section-title">Приём прогнозов закрыт</span>
            <p className="mk-text sub">
              Ждём итог от создателя: бот спросит его {formatDayMonth(m.resolves_at)}. Если автор промолчит, итог смогут
              предложить участники.
            </p>
          </section>
        )}

        {view.phase === 'review' && m.resolution && (
          <ReviewSection
            market={m}
            disputed={m.status === 'disputed'}
            disputeCost={me?.limits.dispute_cost}
            onDispute={openDispute}
          />
        )}

        {view.phase === 'resolved' && <ResolvedSection market={m} />}

        {view.phase === 'resolved' && m.can_brag && (
          <section className="card mk-section" aria-label="Поделиться результатом">
            <button type="button" className="button-primary button-block" onClick={brag} disabled={!me || bragging}>
              Поделиться
            </button>
            <p className="mk-text sub small">Твой результат увидят только те, кому отправишь карточку.</p>
          </section>
        )}

        {view.phase === 'annulled' && (
          <section className="card mk-section" aria-label="Итог">
            <span className="sub small">Итог</span>
            <span className="mk-outcome">Отменён</span>
            {!m.settlement_receipt && <p className="mk-text">Рынок отменён.</p>}
          </section>
        )}

        {m.settlement_receipt && (view.phase === 'resolved' || view.phase === 'annulled') && (
          <Receipt key={`receipt-${m.id}`} receipt={m.settlement_receipt} linked={search.get('receipt') === '1'} />
        )}

        {isMulti ? (
          <>
            <MultiChartSection
              submarkets={m.submarkets!}
              period={period}
              historyKey={historyKey}
              onPeriod={(p) => {
                if (p === period) return;
                tg.HapticFeedback.selection();
                setPeriod(p);
              }}
            />

            <MultiOptionsSection
              market={m}
              submarkets={m.submarkets!}
              phase={view.phase}
              sellingId={sell.sellingId}
              onTrade={(sub, side) =>
                void trade.open(
                  {
                    ...m,
                    ...sub,
                    title: sub.label ? `${m.title} — ${sub.label}` : sub.title,
                  } as MarketDetail,
                  side,
                )
              }
              onSell={(sub, side) =>
                sell.request(
                  {
                    id: sub.id,
                    title: sub.label ? `${m.title} — ${sub.label}` : sub.title,
                    prob: sub.prob,
                    position: sub.my_position!,
                    b: sub.b ?? m.b,
                  },
                  side,
                )
              }
            />
          </>
        ) : (
          <>
          {look === 'oracle' && <ProbabilityOrb prob={m.prob} />}
          <ChartSection
            prob={m.prob}
            change24h={m.change_24h}
            period={period}
            history={history && history.period === period ? history.points : null}
            onPeriod={(p) => {
              if (p === period) return;
              tg.HapticFeedback.selection();
              setPeriod(p);
            }}
          />
          </>
        )}

        <div className="mk-tiles">
          <Tile label="Участники" value={formatMoney(m.participants, 0)} />
          <Tile label="Объём" value={formatCompact(m.volume)} />
          {until ? <Tile label="До итога" value={until} /> : <Tile label="Итог" value={formatDayMonth(m.resolves_at)} />}
        </div>

        {showPosition && stats && (
          <section className="card mk-section" aria-label="Моя позиция">
            <div className="mk-row">
              <span className="mk-section-title">Твоя позиция</span>
              <span className="mk-chips">
                {sides.map((side) => (
                  <span key={side} className={`mk-side-chip is-${side}`}>
                    {sideLabel(side)} · {sharesLabel(sharesOf(m.my_position!, side))}
                  </span>
                ))}
              </span>
            </div>
            <div className="mk-figures">
              <Figure label="Вложено" value={formatMoney(stats.spent, 0)} />
              <Figure label="Стоит сейчас" value={formatMoney(stats.value, 0)} />
              {sides.length === 1 ? (
                <Figure label="Если угадаешь" value={formatMoney(Math.floor(stats.payout), 0)} />
              ) : (
                <>
                  <Figure label="Если ДА" value={formatMoney(Math.floor(stats.payoutYes), 0)} />
                  <Figure label="Если НЕТ" value={formatMoney(Math.floor(stats.payoutNo), 0)} />
                </>
              )}
            </div>
            {sellable && (
              <div className={sides.length > 1 ? 'mk-sell-row' : undefined}>
                {sides.map((side) => (
                  <button
                    key={side}
                    type="button"
                    className="mk-outline-button"
                    disabled={sell.sellingId === m.id}
                    onClick={() =>
                      sell.request(
                        { id: m.id, title: m.title, prob: m.prob, position: m.my_position!, b: m.b },
                        side,
                      )
                    }
                  >
                    Продать {sideLabel(side)}
                  </button>
                ))}
              </div>
            )}
          </section>
        )}

        {m.open_now && (view.phase === 'resolved' || view.phase === 'annulled') && (
          <>
            <h2 className="mk-section-title">Сейчас открыто</h2>
            {m.open_now.length > 0 ? (
              m.open_now.map((card) => (
                <MarketCardView
                  key={card.id}
                  market={card}
                  categoryLabel={categoryLabels.get(card.category) ?? ''}
                  pending={openTrade.pendingId === card.id}
                  onTrade={tradeOpen}
                  onStar={starOpen}
                />
              ))
            ) : (
              <button type="button" className="button-secondary button-block" onClick={() => navigate('/create')}>
                Создать свой рынок
              </button>
            )}
          </>
        )}

        <section className="card mk-section" aria-label="Как определяем результат">
          <h2 className="mk-section-title">Как определяем результат</h2>
          <p className="mk-text sub">{m.criteria}</p>
          <p className="mk-text small sub">{datesLine(m.closes_at, m.resolves_at)}</p>
        </section>

        <TopMovesSection moves={multiTopMoves} />

        <TradesSection trades={multiTrades} />

        {!m.chat && <MarketFriends key={m.id} id={m.id} spent={JSON.stringify(m.submarkets?.map(s => s.my_position?.spent) ?? m.my_position?.spent)} />}

        {!m.is_creator && (
          <button type="button" className="mk-link-button" onClick={() => setReportOpen(true)}>
            Пожаловаться
          </button>
        )}
      </div>

      {!isMulti && (view.phase === 'open' || view.phase === 'closed') ? (
        <div className="mk-footer">
          {blocked ? (
            <p className="mk-block" role="note">
              {blockText}
            </p>
          ) : (
            <div className="mk-actions">
              <button type="button" className="mk-buy is-yes" onClick={() => void trade.open(m, 'yes')}>
                ДА · {pct.yes}%
              </button>
              <button type="button" className="mk-buy is-no" onClick={() => void trade.open(m, 'no')}>
                НЕТ · {pct.no}%
              </button>
            </div>
          )}
        </div>
      ) : isMulti && blocked && (view.phase === 'open' || view.phase === 'closed') ? (
        <div className="mk-footer">
          <p className="mk-block" role="note">
            {blockText}
          </p>
        </div>
      ) : null}

      {trade.sheet}
      {openTrade.sheet}
      {sell.sheet}
      <BottomSheet open={bellOpen} onClose={() => setBellOpen(false)} label="Уведомления о рынке">
        <div className="mk-confirm">
          <div className="mk-section-title">Уведомления о рынке</div>
          <div role="radiogroup" aria-label="Уровень уведомлений" className="mk-levels">
            {NOTIFY_LEVELS.map((o) => {
              const on = m.notify_level === o.level;
              return (
                <button
                  key={o.level}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  className={`mk-level ${on ? 'is-on' : ''}`}
                  onClick={() => pickLevel(o.level)}
                >
                  <span className="mk-level-radio" aria-hidden="true">
                    <span />
                  </span>
                  <span className="mk-level-text">
                    <span className="mk-level-label">{o.label}</span>
                    <span className="sub small">{o.hint}</span>
                  </span>
                </button>
              );
            })}
          </div>
          <p className="mk-text sub small">Вопросы о том, чем закончился рынок, и споры приходят всегда.</p>
        </div>
      </BottomSheet>
      <BottomSheet open={reportOpen} onClose={() => setReportOpen(false)} label="Жалоба на рынок">
        <div className="mk-confirm">
          <div className="mk-section-title">Пожаловаться на рынок?</div>
          <p className="mk-text sub">
            Если вопрос нарушает правила или на него нельзя однозначно ответить, его проверит модератор. После трёх жалоб рынок
            скрывается до решения.
          </p>
          <button type="button" className="button-primary button-block is-ink" onClick={report}>
            Пожаловаться
          </button>
          <button type="button" className="button-secondary button-block" onClick={() => setReportOpen(false)}>
            Отмена
          </button>
        </div>
      </BottomSheet>
    </div>
  );
}

function StarIcon({ on }: { on: boolean }) {
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill={on ? 'var(--gold)' : 'none'}
      stroke={on ? 'var(--gold)' : 'var(--sub)'}
      strokeWidth="1.8"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" />
    </svg>
  );
}

/** Bell of the market: filled for «Всё», plain for «Только итог», crossed out for «Ничего». */
function BellIcon({ level }: { level: NotifyLevel }) {
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill={level === 'all' ? 'currentColor' : 'none'}
      stroke={level === 'none' ? 'var(--sub)' : 'currentColor'}
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z" />
      <path d="M10 20.5a2 2 0 0 0 4 0" fill="none" />
      {level === 'none' && <path d="M4 4l16 16" />}
    </svg>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="mk-tile">
      <span className="sub small">{label}</span>
      <span className="mk-tile-value">{value}</span>
    </div>
  );
}

function Figure({ label, value, extra }: { label: string; value: string; extra?: ReactNode }) {
  return (
    <div className="mk-figure">
      <span className="sub small">{label}</span>
      <span className="mk-figure-value">
        {value}
        {extra}
      </span>
    </div>
  );
}

/** The photo of the result, only when there is one: a result without a photo is a normal result (phase 3d). */
function Evidence({ url, compact = false }: { url: string | null; compact?: boolean }) {
  const [photo, setPhoto] = useState<{ source: string; objectUrl: string | null } | null>(null);
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    let objectUrl: string | undefined;
    fetchMarketEvidence(url, controller.signal).then((blob) => {
      if (controller.signal.aborted) return;
      objectUrl = URL.createObjectURL(blob);
      setPhoto({ source: url, objectUrl });
    }).catch(() => {
      if (!controller.signal.aborted) setPhoto({ source: url, objectUrl: null });
    });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);

  if (!url || photo?.source !== url) return null;
  if (!photo.objectUrl) return <p>Фото-доказательство недоступно.</p>;
  return (
    <a
      className={`mk-evidence ${compact ? 'is-compact' : ''}`}
      href={photo.objectUrl}
      target="_blank"
      rel="noopener noreferrer"
      aria-label="Открыть фото-доказательство"
    >
      <img src={photo.objectUrl} alt="Фото-доказательство от автора" loading="lazy" />
    </a>
  );
}

function ReviewSection({
  market,
  disputed,
  disputeCost,
  onDispute,
}: {
  market: MarketDetail;
  disputed: boolean;
  disputeCost?: string;
  onDispute: () => void;
}) {
  const r = market.resolution!;
  const rv = resolutionView(r);
  const left = timeLeft(r.dispute_until);
  const proposed = r.proposed_outcome;
  const subs = market.submarkets && market.submarkets.length > 0 ? market.submarkets : null;
  const tone = !subs && proposed === 'yes' ? 'is-yes' : !subs && proposed === 'no' ? 'is-no' : '';
  let payoutNote = '';
  if (subs && proposed !== 'cancel') {
    let totalPayout = 0;
    let hasPos = false;
    for (const sub of subs) {
      const subProp = sub.resolution?.proposed_outcome;
      if (sub.my_position && (subProp === 'yes' || subProp === 'no')) {
        hasPos = true;
        totalPayout += settledResult(sub.my_position, subProp).payout;
      }
    }
    if (hasPos) {
      payoutNote = ` Твоя ожидаемая выплата: ${formatMoney(Math.floor(totalPayout), 0)}.`;
    }
  } else if (market.my_position && (proposed === 'yes' || proposed === 'no')) {
    const { payout } = settledResult(market.my_position, proposed);
    payoutNote = ` Твоя выплата при ${sideLabel(proposed)}: ${formatMoney(Math.floor(payout), 0)}.`;
  }
  return (
    <section className="card mk-section" aria-label="Итог на проверке">
      <div className="mk-row is-baseline">
        <span className="sub small">{rv.source}</span>
        <span className="sub small mk-strong">
          {disputed ? 'Спор у модератора' : left ? `Окно спора: ${left}` : 'Окно спора закрыто'}
        </span>
      </div>
      {subs && proposed !== 'cancel' ? (
        <div className="mk-chips">
          {subs.map((sub) => {
            const sp = sub.resolution?.proposed_outcome;
            const sTone = sp === 'yes' ? 'is-yes' : sp === 'no' ? 'is-no' : '';
            return (
              <span key={sub.id} className={`mk-side-chip ${sTone}`}>
                {sub.label}: {sp === 'yes' || sp === 'no' ? sideLabel(sp) : '—'}
              </span>
            );
          })}
        </div>
      ) : (
        <span className={`mk-outcome ${tone}`}>{proposed === 'cancel' ? 'Отменить рынок' : outcomeLabel(proposed)}</span>
      )}
      <Evidence url={rv.evidence} />
      {rv.link ? (
        <a className="mk-text" href={rv.link} target="_blank" rel="noopener noreferrer">
          Источник
        </a>
      ) : (
        r.note && <p className="mk-text">{r.note}</p>
      )}
      <p className="mk-text sub small">
        {disputed
          ? 'Итог оспорили — решение примет модератор, оно окончательное.'
          : `Если никто не оспорит итог, выплаты придут автоматически.${payoutNote}`}
      </p>
      {r.can_dispute && (
        <>
          <button type="button" className="mk-outline-button" onClick={onDispute}>
            Оспорить итог{disputeCost ? ` · ${formatMoney(disputeCost, 0)} монет` : ''}
          </button>
          <p className="mk-text sub small">Спор принимает бот: он спросит подтверждение перед списанием монет.</p>
        </>
      )}
    </section>
  );
}

/** A forecast made from «Сейчас открыто»: the card (or its option) takes the fresh price and my side. */
function withOpenCard(market: MarketDetail, fresh: MarketDetail): MarketDetail {
  if (!market.open_now) return market;
  const update = <T extends MarketCard | SubmarketCard>(card: T): T => ({
    ...card,
    prob: fresh.prob,
    change_24h: fresh.change_24h,
    spark: fresh.spark,
    participants: fresh.participants,
    volume: fresh.volume,
    my_side: fresh.my_side,
  });
  return {
    ...market,
    open_now: market.open_now.map((card) => {
      if (card.id === fresh.id) return update(card);
      if (card.submarkets?.some((s) => s.id === fresh.id)) {
        return { ...card, submarkets: card.submarkets.map((s) => (s.id === fresh.id ? update(s) : s)) };
      }
      return card;
    }),
  };
}

export function Receipt({ receipt, linked }: { receipt: SettlementReceipt; linked: boolean }) {
  const block = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    if (linked) block.current?.scrollIntoView({ block: 'center' });
  }, [linked]);

  const total = Number(receipt.total);
  const tone = total > 0 ? 'is-up' : total < 0 ? 'is-down' : '';
  return (
    <details className="card mk-receipt" ref={block} open={linked || undefined}>
      <summary>
        <span>
          <strong>Квитанция</strong>
          <small className="sub">Твой расчёт по рынку</small>
        </span>
        <strong className={tone}>{formatSigned(total)}</strong>
        <span className="mk-receipt-chevron" aria-hidden="true" />
      </summary>
      <dl>
        {receipt.lines.map(({ kind, label, amount }) => (
          <div key={kind}>
            <dt>{label}</dt>
            <dd>{formatSigned(amount)}</dd>
          </div>
        ))}
        <div className="mk-receipt-total">
          <dt>Итого, монет</dt>
          <dd className={tone}>{formatSigned(total)}</dd>
        </div>
      </dl>
      {receipt.hold_comparison && <HoldComparison comparison={receipt.hold_comparison} />}
    </details>
  );
}

function comparisonAmount(value: Money, signed = true): string {
  // Keep the exact two decimal places supplied by the API, including trailing zeros.
  const [whole, cents = '00'] = value.replace(/^-/, '').split('.');
  const amount = `${formatMoney(whole, 0)},${cents}`;
  if (!signed || amount === '0,00') return amount;
  return (value.startsWith('-') ? '−' : '+') + amount;
}

function HoldComparison({ comparison }: { comparison: NonNullable<SettlementReceipt['hold_comparison']> }) {
  const { actual, if_held, difference, sales_count } = comparison;
  const skipped = sales_count === 1 ? 'одну продажу' : `${sales_count} ${plural(sales_count, 'продажу', 'продажи', 'продаж')}`;
  const delta = Number(difference);
  const change = delta === 0
    ? 'Результат был бы таким же.'
    : `Было бы на ${comparisonAmount(difference, false)} ${delta > 0 ? 'больше' : 'меньше'}.`;

  return (
    <details className="mk-hold-comparison">
      <summary>
        <span>
          <strong>А если бы я не продавал?</strong>
          <small className="sub">От последней покупки до итога</small>
        </span>
        <span className="mk-receipt-chevron" aria-hidden="true" />
      </summary>
      <div className="mk-hold-content">
        <p className="sub">Итог сделок с комиссиями, монет</p>
        <dl>
          <div>
            <dt>Фактически</dt>
            <dd>{comparisonAmount(actual)}</dd>
          </div>
          <div>
            <dt>Если бы держал</dt>
            <dd>{comparisonAmount(if_held)}</dd>
          </div>
        </dl>
        <p className="mk-hold-difference">{change}</p>
        <p className="sub">
          Пропускаем только {skipped} после последней покупки на этом рынке. Исход остаётся тем же.
        </p>
      </div>
    </details>
  );
}

function ResolvedSection({ market }: { market: MarketDetail }) {
  const subs = market.submarkets && market.submarkets.length > 0 ? market.submarkets : null;
  const outcome = market.outcome;
  let result: { payout: number; profit: number } | null = null;
  let totalSpent = 0;
  if (subs) {
    let payout = 0;
    let profit = 0;
    for (const sub of subs) {
      if (sub.my_position && sub.outcome && Number(sub.my_position.spent) > 0) {
        const sr = settledResult(sub.my_position, sub.outcome);
        payout += sr.payout;
        profit += sr.profit;
        totalSpent += Number(sub.my_position.spent);
      }
    }
    if (totalSpent > 0) result = { payout, profit };
  } else if (market.my_position && outcome) {
    result = settledResult(market.my_position, outcome);
    totalSpent = Number(market.my_position.spent);
  }
  const payoutLine = market.settlement_receipt?.lines.find((entry) => entry.kind === 'payout');
  const rv = resolutionView(market.resolution);
  return (
    <section className="card mk-section mk-resolved" aria-label="Итог">
      <div className="mk-resolved-text">
        <span className="sub small">Итог</span>
        {subs ? (
          <div className="mk-chips">
            {subs.map((sub) => (
              <span key={sub.id} className={`mk-side-chip ${sub.outcome === 'yes' ? 'is-yes' : sub.outcome === 'no' ? 'is-no' : ''}`}>
                {sub.label}: {outcomeLabel(sub.outcome)}
              </span>
            ))}
          </div>
        ) : (
          <span className={`mk-outcome ${outcome === 'yes' ? 'is-yes' : outcome === 'no' ? 'is-no' : ''}`}>{outcomeLabel(outcome)}</span>
        )}
        {payoutLine && <span className="mk-result">Выплата {formatMoney(payoutLine.amount)}</span>}
        {!market.settlement_receipt && result && totalSpent > 0 && (
          <span className="mk-result">
            Ты получил {formatMoney(Math.floor(result.payout), 0)}{' '}
            <span className={result.profit >= 0 ? 'is-up' : 'is-down'}>({formatSigned(Math.round(result.profit), 0)})</span>
          </span>
        )}
        {(rv.byParticipant || rv.byAi) && <span className="sub small mk-by-participant">{rv.source}</span>}
        {rv.link && (
          <a className="sub small" href={rv.link} target="_blank" rel="noopener noreferrer">
            Источник
          </a>
        )}
      </div>
      <Evidence url={rv.evidence} compact />
    </section>
  );
}

function ChartSection({
  prob,
  change24h,
  period,
  history,
  onPeriod,
}: {
  prob: number;
  change24h: number;
  period: HistoryPeriod;
  history: HistoryPoint[] | null;
  onPeriod: (p: HistoryPeriod) => void;
}) {
  const chart = useMemo(() => buildChart(history ?? []), [history]);
  const probs = useMemo(() => chart.points.map((pt) => ({ x: pt.x, y: pt.p })), [chart]);
  const [hover, setHover] = useState<number | null>(null);
  // While the line draws itself the big number runs along with its tip.
  const [headX, setHeadX] = useState<number | null>(null);
  useEffect(() => setHover(null), [history]);

  const word = periodWord(period);
  const change = history ? periodChange(history) : period === 'd' ? Math.round(change24h) : null;
  const first = history?.[0];
  const last = history?.[history.length - 1];

  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    if (chart.points.length === 0 || headX !== null) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * CHART.width;
    const i = pointIndexAt(chart.points, Math.min(x, CHART.plotWidth));
    if (i !== hover) setHover(i);
  };

  const hp = hover !== null ? chart.points[hover] : null;
  const boxX = hp ? Math.min(Math.max(hp.x - 52, 0), CHART.plotWidth - 104) : 0;

  return (
    <section className="card mk-section mk-chart" aria-label="Вероятность во времени">
      <div className="mk-row is-end">
        <div className="mk-prob">
          {headX !== null && probs.length > 0 ? (
            <span className="mk-pct" style={{ fontVariantNumeric: 'tabular-nums' }}>
              {formatPercent(lineYAt(probs, headX, 'step'))}
            </span>
          ) : (
            <AnimatedNumber value={prob * 100} format={(n) => Math.round(n) + '%'} className="mk-pct" />
          )}
          <span className="sub small">вероятность ДА</span>
        </div>
        {change !== null && <span className={`mk-delta ${change >= 0 ? 'is-up' : 'is-down'}`}>{changeLabel(change, word)}</span>}
      </div>

      {history === null ? (
        <Skeleton height={180} radius={12} />
      ) : (
        <svg
          className="mk-chart-svg live-chart"
          viewBox={`0 0 ${CHART.width} ${CHART.height}`}
          role="img"
          aria-label={
            first && last
              ? `Вероятность ДА ${word}: от ${formatPercent(first.p)} до ${formatPercent(last.p)}`
              : `Вероятность ДА ${word}`
          }
          onPointerMove={onMove}
          onPointerDown={onMove}
          onPointerLeave={() => setHover(null)}
        >
          {[0.75, 0.5, 0.25, 0].map((p) => (
            <line key={p} x1="0" y1={chartY(p)} x2={CHART.plotWidth} y2={chartY(p)} className="mk-grid" />
          ))}
          {[0.75, 0.5, 0.25].map((p) => (
            <text key={p} x={CHART.width} y={chartY(p) + 4} textAnchor="end" className="mk-axis">
              {Math.round(p * 100)}%
            </text>
          ))}
          <LiveLine
            points={chart.points}
            line={chart.line}
            area={chart.area}
            curve="step"
            showEnd={hp === null}
            onDraw={setHeadX}
          />
          {hp && (
            <g>
              <line x1={hp.x} y1="10" x2={hp.x} y2={CHART.bottom} className="mk-cursor" />
              <circle cx={hp.x} cy={hp.y} r="4" className="mk-dot" />
              <rect x={boxX} y="0" width="104" height="38" rx="8" className="mk-tip" />
              <text x={boxX + 10} y="16" className="mk-tip-value">
                ДА {formatPercent(hp.p)}
              </text>
              <text x={boxX + 10} y="31" className="mk-tip-ago">
                {timeAgo(hp.t)}
              </text>
            </g>
          )}
          {first && (
            <text x="0" y="172" className="mk-axis">
              {timeAgo(first.t)}
            </text>
          )}
          <text x={CHART.plotWidth} y="172" textAnchor="end" className="mk-axis">
            сейчас
          </text>
        </svg>
      )}

      <div role="group" aria-label="Период" className="mk-periods">
        {PERIODS.map((p) => (
          <button
            key={p.key}
            type="button"
            className={`chip-button ${p.key === period ? 'is-active' : ''}`}
            aria-pressed={p.key === period}
            onClick={() => onPeriod(p.key)}
          >
            {p.label}
          </button>
        ))}
      </div>
    </section>
  );
}

const MULTI_CHART_COLORS = look === 'oracle' ? ['#FFB03B', '#8DB7FF', '#FF6A52'] : ['#2563EB', '#F59E0B', '#EA580C'];

function MultiChartSection({
  submarkets,
  period,
  historyKey,
  onPeriod,
}: {
  submarkets: SubmarketCard[];
  period: HistoryPeriod;
  historyKey: number;
  onPeriod: (p: HistoryPeriod) => void;
}) {
  const topSubs = useMemo(() => {
    return [...submarkets]
      .sort((a, b) => Number(b.volume || 0) - Number(a.volume || 0) || b.prob - a.prob)
      .slice(0, 3);
  }, [submarkets]);

  const topIdsKey = topSubs.map((s) => s.id).join(',');

  const [histories, setHistories] = useState<{
    key: string;
    byId: Record<number, HistoryPoint[]>;
  } | null>(null);
  const [hoverX, setHoverX] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    const reqKey = `${topIdsKey}-${period}-${historyKey}`;
    Promise.all(
      topSubs.map((sub) =>
        api
          .history(sub.id, period)
          .then((res) => [sub.id, res.points] as const)
          .catch(() => [sub.id, [] as HistoryPoint[]] as const),
      ),
    ).then((entries) => {
      if (cancelled) return;
      const byId: Record<number, HistoryPoint[]> = {};
      for (const [id, pts] of entries) {
        byId[id] = pts;
      }
      setHistories({ key: reqKey, byId });
    });
    return () => {
      cancelled = true;
    };
  }, [topIdsKey, period, historyKey, topSubs]);

  useEffect(() => setHoverX(null), [period, topIdsKey]);

  const series = useMemo(() => {
    if (!histories) return [];
    return topSubs.map((sub, idx) => {
      const pts = histories.byId[sub.id] ?? [];
      const fallback: HistoryPoint[] = pts.length > 0 ? pts : [{ t: new Date().toISOString(), p: sub.prob }];
      const chart = buildChart(fallback);

      // Slightly stagger overlapping flat lines so all 3 colored lines remain clearly visible
      const sameIdx = topSubs.filter((other, j) => j < idx && Math.abs(other.prob - sub.prob) < 0.005).length;
      const totalSame = topSubs.filter((other) => Math.abs(other.prob - sub.prob) < 0.005).length;
      const offsetY = totalSame > 1 ? (sameIdx - (totalSame - 1) / 2) * 3.5 : 0;

      return {
        sub,
        color: MULTI_CHART_COLORS[idx % MULTI_CHART_COLORS.length],
        points: fallback,
        chart,
        offsetY,
      };
    });
  }, [histories, topSubs]);

  const first = series[0]?.points[0];

  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    if (series.length === 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.min(Math.max(((e.clientX - rect.left) / rect.width) * CHART.width, 0), CHART.plotWidth);
    setHoverX(x);
  };

  return (
    <section className="card mk-section mk-chart" aria-label="Вероятность вариантов во времени">
      <div className="mk-multi-legend">
        {topSubs.map((sub, idx) => {
          const color = MULTI_CHART_COLORS[idx % MULTI_CHART_COLORS.length];
          const s = series[idx];
          const ptIdx = hoverX !== null && s ? pointIndexAt(s.chart.points, hoverX) : -1;
          const hp = ptIdx >= 0 && s ? s.chart.points[ptIdx] : null;
          const shownPct = Math.round((hp ? hp.p : sub.prob) * 100);
          return (
            <div key={sub.id} className="mk-multi-legend-item">
              <span className="mk-multi-legend-dot" style={{ background: color }} aria-hidden="true" />
              <span className="mk-multi-legend-label">{sub.label}</span>
              <span className="mk-multi-legend-pct">{shownPct}%</span>
            </div>
          );
        })}
      </div>

      {histories === null ? (
        <Skeleton height={180} radius={12} />
      ) : (
        <svg
          className="mk-chart-svg live-chart"
          viewBox={`0 0 ${CHART.width} ${CHART.height}`}
          role="img"
          aria-label="График вероятностей топ-вариантов"
          onPointerMove={onMove}
          onPointerDown={onMove}
          onPointerLeave={() => setHoverX(null)}
        >
          {[0.75, 0.5, 0.25, 0].map((p) => (
            <line key={p} x1="0" y1={chartY(p)} x2={CHART.plotWidth} y2={chartY(p)} className="mk-grid" />
          ))}
          {[0.75, 0.5, 0.25].map((p) => (
            <text key={p} x={CHART.width} y={chartY(p) + 4} textAnchor="end" className="mk-axis">
              {Math.round(p * 100)}%
            </text>
          ))}
          {series.map((s) => (
            <g key={s.sub.id} transform={s.offsetY !== 0 ? `translate(0 ${s.offsetY})` : undefined}>
              <LiveLine
                points={s.chart.points}
                line={s.chart.line}
                curve="step"
                color={s.color}
                showEnd={hoverX === null}
                replayKey={`${period}-${s.sub.id}`}
              />
            </g>
          ))}
          {hoverX !== null && (
            <g>
              <line x1={hoverX} y1="10" x2={hoverX} y2={CHART.bottom} className="mk-cursor" />
              {series.map((s) => {
                const idx = pointIndexAt(s.chart.points, hoverX);
                const pt = idx >= 0 ? s.chart.points[idx] : null;
                if (!pt) return null;
                return (
                  <circle
                    key={s.sub.id}
                    cx={pt.x}
                    cy={pt.y + s.offsetY}
                    r="4"
                    className="mk-dot"
                    style={{ fill: s.color }}
                  />
                );
              })}
            </g>
          )}
          {first && (
            <text x="0" y="172" className="mk-axis">
              {timeAgo(first.t)}
            </text>
          )}
          <text x={CHART.plotWidth} y="172" textAnchor="end" className="mk-axis">
            сейчас
          </text>
        </svg>
      )}

      <div role="group" aria-label="Период" className="mk-periods">
        {PERIODS.map((p) => (
          <button
            key={p.key}
            type="button"
            className={`chip-button ${p.key === period ? 'is-active' : ''}`}
            aria-pressed={p.key === period}
            onClick={() => onPeriod(p.key)}
          >
            {p.label}
          </button>
        ))}
      </div>
    </section>
  );
}

function MultiOptionsSection({
  market,
  submarkets,
  phase,
  sellingId,
  onTrade,
  onSell,
}: {
  market: MarketDetail;
  submarkets: SubmarketCard[];
  phase: ReturnType<typeof statusView>['phase'];
  sellingId: number | null;
  onTrade: (sub: SubmarketCard, side: Side) => void;
  onSell: (sub: SubmarketCard, side: Side) => void;
}) {
  const sorted = useMemo(() => {
    return [...submarkets].sort((a, b) => Number(b.volume || 0) - Number(a.volume || 0));
  }, [submarkets]);

  return (
    <section className="card mk-section mk-multi-options" aria-label="Все варианты ответа">
      {sorted.map((sub) => {
        const subPct = splitPercents(sub.prob);
        const subDelta = Math.round(sub.change_24h);
        const subUp = subDelta >= 0;
        const subBlocked = !(sub.can_trade ?? market.can_trade) || phase !== 'open';
        const subSides = heldSides(sub.my_position);
        const subStats = sub.my_position && subSides.length > 0 ? positionStats(sub.my_position) : null;
        const subSellable = canSell(sub);

        return (
          <div key={sub.id} className="mk-multi-opt">
            <div className="mk-multi-opt-top">
              <div className="mk-multi-opt-info">
                <span className="mk-multi-opt-title">{sub.label}</span>
                <div className="mk-multi-opt-meta">
                  <span className="sub small">объём {formatCompact(sub.volume)}</span>
                  <span className="sub small">·</span>
                  <span className={`market-delta mk-multi-opt-delta ${subUp ? 'is-up' : 'is-down'}`}>
                    {subUp ? '▲' : '▼'} {Math.abs(subDelta)} за сутки
                  </span>
                </div>
              </div>
              {phase === 'resolved' && sub.outcome ? (
                <span className={`mk-side-chip is-${sub.outcome}`}>{outcomeLabel(sub.outcome)}</span>
              ) : (
                <span className="mk-multi-opt-pct">{subPct.yes}%</span>
              )}
            </div>

            {subStats && sub.my_position && (
              <div className="mk-multi-opt-pos">
                <div className="mk-multi-opt-pos-line">
                  <span className="mk-chips">
                    {subSides.map((side) => (
                      <span key={side} className={`mk-side-chip is-${side}`}>
                        {sideLabel(side)} · {sharesLabel(sharesOf(sub.my_position!, side))}
                      </span>
                    ))}
                  </span>
                  <span className="sub small">
                    Стоит {formatMoney(subStats.value, 0)} (вложено {formatMoney(subStats.spent, 0)})
                  </span>
                </div>
                {subSellable && (
                  <div className={subSides.length > 1 ? 'mk-sell-row' : undefined}>
                    {subSides.map((side) => (
                      <button
                        key={side}
                        type="button"
                        className="mk-outline-button"
                        disabled={sellingId === sub.id}
                        onClick={() => onSell(sub, side)}
                      >
                        Продать {sideLabel(side)}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="mk-multi-opt-buttons">
              <button
                type="button"
                className="side-button is-yes"
                disabled={subBlocked}
                onClick={() => onTrade(sub, 'yes')}
              >
                ДА · {subPct.yes}%
              </button>
              <button
                type="button"
                className="side-button is-no"
                disabled={subBlocked}
                onClick={() => onTrade(sub, 'no')}
              >
                НЕТ · {subPct.no}%
              </button>
            </div>
          </div>
        );
      })}
    </section>
  );
}

function TopMovesSection({ moves }: { moves: MarketDetail['top_moves'] }) {
  const rows = useMemo(() => topMovesView(moves), [moves]);
  if (rows.length === 0) return null;
  return (
    <section className="card mk-section mk-trades" aria-label="Самые резкие сдвиги">
      <h2 className="mk-section-title">Самые резкие сдвиги</h2>
      <ul className="mk-trade-list">
        {rows.map((r) => (
          <li key={r.key} className="mk-trade">
            <span className={`mk-move-arrow ${r.up ? 'is-up' : 'is-down'}`} aria-hidden="true">
              {r.up ? '▲' : '▼'}
            </span>
            <span className="mk-trade-text sub small">{r.when}</span>
            <span className="mk-trade-move">{r.move}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function TradesSection({ trades }: { trades: MarketDetail['trades'] }) {
  return (
    <section className="card mk-section mk-trades" aria-label="Последние прогнозы">
      <h2 className="mk-section-title">Последние прогнозы</h2>
      {trades.length === 0 ? (
        <p className="mk-text sub">Пока никто не сделал прогноз.</p>
      ) : (
        <ul className="mk-trade-list">
          {trades.map((t, i) => {
            const before = trades[i + 1]?.prob_after;
            return (
              <li key={`${t.at}-${i}`} className="mk-trade">
                <span className={`mk-trade-dot is-${t.side}`} aria-hidden="true" />
                <div className="mk-trade-text">
                  <span className="mk-trade-what">
                    Кто-то{t.sell ? ' продал' : ':'} {sideLabel(t.side as Side)} на {formatMoney(t.amount)}
                  </span>
                  <span className="sub small">{timeAgo(t.at)}</span>
                </div>
                <span className="mk-trade-move sub">
                  {before !== undefined ? `${formatPercent(before)} → ` : ''}
                  {formatPercent(t.prob_after)}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function MarketSkeleton() {
  return (
    <div className="mk-body" aria-hidden="true">
      <Skeleton width={160} height={14} />
      <Skeleton height={24} />
      <Skeleton width="70%" height={24} />
      <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        <Skeleton width={32} height={32} radius={999} />
        <Skeleton width={180} height={14} />
      </div>
      <div className="card mk-section">
        <Skeleton width={90} height={44} />
        <Skeleton height={180} radius={12} />
        <Skeleton height={36} radius={10} />
      </div>
      <div className="mk-tiles">
        <Skeleton height={60} radius={14} />
        <Skeleton height={60} radius={14} />
        <Skeleton height={60} radius={14} />
      </div>
    </div>
  );
}
