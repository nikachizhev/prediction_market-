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
  await page.route('**/api/social?list=friends', route => route.fulfill({
    json: { people: people.filter(p => p.state === 'friends') },
  }));
  await page.route('**/api/social?list=requests', route => route.fulfill({
    json: { people: people.filter(p => p.state !== 'friends'), unread_requests: unread ? [42] : [] },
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
  await page.getByText('Все →').click();
  await expect(page.locator('.social-row')).toHaveCount(6);
  await expect(page.getByText('Игрок 6')).toHaveCount(0);
  await page.getByRole('searchbox').fill('Игрок 5');
  await expect(page.locator('.social-row')).toHaveCount(1);
  await page.goBack();
  await expect(page.getByLabel('Новые заявки')).toBeVisible();
  expect(unread).toBe(true);
  await page.locator('.request-link').click();
  await expect(page.locator('.social-row')).toHaveCount(6);
  await expect(page.getByText('Игрок 5')).toHaveCount(0);
  await page.getByRole('searchbox').fill('иГрОк 10');
  await expect(page.locator('.social-row')).toHaveCount(1);
  await page.getByText('Отклонить').click();
  await expect(page.getByText('Никого не нашли')).toBeVisible();
  await page.getByRole('searchbox').clear();
  await expect(page.locator('.social-row')).toHaveCount(5);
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
  const bell = page.locator('.person-actions button[aria-pressed]');
  await expect(bell).toHaveAccessibleName('Уведомлять о новых рынках');
  await expect(bell).toHaveAttribute('aria-pressed', 'false');
  await bell.click();
  await expect(bell).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText('Активные ставки')).toHaveCount(0);
  await expect(page.getByText('Точность прогнозов')).toHaveCount(0);
  await page.getByRole('button', { name: 'Отключить уведомления о рынках' }).click();
  await expect(bell).toHaveAttribute('aria-pressed', 'false');
});

test('Настройки друга, блокировка и разблокировка', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  const permissions: Record<string, boolean> = {
    allow_invites: true, allow_bets: true, allow_markets: true, allow_avatar: true,
  };
  let blocked = false;
  let state = 'friends';
  await page.route('**/api/social/people/*', route => {
    const req = route.request();
    if (req.method() === 'POST') {
      const { action, name, allow } = req.postDataJSON();
      if (action === 'permission') permissions[name] = allow;
      else {
        blocked = action === 'block';
        state = 'none';
      }
    }
    return route.fulfill({ json: { state, permissions, blocked, restricted: blocked, subscribed: false, created: [] } });
  });
  await page.goto('/app/trader/' + fixtures.meta.trader);
  const menu = page.getByRole('button', { name: 'Настройки доступа' });
  await menu.click();
  const switches = page.getByRole('switch');
  await expect(switches).toHaveCount(4);
  for (const toggle of await switches.all()) {
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-checked', 'false');
  }
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: 'Заблокировать', exact: true }).click();
  await expect(page.getByText('Вы заблокировали пользователя')).toBeVisible();
  await expect(page.locator('.person-actions button[aria-pressed]')).toHaveCount(0);
  await menu.click();
  await page.getByRole('button', { name: 'Разблокировать' }).click();
  await expect(page.getByText('Добавить в друзья')).toBeVisible();
});

test('Рассылка учитывает колокольчик, личное приглашение доступно отдельно', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  await page.route('**/api/social/markets/*', route => route.fulfill({ json: {
    people: [{ id: 101, name: 'Анна', invited: false }], has_friends: true,
    recipients: 0, queued: null, mine: [],
  } }));
  await page.goto('/app/market/' + fixtures.meta.market);
  await page.getByText('Разослать друзьям').click();
  await expect(page.getByText(/Сейчас нет новых получателей/)).toBeVisible();
  await page.getByText('Пригласить лично').click();
  await expect(page.getByText('Анна · Пригласить')).toBeEnabled();
});

test('Действия закреплены справа, значки выше активности, удаление только в меню', async ({ page }) => {
  const fixtures = loadFixtures();
  await serve(page, fixtures, { missing: [], failed: [] });
  let name = 'Я';
  await page.route('**/api/traders/*', route => route.fulfill({
    json: { id: fixtures.meta.trader, display_name: name, photo_url: null, frame: null, badges: [] },
  }));
  await page.route('**/api/social/people/*', route => {
    const remove = route.request().method() === 'POST';
    if (remove) expect(route.request().postDataJSON()).toEqual({ action: 'remove' });
    return route.fulfill({ json: { state: remove ? 'none' : 'friends', subscribed: false, created: [] } });
  });
  const menu = page.getByRole('button', { name: 'Настройки доступа' });
  await page.goto('/app/trader/' + fixtures.meta.trader);
  await expect(menu).toBeVisible();
  const first = await menu.boundingBox();
  name = 'ОченьДлинноеИмяБезПробелов'.repeat(3);
  await page.reload();
  await expect(menu).toBeVisible();
  const next = await menu.boundingBox();
  expect(next?.x).toBe(first?.x);
  expect(next?.y).toBe(first?.y);
  const head = await page.locator('.profile-head').boundingBox();
  expect(next!.x + next!.width).toBeCloseTo(head!.x + head!.width, 0);
  const badges = await page.getByRole('region', { name: 'Значки' }).boundingBox();
  const activity = await page.getByRole('group', { name: 'Активность пользователя' }).boundingBox();
  expect(badges!.y + badges!.height).toBeLessThanOrEqual(activity!.y);
  const remove = page.getByRole('button', { name: 'Удалить из друзей' });
  await expect(remove).toHaveCount(0);
  await menu.click();
  await expect(remove).toBeVisible();
  page.once('dialog', dialog => dialog.accept());
  await remove.click();
  await expect(page.getByText('Добавить в друзья')).toBeVisible();
});
