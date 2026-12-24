# Чутьё — рынок прогнозов

[![GitHub CI](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml)

Mini App и бот, в которых друзья, учебные группы и Telegram-чаты прогнозируют события на виртуальные монеты. Вход в Mini App через Telegram. Монеты нельзя купить или вывести.

| | |
| --- | --- |
| Попробовать | бот [@PredictsMarketBot](https://t.me/PredictsMarketBot) → «Открыть приложение» |
| Демо | [Видеообзор Mini App](https://drive.google.com/file/d/1rK4TmAGKawDZF6a9WJAmUDcIZ_Wifx5u/view) — интерфейс, создание рынка, ставка и рейтинги |
| Стенд | `https://2-56-179-137.sslip.io/app/` — прод. Mini App открывается внутри Telegram. При прямом входе без данных Telegram API отвечает 401 |
| Версия для защиты | **defence_v3** · [Результаты CI и проверенный коммит](docs/test-report.md) · [Предыдущая версия](https://github.com/nikachizhev/prediction_market-/tree/defence_v2) |
| Проверки | [GitHub Actions](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml), [CI в GitLab Т‑Образования](https://gitlab.t-education.com/spbu-mkn/guess/-/pipelines) (открывается из сети Т‑Образования), [команды для локального повтора](#проверки) |

## Критерии защиты

- **[Презентация для защиты defence_v3](docs/defense/chutye-presentation.pdf)** — PDF: слайды 1–9 основные, 10–17 запасные для вопросов.
- **[Демо (для защиты)](docs/defense/chutye-demo.mp4)** — видео на минуту без звука: рынок из спора в чате, ставка, итог через бота и выплата. Выплата снята на локальном стенде, 24 часа окна спора промотаны.
- **Исследования, на которые ссылается защита:**
  - Рынок прогнозов точнее простого среднего по опросу, но командные опросы с весами обгоняют биржу заявок: [Atanasov и др., Management Science, 2017](https://doi.org/10.1287/mnsc.2015.2374).
  - Рынок на LMSR, как у нас, точнее биржи заявок, особенно когда участников мало, и наравне с командными опросами: [Atanasov и др., Crowd Prediction Systems, препринт 2024](https://faculty.wharton.upenn.edu/wp-content/uploads/2016/11/Crowd-Prediction-Systems.pdf).
  - Рынки на виртуальные деньги прогнозируют не хуже, чем на настоящие: [Servan-Schreiber и др., Electronic Markets, 2004](https://stafforini.com/works/servan-schreiber-2004-prediction-markets-does/).
  - Рынки прогнозов внутри Google и Ford: [Cowgill, Zitzewitz, 2013](https://business.columbia.edu/sites/default/files-efs/pubfiles/25925/CowgillCorporatePredictionMarkets.pdf).
  - Рынок прогнозов разведки США и почему его мало использовали: [Samotin, Friedman, Horowitz](https://cpb-us-e1.wpmucdn.com/sites.dartmouth.edu/dist/0/433/files/2022/10/Samotinl-Friedman-Horowitz-Crowdsourcing-INS.pdf).

| Критерий | Что показываем | Где посмотреть | Как повторить |
| --- | --- | --- | --- |
| 1. Ценность и путь пользователя | Новичок по ссылке друга делает прогноз и получает выплату; развилка — ответил ли создатель и оспорили ли итог | [Путь пользователя](#путь-пользователя), [сценарий записи](docs/demo-script.md), [видеообзор](#демо) | Бот [@PredictsMarketBot](https://t.me/PredictsMarketBot) → «Открыть приложение» → прогноз |
| 2. Архитектура | Покупка и выплата прослежены от нажатия до строки кода; где менять правило; почему LMSR | [docs/architecture.md](docs/architecture.md) | Пройти по ссылкам от [`services.buy`](market/services.py#L192) |
| 3. Корректность | Монеты не создаются и не списываются дважды: три одинаковых запроса — одна сделка; без защиты скрипт это ловит | [evidence/repeat-purchase.txt](docs/evidence/repeat-purchase.txt), [контрольный прогон](docs/evidence/repeat-purchase-control.txt) | Запустить сервер по [«Попробовать»](#попробовать) → `scripts/repeat_purchase.py` |
| 4. Проверяемость | Тесты Django, Mini App и Playwright; таблица «сценарий → ожидание → факт → доказательство» | [docs/test-report.md](docs/test-report.md), [GitHub Actions](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml) | Команды из [«Проверки»](#проверки) |
| 5. Поставка и эксплуатация | Запуск с нуля по README, выкатка тега с проверкой после, откат, бэкапы, типовые сбои | [Попробовать](#попробовать), [docs/operations.md](docs/operations.md) | Для повтора CI № 62 выполните `git checkout b1353f5` после клонирования и продолжите шаги из «Попробовать» |
| 6. Доступ и данные | Какие данные, где лежат, кто читает, что уходит в ИИ; чужой приватный рынок — 404, без подписи — 401 | [docs/data.md](docs/data.md), [evidence/access-boundary.txt](docs/evidence/access-boundary.txt) | Тесты и `curl` из [docs/data.md](docs/data.md#проверить-границу-доступа-самому) |

## Для кого и зачем

**Задача.** В чатах постоянно спорят, чем закончится событие: сдаст ли группа проект в срок, выйдет ли игра до конца года, наберёт ли видео 10 тысяч просмотров. Спор на словах забывается, и никто не знает, кто обычно прав. Рынок прогнозов превращает такой спор в вопрос с ценой. Каждый ставит монеты на ДА или НЕТ, цена показывает, во что верит компания, а после итога монеты получают те, кто угадал. Рейтинг показывает, кто прогнозирует лучше.

**Для кого.** Участники Telegram-чатов (учебные группы, компании друзей, тематические сообщества) и все, кто прогнозирует в общей ленте. Роли:

- **участник** — открывает рынок и делает прогноз;
- **создатель** — задаёт вопрос и правила, а после даты итога одним нажатием в боте говорит, чем кончилось;
- **админ чата** — подключает бота к чату и решает споры в рынках чата;
- **модератор** (команда проекта) — решает споры общей ленты и жалобы.

## Что можно делать

| Раздел | Как пользоваться |
| --- | --- |
| Лента | В «Для тебя» собраны рекомендации, в «Новые» — свежие вопросы. «Друзья» показывает доступные вам рынки с прогнозами друзей, «Новости» связывает события с прогнозами. |
| Карточка рынка | Прочитайте правило определения итога, посмотрите график, выберите «Да» или «Нет». Перед покупкой проверьте сумму, комиссию, возможную выплату и изменение цены. |
| Мои | «Позиции» показывает купленные акции, «Слежу» — сохранённые вопросы, «Мои рынки» — созданные вами. В «Вызовах» можно соревноваться один на один. |
| Создание | Задайте вопрос, сроки и критерий итога. Например, уточните, учитываются ли дополнительное время и пенальти. После отправки вопрос проходит премодерацию. |
| Профиль | Следите за личной статистикой, серией прогнозов и значками. Приглашайте друзей по ссылке. |
| Рейтинг | Сравните себя со всеми участниками или друзьями за неделю, месяц или всё время. |

### Как читать рейтинг

- **Чутьё** учитывает первую покупку от 10 монет на каждом завершённом публичном рынке «Да/Нет». Чем ниже была вероятность выбранного исхода до сделки, тем больше баллов приносит верный прогноз. Ошибка на вероятном исходе обходится дороже. При малом числе прогнозов оценка остаётся ближе к 1000.
- **Прибыль** показывает финансовый результат без бонусов.
- **Точность** показывает долю верных прогнозов.
- **Пригласили** учитывает друзей, пришедших по вашей ссылке за выбранный период.

[Правила рейтинга в интерфейсе](miniapp/src/screens/Rating.tsx) · [Как формируется персональная лента](docs/recommendations.md) · [Как новости попадают в приложение](docs/prediction-news.md)

### Кто отвечает за итог

Автор сообщает результат через бота. У участников есть 24 часа на спор. В закрытом чате спор разбирает администратор чата, в общей ленте — модератор. Если автор не отвечает, предложить итог могут участники. Для публичных вопросов «Да/Нет» доступна помощь ИИ с веб-поиском.

Новый участник получает 1000 монет. Создание публичного рынка стоит 100 монет. В чатах цена зависит от размера группы и настроек администратора. Лимит покупки — 20% баланса и максимум 200 монет. Комиссия составляет 2%. Цена меняется по [формуле LMSR](market/lmsr.py) и отражает мнение участников. До закрытия торгов акции можно продать. После расчёта каждая выигравшая акция приносит одну монету.

## Демо

[Запись экрана в Telegram Mini App](https://drive.google.com/file/d/1rK4TmAGKawDZF6a9WJAmUDcIZ_Wifx5u/view) показывает интерфейс «Чутья», создание рынка, выбор исхода и суммы ставки, подтверждение прогноза и рейтинги. Для просмотра на Google Диске вход в бота не нужен.

Для проверки расчёта выплат есть [отдельный сценарий с Django и Chromium](scripts/browser_lifecycle.py). Он проверяет баланс участника при обоих исходах. [Как повторить проверку](#проверки).

**[Прогнозы по новостям](docs/prediction-news.md).** После установки зависимостей запустите `.venv/bin/python scripts/preview_news.py` и откройте [локальную ленту](http://127.0.0.1:8173/app/news). Прогнозы и баланс тестовые. Telegram и ключ ИИ не нужны.

**Основной сценарий.** Новый человек по ссылке друга открывает Mini App и получает 1000 монет. Он делает прогноз, создатель указывает итог в боте, после окна спора участник получает выплату и сообщение. Это полный круг MVP из спеки.

**Сложный случай.** Повтор покупки: связь пропала после нажатия «Прогноз ДА на 50», и приложение отправило тот же запрос ещё раз. Сервер узнаёт повтор по `request_key` и возвращает прежнюю сделку: монеты списаны один раз. Воспроизводится скриптом на локальном сервере:

```bash
.venv/bin/python scripts/repeat_purchase.py
```

Скрипт шлёт два одинаковых запроса одновременно и третий через 0,6 секунды, печатает баланс и вложенное до и после и завершается с кодом 1 при расхождении. [Прогон на исправном коде](docs/evidence/repeat-purchase.txt) — одна сделка. [Прогон без защиты](docs/evidence/repeat-purchase-control.txt) — тройное списание, скрипт это ловит.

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
    DB[("PostgreSQL 17<br/>рынки, сделки, балансы")]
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
| В общей ленте сделок нет имён участников | [market/api/serializers.py](market/api/serializers.py) | `test_api.py::test_quote_buy_idempotent_and_anonymous_feed` |

Числа экономики живут в одном месте — блок `Economy` в [config/settings.py](config/settings.py). Новое правило для денег добавляется в `services.py` вместе с тестом: вьюхи, бот и воркер баланс сами не меняют. Последовательности покупки и выплаты со ссылками на строки кода, пример нового правила и решение про LMSR — [docs/architecture.md](docs/architecture.md); контракт API — [docs/api.md](docs/api.md).

## Попробовать

**В Telegram.** Откройте [@PredictsMarketBot](https://t.me/PredictsMarketBot), нажмите «Старт», затем «Открыть приложение».

### Локальный запуск

Нужны Python 3.12, Docker, Node.js 20.19+ или 22.12+ (в CI — 24) и Git. Версии Python-пакетов закреплены в [requirements.txt](requirements.txt).

Linux и macOS:

```bash
git clone https://github.com/nikachizhev/prediction_market-.git
cd prediction_market-
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Windows (PowerShell):

```powershell
git clone https://github.com/nikachizhev/prediction_market-.git
cd prediction_market-
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

В `.env` задайте `TELEGRAM_BOT_TOKEN=123456:local-only`. Подойдёт любая строка: локально ей только подписываются тестовые данные входа, в Telegram ничего не уходит. Если порт 5432 занят, поменяйте `POSTGRES_PORT`. Дальше в Windows вместо `.venv/bin/python` пишите `.\.venv\Scripts\python.exe`:

```bash
docker compose up -d --wait
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_miniapp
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
npm run test:ui                   # браузерные сценарии Playwright
```

Чтобы узнать SHA текущей копии, выполните `git rev-parse HEAD`. Для сравнения стенда с CI сверьте SHA в файле `/opt/prediction_market/app/REVISION` с коммитом запуска. Для видео SHA не подтверждён.

### Нагрузочные тесты Locust

Запускайте из корня проекта в Linux или WSL. Нужны зависимости проекта в `.venv` и локальный PostgreSQL.

```bash
docker compose up -d --wait db
.venv/bin/python -m pip install -r requirements-loadtest.txt
.venv/bin/python scripts/loadtest.py --report loadtest-report.json
```

Скрипт создаёт временную базу и сохраняет RPS, p95, p99 и ошибки. После нагрузки он сверяет сделки, выплаты и балансы. Быстрый прогон и настройки PostgreSQL описаны в [инструкции разработчика](docs/development.md#нагрузочная-проверка-на-локальном-postgresql).

### Что проверяет CI

[Workflow GitHub Actions](.github/workflows/ci.yml) содержит девять задач. Сначала стартуют бэкенд с PostgreSQL, сборка и тесты Mini App и пять проверок безопасности. После успешной сборки запускаются Playwright и сценарий рынка в Chromium.

- **Бэкенд** проверяет права, сделки, конкурентные запросы и расчёт выплат.
- **Mini App** проходит проверку типов, Vitest, сборку и браузерные тесты, включая [плотность интерфейса](docs/development.md#плотность-интерфейса).
- **Сценарий рынка** проверяет покупку через интерфейс и сверяет выплату с балансом в БД и ответом API.
- **Безопасность** включает поиск секретов, Bandit, аудит зависимостей Python и Node.js и проверку настроек Django для развёртывания.

Чтобы повторить сценарий рынка, вернитесь в корень проекта после сборки Mini App. Нужны запущенный PostgreSQL и тестовое окружение Python.

```bash
.venv/bin/python -m pip install -r requirements-mcp.txt playwright==1.66.1
.venv/bin/python -m playwright install chromium --only-shell
.venv/bin/python -m pytest --ds=config.postgres_test_settings -v scripts/browser_lifecycle.py
```

В [GitHub Actions](https://github.com/nikachizhev/prediction_market-/actions/workflows/ci.yml) выберите запуск по SHA. В Summary смотрите покрытие, в Artifacts — отчёты и диагностику. Для проверки самого стенда после выкатки используйте [инструкцию по эксплуатации и откату](docs/operations.md).

## Ограничения

- Прод работает на одном сервере: бот — один процесс с long polling, веб — три процесса gunicorn. Для второго сервера бота нужно перевести на webhook.
- База прода начата заново 17.12.2026: при переезде со старого VPS, где не было бэкапов, данные пропали. С тех пор бэкапы делаются каждый день и перед каждой выкаткой ([docs/operations.md](docs/operations.md)). Восстановление из бэкапа пока не проверялось на практике.
- CI и локальная разработка — на Python 3.12, сервер — на Python 3.14 (системный Python Ubuntu 26.04). Версии пакетов одинаковые, их колёса есть для обеих версий.
- Код первой версии (сайт с регистрацией по почте, GitHub-источник, заглушка A/B) ещё в репозитории. На проде он выключен флагом `LEGACY_SITE_ENABLED`, его тесты остаются в общем наборе ([docs/legacy.md](docs/legacy.md)).
- Итог от ИИ работает только для рынков общей ленты с ответом ДА/НЕТ; рынки чатов в поиск не уходят.
- Удаления аккаунта нет ни в интерфейсе, ни в виде процедуры ([docs/data.md](docs/data.md#хранение-и-бэкапы)). Лицензия на код проекта не указана.
- Монеты виртуальные: покупки за Telegram Stars нет и не планируется (см. «Монетизацию» в спеке).

## Сайт — дополнительный способ входа

[Открыть сайт](https://2-56-179-137.sslip.io/web/) · [Регистрация](https://2-56-179-137.sslip.io/web/register/) · [Вход через Telegram](https://2-56-179-137.sslip.io/web/telegram/)

**Если вы уже делали прогнозы в Mini App, выберите «Войти через Telegram».** Нажмите «Получить код в Telegram», откройте бота и нажмите «Старт». Скопируйте код из личного сообщения и введите его на сайте. Откроется тот же профиль с балансом и историей прогнозов.

**Если вы впервые в Чутье**, нажмите «Создать аккаунт без почты». Придумайте логин и дважды введите пароль. Логин будет виден другим участникам. После регистрации откроется лента. Для входа по паролю Telegram не нужен.

### Как связать аккаунт сайта с Telegram

1. Войдите на сайт по паролю. Откройте «Профиль» → «Аккаунт · Telegram и выход».
2. Нажмите «Получить код в Telegram», затем «Старт» в личном чате с ботом.
3. Введите код на сайте и нажмите «Привязать Telegram». В профиле появится подтверждение.

Код действует пять минут и принимается один раз. Для входа и привязки нужны разные коды. Если Telegram уже связан с другим профилем, выйдите из аккаунта сайта и войдите через Telegram. История и балансы двух профилей автоматически не объединяются.

### Локальная версия сайта

Пройдите [локальную настройку](#локальный-запуск) до `manage.py seed_miniapp` включительно. Для сайта можно пропустить `make_init_data`, создание `miniapp/.env.local` и запуск Vite. Из корня проекта выполните команды ниже. В PowerShell замените `.venv/bin/python` на `.\venv\Scripts\python.exe`.

```bash
npm --prefix miniapp ci
npm --prefix miniapp run build
.venv/bin/python manage.py runserver
```

Откройте [локальную регистрацию](http://127.0.0.1:8000/web/register/), создайте аккаунт, перейдите из профиля в ленту и обновите страницу. Рынки должны загружаться и на `/web`, и на `/web/` без запроса входа через Telegram.

Для проверки кодов укажите в `.env` имя и токен **тестового** бота (`TELEGRAM_BOT_USERNAME` и `TELEGRAM_BOT_TOKEN`). Перезапустите Django и в отдельном терминале запустите `.venv/bin/python manage.py run_telegram_bot`. Подробности — в [инструкции разработчика](docs/development.md).

Сайт работает при `LEGACY_SITE_ENABLED=0`. Он использует сессию Django и CSRF-защиту. Проверки входа, повторного использования кода и сохранения баланса собраны в [test_web_accounts.py](market/tests/test_web_accounts.py) и [test_website.py](market/tests/test_website.py).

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
market/api/          JSON API для Mini App и сайта
market/management/   команды: бот, воркеры, демо-данные, рассылка
market/tests/        тесты бэкенда
miniapp/             Mini App: React + Vite + TypeScript, тесты vitest рядом с кодом;
                     e2e/ — браузерные сценарии Playwright
scripts/             проверка жизненного цикла рынка, повтора покупки и демо новостей
config/              настройки Django; экономика — в config/settings.py
deploy/              выкатка на сервер, systemd-юниты, Caddy, бэкапы
docs/                спека, макеты, API, эксплуатация
sources/, abmock/    первая версия: GitHub-источник и заглушка A/B
```
