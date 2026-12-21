// Giveaway 18–30.12.2026 at the top of the feed: one tappable line, details on the «Розыгрыш» screen.
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type GiveawayAnnouncement, type GiveawayState } from '../api';
import { contestLeft } from '../contest';
import { stripStatus, stripTitle } from '../giveaway';
import './giveaway.css';

export function GiveawayStrip({ giveaway }: { giveaway: GiveawayAnnouncement }) {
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
  return (
    <Link to="/giveaway" className="giveaway-strip">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="var(--gold-ink, var(--ink))" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true">
        <rect x="4" y="10" width="16" height="10" rx="1.5" />
        <path d="M3 7h18v3H3zM12 7v13M12 7c-1.5-3.5-5.5-3-4 0M12 7c1.5-3.5 5.5-3 4 0" />
      </svg>
      <span className="giveaway-strip-text">
        <span className="giveaway-strip-title">{stripTitle(giveaway.prizes)}</span>
        <span className="giveaway-strip-status">{stripStatus(state, left, giveaway.draw_at)}</span>
      </span>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--sub)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M9 6l6 6-6 6" />
      </svg>
    </Link>
  );
}
