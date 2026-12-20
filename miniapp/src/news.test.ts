import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { StaticRouter } from 'react-router-dom/server';
import { describe, expect, it } from 'vitest';
import type { NewsItem } from './api';
import { newsAge, remaining, resultLabel, selectNews } from './news';
import { chooseCovers, coverSets, coverTopic } from './newsCovers';
import { NewsCards } from './screens/News';

const now = Date.parse('2026-12-19T13:00:00Z');
const at = (minutes: number) => new Date(now + minutes * 60000).toISOString();
const story: NewsItem = {
  id: 1, title: 'Победит ли команда?', headline: 'Уже известен состав', category: 'sport',
  published_at: at(-180), closes_at: at(65), status: 'open', my_side: null, outcome: null, yes_percent: null,
  url: 'https://news.example/1', publisher: 'news.example',
};

describe('news feed', () => {
  it('keeps recommendations intact after other sorts', () => {
    const stories = [story, { ...story, id: 2, category: 'fun', published_at: at(-5), closes_at: at(300) },
      { ...story, id: 3, published_at: at(-15), closes_at: at(10) }];
    expect(selectNews(stories, '', 'new', 'active', now).map(s => s.id)).toEqual([2, 3, 1]);
    expect(selectNews(stories, 'sport', 'soon', 'active', now).map(s => s.id)).toEqual([3, 1]);
    expect(selectNews(stories, '', 'recommended', 'active', now)).toEqual(stories);
    expect(stories[0].id).toBe(1);
  });

  it('removes expired predictions even while the screen stays open', () => {
    const ended = [{ ...story, closes_at: at(0) }, { ...story, status: 'closed' as const }];
    expect(selectNews(ended, '', 'recommended', 'active', now)).toEqual([]);
    expect(selectNews(ended, '', 'recommended', 'mine', now)).toEqual(ended);
    expect(selectNews(ended, '', 'recommended', 'results', now)).toEqual(ended);
  });

  it('distinguishes publication age and time left', () => {
    expect(newsAge(at(-45), now)).toBe('45 мин назад');
    expect(newsAge(at(-125), now)).toBe('2 ч назад');
    expect(remaining(at(65), now)).toBe('1 ч 5 мин');
    expect(remaining(at(0.1), now)).toBe('1 мин');
    expect(remaining(at(0), now)).toBe('Приём закрыт');
    expect(remaining(at(1500), now)).toBe('1 дн. 1 ч');
  });

  it('waits for settlement and distinguishes cancellation from a loss', () => {
    const mine = { ...story, my_side: 'yes' as const, outcome: 'yes' as const };
    expect(resultLabel({ ...mine, status: 'pending' }, now)).toBe('Ждём итог');
    expect(resultLabel({ ...mine, status: 'disputed' }, now)).toBe('Идёт спор');
    expect(resultLabel({ ...mine, status: 'annulled' }, now)).toBe('Отменён');
    expect(resultLabel({ ...mine, status: 'resolved' }, now)).toBe('Верный прогноз');
    expect(resultLabel({ ...mine, status: 'resolved', outcome: 'no' }, now)).toBe('Итог — Нет');
  });
});

describe('news covers', () => {
  it('links all three views to the original Telegram post', () => {
    const item = { ...story, url: 'https://t.me/portal_games/42', publisher: '@portal_games' };
    for (const view of ['active', 'mine', 'results'] as const) {
      const html = renderToStaticMarkup(createElement(StaticRouter, { location: '/news' },
        createElement(NewsCards, { items: [item], view, now, pendingId: null, onTrade() {}, onHide() {} })));
      expect(html).toContain('Открыть источник @portal_games');
      expect(html.split('href="' + item.url + '"').length - 1).toBe(view === 'active' ? 2 : 1);
    }
  });

  it('keeps the cover and links after a prediction and when results arrive', () => {
    const render = (view: 'active' | 'mine' | 'results', item: NewsItem) =>
      renderToStaticMarkup(createElement(StaticRouter, { location: '/news' },
        createElement(NewsCards, { items: [item], view, now, pendingId: null, onTrade() {}, onHide() {} })));
    const mine: NewsItem = { ...story, my_side: 'yes' };
    const active = render('active', story);
    const predicted = render('mine', mine);
    const results = render('results', { ...mine, status: 'resolved', outcome: 'yes', yes_percent: 67 });
    const [image] = active.match(/<img [^>]+>/) ?? [];
    expect(image).toContain(chooseCovers([story])[0].src);
    for (const html of [predicted, results]) {
      expect(html).toContain(image);
      expect(html).toContain('href="/market/1"');
      expect(html).toContain(story.url);
      expect(html).toContain('Твой прогноз — Да');
      expect(html).not.toContain('story-actions');
    }
    expect(predicted).not.toContain('news-split');
    expect(results).toContain('Верный прогноз');
    expect(results).toContain('За «Да» — 67%');
  });

  it.each([
    ['sport', 'Финал чемпионата', 'sport'],
    ['sport', 'Первая ракетка мира вышла в финал', 'tennis'],
    ['sport', 'Новый сезон НХЛ', 'hockey'],
    ['sport', 'Финал Лиги чемпионов', 'football'],
    ['sport', 'Короткая программа на льду', 'figureskating'],
    ['sport', 'Лучший прокат фигуристки на турнире', 'figureskating'],
    ['sport', 'Матч НБА', 'basketball'],
    ['games', 'Квалификация Counter-Strike 2', 'esports'],
    ['games', 'Трейлер новой игры', 'games'],
    ['games', 'Nintendo проведёт эфир о фильме по игре', 'cinema'],
    ['games', 'Представлены первые кадры сериала по игре', 'series'],
    ['games', 'AMD Radeon RX научили запускать DLSS', 'graphics'],
    ['tech', 'Запуск ракеты', 'space'],
    ['tech', 'Спутник на орбите', 'orbit'],
    ['tech', 'Ожидания от ИИ в России', 'ai'],
    ['tech', 'Рост продаж в России', 'tech'],
    ['tech', 'Смартфон с новой камерой', 'phones'],
    ['fun', 'В кино вышел фильм', 'cinema'],
    ['fun', 'Соберёт ли «Зима в Простоквашино» больше, чем «Ёлки 13», за уикенд?', 'cinema'],
    ['fun', 'Концерт возглавил чарт', 'concert'],
    ['fun', 'Новый альбом', 'music'],
    ['fun', 'Сколько выпадет снега?', 'winter'],
    ['study', 'Стартует чемпионат по программированию', 'study'],
  ])('matches %s / %s', (category, headline, expected) => {
    expect(coverTopic({ ...story, category, headline })).toBe(expected);
  });

  it('uses the source section for ambiguous headlines', () => {
    const url = 'https://www.championat.com/hockey/news-123.html';
    expect(coverTopic({ ...story, url, publisher: 'championat.com', headline: 'Решающий гол' })).toBe('hockey');
    expect(coverTopic({ ...story, url: 'https://www.championat.com/cybersport/news-123.html',
      publisher: 'championat.com', headline: 'Фильм собрал миллионы за день' })).toBe('cinema');
    expect(coverTopic({ ...story, category: 'fun', publisher: 'film.ru' })).toBe('cinema');
  });

  it('uses all four tennis covers even for colliding IDs, then cycles', () => {
    const stories = [1, 5, 9, 13, 17].map(id => ({ ...story, id, headline: 'Финал челленджера' }));
    const covers = chooseCovers(stories);
    expect(new Set(covers.slice(0, 4))).toEqual(new Set(coverSets.tennis));
    expect(covers[4]).toEqual(covers[0]);
    expect(chooseCovers(stories.slice(0, 3))).toEqual(covers.slice(0, 3));
  });

  it('avoids adjacent copies when a sport has just one illustration', () => {
    const covers = chooseCovers([1, 2, 3].map(id => ({ ...story, id, title: 'Победит ли боксёр?' })));
    expect(covers[0]).toEqual(coverSets.boxing[0]);
    expect(coverSets.sport).toContain(covers[1]);
    expect(covers[2]).toEqual(covers[0]);
  });

  it('uses all nine tiles of every local sheet', () => {
    const tiles = Object.values(coverSets).flat();
    const sheets = new Set(tiles.map(tile => tile.src));
    expect(sheets.size).toBe(10);
    for (const src of sheets) {
      expect(src).toMatch(/news-\w+\.webp$/);
      const positions = tiles.filter(tile => tile.src === src).map(tile => tile.y * 3 + tile.x);
      expect(new Set(positions)).toEqual(new Set([0, 1, 2, 3, 4, 5, 6, 7, 8]));
    }
  });
});
