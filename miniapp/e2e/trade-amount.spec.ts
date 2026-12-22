import { test, expect } from '@playwright/test';
import { loadFixtures, serve } from './api';

test('Telegram confirms the selected stake while the new quote is pending', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  await page.clock.setFixedTime(new Date(fixtures.capturedAt));
  await page.goto(`/app/market/${fixtures.meta.market}`);
  const no = page.getByRole('button', { name: /^НЕТ ·/ }).first();
  await expect(no).toBeVisible();
  await page.evaluate(() => {
    const noop = () => {};
    Object.assign(window, { Telegram: { WebApp: {
      initData: 'fixture', initDataUnsafe: {}, themeParams: {},
      HapticFeedback: { impactOccurred: noop, selectionChanged: noop, notificationOccurred: noop },
      BackButton: { show: noop, hide: noop, onClick: noop, offClick: noop },
      onEvent: noop, offEvent: noop,
    } } });
  });
  await page.route('**/quote', async route => {
    const { side, amount } = route.request().postDataJSON();
    if (Number(amount) === 10) return;
    await route.fulfill({ json: { side, amount, payout_if_win: '92', prob_after: 0.4, fee: '1' } });
  });
  await page.route('**/buy', route => route.fulfill({ status: 400, json: { error: 'Test' } }));
  await no.click();
  const panel = page.locator('.trade-panel');
  await panel.getByRole('button', { name: '50', exact: true }).click();
  await expect(panel.getByRole('button', { name: 'Прогноз НЕТ на 50' })).toBeVisible();
  await expect(panel.locator('.quote-strong')).toBeVisible();
  await panel.getByRole('button', { name: '10', exact: true }).click();
  await expect(panel.locator('.quote-strong')).toHaveCount(0);
  const hidden = panel.getByLabel("Ставка не видна друзьям");
  await expect(hidden).not.toBeChecked();
  await hidden.check();
  const sent = page.waitForRequest('**/buy');
  await panel.getByRole('button', { name: 'Прогноз НЕТ на 10' }).click();
  expect((await sent).postDataJSON()).toMatchObject({ side: 'no', amount: '10.00', friends_shared: false, friends_counted: true });
});
