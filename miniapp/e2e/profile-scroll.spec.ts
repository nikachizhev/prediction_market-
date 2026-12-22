import { expect, test } from '@playwright/test';
import { loadFixtures, serve } from './api';

test('profile scroll ends above the tab bar', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  await page.goto('/app/profile');
  const ledger = page.getByRole('region', { name: 'История операций' });
  await expect(ledger).toBeVisible();

  expect(await page.evaluate(() => document.scrollingElement!.scrollHeight)).toBe(await page.evaluate(() => document.scrollingElement!.clientHeight));
  const main = page.locator('.app-main');
  await main.evaluate((element) => { element.scrollTop = element.scrollHeight; });
  const tabs = page.getByRole('navigation', { name: 'Разделы' });
  await expect(tabs).toBeInViewport();
  const ledgerBox = (await ledger.boundingBox())!;
  const tabsBox = (await tabs.boundingBox())!;
  expect(tabsBox.y - ledgerBox.y - ledgerBox.height).toBeLessThanOrEqual(17);
  await page.mouse.move(100, 200);
  await page.mouse.wheel(0, 1000);
  await expect.poll(() => page.evaluate(() => ({
    outerScroll: window.scrollY,
    outerOverflow: document.scrollingElement!.scrollHeight - document.scrollingElement!.clientHeight,
  }))).toEqual({ outerScroll: 0, outerOverflow: 0 });
});
