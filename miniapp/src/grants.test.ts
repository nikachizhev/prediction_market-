import { describe, expect, it } from 'vitest';
import { grantMessage, tradeMessage } from './grants';

describe('grantMessage', () => {
  it('announces the daily bonus as in the mockup', () => {
    expect(grantMessage([{ kind: 'daily', amount: '20.00' }])).toBe('Бонус дня: +20 монет');
  });

  it('tells no run with the daily bonus (T56), even if an older server sends one', () => {
    expect(grantMessage([{ kind: 'daily', amount: '25.00', streak: 2, tomorrow: '30.00' }])).toBe('Бонус дня: +25 монет');
  });

  it('tells the run of forecasts and tomorrow (T56)', () => {
    expect(grantMessage([{ kind: 'forecast', amount: '10.00', streak: 2, tomorrow: '15.00' }])).toBe(
      'Бонус за прогноз: +10 монет · 2 дня подряд, завтра +15',
    );
    expect(grantMessage([{ kind: 'forecast', amount: '30.00', streak: 21, tomorrow: '30.00' }])).toBe(
      'Бонус за прогноз: +30 монет · 21 день подряд, завтра +30',
    );
    expect(grantMessage([{ kind: 'forecast', amount: '5.00', streak: 1, tomorrow: '10.00' }])).toBe(
      'Бонус за прогноз: +5 монет · завтра +10',
    );
    expect(grantMessage([{ kind: 'forecast', amount: '25.00', streak: 5, tomorrow: '30.00' }])).toBe(
      'Бонус за прогноз: +25 монет · 5 дней подряд, завтра +30',
    );
  });

  it('joins several grants', () => {
    expect(
      grantMessage([
        { kind: 'daily', amount: '20.00' },
        { kind: 'insurance', amount: '200.00' },
      ]),
    ).toBe('Бонус дня: +20 монет · Страховка: +200 монет');
  });

  it('leaves the starter pack to onboarding', () => {
    expect(grantMessage([{ kind: 'starter', amount: '1000.00' }])).toBeNull();
    expect(grantMessage([])).toBeNull();
  });
});

describe('tradeMessage', () => {
  const accepted = 'Принято: Да на 10. Выплата, если угадаешь: 18';

  it('adds the forecast bonus to the purchase toast', () => {
    expect(tradeMessage(accepted, { kind: 'forecast', amount: '10.00', streak: 2, tomorrow: '15.00' })).toBe(
      'Принято: Да на 10. Выплата, если угадаешь: 18. Бонус за прогноз: +10 монет · 2 дня подряд, завтра +15',
    );
  });

  it('leaves the toast alone without a bonus', () => {
    expect(tradeMessage(accepted, undefined)).toBe(accepted);
  });
});
