import { describe, expect, it } from 'vitest';
import type { NewsItem } from './api';
import { coverFor, newsAge, remaining, resultLabel, selectNews } from './news';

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

  it('uses the story context to pick local art', () => {
    expect(coverFor(story)).toBe(11);
    expect(coverFor({ ...story, headline: 'Первая ракетка мира вышла в финал' })).toBe(10);
    expect(coverFor({ ...story, headline: 'Новый сезон НХЛ' })).toBe(9);
    expect(coverFor({ ...story, category: 'tech', headline: 'Запуск ракеты' })).toBe(4);
    expect(coverFor({ ...story, category: 'fun', headline: 'В кино вышел фильм' })).toBe(3);
  });
});
