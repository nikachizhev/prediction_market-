/**
 * API answers for the density check. Normally they are replayed from e2e/fixtures/api.json, so the
 * check needs no backend, no Telegram and no network. With UI_CAPTURE_BACKEND set they are fetched
 * from a running backend with demo data and recorded (docs/development.md, «Плотность интерфейса»).
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import type { APIRequestContext, Page, Route } from '@playwright/test';

export const FIXTURES = path.join(import.meta.dirname, 'fixtures', 'api.json');

export interface Fixtures {
  /** The page clock is frozen at this moment, so deadlines and the giveaway look as when recorded. */
  capturedAt: string;
  /** Ids the screens open: a binary market, a multiple-choice market and another trader's profile. */
  meta: { market: number; multiMarket: number; trader: number };
  /** «GET /markets?sort=hot» → the recorded answer. */
  responses: Record<string, { status: number; body: unknown }>;
}

export const capture = process.env.UI_CAPTURE_BACKEND?.replace(/\/$/, '') ?? '';
// The capture backend's own token, never the real bot's: the signed data is good only there.
const captureToken = process.env.UI_CAPTURE_BOT_TOKEN ?? '';

/** initData signed like Telegram does (market/miniapp_auth.py, sign_init_data). */
function signInitData(user: { id: number; first_name: string }): string {
  const fields: Record<string, string> = {
    auth_date: String(Math.floor(Date.now() / 1000)),
    user: JSON.stringify({ ...user, language_code: 'ru' }),
  };
  const check = Object.keys(fields).sort().map((key) => `${key}=${fields[key]}`).join('\n');
  const secret = crypto.createHmac('sha256', 'WebAppData').update(captureToken).digest();
  const hash = crypto.createHmac('sha256', secret).update(check).digest('hex');
  return new URLSearchParams({ ...fields, hash }).toString();
}

const ME = { id: 100000777, first_name: 'Тест' };
const FRIEND = { id: 100000778, first_name: 'Сосед' };

const keyOf = (method: string, url: URL) => `${method} ${url.pathname.replace(/^\/api/, '')}${url.search}`;
const isEvent = (method: string, url: URL) => method === 'POST' && url.pathname === '/api/events';

export function loadFixtures(): Fixtures {
  return JSON.parse(fs.readFileSync(FIXTURES, 'utf8')) as Fixtures;
}

export function saveFixtures(fixtures: Fixtures): void {
  const responses = Object.fromEntries(Object.entries(fixtures.responses).sort(([a], [b]) => a.localeCompare(b)));
  fs.mkdirSync(path.dirname(FIXTURES), { recursive: true });
  fs.writeFileSync(FIXTURES, `${JSON.stringify({ ...fixtures, responses }, null, 1)}\n`);
}

/** What the page asked the API for and did not get. */
export interface Problems {
  /** Requests without a recorded answer. */
  missing: string[];
  /** Answers with an error status: the screen would show an error, not its usual content. */
  failed: string[];
}

/**
 * Serve the page: the app from the preview server, the API from fixtures (or the capture backend),
 * a stand-in Telegram SDK without initData (as the real SDK in a plain browser: the app starts at
 * once and runs outside Telegram), nothing from other hosts.
 */
export async function serve(page: Page, fixtures: Fixtures, problems: Problems): Promise<void> {
  const initData = capture ? signInitData(ME) : '';
  await page.route('**/*', async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (!['127.0.0.1', 'localhost'].includes(url.hostname)) {
      if (url.pathname.endsWith('/telegram-web-app.js')) {
        return route.fulfill({ status: 200, contentType: 'text/javascript', body: "window.Telegram = { WebApp: { initData: '' } };" });
      }
      return route.abort();
    }
    if (!url.pathname.startsWith('/api/')) return route.continue();

    const method = request.method();
    const key = keyOf(method, url);
    if (capture) {
      const headers = { ...request.headers(), authorization: `tma ${initData}` };
      delete headers.host;
      const response = await route.fetch({ url: `${capture}${url.pathname}${url.search}`, headers });
      const text = await response.text();
      if (!isEvent(method, url)) {
        fixtures.responses[key] = { status: response.status(), body: text ? JSON.parse(text) : null };
        if (response.status() >= 400) problems.failed.push(`${response.status()} ${key}`);
      }
      return route.fulfill({ response, body: text });
    }
    if (isEvent(method, url)) return route.fulfill({ status: 200, json: { ok: true } });
    const recorded = fixtures.responses[key];
    if (!recorded) {
      problems.missing.push(key);
      return route.fulfill({ status: 404, json: { error: 'Нет записанного ответа в e2e/fixtures/api.json.' } });
    }
    if (recorded.status >= 400) problems.failed.push(`${recorded.status} ${key}`);
    return route.fulfill({ status: recorded.status, json: recorded.body });
  });
}

/**
 * Before recording: the test user is past onboarding and holds two positions, so «Мои» and
 * «Профиль» are not empty; a second Telegram user has a forecast and is the profile «Чужой профиль»
 * opens (demo traders of seed_miniapp have no Telegram and no social profile).
 */
export async function prepareCapture(request: APIRequestContext): Promise<Fixtures['meta']> {
  if (!captureToken) throw new Error('Задайте UI_CAPTURE_BOT_TOKEN — токен, с которым запущен бэкенд для записи.');
  const as = (user: typeof ME) => {
    const headers = { Authorization: `tma ${signInitData(user)}`, 'Content-Type': 'application/json' };
    return async (method: 'get' | 'post' | 'patch', apiPath: string, data?: unknown) => {
      const response = await request[method](`${capture}/api${apiPath}`, { headers, data });
      if (!response.ok()) throw new Error(`${method.toUpperCase()} ${apiPath}: ${response.status()} ${await response.text()}`);
      return response.json();
    };
  };
  type Card = { id: number; status: string; submarkets?: unknown[]; my_side?: string | null };
  const allOpen = async (call: ReturnType<typeof as>) => ((await call('get', '/markets?sort=hot')).items as Card[])
    .filter((m) => m.status === 'open');
  const openMarkets = async (call: ReturnType<typeof as>) => (await allOpen(call)).filter((m) => !m.submarkets?.length);
  const forecast = (call: ReturnType<typeof as>, market: number, side: 'yes' | 'no', amount: string) =>
    call('post', `/markets/${market}/buy`, { side, amount, request_key: crypto.randomUUID() });

  const me = as(ME);
  await me('post', '/session', {});
  await me('patch', '/me', { onboarded: true });
  const open = await openMarkets(me);
  if (open.length < 3) throw new Error('В базе для записи меньше трёх открытых рынков: запустите seed_miniapp --reset.');
  if (!open.some((m) => m.my_side)) {
    await forecast(me, open[1].id, 'yes', '50');
    await forecast(me, open[2].id, 'no', '30');
  }

  const friend = as(FRIEND);
  const { me: friendMe } = (await friend('post', '/session', {})) as { me: { id: number } };
  await friend('patch', '/me', { onboarded: true });
  if (!(await openMarkets(friend)).some((m) => m.my_side)) await forecast(friend, open[1].id, 'no', '40');

  let multi = (await allOpen(me)).find((m) => m.submarkets?.length);
  if (!multi) {
    const closes = new Date(Date.now() + 5 * 86400_000);
    const resolves = new Date(closes.getTime() + 12 * 3600_000);
    const created = (await friend('post', '/markets', {
      title: 'Защита кончится до …',
      criteria: 'По часам в аудитории, когда выступит последняя команда.',
      category: 'study',
      closes_at: closes.toISOString(),
      resolves_at: resolves.toISOString(),
      options: ['до 20:00', 'до 21:00', 'до 22:00'],
    })) as { market?: Card };
    if (created.market?.status === 'open') multi = created.market;
  }
  if (!multi) {
    throw new Error('В базе для записи нет открытого мультирынка: создайте его или отключите премодерацию при записи.');
  }

  return { market: open[0].id, multiMarket: multi.id, trader: friendMe.id };
}
