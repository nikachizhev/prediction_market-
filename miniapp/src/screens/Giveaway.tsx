// «Розыгрыш» (giveaway 18–30.12.2026, draw 31.12): my tickets, what is missing, the rules.
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, ApiError, type GiveawayState } from '../api';
import { Skeleton } from '../components/Skeleton';
import { contestLeft } from '../contest';
import { missingToPlay, moscowDate, prizeList, rulesText, ticketRows, ticketsLabel } from '../giveaway';
import { plural, pluralize } from '../format';
import { shareInvite } from '../invite';
import { useSession } from '../session';
import '../components/giveaway.css';

type LoadState = 'loading' | 'ready' | 'missing' | 'error';

export function GiveawayScreen() {
  const { me } = useSession();
  const navigate = useNavigate();
  const [data, setData] = useState<GiveawayState | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState('loading');
    api
      .giveaway()
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setState('ready');
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) {
          setState('missing');
          return;
        }
        setError(err instanceof ApiError ? err.message : 'Что-то пошло не так. Попробуйте ещё раз.');
        setState('error');
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  if (state === 'missing') {
    return (
      <div className="screen giveaway">
        <div className="feed-message sub">Розыгрыша сейчас нет.</div>
      </div>
    );
  }
  if (state === 'error') {
    return (
      <div className="screen giveaway">
        <div className="feed-message" role="alert">
          <p>Не удалось загрузить розыгрыш. {error}</p>
          <button type="button" className="button-secondary" onClick={() => setAttempt((n) => n + 1)}>
            Повторить
          </button>
        </div>
      </div>
    );
  }
  if (state === 'loading' || !data) {
    return (
      <div className="screen giveaway" aria-busy="true">
        <Skeleton width="70%" height={30} radius={8} />
        <Skeleton width="100%" height={160} radius={16} />
        <Skeleton width="100%" height={220} radius={16} />
      </div>
    );
  }

  const left = contestLeft(data.ends_at);
  const missing = missingToPlay(data);
  const invite = () => me && shareInvite(me.referral_link, 'giveaway');

  return (
    <div className="screen giveaway">
      <h1 className="giveaway-title">Розыгрыш {prizeList(data.prizes)}</h1>
      <p className="sub giveaway-dates">
        {left ? `Билеты копятся ещё ${left}` : 'Приём билетов закрыт'} · жребий {moscowDate(data.draw_at, true)} МСК
      </p>

      <section aria-label="Мои билеты" className="card giveaway-card">
        <div className="giveaway-tickets">
          <span className="giveaway-tickets-number">{data.me.tickets}</span>
          <span className="sub">{plural(data.me.tickets, 'билет', 'билета', 'билетов')}</span>
        </div>
        {data.me.excluded ? (
          <p className="giveaway-note">Ты в команде проекта: играешь без билетов.</p>
        ) : missing ? (
          <p className="giveaway-note">
            {missing}. Прогноз — покупка от {Number(data.rules.min_stake)} монет в рынке общей ленты, созданном не тобой.
            Сейчас: {pluralize(data.me.forecasts, 'прогноз', 'прогноза', 'прогнозов')} в{' '}
            {pluralize(data.me.markets, 'рынке', 'рынках', 'рынках')}.
          </p>
        ) : (
          <ul className="giveaway-rows">
            {ticketRows(data).map((row) => (
              <li key={row.label} className="giveaway-row">
                <span>
                  {row.label} <span className="sub">· {row.progress}</span>
                </span>
                <span className="giveaway-row-value">+{row.tickets}</span>
              </li>
            ))}
          </ul>
        )}
        {left && (
          <div className="giveaway-actions">
            <button type="button" className="button-primary is-ink giveaway-main" onClick={invite}>
              Позвать друга
            </button>
            <button type="button" className="giveaway-ghost" onClick={() => navigate(missing ? '/' : '/create')}>
              {missing ? 'К рынкам' : 'Создать рынок'}
            </button>
          </div>
        )}
        <p className="sub giveaway-note">
          Сейчас участвуют {pluralize(data.participants, 'человек', 'человека', 'человек')}, у всех вместе{' '}
          {ticketsLabel(data.tickets_total)}.
        </p>
      </section>

      <section aria-label="Правила" className="card giveaway-card">
        <h2 className="giveaway-section-title">Правила</h2>
        <ol className="giveaway-rules">
          {rulesText(data).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ol>
      </section>
    </div>
  );
}
