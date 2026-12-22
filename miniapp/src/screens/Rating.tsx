// Rating screen from docs/mockups/Rating.dc.html.
import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, ApiError, type RatingResponse, type RatingRow } from '../api';
import { Avatar } from '../components/Avatar';
import { HonorBoard } from '../components/HonorBoard';
import { Skeleton } from '../components/Skeleton';
import { formatMoney, formatSigned, plural, pluralize } from '../format';
import { shareInvite } from '../invite';
import {
  filtersFromParams,
  formatRatingValue,
  hasOthers,
  medalOf,
  type RatingBy,
  type RatingFilters,
  type RatingPeriod,
  type RatingScope,
} from '../rating';
import { frameLabel, weekEndsLabel } from '../rewards';
import { useSession } from '../session';
import { tg } from '../telegram';
import './rating.css';

const SCOPES: { key: RatingScope; label: string }[] = [
  { key: 'all', label: 'Все' },
  { key: 'friends', label: 'Друзья' },
];

const METRICS: { key: RatingBy; label: string }[] = [
  { key: 'intuition', label: 'Чутьё' },
  { key: 'profit', label: 'Прибыль' },
  { key: 'accuracy', label: 'Точность' },
  { key: 'invites', label: 'Пригласили' },
];

const PERIODS: { key: RatingPeriod; label: string }[] = [
  { key: 'week', label: 'Неделя' },
  { key: 'month', label: 'Месяц' },
  { key: 'all', label: 'Всё время' },
];

// Filters survive switching tabs.
let lastFilters: RatingFilters = { scope: 'all', by: 'profit', period: 'all' };

type LoadState = 'loading' | 'ready' | 'error';

/** "47 прогнозов · точность 64%", in the accuracy rating "47 прогнозов · прибыль +312", in «Пригласили» "5 друзей · засчитано 3". */
function rowSub(row: Pick<RatingRow, 'invited' | 'counted' | 'predictions' | 'profit' | 'accuracy'>, by: RatingBy): string {
  if (by === 'invites') return `${pluralize(row.invited ?? 0, 'друг', 'друга', 'друзей')} · засчитано ${row.counted ?? 0}`;
  const count = pluralize(row.predictions, 'прогноз', 'прогноза', 'прогнозов');
  if (by === 'intuition') return count;
  if (by === 'accuracy') return `${count} · прибыль ${formatSigned(row.profit, 0)}`;
  return row.accuracy === null ? count : `${count} · точность ${Math.round(row.accuracy * 100)}%`;
}

export function RatingScreen() {
  const { me } = useSession();
  // The contest banner links to `/rating?by=invites&period=week`; without params the last filters stay.
  const [params] = useSearchParams();
  const [initial] = useState(() => filtersFromParams(params, lastFilters));
  const [scope, setScope] = useState<RatingScope>(initial.scope);
  const [by, setBy] = useState<RatingBy>(initial.by);
  const [period, setPeriod] = useState<RatingPeriod>(initial.period);
  const [data, setData] = useState<RatingResponse | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const generation = useRef(0);

  useEffect(() => {
    lastFilters = { scope, by, period };
    const gen = ++generation.current;
    setState('loading');
    api
      .rating({ scope, by, period })
      .then((res) => {
        if (gen !== generation.current) return;
        setData(res);
        setState('ready');
      })
      .catch((err: unknown) => {
        if (gen !== generation.current) return;
        setError(err instanceof ApiError ? err.message : 'Что-то пошло не так. Попробуйте ещё раз.');
        setState('error');
      });
  }, [scope, by, period, attempt]);

  const pick = <T,>(value: T, current: T, set: (v: T) => void) => {
    if (value === current) return;
    tg.HapticFeedback.selection();
    set(value);
  };

  const friendsEmpty = state === 'ready' && scope === 'friends' && data !== null && !hasOthers(data);
  const weekEnds = state === 'ready' && data && period === 'week' ? weekEndsLabel(data.week_ends_in_days) : null;
  const invite = () => me && shareInvite(me.referral_link, 'rating');

  return (
    <div className="screen rating">
      <header className="rating-header">
        <h1 className="rating-title">Рейтинг</h1>
        <div role="tablist" aria-label="Кого показывать" className="segmented rating-scopes">
          {SCOPES.map((s) => (
            <button
              key={s.key}
              type="button"
              role="tab"
              aria-selected={s.key === scope}
              className={`segmented-option ${s.key === scope ? 'is-on' : ''}`}
              onClick={() => pick(s.key, scope, setScope)}
            >
              {s.label}
            </button>
          ))}
        </div>
        <div className="rating-filters">
          <div role="group" aria-label="Показатель" className="rating-metrics">
            {METRICS.map((m) => (
              <button
                key={m.key}
                type="button"
                aria-pressed={m.key === by}
                className={`chip rating-chip ${m.key === by ? 'is-on' : ''}`}
                onClick={() => pick(m.key, by, setBy)}
              >
                {m.label}
              </button>
            ))}
          </div>
          <div role="group" aria-label="Период" className="rating-periods">
            {PERIODS.map((p) => (
              <button
                key={p.key}
                type="button"
                aria-pressed={p.key === period}
                className={`sort-tab rating-period ${p.key === period ? 'is-active' : ''}`}
                onClick={() => pick(p.key, period, setPeriod)}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
        {weekEnds && <p className="sub rating-week">{weekEnds}</p>}
      </header>

      <div className="rating-body">
        {state === 'loading' && (
          <div className="rating-list" aria-busy="true">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="rating-row">
                <Skeleton width={28} height={28} radius={999} />
                <Skeleton width={36} height={36} radius={999} />
                <Skeleton width="50%" height={16} radius={6} />
              </div>
            ))}
          </div>
        )}

        {state === 'error' && (
          <div className="feed-message" role="alert">
            <p>Не удалось загрузить рейтинг. {error}</p>
            <button type="button" className="button-secondary" onClick={() => setAttempt((n) => n + 1)}>
              Повторить
            </button>
          </div>
        )}

        {state === 'ready' && data && scope === 'all' && by !== 'invites' && by !== 'intuition' && <HonorBoard honor={data.honor} />}

        {state === 'ready' && data && by === 'invites' && !friendsEmpty && (
          <div className="card rating-empty">
            <p>
              Друг засчитывается, когда сделает прогнозы в {data.predictions_needed ?? 2} разных рынках, — и вам обоим по{' '}
              {formatMoney(data.reward ?? '300', 0)} монет.
            </p>
            <button type="button" className="button-primary is-ink" onClick={invite}>
              Пригласить друга
            </button>
          </div>
        )}

        {friendsEmpty && (
          <div className="card rating-empty">
            <p>В рейтинге участвуют друзья и те, с кем ты связан приглашением.</p>
            <button type="button" className="button-primary is-ink" onClick={invite}>
              Пригласить друга
            </button>
          </div>
        )}

        {state === 'ready' && data && !friendsEmpty && data.items.length === 0 && (
          <div className="feed-message sub">
            {by === 'intuition'
              ? `Для места в таблице нужно набрать минимум ${data.min_resolved} завершённых прогнозов.`
              : by === 'accuracy'
              ? 'Пока нет завершённых прогнозов за этот период.'
              : by === 'invites'
                ? 'За этот период пока никто не позвал друзей. Будь первым.'
                : 'Пока здесь никого нет.'}
          </div>
        )}

        {state === 'ready' && data && !friendsEmpty && data.items.length > 0 && (
          <ol aria-label="Таблица лидеров" className="rating-list">
            {data.items.map((item) => {
              const medal = medalOf(item.rank);
              const name = item.is_me ? 'Ты' : item.display_name;
              const frame = frameLabel(item.frame);
              // A newer server sends the trader id: the whole row opens their profile.
              const link = !item.is_me && typeof item.id === 'number' ? `/trader/${item.id}` : null;
              return (
                <li
                  key={`${item.rank}-${item.display_name}`}
                  className={`rating-row ${item.is_me ? 'is-me' : ''} ${link ? 'has-link' : ''}`}
                >
                  <span className={`rating-rank ${medal ? `is-${medal}` : ''}`}>{item.rank}</span>
                  <Avatar name={item.display_name} photo={item.photo_url} frame={item.frame} />
                  <span className="rating-text">
                    {link ? (
                      <Link to={link} className="rating-name rating-link">
                        {name}
                      </Link>
                    ) : (
                      <span className="rating-name">{name}</span>
                    )}
                    {frame && <span className="visually-hidden">{frame}</span>}
                    <span className="sub rating-sub">{rowSub(item, by)}</span>
                  </span>
                  <span className="rating-value">{formatRatingValue(item.value, by)}</span>
                </li>
              );
            })}
          </ol>
        )}

        {state === 'ready' && data && (!friendsEmpty || by === 'intuition') && (
          <p className="sub rating-footnote">
            {by === 'invites' ? 'Считаются друзья, пришедшие по твоей ссылке за этот период.' : by === 'intuition' ? 'На каждом завершённом публичном рынке ДА/НЕТ учитывается первая покупка от 10 монет. Чем ниже был шанс выбранного исхода до покупки, тем больше баллов за верный прогноз. Ошибка на вероятном исходе отнимает больше баллов. Пока прогнозов мало, балл остаётся ближе к 1000.' : 'Прибыль считается без бонусов.'}
            {scope === 'all' &&
              by !== 'invites' && by !== 'intuition' &&
              ` В рейтинг по точности попадают те, у кого от ${data.min_resolved} ${plural(
                data.min_resolved,
                'завершённого прогноза',
                'завершённых прогнозов',
                'завершённых прогнозов',
              )}.`}
          </p>
        )}
      </div>

      {state === 'ready' && data && !friendsEmpty && (
        <section aria-label="Твоё место" className="rating-me">
          <span className="rating-rank is-me">{data.me?.rank ?? '—'}</span>
          <Avatar name="Ты" photo={null} label="Ты" className="is-me" frame={data.me?.frame} />
          <span className="rating-me-text">
            <span className="rating-name">Ты</span>
            {frameLabel(data.me?.frame) && <span className="visually-hidden">{frameLabel(data.me?.frame)}</span>}
            <span className="sub rating-me-sub">{data.me ? rowSub(data.me, by) : by === 'invites' ? 'Пока никого не позвал' : 'Пока не в рейтинге'}</span>
          </span>
          <span className="rating-value">{data.me ? formatRatingValue(data.me.value, by) : '—'}</span>
        </section>
      )}
    </div>
  );
}
