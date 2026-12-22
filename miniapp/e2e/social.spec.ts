import { test, expect } from '@playwright/test';
import { loadFixtures, serve } from './api';

test('Краткий список, поиск и отклонение входящей заявки', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  let people = Array.from({ length: 12 }, (_, i) => ({
    id: 100 + i, name: 'Игрок ' + i, state: i < 6 ? 'friends' : i < 11 ? 'received' : 'sent',
  }));
  await page.route('**/api/social', route => route.fulfill({ json: { people, markets: [] } }));
  await page.route('**/api/social/people/110', route => {
    expect(route.request().postDataJSON()).toEqual({ action: 'decline' });
    people = people.filter(p => p.id !== 110);
    return route.fulfill({ json: { state: 'none', created: [], subscribed: false } });
  });
  await page.goto('/app/friends');
  await expect(page.locator('.social-row')).toHaveCount(8);
  await expect(page.getByText('Отклонить')).toHaveCount(4);
  await page.getByText('Все →').first().click();
  await expect(page.locator('.social-row')).toHaveCount(12);
  await page.getByRole('searchbox').fill('иГрОк 10');
  await expect(page.locator('.social-row')).toHaveCount(1);
  await page.getByText('Отклонить').click();
  await expect(page.getByText('Никого не нашли')).toBeVisible();
  await page.getByRole('searchbox').clear();
  await expect(page.locator('.social-row')).toHaveCount(11);
});

test('Колокольчик без доступа к ставкам и статистике', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  await page.route('**/api/social/people/*', route => {
    const req = route.request();
    const subscribed = req.method() === 'POST' && req.postDataJSON().action === 'subscribe';
    return route.fulfill({ json: { state: 'none', created: [], subscribed, calibration: [] } });
  });
  await page.goto('/app/trader/' + fixtures.meta.trader);
  await page.getByText('Уведомлять о новых рынках').click();
  await expect(page.getByText('Отключить уведомления о рынках')).toBeVisible();
  await expect(page.getByText('Активные ставки')).toHaveCount(0);
  await expect(page.getByText('Точность прогнозов')).toHaveCount(0);
  await page.getByText('Отключить уведомления о рынках').click();
  await expect(page.getByText('Уведомлять о новых рынках')).toBeVisible();
});
