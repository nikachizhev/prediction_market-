// Forecast streak in the profile (spec E12.1) as a plain plate, like the profile tiles.
import type { Streak } from '../api';
import { streakView } from '../rewards';
import './rewards.css';

/** Nothing when the server sends no streak. */
export function StreakPlate({ streak }: { streak: Streak | null | undefined }) {
  const view = streakView(streak);
  if (!view) return null;
  return (
    <section aria-label="Серия прогнозов" className={`streak-plate ${view.active ? 'is-active' : ''}`}>
      <span className="streak-text">
        <span className="sub streak-label">Серия прогнозов</span>
        <span className="streak-title">{view.title}</span>
      </span>
      {view.note && <span className="streak-note">{view.note}</span>}
    </section>
  );
}
