# Архитектура

Как устроен рынок прогнозов: процессы, где хранится состояние, путь двух главных действий через код, где менять правило и почему цену ведёт LMSR. Общая схема компонентов — в [README](../README.md#как-устроено). Архитектура первой версии (сайт для компании) — [architecture-v1.md](architecture-v1.md).

## Процессы и состояние

Модульный монолит на Django: один код, одна база, несколько процессов. Процессы не вызывают друг друга напрямую, а встречаются в PostgreSQL. Веб записывает сделку, воркер позже видит рынок с наступившей датой и спрашивает создателя об итоге.

| Процесс | Команда | Что делает | Пишет в базу |
| --- | --- | --- | --- |
| `pm-web` | gunicorn `config.wsgi` | Отдаёт Mini App (`/app/`) и JSON API (`/api/`), админку | Сделки, рынки, профили, события |
| `pm-bot` | `run_telegram_bot` | Long polling: команды, кнопки итога, споры, бот в чатах | Итоги, споры, черновики итога |
| `pm-worker` | `run_worker` | Раз в минуту `resolution.tick`: закрывает приём, спрашивает создателя, завершает окно спора, отменяет брошенные рынки; отправляет уведомления из очереди `BotMessage` | Статусы рынков, выплаты, очередь сообщений |
| `pm-bot-jobs` | `run_bot_jobs` | Очередь `BotJob`: анимации графиков и сообщения участникам об итоге | Статусы задач |
| `pm-premoderation` | `run_premoderation` | Проверка новых рынков моделью, черновики ленты, ежедневная сводка команде | Решения о публикации |

**Где лежит состояние.**

| Что | Где | Кто меняет |
| --- | --- | --- |
| Балансы, позиции, сделки, выплаты, журнал операций (`LedgerEntry`) | PostgreSQL | Только функции [market/services.py](../market/services.py) |
| Рынки, итоги, споры, решения модерации | PostgreSQL | `services.py`, премодерация, админка через сервис |
| Очереди сообщений бота (`BotMessage`, `BotJob`) | PostgreSQL | Веб, бот и воркер ставят; воркеры забирают арендой строки |
| События для аналитики (`Event`) | PostgreSQL, схема `analytics` для Metabase | Все процессы пишут, Metabase читает без имён |
| Фото-доказательства итога | `media/` на диске сервера | Бот |
| Черновик создаваемого рынка, флаг «бот может писать» | `sessionStorage` / `localStorage` в Telegram WebView | Mini App; на сервер не влияет |

Сессий и cookie у Mini App нет: каждый запрос несёт `Authorization: tma <initData>`, и сервер заново проверяет подпись. Поэтому веб можно перезапускать в любой момент: пользователь ничего не теряет.

## Покупка: от нажатия до записи в базу

Сценарий из демо: пользователь нажимает «Прогноз ДА на 50».

```mermaid
sequenceDiagram
    autonumber
    participant U as Mini App
    participant A as miniapp_auth.py
    participant V as api/views.py
    participant S as services.buy
    participant D as PostgreSQL
    U->>U: request_key = новый UUID, баланс уменьшен сразу
    U->>A: POST /api/markets/13/buy {side, amount, request_key}<br/>Authorization: tma initData
    A->>A: HMAC-подпись ключом бота, возраст ≤ 24 ч
    alt подпись неверна
        A-->>U: 401
    end
    A->>V: request.trader
    V->>D: get_market: виден ли рынок этому участнику
    alt чужой приватный рынок
        V-->>U: 404 «Рынок не найден»
    end
    V->>S: buy(trader, market, side, amount, request_key)
    S->>D: BEGIN, SELECT … FOR UPDATE рынок и участника
    alt request_key уже есть в Trade
        S-->>V: прежняя сделка, без второго списания
    else новая покупка
        S->>S: рынок открыт, не создатель, лимиты 20% / 200 / 500
        S->>S: цена LMSR, комиссия 2%, округление цены вверх
        S->>D: Trade, Position, баланс, LedgerEntry, COMMIT
    end
    S-->>U: 200: баланс, позиция, новая цена
    Note over U: сетевая ошибка → повтор через 0,6 и 1,5 с с тем же request_key,<br/>отказ сервера → баланс и цена откатываются на экране
```

| Шаг | Код |
| --- | --- |
| Новый `request_key` на каждое нажатие, сразу показанный результат | [TradeSheet.tsx:99](../miniapp/src/components/TradeSheet.tsx#L99), [trade.ts:162 `runOptimisticBuy`](../miniapp/src/trade.ts#L162) |
| Повтор только при сетевой ошибке и с тем же ключом | [trade.ts:186 `withNetworkRetry`](../miniapp/src/trade.ts#L186) |
| Проверка подписи `initData` | [miniapp_auth.py:50 `verify_init_data`](../market/miniapp_auth.py#L50), обёртка [`api_view`](../market/miniapp_auth.py#L209) |
| Ошибки сервиса → 400, неизвестный рынок → 404 | [api/views.py:38 `endpoint`](../market/api/views.py#L38) |
| Видимость рынка | [api/views.py:106 `get_market`](../market/api/views.py#L106), [access.py:6 `visible_questions`](../market/access.py#L6) |
| Сделка целиком | [services.py:191 `buy`](../market/services.py#L191): блокировки — строки 195–196, повтор по ключу — 198–209, лимиты — 210–226 |
| Уникальность ключа в базе | [models.py:476 `Trade.request_key`](../market/models.py#L476) (`unique=True`) |
| Формулы LMSR | [lmsr.py](../market/lmsr.py), котировка — [services.py:144 `quote`](../market/services.py#L144) |

Почему повтор безопасен. Два одинаковых запроса блокируют одну и ту же строку участника. Второй ждёт, пока первый закончит транзакцию, и находит его сделку по `request_key`. Если запросы всё же разошлись, уникальный индекс на `Trade.request_key` не даст записать вторую сделку. Это проверяют `test_purchase_concurrency.py` на настоящем PostgreSQL и скрипт [scripts/repeat_purchase.py](../scripts/repeat_purchase.py) на запущенном сервере.

## Итог рынка и выплата

```mermaid
sequenceDiagram
    autonumber
    participant W as pm-worker
    participant B as pm-bot
    participant C as Создатель
    participant S as services.py
    participant D as PostgreSQL
    W->>D: resolution.tick: рынки с наступившей датой итога
    W->>C: «Чем закончилось?» ДА / НЕТ / Отменить
    C->>B: нажимает ДА
    B->>S: propose_resolution → итог «ждёт», окно спора 24 ч
    Note over C,S: спор: open_dispute, залог 20 монет, решает модератор (moderator_decide)
    W->>S: окно закрыто → finalize_resolution
    S->>D: SELECT … FOR UPDATE рынка, состояние должно быть «ждёт»
    S->>D: выплаты, комиссия создателю, LedgerEntry, рынок «разрешён»
    S->>D: сообщения участникам в очередь (после COMMIT)
    W->>W: следующий проход: та же проверка → MarketError, второй выплаты нет
```

| Шаг | Код |
| --- | --- |
| Проход воркера | [resolution.py:74 `tick`](../market/resolution.py#L74) |
| Вопрос создателю | [bot_resolution.py:131 `ask_creator`](../market/bot_resolution.py#L131) |
| Итог от создателя | [bot_resolution_dialog.py:380](../market/bot_resolution_dialog.py#L380) → [services.py:1069 `propose_resolution`](../market/services.py#L1069) |
| Спор | [services.py:1161 `open_dispute`](../market/services.py#L1161), решение модератора — `moderator_decide` рядом |
| Завершение и защита от повтора | [services.py:1266 `finalize_resolution`](../market/services.py#L1266): блокировка рынка и проверка `resolution_state` |
| Выплаты | [services.py:1236 `_apply`](../market/services.py#L1236) → [`resolve`](../market/services.py#L421) |

## Как добавить правило или заменить компонент

**Новое правило для денег.** Пример: не больше 10 прогнозов в день на человека.

1. Число — в блок `Economy` в [config/settings.py](../config/settings.py), рядом с `MAX_TRADE`. Экраны берут лимиты из API, а не хранят у себя.
2. Проверка — в [`services.buy`](../market/services.py#L191), рядом с `trade_limit`. Там участник уже заблокирован (`select_for_update`), так что два параллельных запроса не проскочат лимит вместе.
3. Ошибка — `MarketError("…")` с текстом для человека: [`endpoint`](../market/api/views.py#L38) сам превратит её в ответ 400, Mini App покажет текст и откатит баланс на экране.
4. Тест — в [market/tests/test_economy.py](../market/tests/test_economy.py): граница лимита и повтор того же `request_key`, который не должен считаться вторым прогнозом.

Вьюхи, бот и воркер правило не дублируют: все покупки идут через `services.buy`.

**Заменить маркет-мейкер.** Механизм выбирается полем `Question.kind` в [mechanisms.py](../market/mechanisms.py): кроме LMSR там уже есть LS-LMSR и CPMM. В Mini App включён только LMSR (`Question.Kind.LMSR` в выборке ленты); остальные механизмы остались от первой версии и покрыты тестами [test_market_types.py](../market/tests/test_market_types.py).

## Решение: цену ведёт LMSR, а не стакан заявок

**Контекст.** Рынки создают обычные пользователи, часто в чатах на 10–30 человек. В таком рынке прогнозов мало, и они приходят в разное время. Если ждать встречную заявку, как на бирже, человек не сможет поставить в тот момент, когда открыл рынок.

**Решение.** Каждый рынок торгует с автоматическим маркет-мейкером LMSR (Logarithmic Market Scoring Rule, Hanson). Цена акции ДА равна текущей вероятности, купить можно всегда. Параметр `b = 144` одинаковый для всех рынков общей ленты.

**Почему именно так.** Худший убыток маркет-мейкера LMSR с двумя исходами и стартовой ценой 50% равен `b · ln 2 ≈ 99,8` монеты ([lmsr.py:63 `max_loss`](../market/lmsr.py#L63)). Создатель платит за рынок 100 монет (`MARKET_CREATION_COST`), и эта субсидия покрывает худший случай. Поэтому система никогда не печатает монеты из воздуха, сколько бы ни торговали. Проверка — `test_economy.py::test_settlement_never_prints_coins`.

| Вариант | Почему не он |
| --- | --- |
| Стакан заявок | В маленьком рынке нет встречных заявок: прогноз нельзя сделать сразу |
| Тотализатор (банк делится между угадавшими) | Цена неизвестна до конца, нет вероятности «сейчас», нельзя продать до итога |
| CPMM (как в Manifold) | Тоже даёт сделку сразу и уже есть в [mechanisms.py](../market/mechanisms.py). Но глубина рынка зависит от текущих резервов пула, а у LMSR она постоянна, и худший убыток задан одной формулой, под которую подобрана цена создания |

**Цена решения.**

- Создание рынка стоит 100 монет: это барьер для спама, но и для новичка.
- При `b = 144` крупная ставка сильно двигает цену. Поэтому есть лимиты: 20% баланса и не больше 200 за сделку, не больше 500 в один рынок.
- Математика LMSR — в `float`, деньги — в `Decimal`. Чтобы на округлении не появлялись монеты, цену сделки округляем вверх, а выручку при продаже — вниз.
- Цены ДА и НЕТ считаем каждую по своей формуле, а не как «1 минус другая»: около 100% вычитание съедает все значащие цифры, и рынок выдавал больше акций, чем оплачено. Ошибку нашли 24.12.2026, пока писали проверку денег на случайных историях — `test_money_state_machine.py`.
