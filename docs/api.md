# JSON API Mini App

## Премодерация (ветка market-premoderation)

`POST /api/markets` до одобрения возвращает `market: null`, `publication`
(pending/checking/review/error/rejected), `draft_id`, `balance` и `bot_notified: null`.
Стоимость создания зарезервирована; повтор с тем же request_key не списывает её
заново. При отказе резерв возвращается через обычное аннулирование.
Если публикация уже одобрена, сохраняется прежний ответ с `market`.
Обновлённый frontend обязателен для обработки `market: null`.

`GET /api/publication-drafts` — авторизованный список собственных непроверенных
вопросов: `items: [{id, title, state, label, at}]`, не более 100 последних.
Чужие черновики недоступны; обычный `GET /api/markets/<id>` до одобрения даёт 404,
включая приватные чаты. Публикация выполняется только воркером или уполномоченным
модератором, отдельного пользовательского endpoint одобрения нет.

Контракт между `miniapp/` и Django. Все пути под `/api/`. Тела и ответы — JSON, суммы — строки с двумя знаками (`"123.45"`), вероятности — числа `0..1`, даты — ISO 8601 с часовым поясом.

## Авторизация

Каждый запрос несёт заголовок `Authorization: tma <initData>` — строку `Telegram.WebApp.initData` как есть. Сервер проверяет HMAC-SHA256 (ключ `HMAC_SHA256("WebAppData", BOT_TOKEN)`) и `auth_date` не старше 24 ч. Нет заголовка или подпись неверна → `401 {"error": "..."}`. Аккаунт создаёт только `POST /api/session`; до него остальные эндпоинты отвечают 401 — клиент сначала ждёт сессию.

## Ошибки

`4xx {"error": "текст для пользователя по-русски"}`. Чужой приватный или скрытый рынок → `404`. Нарушение правил (лимит, баланс, рынок закрыт) → `400`.

## Типы

```ts
type Money = string;                 // "123.45"
type Side = "yes" | "no";
type MarketStatus = "open" | "closed" | "pending" | "disputed" | "resolved" | "annulled";
// open — идёт приём; closed — приём закрыт, ждём итог; pending — итог указан, идёт окно спора;
// disputed — спор у модератора; resolved — завершён; annulled — отменён, деньги возвращены

interface Limits { max_trade: Money; market_cap: Money; fee_rate: number; creation_cost: Money; dispute_cost: Money; b: number; trade_limit_share: number }  // 0.2 — доля баланса на сделку

interface Me {
  id: number; name: string; pseudonym: string; show_real_name: boolean; display_name: string;
  photo_url: string | null; balance: Money; onboarded: boolean;
  interests: string[];                                  // ключи категорий из онбординга
  referral_link: string; referred_by: string | null;     // display_name пригласившего
  invested: { [marketId: number]: Money };               // сколько вложено в открытые рынки (для лимита 500)
  limits: Limits;
}

interface NewsItem {
  id: number; title: string; category: string; closes_at: string; status: MarketStatus;
  outcome: Side | null; my_side: Side | null;
  headline: string; url: string; publisher: string; published_at: string;
  yes_percent: number | null;        // доля участников за ДА после итога, только от 5 участников
}

interface MarketCard {
  id: number; title: string; category: string; prob: number;
  change_24h: number;                // в процентных пунктах, со знаком
  spark: number[];                   // вероятность ДА, 7 точек — по одной на день
  participants: number; volume: Money;
  closes_at: string; resolves_at: string | null; status: MarketStatus; outcome: Side | null;
  starred: boolean;
  my_side: Side | null;              // куда склоняется моя позиция — «Твой прогноз» в ленте
  recommendation_reason?: string;  // пояснение порядка только для sort=recommended
}

interface Position { yes_shares: string; no_shares: string; spent: Money; value: Money; payout_if_yes: Money; payout_if_no: Money }

interface MarketDetail extends MarketCard {
  criteria: string; resolves_at: string; created_at: string;
  author: { display_name: string; photo_url: string | null; resolved: number; disputes_lost: number };
  is_creator: boolean; can_trade: boolean; trade_block: string | null;   // причина, почему ставить нельзя max_amount: Money;   // сколько можно поставить сейчас (лимит сделки, 500 на рынок, баланс)
  my_position: Position | null;
  settlement_receipt: {
    lines: { kind: string; label: string; amount: Money }[];
    total: Money;
    hold_comparison?: { actual: Money; if_held: Money; difference: Money; sales_count: number };
  } | null;
  b: number;                         // глубина рынка LMSR
  trades: { side: Side; amount: Money; prob_before: number; prob_after: number; at: string; sell: boolean }[];   // анонимная лента, последние 20
  resolution: { proposed_outcome: Side | "cancel" | null; evidence_url: string | null; note: string; dispute_until: string | null; can_dispute: boolean } | null;
}

interface Quote { side: Side; amount: Money; fee: Money; cost: Money;   // cost — сколько спишется (≤ amount)
                shares: string; payout_if_win: Money; prob_before: number; prob_after: number; max_amount: Money }
interface TradeResult { balance: Money; market: MarketDetail; trade: { side: Side; shares: string; cost: Money; fee: Money } }

interface LedgerEntry { kind: string; label: string; amount: Money; at: string; market: { id: number; title: string } | null }
```

Квитанция в `settlement_receipt` доступна после расчёта или отмены рынка, если у текущего пользователя есть операции по нему. Для рынка с вариантами учитываются операции по всем его вариантам. Суммы в строках подписаны, а `total` — их сумма. Покупки уже включают комиссии.

Поле `hold_comparison` есть в личной квитанции завершённого рынка, если после последней покупки по любому варианту игрок продавал акции. Сравнение сохраняет все предыдущие сделки, пропускает только эти продажи и применяет окончательные исходы к оставшимся после покупки акциям. Выплата округляется вниз до сотых отдельно по каждому варианту. При отмене хотя бы одного варианта, незавершённом споре или расхождении сделок с журналом и остатками поле отсутствует.

- `actual` — фактический итог сделок с комиссиями и выплатами. В отличие от `total`, залоги и вознаграждения за решение рынка в него не входят.
- `if_held` — итог тех же сделок без последних `sales_count` продаж.
- `difference` равно `if_held - actual`. Положительное значение означает, что при удержании результат был бы выше. Все суммы передаются строками с двумя десятичными знаками.

У личного уведомления об итоге (`kind=results`, `action=market`) и окончательного решения по предложенному итогу (`kind=resolve`, `action=market`) кнопка «Посмотреть расчёт» открывает `/market/{id}?receipt=1`. Обычное уведомление подписчика `market_result` открывает рынок без перехода к квитанции.

Если часть покупок или продаж сделана до появления журнала баланса, квитанция и карточка восстанавливают их суммы из истории сделок. Восстановление не меняет баланс и записи журнала.

## Эндпоинты

| Метод и путь | Тело / параметры | Ответ |
| --- | --- | --- |
| `POST /api/session` | `{start_param?: string}` — вызывается при каждом открытии. Создаёт аккаунт (стартовый пакет, пригласивший по `ref_<код>`), начисляет бонус дня, пишет событие `app_open` | `{me: Me, new_account: boolean, granted: {kind: "starter" \| "daily" \| "insurance", amount: Money}[]}` — в день регистрации бонуса дня нет |
| `GET /api/me` | — | `Me` |
| `PATCH /api/me` | `{pseudonym?, show_real_name?, onboarded?, interests?: string[]}` — `interests` только из ключей категорий | `Me` |
| `GET /api/categories` | — | `{slug, label}[]`: games «Игры», study «Учёба», tech «Технологии», sport «Спорт», fun «Фан» (weather «Погода» убрана 28.10.2026) |
| `GET /api/markets` | `?category=&q=&sort=recommended\|hot\|new\|soon\|friends\|archive&page=` (20 на страницу) | `{items: MarketCard[], next_page: number \| null, total: number}` |
| `GET /api/news` | `?view=active\|mine\|results` (по умолчанию `active`) | `{items: NewsItem[]}` — до 100 [прогнозов по новостям](prediction-news.md). Неизвестный режим возвращает 400 |
| `GET /api/markets/{id}` | — | `MarketDetail` |
| `GET /api/markets/{id}/history` | `?period=d\|w\|m\|all` | `{points: {t: string, p: number}[]}` |
| `POST /api/markets/{id}/quote` | `{side, amount}` | `Quote` |
| `POST /api/markets/{id}/buy` | `{side, amount, request_key: uuid}` — повтор с тем же ключом не списывает второй раз | `TradeResult` |
| `POST /api/markets/{id}/sell` | `{side, shares}` | `TradeResult` |
| `POST /api/markets/{id}/star` | `{starred: boolean}` | `{starred}` |
| `POST /api/markets/{id}/report` | `{reason?: string}` | `{ok: true}` |
| `POST /api/markets` | `{title, criteria, category, closes_at, resolves_at, request_key?: uuid}` — повтор с тем же ключом возвращает уже созданный рынок и не списывает 100 второй раз | `{market: MarketDetail, balance: Money}` |
| `GET /api/mine` | — | `{positions: (MarketCard & {position: Position})[], watched: MarketCard[], created: (MarketCard & {fee_expected: Money, needs_resolution: boolean, resolve_link: string})[]}` |
| `GET /api/rating` | `?scope=all\|friends&by=profit\|accuracy&period=week\|month\|all` | `{items: {rank, display_name, photo_url, value: string, is_me, predictions: number, accuracy: number \| null, profit: Money}[], me: {rank, value, predictions, accuracy, profit} \| null, min_resolved: number}`; `value` — прибыль (`"123.45"`) или доля верных (`"0.6300"`). Прибыль за неделю/месяц — по рынкам, завершённым за период. `predictions` — завершённые прогнозы за период; в рейтинг по точности среди всех попадают те, у кого их не меньше `min_resolved` (20) |
| `GET /api/profile` | — | `{me: Me, stats: {profit: Money, accuracy: number \| null, correct: number, evaluated: number, rank: number \| null, predictions: number, markets_created: number, disputes_lost: number}, joined_at: string \| null, invited: number, calibration: {price: number, count: number, hits: number}[], best_prediction: {market: {id, title}, side: Side, price: number, gain: Money} \| null, balance_history: {t, balance}[], ledger: LedgerEntry[]}` |
| `POST /api/events` | `{name: "share" \| "onboarding_done" \| "onboarding_skip" \| "open_bot", props?: object}` | `{ok: true}` |

«Указать итог» в «Моих» открывает бота: `https://t.me/<бот>?start=resolve_<id>`; «Оспорить итог» — `https://t.me/<бот>?start=dispute_<id>`.

### Фото-доказательства

`GET /api/markets/{id}/evidence` отдаёт файл из хранилища Django с `Cache-Control: private, no-store`.
Запрос использует тот же заголовок `Authorization: tma <initData>` и те же правила доступа, что карточка рынка.
Без действующей авторизации ответ 401. При отсутствии доступа или файла ответ 404.
Для варианта рынка возвращается доказательство родительского рынка после проверки доступа к обоим.
Поле `resolution.evidence_url` содержит адрес этого API, если к итогу приложен файл.
Старые адреса `/media/evidence/…` закрыты. Публичные миниатюры для пересылки остаются под `/media/share/`.
Для установки актуального Caddyfile используйте `deploy/deploy-server.sh` со сдаваемой ревизией.

## Фаза 2 (контракт, 27.10.2026)

Добавления к MVP. Старые поля не меняются.

```ts
type NotifyKind = "results" | "moves" | "closing" | "referral" | "creator";
// results — итог рынка и выплата; moves — вероятность отслеживаемого рынка сдвинулась на 10+ п.п. за сутки;
// closing — до конца приёма прогнозов 24 часа; referral — награда за друга; creator — события моих рынков (спор открыт, решение модератора)

interface Me {                                   // + к MVP
  notify: { [k in NotifyKind]: boolean };        // что бот присылает; в приложении («Уведомления») видно всё
  unread_notifications: number;
}

interface Notice {
  id: number; kind: NotifyKind | string;
  group: "mine" | "pay" | "markets";             // фильтры экрана: Мои рынки / Выплаты / Слежу
  title: string; text: string; at: string; read: boolean;
  market: { id: number; title: string } | null;
  action: "resolve" | "market" | null;  // для окончательного решения по предложенному итогу — market
}

interface ReferralSummary {
  invited: number;            // сколько людей пришло по моей ссылке
  rewarded: number;           // за скольких получена награда
  earned: Money;              // сколько монет получено за друзей
  reward: Money;              // "300.00" — по столько обоим
  predictions_needed: number; // REFERRAL_PREDICTIONS: 2 с 18.12.2026 (конкурс), по спеке 5 — прогнозов в разных рынках
}

interface CategoryStat { slug: string; label: string; predictions: number; correct: number; accuracy: number | null; profit: Money }

interface BestPrediction { market: { id: number; title: string }; side: Side; price: number; gain: Money }

interface MarketDetail {                          // + к MVP
  top_moves: { at: string; from: number; to: number }[];   // до 3 самых резких сдвигов цены одной сделкой, анонимно
}
```

| Метод и путь | Тело / параметры | Ответ |
| --- | --- | --- |
| `PATCH /api/me` | + `{notify?: Partial<{[k in NotifyKind]: boolean}>}` — неизвестные ключи → 400 | `Me` |
| `GET /api/notifications` | `?filter=all\|mine\|pay\|markets` | `{items: Notice[], unread: number}` — последние 50, новые сверху |
| `POST /api/notifications/read` | `{ids?: number[]}` — без `ids` прочитать все | `{unread: number}` |
| `GET /api/profile` | + поля | `+ {referral: ReferralSummary, categories: CategoryStat[], best_predictions: BestPrediction[]}` — `best_predictions` до 3, первым идёт `best_prediction`; `categories` только где есть завершённые прогнозы |
| `GET /api/profile/history` | `?period=d\|w\|m\|all` | `{points: {t: string, balance: Money, profit: Money}[]}` — до 200 точек; `profit` — реализованная прибыль без бонусов: сделки рынка учитываются в момент его завершения |
| `POST /api/markets/{id}/share` | — | `{prepared_message_id: string}` — для `Telegram.WebApp.shareMessage`; `503 {error}`, если Telegram недоступен — тогда клиент открывает обычную ссылку `t.me/share` |

**Ссылка на рынок** — `t.me/<бот>/<приложение>?startapp=ref_<код>-m<id>` (или `m<id>` без приглашения). Сервер берёт код пригласившего до `-m`; Mini App после входа открывает `/market/<id>`.

## Фаза 3a (контракт, 28.10.2026)

Быстрое создание рынка (спека E9.1–E9.3, макет `docs/mockups/quick-create/`). Старые поля не меняются.

```ts
interface Me {                                     // + к MVP
  assist: { enabled: boolean; left: number };      // enabled = false: нет ключа или помощник выключен — карточки помощника нет
}

interface AssistResult {
  question: string | null;   // уточнённая формулировка; null — вопрос и так однозначный
  why: string | null;        // зачем уточнили, одной фразой
  criteria: string;          // «ДА — если… / НЕТ — если… / Чем подтвердить… / Если перенесут или отменят…»
  category: string;          // ключ из GET /api/categories
  closes_at: string;         // уже проверено правилами создания: приём от 1 ч до 1 года
  resolves_at: string;
  left: number;              // сколько подсказок осталось сегодня
}

interface AssistWarning { warning: "forbidden"; text: string; left: number }   // запрещённая тема, поля не заполняем

interface MarketTemplate {
  id: string;
  category: string;
  text: string;              // "Сдам ли {subject} на 4 или 5 до {date}?"
  criteria: string;          // с теми же {key}
  blanks: { key: string; label: string; type: "text" | "date" | "number"; placeholder: string; hint: string }[];
  // сроки: приём до 23:59 накануне {date}, итог — на следующий день после {date}
}
```

| Метод и путь | Тело / параметры | Ответ |
| --- | --- | --- |
| `POST /api/assist` | `{title: string, category?: string}` — `title` от 10 до 120 символов | `AssistResult` или `AssistWarning`; `429 {error}` — лимит 20 в день (МСК); `503 {error}` — помощник выключен, нет ключа или модель не ответила за 10 с, ответ не по схеме тоже 503 |
| `GET /api/templates` | — | `MarketTemplate[]`, по 2 на категорию, в порядке категорий |
| `GET /api/markets/similar` | `?q=` — от 10 символов | `{items: MarketCard[]}` — до 3 открытых рынков, которые видит пользователь (`visible_questions`), похожесть по словам вопроса, без ИИ |
| `POST /api/markets` | + `{assist?: "accepted" \| "edited" \| "undone", template?: string}` | как раньше; оба поля пишутся в событие `market_create` |

Сервер пишет событие `assist_request` с `props.result`: `"ok" | "warning" | "limit" | "error"`. Модели уходят только текст вопроса, категория и сегодняшняя дата. Лимит считают события `assist_request` за московский день, кроме `limit`; при выключенном помощнике события нет. Неизвестные значения `assist` и `template` в `POST /api/markets` отбрасываются, рынок создаётся.

## Фаза 3b (контракт, 29.10.2026)

Закрытые чаты (спека E8, макет `docs/mockups/Chat.dc.html`). Старые поля не меняются. Чат — это `Group` с `kind="chat"`; членство даёт только Telegram (`getChatMember`, ответ кэшируется на 10 минут; событие `chat_member` о выходе закрывает доступ сразу).

```ts
interface ChatRef { code: string; title: string }    // code — случайный код ссылки, не ID чата

interface MarketCard {                                 // + к MVP
  chat: ChatRef | null;      // рынок закрытого чата виден участникам в «Новых», «Друзьях» и архиве
  created_at: string;        // для пометки «новый» (меньше суток) в рынках чата
  b: number;                 // глубина рынка LMSR: у рынка чата своя (цена / ln 2)
}

interface ChatSpace {
  code: string; title: string;
  members: number;           // последний getChatMemberCount
  frozen: boolean;           // бот удалён или снят с админа: новых рынков нет, открытые доживают до итога
  markets: number;           // открытые рынки чата (приём идёт или ждём итог), без скрытых жалобами
  volume: Money;             // объём всех рынков чата
  my_rank: number | null;    // моё место в рейтинге чата по прибыли за всё время; null — нет завершённых прогнозов в чате и прибыль 0 (создатель с доходом место получает)
  creation_cost: Money;      // цена создания рынка в этом чате ("40.00" / "70.00" / "100.00" или своя цена админа 30–200)
  b: number;                 // глубина рынка при этой цене: floor(цена / ln 2)
  assist: boolean;           // ИИ-помощник при создании рынка для этого чата (выключен админом или глобально → false)
  link: string;              // t.me/<бот>/<приложение>?startapp=chat_<code>
}
```

| Метод и путь | Тело / параметры | Ответ |
| --- | --- | --- |
| `GET /api/chats` | — | `{items: ChatSpace[]}` — чаты, где я участник по последней проверке, без запросов к Telegram; сначала с открытыми рынками, дальше по названию |
| `GET /api/chats/{code}` | — | `ChatSpace`. Проверяет членство через `getChatMember` (кэш 10 мин): первый вход по ссылке создаёт членство. Неизвестный код, не участник или вышел → `404` `{error: "Чат не найден."}` — одинаково во всех случаях |
| `GET /api/chats/{code}/markets` | `?page=` (20 на страницу) | `{items: MarketCard[], next_page: number \| null, total: number}` — рынки чата: сначала открытые и ждущие итога (новые сверху), потом завершённые (недавний итог сверху); скрытые жалобами не показываются; `404` как выше |
| `GET /api/chats/{code}/rating` | `?by=profit\|accuracy&period=week\|month\|all` | как `GET /api/rating`; только участники чата и только рынки этого чата; `min_resolved` = 1; неизвестные `by`/`period` — как в `GET /api/rating` (прибыль, всё время) |
| `POST /api/markets` | + `{chat?: string}` — код чата | рынок для чата: `chat` не строка → `400`, пустая строка или `null` — общая лента; не участник или нет чата → `404`, чат заморожен → `400`. Цена и b — по правилам чата на момент создания (`getChatMemberCount`), фиксируются в рынке. В событии `market_create` — `chat: true` (без кода и ID чата). Повтор с тем же `request_key` и другим чатом → `400` |
| `POST /api/assist` | + `{chat?: string}` | в чате с выключенным помощником → `503` как при выключенном помощнике, событие не пишется; не участник → `404`, `chat` не строка → `400` |
| `GET /api/markets/{id}` и действия с рынком | — | рынок чата: членство проверяется (кэш 10 мин); вышел из чата → `404`. Участник чата, открывший ссылку на рынок раньше, чем сам чат, проходит ту же проверку и получает доступ. Выплаты по позициям приходят как обычно |

**Ссылка на чат** — `t.me/<бот>/<приложение>?startapp=chat_<code>`: Mini App после входа открывает `/chat/<code>`. Сервер параметр `chat_` при входе не использует (пригласившего в нём нет).

### Бот в чатах (для бэкенда)

- Callback-данные: `chat:…` — `market/bot_chats.py` (настройки чата), `cdis:…` — `market/chat_disputes.py` (решение спора админом). Маршрутизация — `market/telegram.py`.
- Апдейты групп (`my_chat_member`, `chat_member`, сообщения из `group`/`supergroup`) получает `bot_chats.handle_update`. Бот запрашивает `allowed_updates` с `my_chat_member` и `chat_member`.
- Воркер (`resolution.tick`) раз в минуту вызывает `chat_disputes.tick(now)` и `bot_chats.tick(now)`; оба идемпотентны: наполнение очереди — по уникальным ключам, без хуков в `services.py`.
- Общие функции — `market/chats.py`: `creation_cost`, `depth`, `link`, `check_member`, `set_membership`, `refresh_member_count`, `admins`, `is_admin`, `post_enabled`, `chats_of`, `by_code`. Рейтинг чата — `rating.leaderboard(me_or_None, group=chat)`.

## Фаза 3d (контракт, 04.11.2026)

Меньше рутины (спека E4, E6.3, E8.4, E9.4, E9.5). Старые поля не меняются. Основа — ветка `e3d-base` (миграция 0034).

```ts
type NotifyLevel = "all" | "result" | "none";
// all — сдвиги, «24 часа до конца» и итог; result — только итог; none — событие только во «Входящих» приложения.
// Без явного выбора: рынок со звёздочкой — all, только с моей позицией — result, иначе none.

interface Me {                                     // + к фазе 2
  notify_quiet: boolean;     // тихий режим: бот присылает только итоги с выплатами и шаги разрешения, остальное — во «Входящих»
}

interface MarketDetail {                           // + к прежнему
  notify_level: NotifyLevel; // колокольчик в карточке рынка
  author: { display_name: string; photo_url: string | null; resolved: number; disputes_lost: number;
            resolved_by_participants: number };   // + сколько рынков автора разрешили участники
  resolution: { proposed_outcome: Side | "cancel" | null; evidence_url: string | null; note: string;
                dispute_until: string | null; can_dispute: boolean;
                by_participant: boolean }         // + итог предложил участник, а не автор
              | null;                              // evidence_url = null — итог без фото, это нормальный итог
}

interface AssistResult {                           // + к фазе 3a
  options: string[] | null;  // для «кто из…» — 2–10 вариантов ответа; null — рынок ДА/НЕТ
}

interface MarketDraftView {                        // рынок из сообщения в чате (E9.4), открывается по startapp=draft_<code>
  code: string;
  chat: ChatRef;
  title: string; criteria: string; category: string | null;
  closes_at: string | null; resolves_at: string | null;
  options: string[];         // [] — рынок ДА/НЕТ
  assisted: boolean;         // false — помощник не помог: заполнено только title (текст сообщения)
  market_id: number | null;  // рынок по черновику уже создан (кнопкой в чате или раньше в приложении)
}
```

| Метод и путь | Тело / параметры | Ответ |
| --- | --- | --- |
| `PATCH /api/me` | + `{notify_quiet?: boolean}` | `Me` |
| `POST /api/markets/{id}/notify` | `{level: NotifyLevel}` — неизвестный уровень → `400`; для варианта мультирынка уровень ставится на весь рынок | `{level: NotifyLevel}` |
| `POST /api/markets/{id}/star` | как раньше | `{starred, notify_level}` — звёздочка ставит `all`; снятие звёздочки убирает явный выбор (уровень снова по умолчанию) |
| `POST /api/markets` | + `{announce?: boolean}` — только вместе с `chat`, без чата игнорируется: бот объявит рынок в чате (E8.4). + `{draft?: string}` — код черновика из чата: только свой, живой, того же чата, иначе `404`; рынок объявляется в чате ответом на исходное сообщение. Рынок по черновику уже создан и ключ другой → `400`. + `assist`: `"oneline"` (создан как есть после «Сделать рынок») \| `"oneline_edited"` (после правки полей) | как раньше; `announce` и `draft: true` — в событие `market_create` |
| `POST /api/markets` | + `{expected_cost?: number}` — цена рынка чата на кнопке, целое число | цена разошлась (админ сменил её или чат перешёл порог) → `409 {error, creation_cost}`, монеты не списаны; повтор с тем же `request_key` возвращает уже созданный рынок без проверки |
| `POST /api/assist` | + `{mode?: "oneline"}` — экран «О чём спорим?» | `AssistResult` (с `options`) или как раньше; `mode` пишется в `props` события `assist_request` (`/market` в чате пишет `mode: "chat"`) |
| `POST /api/events` | + `name: "oneline_wizard"`, `props: {reason: "manual" \| "unavailable"}` — ушёл в мастер: «Заполнить самому» или помощник не ответил | `{ok: true}` |
| `GET /api/drafts/{code}` | — | `MarketDraftView`; чужой, истёкший (24 ч) черновик или не участник чата → `404` `{error: "Черновик не найден."}` |

**Ссылка на черновик** — `t.me/<бот>/<приложение>?startapp=draft_<code>`: Mini App после входа открывает предпросмотр создания с полями черновика и чатом. Сервер параметр `draft_` при входе не использует.

### Бот (для бэкенда)

- Callback-данные: `draft:…` — `market/bot_draft.py` (`Создать за <цена>` в чате). `/market` в чате `bot_chats._command` передаёт в `bot_draft.handle_command(message, group)`. Маршрутизация — `market/telegram.py`.
- Кнопка `🔕 Не присылать про этот рынок` под уведомлением о рынке — callback `bot_notifications` (свой префикс), ставит `none`.
- Уровень рынка — `market/notify_levels.py`: `level`, `default_level`, `set_level` (всегда на корень мультирынка).
- Режим чата — `Group.post_settings["mode"]`: `quiet` / `important` (по умолчанию) / `all`, см. `CHAT_POST_MODES`. Миграция 0036 перевела старые переключатели: всё выключено → `quiet`, иначе `important`.
- Объявление в чате: `Question.announce` (галочка, из сообщения) и `Question.announced_at` (когда бот поставил объявление в очередь; итог пишем только по объявленным). Ответ на исходное сообщение — `question.chat_draft.source_message_id` → `reply_parameters` в `ChatPost.payload`.
- Итог участника: `Question.proposed_by` (кто указал итог), `Question.proposal_bond`; запрос доказательства при споре — `evidence_requested_at`, `evidence_reminded_at`; вопрос участникам — `participants_asked_at`. Проводки: `proposal_bond`, `proposal_refund`, `proposer_fee`.
- Параметры — `config/settings.py`: `PARTICIPANT_PROPOSAL_HOURS`, `PROPOSAL_BOND`, `EVIDENCE_HOURS`, `CHAT_ANNOUNCE_PARTICIPANTS`, `CHAT_DRAFT_HOURS`.

## Фаза 3e (контракт, 07.11.2026)

Рынки чата без ожидания проверки (спека E3), итог от ИИ (E4), вызов 1 на 1 (E11). Старые поля не меняются.

```ts
// POST /api/assist — новое поле ответа.
interface AssistResult {
  public_source?: string | null; // чем проверить итог публично: название источника без ссылки; null — событие локальное
}

// POST /api/markets — новые поля. Только общая лента и ДА/НЕТ, иначе не учитываются.
interface CreateMarketData {
  ai_check?: boolean;  // «Итог проверит ИИ»
  ai_source?: string;  // до 120 символов, без ссылок
}

// Карточка рынка: market.resolution (тип Resolution)
interface Resolution {
  by_ai?: boolean;     // итог предложил ИИ, потому что создатель промолчал; ссылка — в note
}

// Карточка рынка
interface MarketDetail {
  ai_check?: boolean;  // ждём предложения ИИ; видно только создателю
  ai_source?: string;  // видно только создателю
}

// Репутация создателя: author
interface MarketAuthor {
  resolved_by_ai?: number;
}

type ChallengeStatus = "open" | "active" | "disputed" | "finished" | "cancelled";
type ChallengeRole = "author" | "opponent" | "guest"; // guest — открыл ссылку, ещё не принял

interface Challenge {
  code: string;
  title: string;
  criteria: string;
  role: ChallengeRole;
  my_side: "yes" | "no";    // у гостя — сторона, которая ему достанется
  stake: string;            // ставка каждого
  pot: string;              // общий банк, 2 × stake
  prize: string;            // сколько получит победитель: банк минус 2%
  resolves_at: string;
  expires_at: string;       // принять до
  status: ChallengeStatus;
  author_name: string;
  opponent_name: string | null;
  link: string;             // t.me/<бот>/<приложение>?startapp=ch_<код>; только автору, пока вызов открыт
  can_accept: boolean;
  can_cancel: boolean;      // автор, пока вызов никто не принял
  can_answer: boolean;      // наступила дата итога, ответа ещё нет
  my_answer: "yes" | "no" | "cancel" | null;
  rival_answer: "yes" | "no" | "cancel" | null;  // виден, когда я ответил или когда соперник ждёт моего ответа
  answer_until: string | null;
  dispute_cost: string;     // сколько стоит ответить иначе, чем соперник
  proof_until: string | null;
  outcome: "yes" | "no" | "cancel" | null;
  result: "won" | "lost" | "refunded" | null;
  payout: string | null;    // что я получил
  closed_reason: string | null; // agreed, timeout, moderator, both_cancelled, silent, expired, withdrawn, rejected
}
```

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| GET | `/api/challenges` | — | `{ challenges: Challenge[], limits: { min_stake, max_stake, fee, min_hours, max_days, accept_hours } }` — только мои, новые сверху; `limits` — для формы создания |
| POST | `/api/challenges` | `{ title, criteria, side, stake, resolves_at, request_key }` | `{ challenge, balance }`; повтор с тем же `request_key` не списывает второй раз |
| GET | `/api/challenges/{code}` | — | `{ challenge, balance }`; 404, если вызов принят другими, отменён или отклонён |
| POST | `/api/challenges/{code}/accept` | — | `{ challenge, balance }`; повтор принявшего не списывает второй раз |
| POST | `/api/challenges/{code}/cancel` | — | `{ challenge, balance }` |
| POST | `/api/challenges/{code}/answer` | `{ answer: "yes" \| "no" \| "cancel" }` | `{ challenge, balance }` |
| POST | `/api/challenges/{code}/complaint` | `{ reason? }` | `{ ok: true }` |
| POST | `/api/challenges/{code}/share` | — | `{ prepared_message_id }` для `WebApp.shareMessage`; только автор и только пока вызов открыт, иначе 400; Telegram недоступен — 503 |

Ошибки правил — 400 с текстом, как у сделок. Чужой вызов — 404, как чужой приватный рынок.

### Бот (для бэкенда)

- Инлайн-режим (`market/share.py`): над результатами кнопка `Создать вызов` — `start_parameter` `newch_<ключ>`: чат с ботом, затем его кнопка `web_app` на `/app/challenge/new?text=<текст>`. Текст ждёт в кэше процесса бота 10 минут, потерялся — форма откроется пустой. Запрос `ch_<код>` отдаёт автору карточку его открытого вызова.
- Callback-данные: `chal:…` — `market/bot_challenges.py`; `aiok:<id>` и `aino:<id>` — ответ создателя на предложение ИИ (`market/bot_resolution_dialog.py`).
- Проводки вызова — `LedgerEntry.CHALLENGE_KINDS`, поле `LedgerEntry.challenge`. Они не входят в рейтинг и статистику.
- Рынок чата: `publication_state="approved"` сразу, состояние проверки — `Question.background_check`.
- Параметры — `config/settings.py`: `CHALLENGE_*`, `AI_RESOLVE_*`.


## Фаза 3f (контракт, 08.11.2026, дополнен 10.11.2026)

> Вечером 10.11.2026 спека E12 уточнена (рейтинг только по общей ленте, серия за прогнозы, правила значков, карточка-хвастовство, рассылка). Что из этого меняет контракт — в разделе «Правки 10.11.2026» ниже; при расхождении с таблицами верен он.

Награды и возвращение (спека E12). Старые поля не меняются. Монеты дают только серия дней и колесо; оба — бонусы, в прибыль не входят. Основа — ветка `e12-rewards-base` (миграция 0042: `Badge`, `WeeklyTop`; `WheelSpin` — 0041).

```ts
type NotifyKind = "results" | "moves" | "closing" | "referral" | "creator" | "badges";
// badges — новый значок; обычный переключатель в профиле, тихий режим его глушит

interface Streak {                                 // серия дней (E12.1)
  days: number;        // дней подряд с бонусом дня, считая сегодня; день стартового пакета — первый
  tomorrow: Money;     // бонус за следующий день серии (20, 25, … 50; дальше 50)
}

interface Grant {                                  // POST /api/session
  kind: "starter" | "daily" | "insurance";
  amount: Money;
  streak?: number;     // только у daily: какой это день серии
  tomorrow?: Money;    // только у daily: сколько будет завтра
}

type Frame = "gold" | "silver" | "bronze";         // рамка топ-3 прошлой недели (E12.3), держится неделю
type BadgeKind = "first" | "prophet" | "against" | "judge" | "leader" | "duel" | "optimist";

interface BadgeView {
  kind: BadgeKind;
  title: string;       // «Первая кровь», «Пророк», …
  hint: string;        // за что; у неполученного — подсказка с прогрессом: «3 из 5 верных подряд»
  earned: boolean;
  awarded_at: string | null;  // в чужом профиле всегда null: по времени значка видно, кто как поставил
}

interface HonorPlace { place: 1 | 2 | 3; display_name: string; photo_url: string | null; profit: Money; is_me: boolean }

interface Me {                                     // + к фазе 3e
  streak: Streak;
  frame: Frame | null;
  badges: BadgeKind[];                             // полученные, в порядке получения
}
```

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| GET | `/api/rating` | как раньше | + `frame: Frame \| null` у каждой строки и у `me`; + `honor: { week_start: string, places: HonorPlace[] }` — «Топ-3 прошлой недели», `places: []`, пока снимка нет или никто не набрал `HONOR_MIN_RESOLVED` (1) разрешённых прогнозов. Рейтинги чатов рамок и блока не дают |
| GET | `/api/markets/{id}` | — | `author` + `frame: Frame \| null`; + `can_brag: boolean` — рынок завершён, я выиграл, рынок не из чата |
| GET | `/api/profile` | — | + `badges: BadgeView[]` (все семь, с подсказками); + `streak: Streak` |
| GET | `/api/traders/{id}` | — | `{ id, display_name, photo_url, frame, badges }` — чужой профиль (с 19.11.2026): только полученные значки (`earned: true`, `awarded_at: null`) в постоянном порядке; без баланса, статистики и позиций. Не участник — 404 |
| POST | `/api/markets/{id}/brag` | — | `{ prepared_message_id }` для `WebApp.shareMessage` — «Угадал с шансом 12%, +340 монет», вопрос и кнопка с моей реферальной ссылкой; не выиграл или рынок чата — 400; Telegram недоступен — 503 (клиент открывает `t.me/share` с той же ссылкой) |

Серия дней — в `POST /api/session` (`granted`) и в `Me.streak`; текст тоста: «Бонус дня: +25 монет · 2 дня подряд, завтра +30», на первом дне серии — без «подряд». Значок — запись во «Входящих» (`kind: "badges"`, фильтр «Мои») и сообщение бота. Место на доске — сообщение бота троим после 09:00 (`kind: "honor"`, переключателя нет, тихий режим глушит), во «Входящих» тоже.

### Бот и бэкенд

- Серия (с T56): бонус дня — плоские `DAILY_BONUS` (20); бонус за прогноз — `services._grant_forecast_bonus` внутри `buy`, запись `ForecastBonus` на человека и день, таблица `FORECAST_BONUS_STREAK`; `services.forecast_streak_state(trader)` отдаёт `Streak`.
- Доска: `WeeklyTop` — снимок (неделя, место, участник, прибыль, число разрешённых прогнозов); уникальны место в неделе и участник в неделе. Снимок делает воркер в понедельник (T47), `notified_at` — когда поставлено сообщение.
- Значки: `Badge` — один на человека и вид (`one_badge_per_kind`); `question` — рынок, которым значок закрыт (другим не показывается); `silent` — выдан за прошлое при запуске, без сообщений. Правила — T48 (`market/badges.py`), пороги — `BADGE_*` в настройках.
- Колесо: `WheelSpin`, проводка `wheel` в `LedgerEntry.BONUS_KINDS`, `WHEEL_PRIZES`, `WHEEL_MIN_TRADE`, `WHEEL_ENABLED`.
- Рассылка (T51): команда сервера, отказ «Не присылать» хранится у участника.

### Правки 10.11.2026

Решения — спека E12, «Что считает общий рейтинг» (E5) и E9.6; задачи — `docs/tasks.md`, T47–T51 и T55–T57.

- **Рейтинг (T55).** `GET /api/rating`: общий рейтинг и `scope=friends` считают только рынки общей ленты — и прибыль, и `predictions`, и точность, за любой период. `period=week` — календарная неделя с понедельника 00:00 МСК, а не последние 7 дней; в ответе + `week_ends_in_days: number` (сколько полных дней до конца недели). `GET /api/chats/{code}/rating` не меняется, кроме той же календарной недели.
- **Доска (T47).** `honor.places` — только люди с прибылью за неделю больше нуля и не меньше `HONOR_MIN_RESOLVED` разрешённых прогнозов (на старте 1, а не 3); мест может быть меньше трёх. `HonorPlace.profit` — прибыль только на рынках общей ленты.
- **Значки (T48).** `GET /api/traders/{id}`: `awarded_at: null` у всех значков. `hint` у неполученного считает прогнозы от `BADGE_MIN_STAKE` (10) монет, рынок с вариантами — один прогноз.
- **Карточка-хвастовство (T49).** `can_brag` доступен при положительном чистом результате на завершённом рынке. Для скрытых рынков и рынков закрытых чатов кнопка выключена. `POST /api/markets/{id}/brag` возвращает и `text` для `t.me/share`. Если акция принесла выплату, шанс в «Угадал с шансом 12%, +340 монет» равен средней цене удержанных до итога выигравших акций. От 50% карточка показывает «Угадал» и сумму. При прибыли от продаж без выплаты по исходу карточка показывает «Заработал» и чистый результат. Кнопка с `startapp=ref_<код>-b<id>` открывает тот же рынок, что `ref_<код>-m<id>`, записывает пригласившего и событие `brag_open`. У завершённого рынка `GET /api/markets/{id}` возвращает `open_now: MarketCard[]` — до трёх открытых рынков ленты для блока «Сейчас открыто».
- **Серия прогнозов (T56, заменит серию дней T45).** До T56 действует описанное выше. После: `Grant.kind` + `"forecast"`; `POST /api/session` отдаёт `daily` всегда на 20 монет и без `streak` / `tomorrow`; `TradeResult` покупки + `granted?: Grant` с `kind: "forecast"`, `streak` и `tomorrow`, когда это первая за день покупка от `FORECAST_BONUS_MIN_TRADE` (10) монет. `Streak.days` — дней подряд с такой покупкой, `Streak.tomorrow` — бонус за завтрашний прогноз (5, 10, … 30). Тост после покупки: «Бонус за прогноз: +10 монет · 2 дня подряд, завтра +15».
- **Рассылка (T51).** Вид сообщения `broadcast`: переключателя в профиле нет, в `Me.notify` не попадает; отказ — `notify_prefs["broadcast"] = false`. Ссылка кнопки — `startapp=bc_<имя>` или `bc_<имя>-m<id>`; `POST /api/session` с таким `start_param` пишет событие `broadcast_open`.
- **События (E7).** `forecast_bonus`, `badge_awarded`, `honor_snapshot`, `brag_share`, `brag_open`, `broadcast_queued`, `broadcast_sent`, `broadcast_optout`, `broadcast_open`, `feed_draft_offered`, `feed_draft_created`, `feed_draft_skipped`.

### Итог фазы 3f (19.11.2026)

- Строки `GET /api/rating` (общий, друзья, чат) + `id` — для ссылки на чужой профиль; у `me` его нет.
- `GET /api/profile` → `badges`: сначала полученные в порядке получения, потом остальные с подсказкой-прогрессом («3 из 5 верных подряд»).
- `MarketDetail.author.frame` — рамка автора (T47).
- Ссылка `bc_<имя>-m<id>` открывает рынок в Mini App так же, как `ref_<код>-m<id>`.

### Колесо дня (E12.2)

С 10.11.2026 колеса в продукте нет: адреса ниже не подключены и отвечают 404, контракт оставлен на случай возврата.

```ts
interface WheelPrize {
  prize: string;   // монеты
  chance: number;  // доля от 0 до 1; доли на колесе рисуются по ней
}

interface WheelState {
  unlocked: boolean;      // сегодня была покупка в рынке от WHEEL_MIN_TRADE монет
  spun: string | null;    // уже вращал сегодня: сколько выпало
  prizes: WheelPrize[];   // в порядке долей на колесе, по часовой стрелке от стрелки
}
```

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| GET | `/api/wheel` | — | `WheelState` |
| POST | `/api/wheel/spin` | — | `{ prize, balance, wheel: WheelState }`; повтор в тот же день возвращает то же вращение и ничего не начисляет; колесо закрыто — 400 |


### Друзья в Mini App

- Для `sort=recommended` и `sort=new` сервер исключает рынки текущего автора до подсчёта результатов и разбивки на страницы. В «Моих» созданные рынки остаются.
- `GET /api/markets?sort=new` возвращает открытые публичные рынки и рынки чатов с подтверждённым участием пользователя. Сортировка по времени создания и ID по убыванию. Проверка членства применяется до подсчёта результатов и разбивки на страницы.
- `GET /api/markets?sort=friends` — доступные рынки по последней учитываемой покупке друга, с поиском, категориями и страницами. Закрытые чаты проверяются через членство. Данные ставок друзей в карточку не входят.

- `GET /api/social?preview=1` возвращает до трёх друзей в `people`, общее число друзей `friend_count`, признак новых входящих `has_new_requests` и список заблокированных `blocked`. Данные отправителей и получателей заявок в ответ не входят.
- `GET /api/social?list=friends` возвращает только подтверждённых друзей. `GET /api/social?list=requests` возвращает входящие и отправленные заявки и включает `unread_requests` с ID непросмотренных входящих заявок. После отображения списка клиент отправляет эти ID в `POST /api/social/requests/seen` полем `ids`. Сервер отмечает только входящие заявки текущего пользователя и возвращает число изменений в `updated`.
- `GET /api/social` — друзья, заявки и последние 50 рынков с прогнозами друзей без раскрытия участников и ставок. Рефералы остаются в рейтинге, доступа к покупкам это не даёт. У каждого элемента `people` есть `photo_url` или `null`. Друзья упорядочены по убыванию числа открытий профиля текущим пользователем, затем по имени и ID.
- `GET /api/traders/{id}` учитывает открытие профиля подтверждённого друга. Счётчики хранятся отдельно для двух направлений дружбы и не возвращаются клиенту. При удалении дружбы счётчики удаляются.
- `GET /api/social/people/{id}` возвращает состояние дружбы `state`, независимую подписку `subscribed` и открытые публичные рынки автора `created`. Только подтверждённые друзья с разрешением на просмотр ставок получают `calibration`, `correct` и `count`. Счётчики суммируют попадания и покупки из графика по доступным публичным рынкам с итогом и `friends_counted=true`.
- `POST /api/social/people/{id}` принимает поле `action`. Действия `request`, `accept`, `decline` и `remove` управляют дружбой. Отклонить можно только входящую неподтверждённую заявку. Действия `subscribe` и `unsubscribe` управляют уведомлениями `author_market` в разделе «Слежу». Ссылка `startapp=friend_{id}` только открывает профиль.
- `GET /api/social/people/{id}/bets` возвращает подтверждённым друзьям открытые по имени ставки на активных публичных рынках. Для остальных отвечает 404.
- `POST /api/social/people/{id}` с `action=block` удаляет дружбу, заявки и подписки в обе стороны. `unblock` снимает только собственную блокировку. Ответ содержит `blocked` (моя блокировка) и `restricted` (взаимодействие недоступно). Полный `GET /api/social` возвращает список `blocked`. После отклонения заявки повторная попытка отправителя в течение 24 часов получает 400.
- Для подтверждённого друга запрос `{"action":"permission","name":"allow_invites","allow":false}` запрещает ему приглашать меня. Другие имена — `allow_bets` (мои ставки и статистика), `allow_markets` (мои рынки в профиле и уведомления о публикации), `allow_avatar` (моя фотография в Mini App). В ответе `permissions` содержит мои настройки для этого друга. `bets_visible` и `markets_visible` учитывают встречные настройки. Права проверяются на сервере.
- `GET /api/social/markets/{id}` возвращает свои покупки, `has_friends`, список для личных приглашений `people` и число доступных адресатов рассылки `recipients`. `POST` с `{invite: id}` приглашает лично без требования подписки. `{broadcast: true}` адресован только друзьям с подпиской на отправителя. `delivered` — количество созданных уведомлений в приложении, `queued` — сообщений в очереди бота. Лимит на пару отправитель–получатель составляет три ручных отправки за 24 часа, без дублей одного рынка. `{trade: id, share: true | false}` управляет доступом к данным покупки в пределах персональных разрешений.
- `GET /api/social/markets/{id}/votes` — только по кнопке. Именные покупки доступны независимо от процентов. Проценты от трёх друзей по последней учитываемой покупке каждого на вопрос. Продажи не голосуют. Только публичные рынки.
- `POST /api/markets/{id}/buy` принимает два независимых логических поля. Mini App по умолчанию отправляет `friends_shared=true` и `friends_counted=true` для публичного рынка. Если поля пропущены, API включает показ по имени и выключает учёт в статистике. Покупки в закрытых чатах не открываются по имени. Повтор с тем же `request_key` сохраняет первоначальный выбор.

### Рейтинг «Чутьё»

В `GET /api/rating` параметр `by=intuition` возвращает балл
`1000 + 10 × сумма(100 × (y − p)) / (n + 20)`.
Здесь `p` — цена выбранной стороны до первой покупки от 10 монет, `y` — 1 при
верном выборе, `n` — число зачтённых прогнозов. Для старых сделок без исходной
суммы покупки порог применяется к списанной сумме. Последующие сделки не меняют
зачёт. Период определяется датой расчёта рынка.

Учитываются видимые завершённые публичные рынки LMSR с бинарным исходом. Свои
рынки и рынки с вариантами исключаются. Для общего рейтинга нужно пять
прогнозов, среди друзей достаточно одного. Личный балл показывается и до порога,
в таком случае `me.rank` равен `null`. При равенстве точных баллов выше участник
с большим числом прогнозов, затем используется ID.

`python manage.py audit_intuition` пересчитывает баллы из истории сделок и
печатает агрегаты. Команда не записывает начисления в базу.
