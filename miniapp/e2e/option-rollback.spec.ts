import { expect, test } from '@playwright/test';
import type { MarketDetail } from '../src/api';
import { loadFixtures, serve } from './api';

test('a rejected option purchase restores the feed price and daily change', async ({ page }) => {
  const fixtures = loadFixtures();
  const market = fixtures.responses[`GET /markets/${fixtures.meta.multiMarket}`].body as MarketDetail;
  const [option, sibling] = market.submarkets!;
  Object.assign(option, { prob: 0.5, change_24h: 0 });
  market.submarkets = [option, sibling];
  fixtures.responses['GET /markets?sort=recommended&page=1'].body = { items: [market], next_page: null };
  fixtures.responses[`GET /markets/${option.id}`] = { status: 200, body: option };
  await serve(page, fixtures, { missing: [], failed: [] });
  await page.clock.setFixedTime(new Date(fixtures.capturedAt));
  await page.route('**/quote', route => route.fulfill({
    json: { ...route.request().postDataJSON(), payout_if_win: '150', prob_after: 0.65, fee: '2' },
  }));
  let rejectBuy!: () => void;
  const decision = new Promise<void>(resolve => { rejectBuy = resolve; });
  await page.route('**/buy', async route => {
    await decision;
    await route.fulfill({ status: 400, json: { error: 'Покупка отклонена' } });
  });
  await page.goto('/app/');
  const row = page.locator('.multi-option-row').filter({ hasText: option.label });
  const yes = row.locator('.is-yes');
  const delta = row.locator('.multi-option-delta');
  await expect(yes).toHaveText('ДА · 50%');
  await yes.click();
  await expect(page.locator('.quote-strong')).toBeVisible();
  await page.getByRole('button', { name: /^Прогноз ДА на/ }).click();
  await expect(yes).toHaveText('ДА · 65%');
  await expect(delta).toHaveText('▲ 15 за сутки');
  rejectBuy();
  await expect(page.getByText('Покупка отклонена')).toBeVisible();
  await expect(yes).toHaveText('ДА · 50%');
  await expect(delta).toHaveText('▲ 0 за сутки');
});
