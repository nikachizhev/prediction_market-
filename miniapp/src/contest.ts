// Contest 18–20.12.2026: the feed banner's countdown.
import { plural } from './format';

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** "2 дня 7 часов", "5 часов 12 минут", "1 минута"; null once the contest is over or the date is broken. */
export function contestLeft(endsAt: string, now: number = Date.now()): string | null {
  const end = Date.parse(endsAt);
  if (!Number.isFinite(end)) return null;
  const left = end - now;
  if (left <= 0) return null;
  const unit = (n: number, one: string, few: string, many: string) => `${n} ${plural(n, one, few, many)}`;
  const days = Math.floor(left / DAY);
  const hours = Math.floor((left % DAY) / HOUR);
  const minutes = Math.floor((left % HOUR) / MINUTE);
  if (days > 0) return [unit(days, 'день', 'дня', 'дней'), hours > 0 && unit(hours, 'час', 'часа', 'часов')].filter(Boolean).join(' ');
  if (hours > 0) return [unit(hours, 'час', 'часа', 'часов'), minutes > 0 && unit(minutes, 'минута', 'минуты', 'минут')].filter(Boolean).join(' ');
  return unit(Math.max(1, minutes), 'минута', 'минуты', 'минут');
}
