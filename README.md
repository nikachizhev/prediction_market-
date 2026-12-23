# Рынок прогнозов в Telegram

[![GitHub CI](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml)

Mini App и бот, в которых друзья, учебные группы и Telegram-чаты прогнозируют события на виртуальные монеты. Вход только через Telegram. Монеты нельзя купить или вывести.

| | |
| --- | --- |
| Попробовать | бот [@PredictsMarketBot](https://t.me/PredictsMarketBot) → «Открыть приложение» |
| Стенд | `https://2-56-179-137.sslip.io/app/` — это прод; Mini App открывается внутри Telegram, в обычном браузере API отвечает 401 |
| Версия для защиты | тег [`defense-v1`](https://github.com/nikachizhev/prediction_market-/tree/defense-v1); материалы ниже относятся к нему |
| Проверки | [GitHub Actions](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml), [CI в GitLab Т‑Образования](https://gitlab.t-education.com/spbu-mkn/guess/-/pipelines) (открывается из сети Т‑Образования), [команды для локального повтора](#проверки) |

## Критерии защиты

| Критерий | Что показываем | Где посмотреть | Как повторить |
| --- | --- | --- | --- |
| 1. Ценность и путь пользователя | Новичок по ссылке друга делает прогноз и получает выплату; развилка — ответил ли создатель и оспорили ли итог | [Путь пользователя](#путь-пользователя), [сценарий записи](docs/demo-script.md) | Бот [@PredictsMarketBot](https://t.me/PredictsMarketBot) → «Открыть приложение» → прогноз |
| 2. Архитектура | Покупка и выплата прослежены от нажатия до строки кода; где менять правило; почему LMSR | [docs/architecture.md](docs/architecture.md) | Пройти по ссылкам от [`services.buy`](market/services.py#L191) |
| 3. Корректность | Монеты не создаются и не списываются дважды: три одинаковых запроса — одна сделка; без защиты скрипт это ловит | [evidence/repeat-purchase.txt](docs/evidence/repeat-purchase.txt), [контрольный прогон](docs/evidence/repeat-purchase-control.txt) | Запустить сервер по [«Попробовать»](#попробовать) → `scripts/repeat_purchase.py` |
| 4. Проверяемость | Тесты Django, Mini App и Playwright; таблица «сценарий → ожидание → факт → доказательство» | [docs/test-report.md](docs/test-report.md), [GitHub Actions](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml) | Команды из [«Проверки»](#проверки) |
| 5. Поставка и эксплуатация | Запуск с нуля по README, выкатка тега с проверкой после, откат, бэкапы, типовые сбои | [Попробовать](#попробовать), [docs/operations.md](docs/operations.md) | `git checkout defense-v1` и шаги из «Попробовать» |
| 6. Доступ и данные | Какие данные, где лежат, кто читает, что уходит в ИИ; чужой приватный рынок — 404, без подписи — 401 | [docs/data.md](docs/data.md), [evidence/access-boundary.txt](docs/evidence/access-boundary.txt) | Тесты и `curl` из [docs/data.md](docs/data.md#проверить-границу-доступа-самому) |

## Для кого и зачем

**Задача.** В чатах постоянно спорят, чем закончится событие: сдаст ли группа проект в срок, выйдет ли игра до конца года, наберёт ли видео 10 тысяч просмотров. Спор на словах забывается, и никто не знает, кто обычно прав. Рынок прогнозов превращает такой спор в вопрос с ценой. Каждый ставит монеты на ДА или НЕТ, цена показывает, во что верит компания, а после итога монеты получают те, кто угадал. Рейтинг показывает, кто прогнозирует лучше.

**Для кого.** Участники Telegram-чатов (учебные группы, компании друзей, тематические сообщества) и все, кто прогнозирует в общей ленте. Роли:

- **участник** — открывает рынок и делает прогноз;
- **создатель** — задаёт вопрос и правила, а после даты итога одним нажатием в боте говорит, чем кончилось;
- **админ чата** — подключает бота к чату и решает споры в рынках чата;
- **модератор** (команда проекта) — решает споры общей ленты и жалобы.

**Что работает в сдаваемой версии.**

- Вход по подписанным данным Telegram (`initData`), стартовые 1000 монет, приглашение друзей по ссылке.
- Лента с категориями (Игры, Учёба, Технологии, Спорт, Фан), карточка рынка с графиком, прогноз ДА или НЕТ, продажа до итога. Цену ведёт автоматический маркет-мейкер LMSR: цена акции — вероятность по мнению участников.
- Создание рынка в три шага с ИИ-помощником правил. ИИ проверяет рынок перед публикацией; дальше работают жалобы.
- Итог в боте одним нажатием, затем окно спора 24 часа. Создатель молчит — итог предлагают участники, а для публичных событий ИИ с веб-поиском. Спор решает модератор.
- Выплаты и сообщения в боте, «Мои рынки» с анимированным графиком.
- Закрытые чаты: рынки и рейтинг видят только участники чата.
- Рейтинг, личная статистика, серия прогнозов, значки, доска почёта недели, вызов 1 на 1, конкурс и розыгрыш.
- Экономика из спеки: лимит сделки 20% баланса и не больше 200 монет, комиссия 2% (половина создателю, половина сгорает), создание рынка 100 монет.

Полная спека с эпиками и критериями приёмки — [docs/spec.md](docs/spec.md), макеты экранов — [docs/mockups/](docs/mockups/README.md).

## Демо

**Создание рынка в Telegram Mini App.** [Посмотреть запись (MP4)](https://drive.google.com/file/d/1rK4TmAGKawDZF6a9WJAmUDcIZ_Wifx5u/view?usp=drivesdk).

**[Прогнозы по новостям](docs/prediction-news.md).** После установки зависимостей запустите `.venv/bin/python scripts/preview_news.py` и откройте [локальную ленту](http://127.0.0.1:8173/app/news). Прогнозы и баланс тестовые. Telegram и ключ ИИ не нужны.

**Основной сценарий.** Новый человек по ссылке друга открывает Mini App и получает 1000 монет. Он делает прогноз, создатель указывает итог в боте, после окна спора участник получает выплату и сообщение. Это полный круг MVP из спеки.

**Сложный случай.** Повтор покупки: связь пропала после нажатия «Прогноз ДА на 50», и приложение отправило тот же запрос ещё раз. Сервер узнаёт повтор по `request_key` и возвращает прежнюю сделку: монеты списаны один раз. Воспроизводится скриптом на локальном сервере:

```bash
.venv/bin/python scripts/repeat_purchase.py
```

Скрипт шлёт два одинаковых запроса одновременно и третий через 0,6 секунды, печатает баланс и вложенное до и после и завершается с кодом 1 при расхождении. [Прогон на исправном коде](docs/evidence/repeat-purchase.txt) — одна сделка. [Прогон без защиты](docs/evidence/repeat-purchase-control.txt) — тройное списание, скрипт это ловит.

Записи экрана с таймкодами появятся здесь; что и как снимать — [docs/demo-script.md](docs/demo-script.md).

## Путь пользователя

Развилка — что происходит после даты итога: ответил ли создатель и оспорил ли кто-то итог. Экраны каждого шага — в [макетах](docs/mockups/README.md): `Onboarding`, `Main`, `Market`, `Create`, `Bot`.

```mermaid
flowchart TD
    A["Друг присылает ссылку-приглашение"] --> B["Mini App открывается в Telegram<br/>аккаунт по Telegram ID, +1000 монет"]
    B --> C["Лента: вопрос, вероятность, график"]
    C --> D["Прогноз ДА или НЕТ<br/>монеты списаны, цена сдвинулась"]
    C -. "свой вопрос" .-> K["Создать рынок: 3 шага, 100 монет<br/>ИИ проверяет перед публикацией"]
    K -.-> C
    D --> E{"Наступила дата итога.<br/>Создатель ответил боту?"}
    E -- "да, одно нажатие" --> F["Итог создателя"]
    E -- "молчит 24 часа" --> G["Итог предлагает участник<br/>или ИИ для публичных событий"]
    G -- "никто за 72 часа" --> X["Рынок отменён,<br/>всем возврат"]
    F --> H{"Окно спора 24 часа.<br/>Кто-то оспорил за 20 монет?"}
    G --> H
    H -- "нет" --> I["Выплаты: 1 монета за верную акцию<br/>сообщение в боте, рейтинг"]
    H -- "да" --> J["Автор итога присылает доказательство,<br/>решает модератор"]
    J --> I
```

## Как устроено

Модульный монолит на Django. Одна база PostgreSQL; веб, бот и фоновые задачи работают отдельными процессами, но меняют деньги только через `market/services.py`.

```mermaid
flowchart TB
    subgraph TG["Telegram"]
        MA["Mini App<br/>React + Vite, miniapp/"]
        BAPI["Bot API"]
    end
    subgraph WEB["pm-web: Django + gunicorn за Caddy"]
        AUTH["miniapp_auth.py<br/>подпись initData"] --> ACC["access.py<br/>видимость рынков"] --> API["market/api/<br/>JSON-вьюхи"]
    end
    subgraph BG["Фоновые процессы"]
        BOT["pm-bot<br/>команды, итог от создателя"]
        WRK["pm-worker, раз в минуту<br/>закрытие, итоги, выплаты"]
        JOBS["pm-bot-jobs<br/>графики, сообщения"]
        PRE["pm-premoderation<br/>проверка рынков ИИ"]
        BOT ~~~ JOBS
        WRK ~~~ PRE
    end
    SVC["services.py<br/>деньги: atomic + select_for_update,<br/>LMSR, лимиты, комиссия"]
    DB[("PostgreSQL 17<br/>media/, бэкапы")]
    LLM["OpenRouter + Exa<br/>модель и веб-поиск"]

    MA -- "HTTPS, Authorization: tma initData" --> AUTH
    BAPI <-- "long polling, сообщения" --> BG
    API --> SVC
    BG --> SVC
    SVC --> DB
    WEB -. "ИИ-помощник" .-> LLM
    BG -. "итог от ИИ, проверка" .-> LLM
```

**Путь покупки из демо.** Mini App шлёт `POST /api/markets/<id>/buy` с заголовком `Authorization: tma <initData>`. [`miniapp_auth.verify_init_data`](market/miniapp_auth.py) проверяет HMAC-подпись ключом бота и возраст данных. [`access.visible_questions`](market/access.py) не пускает к чужому приватному рынку (404). [`services.buy`](market/services.py) в `transaction.atomic()` блокирует рынок и участника (`select_for_update`). Затем он проверяет повтор по `request_key`, запрет ставить на свой рынок и лимиты, считает цену LMSR и пишет сделку, позицию и баланс.

**Где проверяются ключевые правила.**

| Правило | Где в коде | Тест |
| --- | --- | --- |
| Пользователь определяется только по подписи `initData`; на проде — не старше 24 часов | [market/miniapp_auth.py](market/miniapp_auth.py) | [test_miniapp_auth.py](market/tests/test_miniapp_auth.py) |
| Чужой приватный рынок отвечает 404 | [market/access.py](market/access.py) | `test_api.py`, `test_notify_quiet.py::test_notify_on_someone_elses_private_market_is_404` |
| Повтор покупки не списывает второй раз | `Trade.request_key`, [market/services.py](market/services.py) | `test_api.py::test_quote_buy_idempotent_and_anonymous_feed`, [test_purchase_safety.py](market/tests/test_purchase_safety.py) |
| Одновременные покупки не портят баланс | `select_for_update` в `services.buy` | [test_purchase_concurrency.py](market/tests/test_purchase_concurrency.py) (только PostgreSQL) |
| Округление не создаёт монеты: цена вверх, выручка вниз | [market/services.py](market/services.py) | `test_economy.py::test_settlement_never_prints_coins` |
| Повторное завершение рынка не платит второй раз | `services.finalize_resolution`, воркер | `test_resolution.py::test_worker_finalizes_and_sends_results_once`, `test_admin.py::test_admin_payout_is_not_repeated` |
| Создатель не ставит на свой рынок; лимит сделки | `services.buy` | `test_api.py::test_creator_cannot_buy_and_limits_are_400` |
| Кто как поставил, видит только сам участник | [market/api/serializers.py](market/api/serializers.py) | `test_api.py::test_quote_buy_idempotent_and_anonymous_feed` |

Числа экономики живут в одном месте — блок `Economy` в [config/settings.py](config/settings.py). Новое правило для денег добавляется в `services.py` вместе с тестом: вьюхи, бот и воркер баланс сами не меняют. Последовательности покупки и выплаты со ссылками на строки кода, пример нового правила и решение про LMSR — [docs/architecture.md](docs/architecture.md); контракт API — [docs/api.md](docs/api.md).

## Попробовать

**В Telegram.** Откройте [@PredictsMarketBot](https://t.me/PredictsMarketBot), нажмите «Старт», затем «Открыть приложение».

**Локально, без Telegram, в обычном браузере.** Нужны Python 3.12, Docker, Node.js 20.19+ или 22.12+ (в CI — 24) и Git. Версии Python-пакетов закреплены в [requirements.txt](requirements.txt).

Linux и macOS:

```bash
git clone https://github.com/nikachizhev/prediction_market-.git
cd prediction_market-
git checkout defense-v1
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Windows (PowerShell):

```powershell
git clone https://github.com/nikachizhev/prediction_market-.git
cd prediction_market-
git checkout defense-v1
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

В `.env` задайте `TELEGRAM_BOT_TOKEN=123456:local-only`. Подойдёт любая строка: локально ей только подписываются тестовые данные входа, в Telegram ничего не уходит. Если порт 5432 занят, поменяйте `POSTGRES_PORT`. Дальше в Windows вместо `.venv/bin/python` пишите `.\.venv\Scripts\python.exe`:

```bash
docker compose up -d --wait
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_miniapp --reset
.venv/bin/python manage.py make_init_data --first-name Тест
```

Последняя команда печатает подписанные данные входа. Создайте файл `miniapp/.env.local` с одной строкой `VITE_DEV_INIT_DATA=<напечатанная строка>`. При `DJANGO_DEBUG=1`, как в образце `.env`, эта строка не устаревает; на проде данные старше 24 часов отклоняются. Затем в двух терминалах:

```bash
.venv/bin/python manage.py runserver
```

```bash
cd miniapp
npm ci
npm run dev
```

**Проверка после запуска.**

| Действие | Ожидаемый результат |
| --- | --- |
| Открыть `http://localhost:5173/app/` | Лента «7 рынков» с графиками за неделю, у пользователя «Тест» 1000 монет |
| Нажать ДА на любом рынке, выбрать 50, нажать «Прогноз ДА на 50» | Баланс 1000 → 955: 50 ушло в прогноз, 5 — бонус за первый прогноз дня. Рынок появился во вкладке «Мои» → «Позиции» |
| `curl -s -o /dev/null -w '%{http_code}\n' -H 'Authorization: tma auth_date=1&hash=00' http://127.0.0.1:8000/api/me` | `401`: с неверной подписью Telegram API не отвечает |

Эту инструкцию прошли 18.12.2026 в чистом клоне на Linux (Python 3.12, Node 24, Docker 29): все три результата совпали. Прогон нашёл и исправил ошибку: с включённой премодерацией демо-рынки ждали модератора, и лента была пустой.

Запуск с настоящим Telegram (тестовый бот, HTTPS-туннель, бот, воркеры) — [docs/development.md](docs/development.md).

## Проверки

[Матрица прав, локальное покрытие и отчёты GitLab](docs/security.md)
содержат команды для текущей ветки и сценарии проверки отзыва доступа.
Версия для этих проверок определяется SHA пайплайна.

```bash
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run --settings=config.test_settings
.venv/bin/python -m pytest --ds=config.test_settings -q            # SQLite в памяти, база не нужна
.venv/bin/python -m pytest --ds=config.postgres_test_settings -q   # PostgreSQL из docker compose: блокировки и гонки
cd miniapp
npm ci
npm test -- --run
npm run build
npx playwright install chromium   # один раз: браузер для следующей проверки
npm run test:ui                   # плотность экранов: элементы, мелкие кнопки, текст против пределов
```

Проверка плотности открывает 14 экранов Mini App на экране телефона и сравнивает число элементов, главных кнопок, мелких целей и слов с пределами в `miniapp/e2e/ui-budget.json` ([как устроена](docs/development.md#плотность-интерфейса)).

Тесты не ходят в сеть: Telegram и модель подменены, токены из `.env` в тестах обнуляются. [GitHub Actions](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml) запускает тесты, сборку и проверки безопасности. В Summary показано покрытие, в Artifacts доступны отчёты тестов и диагностика Playwright. Исторический срез ниже относится к локальному прогону.

Результат на `defense-v1` (18.12.2026, Linux, Python 3.12, Node 24, PostgreSQL 17 в Docker):

| Набор | Результат |
| --- | --- |
| Бэкенд, SQLite | 1435 прошли, 17 пропущены |
| Бэкенд, PostgreSQL 17 | 1451 прошли, 1 пропущен (проверка только для SQLite) |
| Mini App, vitest | 397 прошли, 25 файлов |
| Сборка Mini App | успешно (`tsc --noEmit`, `vite build`) |

Пропущенные на SQLite тесты требуют PostgreSQL (блокировки строк) или ffmpeg (анимация графика).

## Ограничения

- Прод работает на одном сервере: бот — один процесс с long polling, веб — три процесса gunicorn. Для второго сервера бота нужно перевести на webhook.
- База прода начата заново 17.12.2026: при переезде со старого VPS, где не было бэкапов, данные пропали. С тех пор бэкапы делаются каждый день и перед каждой выкаткой ([docs/operations.md](docs/operations.md)). Восстановление из бэкапа пока не проверялось на практике.
- CI и локальная разработка — на Python 3.12, сервер — на Python 3.14 (системный Python Ubuntu 26.04). Версии пакетов одинаковые, их колёса есть для обеих версий.
- Код первой версии (сайт с регистрацией по почте, GitHub-источник, заглушка A/B) ещё в репозитории. На проде он выключен флагом `LEGACY_SITE_ENABLED`, его тесты остаются в общем наборе ([docs/legacy.md](docs/legacy.md)).
- Итог от ИИ работает только для рынков общей ленты с ответом ДА/НЕТ; рынки чатов в поиск не уходят.
- Удаления аккаунта нет ни в интерфейсе, ни в виде процедуры ([docs/data.md](docs/data.md#хранение-и-бэкапы)). Лицензия на код проекта не указана.
- Монеты виртуальные: покупки за Telegram Stars нет и не планируется (см. «Монетизацию» в спеке).

## Документация

Подключение ИИ-клиентов к публичным рынкам описано в [инструкции MCP](docs/mcp.md).

| Документ | Что внутри |
| --- | --- |
| [docs/spec.md](docs/spec.md) | Спека: эпики E1–E12, истории, критерии приёмки, экономика, решения |
| [docs/mockups/](docs/mockups/README.md) | Макеты экранов Mini App и бота |
| [docs/api.md](docs/api.md) | Контракт API Mini App |
| [docs/architecture.md](docs/architecture.md) | Процессы и состояние, последовательности покупки и выплаты со ссылками на код, как добавить правило, решение про LMSR |
| [docs/data.md](docs/data.md) | Данные и доступ: что храним, кто читает, что уходит в ИИ, лицензии, проверка границы |
| [docs/test-report.md](docs/test-report.md) | Отчёт о проверках: сценарий → условия → ожидание → факт → доказательство |
| [docs/demo-script.md](docs/demo-script.md) | Что и как снимать для демо |
| [docs/evidence/](docs/evidence) | Журналы прогонов: повтор покупки, граница доступа, ключевые тесты |
| [docs/prediction-news.md](docs/prediction-news.md) | Лента новостей, отбор по RSS, модерация и расписание |
| [docs/development.md](docs/development.md) | Разработка с настоящим Telegram, переменные окружения, бот в чатах, админка |
| [docs/operations.md](docs/operations.md) | Прод, выкатка и откат, бэкапы, типовые сбои, CI, дашборды |
| [docs/tasks.md](docs/tasks.md) | Задачи по фазам и принятые технические решения |
| [docs/premoderation.md](docs/premoderation.md), [docs/moderation-bot.md](docs/moderation-bot.md) | Проверка рынков ИИ и бот модерации |
| [docs/architecture-v1.md](docs/architecture-v1.md), [docs/legacy.md](docs/legacy.md) | Архитектура и документация первой версии — внутреннего рынка для компании |

## Структура

```text
market/              ядро: модели, services.py (деньги), lmsr.py, access.py (доступ),
                     miniapp_auth.py (вход), resolution.py (итоги), бот (telegram*.py, bot_*.py)
market/api/          JSON API для Mini App
market/management/   команды: бот, воркеры, демо-данные, рассылка
market/tests/        тесты бэкенда
miniapp/             Mini App: React + Vite + TypeScript, тесты vitest рядом с кодом;
                     e2e/ — проверка плотности экранов на Playwright
config/              настройки Django; экономика — в config/settings.py
deploy/              выкатка на сервер, systemd-юниты, Caddy, бэкапы
docs/                спека, макеты, API, эксплуатация
sources/, abmock/    первая версия: GitHub-источник и заглушка A/B
```
