import { describe, expect, it } from 'vitest';
import type { GiveawayState } from './api';
import { missingToPlay, moscowDate, prizeList, rulesText, ticketRows, ticketsLabel } from './giveaway';

const state = (me: Partial<GiveawayState['me']> = {}): GiveawayState => ({
  starts_at: '2026-12-18T00:00:00+03:00',
  ends_at: '2026-12-30T23:59:59+03:00',
  draw_at: '2026-12-31T18:00:00+03:00',
  prizes: ['iPhone SE', 'GTA: San Andreas', 'Motorola RAZR V3'],
  collecting: true,
  organizer: 'команда проекта «Рынок прогнозов»',
  prizes_note: 'GTA: San Andreas — на диске для PC.',
  rules: {
    min_stake: '10.00',
    min_forecasts: 5,
    min_markets: 3,
    friend_tickets: 2,
    friends_cap: 10,
    market_tickets: 2,
    markets_cap: 3,
    market_participants: 5,
    day_tickets: 1,
    days_cap: 7,
  },
  me: {
    plays: false,
    eligible: false,
    excluded: false,
    forecasts: 0,
    markets: 0,
    days: 0,
    friends: 0,
    big_markets: 0,
    tickets: 0,
    parts: { friends: 0, markets: 0, days: 0 },
    ...me,
  },
  participants: 0,
  tickets_total: 0,
});

describe('giveaway texts', () => {
  it('counts tickets in Russian', () => {
    expect([1, 3, 12].map(ticketsLabel)).toEqual(['1 билет', '3 билета', '12 билетов']);
  });

  it('says what is missing to take part', () => {
    expect(missingToPlay(state())).toBe('До участия: ещё 5 прогнозов и 3 новых рынка');
    expect(missingToPlay(state({ forecasts: 4, markets: 3 }))).toBe('До участия: ещё 1 прогноз');
    expect(missingToPlay(state({ forecasts: 6, markets: 2 }))).toBe('До участия: ещё 1 новый рынок');
    expect(missingToPlay(state({ plays: true, forecasts: 5, markets: 3 }))).toBeNull();
  });

  it('shows progress against the caps', () => {
    const rows = ticketRows(state({ friends: 12, days: 3, parts: { friends: 20, markets: 0, days: 3 } }));
    expect(rows.map((r) => [r.progress, r.tickets])).toEqual([
      ['10 из 10', 20],
      ['0 из 3', 0],
      ['3 из 7', 3],
    ]);
  });

  it('writes dates in Moscow time and the rules from the numbers', () => {
    expect(moscowDate('2026-12-31T18:00:00+03:00', true)).toBe('31 декабря в 18:00');
    const rules = rulesText(state());
    expect(rules[1]).toContain('не меньше 5 прогнозов от 10 монет в 3 разных рынках');
    expect(rules[4]).toContain('первый номер — iPhone SE, второй — GTA: San Andreas, третий — Motorola RAZR V3.');
    expect(rules[4]).toContain('тому, кто уже получил приз');
    expect(rules[4]).toContain('на диске для PC');
  });

  it('lists prizes in Russian', () => {
    expect(prizeList(['A'])).toBe('A');
    expect(prizeList(['A', 'B'])).toBe('A и B');
    expect(prizeList(['A', 'B', 'C'])).toBe('A, B и C');
  });
});
