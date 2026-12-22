import { expect, test } from '@playwright/test';
import type { MarketDetail } from '../src/api';
import { loadFixtures, serve } from './api';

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
  await toggle.click();
  await expect(purchases).toBeHidden();

  await page.goto(`/app/market/${id}?receipt=1`);
  await expect(purchases).toBeVisible();
  await expect(receipt).toBeInViewport();
  await toggle.click();
  await expect(purchases).toBeHidden();
  expect(problems).toEqual({ missing: [], failed: [] });
});
