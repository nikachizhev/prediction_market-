// Giveaway 18–30.12.2026 (draw 31.12): texts of the banner and the «Розыгрыш» screen.
import type { GiveawayState } from './api';
import { formatMoney, plural, pluralize } from './format';

const ORDINALS = ['первый', 'второй', 'третий', 'четвёртый', 'пятый'];

/** "A", "A и B", "A, B и C". */
export function prizeList(prizes: string[]): string {
  if (prizes.length <= 1) return prizes.join('');
  return `${prizes.slice(0, -1).join(', ')} и ${prizes[prizes.length - 1]}`;
}

/** "первый номер — A, второй — B, третий — C". */
function drawOrder(prizes: string[]): string {
  return prizes.map((p, i) => (i === 0 ? `${ORDINALS[0]} номер — ${p}` : `${ORDINALS[i] ?? `${i + 1}-й`} — ${p}`)).join(', ');
}

export function ticketsLabel(n: number): string {
  return pluralize(n, 'билет', 'билета', 'билетов');
}

/** "18 декабря" / "31 декабря, 18:00" in Moscow time. */
export function moscowDate(iso: string, withTime = false): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const opts: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'long', timeZone: 'Europe/Moscow' };
  if (withTime) Object.assign(opts, { hour: '2-digit', minute: '2-digit' });
  return new Intl.DateTimeFormat('ru-RU', opts).format(d);
}

/** What is still missing to take part, or null once I play. */
export function missingToPlay(state: GiveawayState): string | null {
  const { me, rules } = state;
  if (me.plays) return null;
  const forecasts = Math.max(0, rules.min_forecasts - me.forecasts);
  const markets = Math.max(0, rules.min_markets - me.markets);
  const parts: string[] = [];
  if (forecasts > 0) parts.push(pluralize(forecasts, 'прогноз', 'прогноза', 'прогнозов'));
  if (markets > 0) {
    parts.push(`${markets} ${plural(markets, 'новый рынок', 'новых рынка', 'новых рынков')}`);
  }
  return `До участия: ещё ${parts.join(' и ')}`;
}

/** The prize the feed strip leads with (decided 21.12.2026); the draw order stays as the server sends it. */
export const STRIP_PRIZE = 'GTA: San Andreas';

/** «Розыгрыш GTA: San Andreas» — one line of the feed strip; the whole list is on the giveaway screen. */
export function stripTitle(prizes: string[]): string {
  const lead = prizes.includes(STRIP_PRIZE) ? STRIP_PRIZE : prizes[0];
  return lead ? `Розыгрыш ${lead}` : 'Розыгрыш';
}

/** The strip's second line: my tickets, what is missing to take part, or the time left. */
export function stripStatus(state: GiveawayState | null, left: string | null, drawAt: string): string {
  if (!left) return `Приём билетов закрыт · жребий ${moscowDate(drawAt)}`;
  if (state?.me.eligible) return `У тебя ${ticketsLabel(state.me.tickets)} · осталось ${left}`;
  if (!state || state.me.plays) return `Осталось ${left}`;
  // Short enough for one line on a phone; the screen spells it out (missingToPlay).
  const forecasts = Math.max(0, state.rules.min_forecasts - state.me.forecasts);
  const markets = Math.max(0, state.rules.min_markets - state.me.markets);
  const parts = [
    forecasts > 0 && pluralize(forecasts, 'прогноз', 'прогноза', 'прогнозов'),
    markets > 0 && pluralize(markets, 'рынок', 'рынка', 'рынков'),
  ].filter(Boolean);
  return parts.length ? `До участия: ${parts.join(', ')}` : `Осталось ${left}`;
}

export interface TicketRow {
  label: string;
  progress: string;
  tickets: number;
}

/** Ticket kinds with progress against their caps. */
export function ticketRows(state: GiveawayState): TicketRow[] {
  const { me, rules } = state;
  return [
    {
      label: 'Друзья, которые играют',
      progress: `${Math.min(me.friends, rules.friends_cap)} из ${rules.friends_cap}`,
      tickets: me.parts.friends,
    },
    {
      label: `Твои рынки с ${rules.market_participants}+ игроками`,
      progress: `${Math.min(me.big_markets, rules.markets_cap)} из ${rules.markets_cap}`,
      tickets: me.parts.markets,
    },
    {
      label: 'Дни с прогнозом',
      progress: `${Math.min(me.days, rules.days_cap)} из ${rules.days_cap}`,
      tickets: me.parts.days,
    },
  ];
}

/** The rules as numbered points, from the server's numbers. */
export function rulesText(state: GiveawayState): string[] {
  const r = state.rules;
  const stake = formatMoney(r.min_stake, 0);
  return [
    `Организатор — ${state.organizer}. Участие бесплатное, монеты в приложении нельзя купить.`,
    `Билеты копятся с ${moscowDate(state.starts_at)} по ${moscowDate(state.ends_at, true)} МСК. Участвует тот, кто сделал не меньше ${pluralize(r.min_forecasts, 'прогноза', 'прогнозов', 'прогнозов')} от ${stake} монет в ${r.min_markets} разных рынках общей ленты других авторов.`,
    `Билеты: +${r.friend_tickets} за каждого друга, который пришёл по твоей ссылке во время розыгрыша и тоже участвует (до ${r.friends_cap}); +${r.market_tickets} за свой рынок общей ленты, где играют ${r.market_participants}+ участников (до ${r.markets_cap}); +${r.day_tickets} за каждый день с прогнозом (до ${r.days_cap}).`,
    'Угадал ты или нет, на билеты не влияет: считается только активность.',
    `${moscowDate(state.draw_at, true)} МСК публикуем список участников без имён с номерами билетов и под запись экрана выбираем номера на random.org по очереди: ${drawOrder(state.prizes)}. Если номер выпал тому, кто уже получил приз, тянем заново.${state.prizes_note ? ' ' + state.prizes_note : ''}`,
    'Перед жеребьёвкой проверяем накрутки — фермы аккаунтов, «друзей», которые играют только в рынках пригласившего: их билеты не считаются. Команда проекта билетов не получает.',
    'Победителям напишем в Telegram, способ вручения согласуем лично. С приза дороже 4000 ₽ победитель платит НДФЛ 35% с суммы сверх 4000 ₽.',
  ];
}
