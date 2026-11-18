// Pure helpers of the rewards in the calm look (spec E12, T50): forecast streak, badges, frames,
// «Топ-3 прошлой недели» and the days left in the calendar week. Every field may be missing on an
// older server: the helpers then return null or an empty list and the screen hides the block.
import type { BadgeKind, BadgeView, Frame, Honor, HonorPlace, Streak } from './api';
import { formatMoney, plural, pluralize } from './format';

const BADGE_KINDS: readonly BadgeKind[] = ['first', 'prophet', 'against', 'judge', 'leader', 'duel', 'optimist'];

/** Drawings of the badges from docs/mockups/oracle/ArtBadges.dc.html: a 24×24 stroke path each. */
export const BADGE_ICONS: Record<BadgeKind, string> = {
  first: 'M12 3v18M5 7h14l-3 4 3 4H5',
  prophet: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  against: 'M5 19L19 5M19 5h-7M19 5v7',
  judge: 'M12 3v18M7 21h10M4 7h16M7 7l-3 7h6zM17 7l-3 7h6z',
  leader:
    'M16 20v-2a4 4 0 0 0-8 0v2M12 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM21 20v-2a3 3 0 0 0-3-3M3 20v-2a3 3 0 0 1 3-3',
  duel: 'M4 20L16 8M16 8V4h4v4h-4zM20 20L8 8M8 8V4H4v4h4z',
  optimist:
    'M12 3v2M12 19v2M5 12H3M21 12h-2M6.3 6.3L5 5M19 19l-1.3-1.3M17.7 6.3L19 5M5 19l1.3-1.3M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
};

export function isBadgeKind(value: unknown): value is BadgeKind {
  return typeof value === 'string' && (BADGE_KINDS as readonly string[]).includes(value);
}

/**
 * Badges for my profile: earned first, then the rest, each group in the server's order.
 * Unknown kinds (a newer server) are dropped: there is no drawing for them.
 */
export function profileBadges(badges: BadgeView[] | null | undefined): BadgeView[] {
  if (!Array.isArray(badges)) return [];
  const known = badges.filter((b) => isBadgeKind(b.kind));
  return [...known.filter((b) => b.earned), ...known.filter((b) => !b.earned)];
}

/** Someone else's profile shows only earned badges, whatever the server sends. */
export function earnedBadges(badges: BadgeView[] | null | undefined): BadgeView[] {
  return profileBadges(badges).filter((b) => b.earned);
}

/** «3 из 7», as in the badges mockup. */
export function badgeCount(badges: BadgeView[]): string {
  return `${badges.filter((b) => b.earned).length} из ${badges.length}`;
}

export interface StreakView {
  /** «3 дня подряд» or the invitation to start a run. */
  title: string;
  /** «завтра +15» or what the first forecast brings. */
  note: string;
  /** True while there is a run. */
  active: boolean;
}

/** Forecast streak in the profile (E12.1); null when the server sends none. */
export function streakView(streak: Streak | null | undefined): StreakView | null {
  if (!streak || typeof streak.days !== 'number' || !Number.isFinite(streak.days)) return null;
  const bonus = Number(streak.tomorrow);
  const amount = Number.isFinite(bonus) && bonus > 0 ? formatMoney(bonus) : null;
  const days = Math.max(0, Math.trunc(streak.days));
  if (days === 0) {
    return {
      title: 'Сделай прогноз сегодня',
      note: amount ? `и начни серию: +${amount} ${plural(bonus, 'монета', 'монеты', 'монет')}` : 'и начни серию',
      active: false,
    };
  }
  return {
    title: `${pluralize(days, 'день', 'дня', 'дней')} подряд`,
    note: amount ? `завтра +${amount}` : '',
    active: true,
  };
}

export function isFrame(value: unknown): value is Frame {
  return value === 'gold' || value === 'silver' || value === 'bronze';
}

/** A frame from the server or null: an unknown value draws nothing. */
export function frameOf(value: unknown): Frame | null {
  return isFrame(value) ? value : null;
}

const FRAME_PLACE: Record<Frame, number> = { gold: 1, silver: 2, bronze: 3 };

/** «1 место прошлой недели» next to a framed name; null without a frame. */
export function frameLabel(value: unknown): string | null {
  const frame = frameOf(value);
  return frame ? `${FRAME_PLACE[frame]} место прошлой недели` : null;
}

/** Frame colour of a place on the board. */
export function frameOfPlace(place: number): Frame | null {
  return place === 1 ? 'gold' : place === 2 ? 'silver' : place === 3 ? 'bronze' : null;
}

/** Places of «Топ-3 прошлой недели» by place; [] hides the block. */
export function honorPlaces(honor: Honor | null | undefined): HonorPlace[] {
  if (!honor || !Array.isArray(honor.places)) return [];
  return honor.places.filter((p) => frameOfPlace(p.place) !== null).sort((a, b) => a.place - b.place);
}

/** «до конца недели 3 дня» on the «Неделя» tab; null when the server does not send the field. */
export function weekEndsLabel(days: number | null | undefined): string | null {
  if (typeof days !== 'number' || !Number.isFinite(days) || days < 0) return null;
  const n = Math.trunc(days);
  if (n === 0) return 'последний день недели';
  return `до конца недели ${pluralize(n, 'день', 'дня', 'дней')}`;
}
