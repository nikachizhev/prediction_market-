// Badges (spec E12.4) in the calm look: a grid of cards like the profile tiles, drawings from
// docs/mockups/oracle/ArtBadges.dc.html. Earned ones are bright, the rest muted with the server's hint.
import type { BadgeKind, BadgeView } from '../api';
import { BADGE_ICONS, badgeCount } from '../rewards';
import './rewards.css';

export function BadgeIcon({ kind, size = 40 }: { kind: BadgeKind; size?: number }) {
  return (
    <svg
      className="badge-icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={BADGE_ICONS[kind]} />
    </svg>
  );
}

export function BadgeGrid({ badges }: { badges: BadgeView[] }) {
  return (
    <ul className="badge-grid">
      {badges.map((b) => (
        <li key={b.kind} className={`badge-card ${b.earned ? 'is-earned' : 'is-locked'}`}>
          <BadgeIcon kind={b.kind} />
          <span className="badge-title">{b.title}</span>
          <span className="badge-hint">{b.hint}</span>
          {!b.earned && <span className="visually-hidden">Ещё не получен.</span>}
        </li>
      ))}
    </ul>
  );
}

/**
 * «Значки» card. `mine` — my profile: all seven with «3 из 7»; otherwise someone else's profile,
 * where the caller passes only earned badges.
 */
export function BadgesCard({ badges, mine }: { badges: BadgeView[]; mine: boolean }) {
  return (
    <section aria-label="Значки" className="card badges-card">
      <div className="badges-head">
        <h2 className="badges-title">Значки</h2>
        {mine && badges.length > 0 && <span className="sub badges-count">{badgeCount(badges)}</span>}
      </div>
      {badges.length > 0 ? <BadgeGrid badges={badges} /> : <p className="sub badges-empty">Значков пока нет.</p>}
    </section>
  );
}
