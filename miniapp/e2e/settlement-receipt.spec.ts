import { expect, test } from '@playwright/test';
import type { MarketDetail } from '../src/api';
import { capture, loadFixtures, serve } from './api';

test.skip(!!capture, 'These scenarios inject settled markets into recorded responses.');

test('settlement receipt can be expanded manually or opened from the bot link', async ({ page }) => {
  const fixtures = loadFixtures();
  const id = fixtures.meta.market;
  const response = fixtures.responses[`GET /markets/${id}`];
  const market = response.body as MarketDetail;
  Object.assign(market, {
    title: 'Выйдет ли релиз до пятницы?',
    status: 'resolved',
    can_trade: false,
    can_brag: false,
    outcome: 'yes',
    settlement_receipt: {
      lines: [
        { kind: 'buy', label: 'Покупки с комиссиями', amount: '-50.00' },
        { kind: 'sell', label: 'Выручка от продаж', amount: '12.30' },
        { kind: 'payout', label: 'Выплата по исходу', amount: '64.70' },
      ],
      total: '27.00',
    },
  });
  const problems = { missing: [], failed: [] };
  await serve(page, fixtures, problems);
  await page.clock.setFixedTime(new Date(fixtures.capturedAt));
  await page.goto(`/app/market/${id}`);

  const receipt = page.locator('details').filter({ hasText: 'Квитанция' });
  const toggle = receipt.locator('summary');
  const purchases = receipt.getByText('Покупки с комиссиями');
  await expect(toggle).toBeVisible();
  await expect(purchases).toBeHidden();
  await toggle.click();
  await expect(purchases).toBeVisible();
  await expect(receipt.getByText('+12,3', { exact: true })).toBeVisible();
  await expect(page.getByText('А если бы я не продавал?')).toHaveCount(0);
  await toggle.click();
  await expect(purchases).toBeHidden();

  await page.goto(`/app/market/${id}?receipt=1`);
  await expect(purchases).toBeVisible();
  await expect(receipt).toBeInViewport();
  await toggle.click();
  await expect(purchases).toBeHidden();
  expect(problems).toEqual({ missing: [], failed: [] });
});

test('a seller can review the result from the inbox on a narrow phone', async ({ page }) => {
  const fixtures = loadFixtures();
  const id = fixtures.meta.market;
  const market = fixtures.responses[`GET /markets/${id}`].body as MarketDetail;
  Object.assign(market, {
    status: 'resolved', outcome: 'yes', can_trade: false, can_brag: true, my_position: null, my_side: null,
    settlement_receipt: {
      lines: [
        { kind: 'buy', label: 'Покупки с комиссиями', amount: '-50.00' },
        { kind: 'sell', label: 'Выручка от продаж', amount: '64.54' },
        { kind: 'payout', label: 'Выплата по исходу', amount: '0.00' },
      ],
      total: '14.54',
      hold_comparison: { actual: '14.54', if_held: '35.49', difference: '20.95', sales_count: 1 },
    },
  });
  fixtures.responses['GET /notifications?filter=all'].body = {
    unread: 0,
    items: [{
      id: 1, kind: 'results', group: 'pay', action: 'market', at: fixtures.capturedAt, read: true,
      title: 'Ты продал все акции до итога.', text: market.title, market: { id, title: market.title },
    }],
  };
  const problems = { missing: [], failed: [] };
  await page.setViewportSize({ width: 320, height: 640 });
  await serve(page, fixtures, problems);
  await page.clock.setFixedTime(new Date(fixtures.capturedAt));
  await page.goto('/app/notifications');
  await page.getByRole('button', { name: 'Посмотреть расчёт' }).click();
  await expect(page).toHaveURL(`/app/market/${id}?receipt=1`);

  const toggle = page.getByText('А если бы я не продавал?', { exact: true });
  const comparison = page.locator('.mk-hold-comparison');
  await expect(comparison.getByText('От последней покупки до итога')).toBeVisible();
  await expect(toggle).toBeInViewport();
  await expect(comparison.getByText('Фактически')).toBeHidden();
  await toggle.click();
  await expect(comparison.getByText('+14,54', { exact: true })).toBeVisible();
  await expect(comparison.getByText('+35,49', { exact: true })).toBeVisible();
  await expect(comparison.getByText(/20,95 больше/)).toBeVisible();
  expect(await comparison.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  await toggle.click();
  await expect(comparison.getByText('Фактически')).toBeHidden();
  await expect(page.getByText('Покупки с комиссиями')).toBeVisible();
  expect(problems).toEqual({ missing: [], failed: [] });
});
