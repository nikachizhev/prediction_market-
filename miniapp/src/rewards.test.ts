import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { BadgeView, Honor, NotifySettings } from './api';
import { Avatar } from './components/Avatar';
import { BadgesCard } from './components/Badges';
import { FrameCaption } from './components/FrameCaption';
import { HonorBoard } from './components/HonorBoard';
import { StreakPlate } from './components/StreakPlate';
import { notifyCountLabel, notifyOptions, noticeIcon } from './notifications';
import {
  BADGE_ICONS,
  badgeCount,
  earnedBadges,
  frameLabel,
  frameOf,
  frameOfPlace,
  honorPlaces,
  profileBadges,
  streakView,
  weekEndsLabel,
} from './rewards';

const badge = (kind: BadgeView['kind'], earned: boolean, hint = 'подсказка'): BadgeView => ({
  kind,
  title: kind,
  hint,
  earned,
  awarded_at: earned ? '2026-11-12T10:00:00Z' : null,
});

const SEVEN: BadgeView[] = [
  badge('first', true, 'первый верный прогноз'),
  badge('prophet', false, '3 из 5 верных подряд'),
  badge('against', true),
  badge('judge', false, '4 из 10 рынков'),
  badge('leader', false),
  badge('duel', true),
  badge('optimist', false, '1 из 5 мимо подряд'),
];

describe('streakView', () => {
  it('tells the run and tomorrow with the right forms of «день»', () => {
    expect(streakView({ days: 1, tomorrow: '10.00' })).toEqual({ title: '1 день подряд', note: 'завтра +10', active: true });
    expect(streakView({ days: 3, tomorrow: '20.00' })?.title).toBe('3 дня подряд');
    expect(streakView({ days: 5, tomorrow: '30.00' })?.title).toBe('5 дней подряд');
    expect(streakView({ days: 11, tomorrow: '30.00' })?.title).toBe('11 дней подряд');
    expect(streakView({ days: 21, tomorrow: '30.00' })?.title).toBe('21 день подряд');
    expect(streakView({ days: 22, tomorrow: '30.00' })?.note).toBe('завтра +30');
  });

  it('invites to make a forecast when there is no run', () => {
    expect(streakView({ days: 0, tomorrow: '5.00' })).toEqual({
      title: 'Сделай прогноз сегодня',
      note: 'и начни серию: +5 монет',
      active: false,
    });
    expect(streakView({ days: 0, tomorrow: '1.00' })?.note).toBe('и начни серию: +1 монета');
    expect(streakView({ days: 0, tomorrow: '' })?.note).toBe('и начни серию');
  });

  it('is null without the field', () => {
    expect(streakView(undefined)).toBeNull();
    expect(streakView(null)).toBeNull();
    expect(streakView({ tomorrow: '5.00' } as never)).toBeNull();
  });
});

describe('badges', () => {
  it('puts earned ones first and keeps the server order inside each group', () => {
    expect(profileBadges(SEVEN).map((b) => b.kind)).toEqual([
      'first',
      'against',
      'duel',
      'prophet',
      'judge',
      'leader',
      'optimist',
    ]);
    expect(badgeCount(SEVEN)).toBe('3 из 7');
  });

  it('shows only earned badges in someone else’s profile', () => {
    expect(earnedBadges(SEVEN).map((b) => b.kind)).toEqual(['first', 'against', 'duel']);
  });

  it('drops kinds it cannot draw and survives a missing list', () => {
    expect(profileBadges([...SEVEN, { ...badge('first', true), kind: 'wizard' as never }])).toHaveLength(7);
    expect(profileBadges(undefined)).toEqual([]);
    expect(earnedBadges(null)).toEqual([]);
  });

  it('has a drawing for each of the seven kinds', () => {
    expect(Object.keys(BADGE_ICONS).sort()).toEqual(SEVEN.map((b) => b.kind).sort());
  });
});

describe('frames', () => {
  it('names the place of last week', () => {
    expect(frameLabel('gold')).toBe('1 место прошлой недели');
    expect(frameLabel('silver')).toBe('2 место прошлой недели');
    expect(frameLabel('bronze')).toBe('3 место прошлой недели');
  });

  it('ignores a missing or unknown frame', () => {
    expect(frameLabel(null)).toBeNull();
    expect(frameLabel(undefined)).toBeNull();
    expect(frameOf('platinum')).toBeNull();
    expect(frameOfPlace(4)).toBeNull();
    expect(frameOfPlace(2)).toBe('silver');
  });
});

describe('honorPlaces', () => {
  const honor: Honor = {
    week_start: '2026-11-09',
    places: [
      { place: 2, display_name: 'Боря', photo_url: null, profit: '310.00', is_me: false },
      { place: 1, display_name: 'Аня', photo_url: null, profit: '540.00', is_me: true },
    ],
  };

  it('sorts by place and allows fewer than three', () => {
    expect(honorPlaces(honor).map((p) => p.display_name)).toEqual(['Аня', 'Боря']);
  });

  it('is empty without a snapshot or the field', () => {
    expect(honorPlaces({ week_start: '2026-11-09', places: [] })).toEqual([]);
    expect(honorPlaces(undefined)).toEqual([]);
    expect(honorPlaces({ week_start: '2026-11-09' } as never)).toEqual([]);
  });
});

describe('weekEndsLabel', () => {
  it('uses the right form of «день»', () => {
    expect(weekEndsLabel(1)).toBe('до конца недели 1 день');
    expect(weekEndsLabel(2)).toBe('до конца недели 2 дня');
    expect(weekEndsLabel(4)).toBe('до конца недели 4 дня');
    expect(weekEndsLabel(5)).toBe('до конца недели 5 дней');
    expect(weekEndsLabel(7)).toBe('до конца недели 7 дней');
  });

  it('says it is the last day on Sunday', () => {
    expect(weekEndsLabel(0)).toBe('последний день недели');
  });

  it('is null for an older server', () => {
    expect(weekEndsLabel(undefined)).toBeNull();
    expect(weekEndsLabel(null)).toBeNull();
    expect(weekEndsLabel(-1)).toBeNull();
  });
});

describe('«Новые значки» switch', () => {
  const old = { results: true, moves: true, closing: true, referral: true, creator: false };

  it('appears only when the server knows it', () => {
    expect(notifyOptions(old).map((o) => o.key)).not.toContain('badges');
    const fresh: NotifySettings = { ...old, badges: true };
    expect(notifyOptions(fresh).map((o) => o.label)).toContain('Новые значки');
    expect(notifyCountLabel(old)).toBe('4 из 5');
    expect(notifyCountLabel(fresh)).toBe('5 из 6');
  });

  it('gives a badge notice the win icon', () => {
    expect(noticeIcon({ kind: 'badges', group: 'mine', action: null })).toBe('win');
  });
});

describe('components', () => {
  const html = (el: ReturnType<typeof createElement>) => renderToStaticMarkup(el);

  it('draws all seven badges in my profile, the locked ones muted with the hint', () => {
    const out = html(createElement(BadgesCard, { badges: profileBadges(SEVEN), mine: true }));
    expect(out.match(/badge-card /g)).toHaveLength(7);
    expect(out.match(/is-locked/g)).toHaveLength(4);
    expect(out).toContain('3 из 7');
    expect(out).toContain('3 из 5 верных подряд');
    expect(out).not.toContain('2026');
  });

  it('shows someone else only earned badges and no count', () => {
    const out = html(createElement(BadgesCard, { badges: earnedBadges(SEVEN), mine: false }));
    expect(out.match(/is-earned/g)).toHaveLength(3);
    expect(out).not.toContain('is-locked');
    expect(out).not.toContain('из 7');
    expect(html(createElement(BadgesCard, { badges: [], mine: false }))).toContain('Значков пока нет.');
  });

  it('renders the streak plate only with a streak', () => {
    expect(html(createElement(StreakPlate, { streak: undefined }))).toBe('');
    const out = html(createElement(StreakPlate, { streak: { days: 3, tomorrow: '20.00' } }));
    expect(out).toContain('Серия прогнозов');
    expect(out).toContain('3 дня подряд');
    expect(out).toContain('завтра +20');
  });

  it('rings a framed avatar and leaves the rest alone', () => {
    expect(html(createElement(Avatar, { name: 'Аня', photo: null, frame: 'gold' }))).toContain('has-frame is-gold');
    expect(html(createElement(Avatar, { name: 'Аня', photo: null }))).not.toContain('has-frame');
    expect(html(createElement(Avatar, { name: 'Аня', photo: null, frame: 'odd' as never }))).not.toContain('has-frame');
    expect(html(createElement(FrameCaption, { frame: 'bronze' }))).toContain('3 место прошлой недели');
    expect(html(createElement(FrameCaption, { frame: null }))).toBe('');
  });

  it('hides «Топ-3 прошлой недели» while it is empty', () => {
    expect(html(createElement(HonorBoard, { honor: { week_start: '2026-11-09', places: [] } }))).toBe('');
    expect(html(createElement(HonorBoard, { honor: undefined }))).toBe('');
    const out = html(
      createElement(HonorBoard, {
        honor: {
          week_start: '2026-11-09',
          places: [{ place: 1, display_name: 'Аня', photo_url: null, profit: '540.00', is_me: true }],
        },
      }),
    );
    expect(out).toContain('Топ-3 прошлой недели');
    expect(out).toContain('Ты');
    expect(out).toContain('+540');
    expect(out).toContain('is-gold');
  });
});
