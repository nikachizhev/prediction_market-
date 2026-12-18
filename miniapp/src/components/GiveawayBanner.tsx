// Giveaway 18–30.12.2026 at the top of the feed: prizes, time left, my tickets, «Мои билеты».
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type GiveawayAnnouncement, type GiveawayState } from '../api';
import { contestLeft } from '../contest';
import { moscowDate, prizeList, ticketsLabel } from '../giveaway';
import { shareInvite } from '../invite';
import './giveaway.css';

export function GiveawayBanner({ giveaway, referralLink }: { giveaway: GiveawayAnnouncement; referralLink: string }) {
  const navigate = useNavigate();
  const [state, setState] = useState<GiveawayState | null>(null);
  useEffect(() => {
    let cancelled = false;
    api
      .giveaway()
      .then((res) => !cancelled && setState(res))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  const left = contestLeft(giveaway.ends_at);
  const status = !left
    ? `Приём билетов закрыт · жребий ${moscowDate(giveaway.draw_at)}`
    : state === null
      ? `Осталось ${left}`
      : state.me.eligible
        ? `У тебя ${ticketsLabel(state.me.tickets)} · осталось ${left}`
        : `Сделай ${state.rules.min_forecasts} прогнозов, чтобы участвовать · осталось ${left}`;
  return (
    <section aria-label="Розыгрыш" className="card giveaway-banner">
      <h2 className="giveaway-banner-title">Розыгрыш {prizeList(giveaway.prizes)}</h2>
      <p className="giveaway-banner-status">{status}</p>
      <div className="giveaway-actions">
        <button type="button" className="button-primary is-ink giveaway-main" onClick={() => navigate('/giveaway')}>
          Мои билеты
        </button>
        {left && (
          <button type="button" className="giveaway-ghost" onClick={() => shareInvite(referralLink, 'giveaway')}>
            Позвать друга
          </button>
        )}
      </div>
    </section>
  );
}
