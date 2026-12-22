import { test, expect } from '@playwright/test';
import { loadFixtures, serve } from './api';

test('Краткий список, поиск и отклонение входящей заявки', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  let people = Array.from({ length: 12 }, (_, i) => ({
    id: 100 + i, name: 'Игрок ' + i, state: i < 6 ? 'friends' : i < 11 ? 'received' : 'sent',
  }));
  let unread = true;
  await page.route('**/api/social?preview=1', route => route.fulfill({
    json: { people: people.slice(0, 3), friend_count: 6, has_new_requests: unread },
  }));
  await page.route('**/api/social', route => route.fulfill({
    json: { people, markets: [], unread_requests: unread ? [42] : [] },
  }));
  await page.route('**/api/social/requests/seen', route => {
    expect(route.request().postDataJSON()).toEqual({ ids: [42] });
    unread = false;
    return route.fulfill({ json: { updated: 1 } });
  });
  await page.route('**/api/social/people/110', route => {
    expect(route.request().postDataJSON()).toEqual({ action: 'decline' });
    people = people.filter(p => p.id !== 110);
    return route.fulfill({ json: { state: 'none', created: [], subscribed: false } });
  });
  await page.goto('/app/friends');
  await expect(page.locator('.social-row')).toHaveCount(3);
  await expect(page.locator('.contact-link .avatar')).toHaveCount(3);
  await expect(page.locator('a[href$="/trader/102"]')).toBeVisible();
  await expect(page.locator('a[href$="/trader/103"]')).toHaveCount(0);
  await expect(page.getByText('Отклонить')).toHaveCount(0);
  await expect(page.getByText('Игрок 6')).toHaveCount(0);
  await expect(page.getByLabel('Новые заявки')).toBeVisible();
  await page.locator('.request-link').click();
  await expect(page.locator('.social-row')).toHaveCount(12);
  await page.getByRole('searchbox').fill('иГрОк 10');
  await expect(page.locator('.social-row')).toHaveCount(1);
  await page.getByText('Отклонить').click();
  await expect(page.getByText('Никого не нашли')).toBeVisible();
  await page.getByRole('searchbox').clear();
  await expect(page.locator('.social-row')).toHaveCount(11);
  await page.goBack();
  await expect(page.locator('.social-row')).toHaveCount(3);
  await expect(page.getByLabel('Новые заявки')).toHaveCount(0);
  expect(unread).toBe(false);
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
  const bell = page.locator('.person-name').getByRole('button');
  await expect(bell).toHaveAccessibleName('Уведомлять о новых рынках');
  await expect(bell).toHaveAttribute('aria-pressed', 'false');
  await bell.click();
  await expect(bell).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText('Активные ставки')).toHaveCount(0);
  await expect(page.getByText('Точность прогнозов')).toHaveCount(0);
  await page.getByRole('button', { name: 'Отключить уведомления о рынках' }).click();
  await expect(bell).toHaveAttribute('aria-pressed', 'false');
});
