import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { SettlementReceipt } from '../api';
import { Receipt } from './Market';

const receipt: SettlementReceipt = {
  lines: [{ kind: 'deposit', label: 'Возврат залога', amount: '100.00' }],
  total: '100.00',
};

function renderReceipt(receipt: SettlementReceipt, linked = false) {
  return renderToStaticMarkup(createElement(Receipt, { receipt, linked }));
}

describe('settlement receipt', () => {
  it('shows the cent-exact trading results separately from the receipt total', () => {
    const html = renderReceipt({
      ...receipt,
      hold_comparison: { actual: '-1.10', if_held: '5.00', difference: '6.10', sales_count: 2 },
    });

    expect(html).toMatch(/<details[^>]*><summary>.*Квитанция.*Возврат залога.*Итого, монет.*<details[^>]*><summary>.*А если бы я не продавал\?/);
    expect(html).toContain('<dt>Фактически</dt><dd>−1,10</dd>');
    expect(html).toContain('<dt>Если бы держал</dt><dd>+5,00</dd>');
    expect(html).toContain('От последней покупки до итога');
    expect(html).toContain('Было бы на 6,10 больше.');
    expect(html).toContain('Пропускаем только 2 продажи');
  });

  it.each([
    { if_held: '1233.99', difference: '-0.01', expected: 'Было бы на 0,01 меньше.' },
    { if_held: '1234.00', difference: '0.00', expected: 'Результат был бы таким же.' },
  ])('describes a difference of $difference coins', ({ if_held, difference, expected }) => {
    const html = renderReceipt({
      ...receipt,
      hold_comparison: { actual: '1234.00', if_held, difference, sales_count: 1 },
    });

    expect(html).toContain('+1\u00a0234,00');
    expect(html).toContain('Пропускаем только одну продажу');
    expect(html).toContain(expected);
  });

  it('keeps the comparison collapsed when a deep link opens the receipt', () => {
    const html = renderReceipt({
      ...receipt,
      hold_comparison: { actual: '0.00', if_held: '0.00', difference: '0.00', sales_count: 1 },
    }, true);

    expect(html.match(/<details[^>]*>/g)).toMatchObject([
      expect.stringContaining('open=""'),
      expect.not.stringContaining('open'),
    ]);
    expect(html).toContain('Фактически</dt><dd>0,00</dd>');
  });

  it('omits the comparison on receipts without the optional data', () => {
    expect(renderReceipt(receipt)).not.toContain('А если бы я не продавал?');
    expect(renderReceipt({ ...receipt, hold_comparison: null })).not.toContain('А если бы я не продавал?');
  });
});
