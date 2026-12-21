import type { Page } from '@playwright/test';
import type { Fixtures } from './api';

/** A screen or state whose density has a budget in e2e/ui-budget.json under `id`. */
export interface Screen {
  id: string;
  title: string;
  path: (meta: Fixtures['meta']) => string;
  /** Steps from the loaded page to the measured state, e.g. opening a sheet. */
  open?: (page: Page) => Promise<void>;
}

export const screens: Screen[] = [
  { id: 'feed', title: 'Лента', path: () => '/' },
  { id: 'market', title: 'Рынок', path: (m) => `/market/${m.market}` },
  { id: 'multi-market', title: 'Мультирынок', path: (m) => `/market/${m.multiMarket}` },
  {
    id: 'trade',
    title: 'Окно ставки',
    path: (m) => `/market/${m.market}`,
    open: async (page) => {
      await page.getByRole('button', { name: /^ДА ·/ }).first().click();
      await page.locator('[aria-modal=true]').waitFor();
    },
  },
  { id: 'create', title: 'Создание рынка с ИИ', path: () => '/create' },
  {
    id: 'create-manual',
    title: 'Создание рынка вручную',
    path: () => '/create',
    open: async (page) => {
      await page.getByRole('button', { name: 'Заполнить самому' }).click();
    },
  },
  { id: 'challenge', title: 'Вызов другу', path: () => '/challenge/new' },
  { id: 'rating', title: 'Рейтинг', path: () => '/rating' },
  { id: 'profile', title: 'Профиль', path: () => '/profile' },
  { id: 'trader', title: 'Чужой профиль', path: (m) => `/trader/${m.trader}` },
  { id: 'mine', title: 'Мои', path: () => '/mine' },
  { id: 'news', title: 'Новости', path: () => '/news' },
  { id: 'notifications', title: 'Уведомления', path: () => '/notifications' },
  { id: 'giveaway', title: 'Розыгрыш', path: () => '/giveaway' },
];
