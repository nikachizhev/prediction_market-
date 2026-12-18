// Contest 18–20.12.2026 at the top of the feed: what counts, time left, «Пригласить друга».
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { Contest } from '../api';
import { contestLeft } from '../contest';
import { formatMoney, plural } from '../format';
import { shareInvite } from '../invite';
import './contest.css';

export function ContestBanner({ contest, referralLink }: { contest: Contest; referralLink: string }) {
  const navigate = useNavigate();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(id);
  }, []);
  const left = contestLeft(contest.ends_at, now);
  if (!left) return null;
  const n = contest.predictions_needed;
  return (
    <section aria-label="Конкурс" className="card contest-banner">
      <div className="contest-head">
        <h2 className="contest-title">Конкурс</h2>
        <span className="contest-left">Осталось {left}</span>
      </div>
      <ul className="contest-list">
        <li>
          <b>Прибыль.</b> Топ‑3 недели получат рамку в рейтинге. Считаются рынки с итогом до конца конкурса.
        </li>
        <li>
          <b>Пригласили.</b> Кто позовёт больше друзей. Друг засчитан после прогнозов в {n}{' '}
          {plural(n, 'рынке', 'разных рынках', 'разных рынках')} — и вам обоим по {formatMoney(contest.reward, 0)} монет.
        </li>
        <li>
          <b>Свой рынок.</b> Чей рынок соберёт больше участников.
        </li>
      </ul>
      <div className="contest-actions">
        <button type="button" className="button-primary is-ink contest-invite" onClick={() => shareInvite(referralLink, 'contest')}>
          Пригласить друга
        </button>
        <button type="button" className="contest-rating" onClick={() => navigate('/rating?by=invites&period=week')}>
          Рейтинг
        </button>
      </div>
    </section>
  );
}
