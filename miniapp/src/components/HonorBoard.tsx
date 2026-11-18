// «Топ-3 прошлой недели» (spec E12.3) on the rating screen, drawn with the rating's own rows.
import type { Honor } from '../api';
import { formatSigned } from '../format';
import { medalOf } from '../rating';
import { frameOfPlace, honorPlaces } from '../rewards';
import { Avatar } from './Avatar';
import './rewards.css';

/** Nothing while the week has no snapshot or nobody qualified. */
export function HonorBoard({ honor }: { honor: Honor | null | undefined }) {
  const places = honorPlaces(honor);
  if (places.length === 0) return null;
  return (
    <section aria-label="Топ-3 прошлой недели" className="card honor-board">
      <h2 className="honor-title">Топ-3 прошлой недели</h2>
      <ol className="honor-list">
        {places.map((p) => (
          <li key={p.place} className={`rating-row honor-row ${p.is_me ? 'is-me' : ''}`}>
            <span className={`rating-rank is-${medalOf(p.place)}`}>{p.place}</span>
            <Avatar name={p.display_name} photo={p.photo_url} frame={frameOfPlace(p.place)} />
            <span className="rating-name">{p.is_me ? 'Ты' : p.display_name}</span>
            <span className="rating-value">{formatSigned(p.profit, 0)}</span>
          </li>
        ))}
      </ol>
      <p className="sub honor-note">Рамка держится всю неделю.</p>
    </section>
  );
}
