/**
 * Interface density budgets (docs/development.md, «Плотность интерфейса»).
 *
 * Every screen opens on a phone viewport with recorded API answers and a frozen clock, is measured
 * by `measure()` and compared with e2e/ui-budget.json. A screen that got denser fails the check;
 * raising its budget is a deliberate change reviewed in the merge request.
 *
 * UI_BUDGET_UPDATE=1 writes the measured values as the new budgets.
 * UI_CAPTURE_BACKEND=<url> UI_CAPTURE_BOT_TOKEN=<its token> records the API answers again.
 */
import fs from 'node:fs';
import path from 'node:path';
import { expect, test } from '@playwright/test';
import { capture, loadFixtures, prepareCapture, saveFixtures, serve, type Fixtures, type Problems } from './api';
import { measure, type Density } from './density';
import { screens } from './screens';

const BUDGET_FILE = path.join(import.meta.dirname, 'ui-budget.json');
const METRICS = [
  ['firstScreen', 'элементов на первом экране'],
  ['total', 'элементов на всём экране'],
  ['primary', 'главных кнопок'],
  ['small', 'целей мельче 44 px'],
  ['words', 'слов на первом экране'],
] as const;
type Metric = (typeof METRICS)[number][0];
type Budgets = Record<string, { title: string } & Record<Metric, number>>;

const updating = process.env.UI_BUDGET_UPDATE === '1';
const readBudgets = (): Budgets => (fs.existsSync(BUDGET_FILE) ? JSON.parse(fs.readFileSync(BUDGET_FILE, 'utf8')) : {});

let fixtures: Fixtures;

test.beforeAll(async ({ request }) => {
  fixtures = capture
    ? { capturedAt: new Date().toISOString(), meta: await prepareCapture(request), responses: {} }
    : loadFixtures();
});

test.afterAll(() => {
  if (capture) saveFixtures(fixtures);
});

for (const screen of screens) {
  test(screen.title, async ({ page }) => {
    const problems: Problems = { missing: [], failed: [] };
    await serve(page, fixtures, problems);
    if (!capture) await page.clock.setFixedTime(new Date(fixtures.capturedAt));

    await page.goto(`/app${screen.path(fixtures.meta)}`);
    await page.waitForFunction(() => !document.getElementById('startup'));
    await page.waitForLoadState('networkidle');
    if (screen.open) {
      await screen.open(page);
      await page.waitForLoadState('networkidle');
    }
    await page.waitForTimeout(700); // sheets slide in, charts draw

    expect(problems.missing, 'Экран запросил API, которого нет в e2e/fixtures/api.json: перезапишите ответы').toEqual([]);
    expect(problems.failed, 'API ответило ошибкой: экран показал бы ошибку вместо себя').toEqual([]);

    const density: Density = await page.evaluate(measure);
    if (process.env.BROWSER_COVERAGE === '1') {
      const coverage = await page.evaluate(() => Reflect.get(window, '__coverage__'));
      expect(coverage, 'Build with --mode browser-coverage').toBeTruthy();
      fs.mkdirSync('test-results/coverage', { recursive: true });
      fs.writeFileSync('test-results/coverage/' + screen.id + '.json', JSON.stringify(coverage));
    }
    const budgets = readBudgets();
    const budget = budgets[screen.id];
    const summary = METRICS.map(([key, name]) => `${name} ${density[key]}${budget ? `/${budget[key]}` : ''}`).join(', ');
    console.log(`${screen.title}: ${summary}`);

    if (updating) {
      budgets[screen.id] = { title: screen.title, ...Object.fromEntries(METRICS.map(([key]) => [key, density[key]])) } as Budgets[string];
      fs.writeFileSync(BUDGET_FILE, `${JSON.stringify(budgets, null, 2)}\n`);
      return;
    }
    if (capture) return;

    expect(budget, `Нет бюджета для «${screen.title}» (${screen.id}): запустите с UI_BUDGET_UPDATE=1`).toBeTruthy();
    const over = METRICS.filter(([key]) => density[key] > budget[key])
      .map(([key, name]) => `${name}: ${density[key]} при бюджете ${budget[key]}`);
    expect(over, [
      `Экран «${screen.title}» стал плотнее.`,
      `На первом экране: ${density.labels.join(' · ')}`,
      `Мельче 44 px: ${density.smallLabels.join(' · ') || 'нет'}`,
      'Если так задумано, поднимите бюджет в miniapp/e2e/ui-budget.json и объясните это в описании MR.',
    ].join('\n')).toEqual([]);

    const under = METRICS.filter(([key]) => density[key] < budget[key])
      .map(([key, name]) => `${name} ${budget[key]} → ${density[key]}`);
    if (under.length) console.log(`  стало проще, можно опустить бюджет: ${under.join(', ')}`);
  });
}
