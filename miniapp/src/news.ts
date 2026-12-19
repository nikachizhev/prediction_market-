import type { NewsItem, NewsView } from './api';

export const views: { key: NewsView; label: string; empty: string }[] = [
  { key: 'active', label: 'Доступные', empty: 'Пока нет новых прогнозов. Загляни в итоги или вернись к рынкам.' },
  { key: 'mine', label: 'Мои прогнозы', empty: 'Здесь появятся твои прогнозы по новостям и их результаты.' },
  { key: 'results', label: 'Итоги', empty: 'Пока нет завершённых событий.' },
];

export const topics = { fun: 'Развлечения', sport: 'Спорт', games: 'Игры', tech: 'Технологии', study: 'Учёба' };
export const sorts = { recommended: 'Для тебя', new: 'Сначала новые', soon: 'Скоро закроются' };
export type NewsSort = keyof typeof sorts;

export function selectNews(items: NewsItem[], topic: string, sort: NewsSort, view: NewsView, now: number) {
  const visible = items.filter(item =>
    (!topic || topic === item.category) &&
    (view !== 'active' || (item.status === 'open' && Date.parse(item.closes_at) > now))
  );
  if (view === 'active' && sort === 'new') {
    visible.sort((a, b) => Date.parse(b.published_at) - Date.parse(a.published_at));
  }
  if (view === 'active' && sort === 'soon') {
    visible.sort((a, b) => Date.parse(a.closes_at) - Date.parse(b.closes_at));
  }
  return visible;
}

export function remaining(iso: string, now: number): string {
  const minutes = Math.ceil((Date.parse(iso) - now) / 60000);
  if (minutes <= 0) return 'Приём закрыт';
  const hours = Math.floor(minutes / 60);
  if (hours >= 24) return Math.floor(hours / 24) + ' дн.' + (hours % 24 ? ' ' + hours % 24 + ' ч' : '');
  if (!hours) return minutes + ' мин';
  return hours + ' ч' + (minutes % 60 ? ' ' + minutes % 60 + ' мин' : '');
}

export function newsAge(iso: string, now: number): string {
  const minutes = Math.floor((now - Date.parse(iso)) / 60000);
  if (minutes < 1) return 'только что';
  if (minutes < 60) return minutes + ' мин назад';
  if (minutes < 1440) return Math.floor(minutes / 60) + ' ч назад';
  return Math.floor(minutes / 1440) + ' дн. назад';
}

export function resultLabel(item: NewsItem, now: number): string {
  if (item.status === 'annulled') return 'Отменён';
  if (item.status === 'resolved' && item.outcome) {
    const outcome = item.outcome === 'yes' ? 'Да' : 'Нет';
    if (!item.my_side) return 'Итог — ' + outcome;
    return item.outcome === item.my_side ? 'Верный прогноз' : 'Итог — ' + outcome;
  }
  if (item.status === 'disputed') return 'Идёт спор';
  if (item.status !== 'open' || Date.parse(item.closes_at) <= now) return 'Ждём итог';
  return 'До закрытия ' + remaining(item.closes_at, now);
}
