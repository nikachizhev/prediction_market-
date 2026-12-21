# Эксплуатация

Прод, выкатка и откат, бэкапы, типовые сбои, CI, рассылка, дашборды и очередь бота.

## Прод: свой сервер

С 17.12.2026 прод работает на своём сервере `2.56.179.137` (Ubuntu 26.04): `https://2-56-179-137.sslip.io`, Mini App — `/app/`, бот — [@PredictsMarketBot](https://t.me/PredictsMarketBot). На сервер заходят по SSH-ключу. Сертификат Let's Encrypt выпускает и продлевает Caddy.

| Компонент | Юнит systemd | Что делает |
| --- | --- | --- |
| Caddy | `caddy` | HTTPS, раздаёт `/static/`, остальное проксирует в gunicorn ([deploy/Caddyfile](../deploy/Caddyfile)) |
| Веб и API | `pm-web` | gunicorn, 3 процесса, `127.0.0.1:8000`: Mini App `/app/`, API `/api/`, админка |
| Бот | `pm-bot` | `run_telegram_bot`, long polling |
| Очередь бота | `pm-bot-jobs` | `run_bot_jobs`: графики и сообщения участникам об итоге |
| Воркер | `pm-worker` | `run_worker` раз в минуту: закрывает приём прогнозов, спрашивает создателей об итоге, ведёт окно спора, выплачивает, рассылает уведомления |
| Премодерация | `pm-premoderation` | `run_premoderation`: проверка новых рынков моделью, черновики ленты, ежедневная сводка команде |
| Бот модерации | `pm-moderation-bot` | Жалобы и споры для команды; стартует, только если заданы `MODERATION_BOT_TOKEN` и `MODERATION_ADMIN_IDS` |
| PostgreSQL 17 | `pm-db` | Docker (`compose.yaml`), `127.0.0.1:5432`, том `prediction_market_postgres_data` |
| Бэкап | `pm-backup.timer` | Каждый день в 03:30 МСК — дамп базы и архив `media/` |

Файлы юнитов — [deploy/systemd/](../deploy/systemd). Секреты — только в `/opt/prediction_market/app/.env` на сервере (права 600, владелец `pm`), не в репозитории.

### Выкатка и откат

Выкатывают с машины разработчика (Linux, macOS или WSL):

```bash
bash deploy/deploy-server.sh main          # выкатить main
bash deploy/deploy-server.sh defense-v1    # выкатить тег; так же делается откат на прошлую версию
```

[deploy/deploy-server.sh](../deploy/deploy-server.sh) берёт закоммиченный `ref` через `git archive`, собирает `miniapp/dist`, копирует код `rsync` в `/opt/prediction_market/app` (не трогая `.env`, `media/` и `staticfiles/`), записывает коммит в `REVISION` и запускает на сервере [deploy/server-apply.sh](../deploy/server-apply.sh): пакеты, venv на системном Python 3.14, дамп базы `predeploy-*.dump`, `migrate`, `collectstatic`, перезапуск юнитов и `setup_bot`. Незакоммиченные изменения не выкатываются. Повторный запуск безопасен.

Откат кода не откатывает миграции. Если новая версия меняла схему или данные, вернуть их можно только из дампа `predeploy-*.dump`, сделанного перед её выкаткой.

Проверка после выкатки:

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://2-56-179-137.sslip.io/app/     # 200
curl -s -o /dev/null -w '%{http_code}\n' https://2-56-179-137.sslip.io/api/me   # 401: запрос без подписи Telegram
ssh root@2.56.179.137 cat /opt/prediction_market/app/REVISION                   # какой коммит на сервере
```

Логи: `journalctl -u pm-web -u pm-bot -u pm-bot-jobs -u pm-worker -u pm-premoderation -f`. Перезапуск без выкатки: `systemctl restart pm-web pm-worker pm-bot pm-bot-jobs pm-premoderation`.

**Бот один на токен.** Боевой бот опрашивается только сервером. Локальный `run_telegram_bot` с его токеном получит от Telegram «Conflict» и будет мешать проду, а локальный `setup_bot` перепишет кнопку меню у всех пользователей на локальный `SITE_URL`. Для разработки нужен отдельный тестовый бот ([development.md](development.md)).

### Что проверяется перед выкаткой

`deploy-server.sh` первым делом вызывает `deploy/check-deploy.sh` и останавливается, если выкатываемая версия:

- не содержит всего из `origin/main` — подтяни и влей (`git pull origin main`), разреши конфликты, прогони тесты;
- сама не запушена в `origin/main` — иначе следующая выкатка из `origin` её откатит (так случилось 21.12.2026);
- не содержит коммит, который сейчас на сервере (`REVISION`), или патч, доложенный поверх вручную (строки `+ <коммит> <тема>` в `REVISION`), — выкатка откатила бы работающее. Доложил патч руками — допиши такую строку и влей его в `main` как можно скорее.

`DEPLOY_FORCE=1 bash deploy/deploy-server.sh <ref>` — намеренный откат, с предупреждением команде. Не откатывайся на версию старше уже применённых миграций: например, после колонки NOT NULL без значения в базе (`Trade.friends_counted`) старый код не сможет записать сделку.

### Бэкапы и восстановление

У старого VPS бэкапов не было, и при переезде 17.12.2026 его база пропала. С этого дня:

- `pm-backup.timer` каждый день в 03:30 МСК запускает [deploy/backup.sh](../deploy/backup.sh): `pg_dump -Fc` базы (дамп проверяется `pg_restore --list`) и `tar.gz` папки `media/` в `/var/backups/prediction_market`. Хранятся последние 14 копий. Перед каждой выкаткой — отдельный `predeploy-*.dump`, последние 5.
- Копия вне сервера: `bash deploy/pull-backups.sh` докачивает новые файлы в `~/prediction_market-backups`. Автоматически — пользовательский таймер `bash deploy/install-backup-pull.sh` (Linux): после входа и каждые 6 часов, уведомление, если свежей копии нет больше 48 часов.
- Проверить бэкапы: `ssh root@2.56.179.137 'systemctl list-timers pm-backup.timer --no-pager; ls -lt /var/backups/prediction_market | head'`. Бэкап вручную: `ssh root@2.56.179.137 systemctl start pm-backup.service`.

Проверить дамп без риска — восстановить его в отдельную базу и сверить число строк:

```bash
cd /opt/prediction_market/app
docker compose -p prediction_market exec -T db sh -c 'createdb -U "$POSTGRES_USER" restore_check'
docker compose -p prediction_market exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d restore_check --no-owner' < /var/backups/prediction_market/db-<дата>.dump
docker compose -p prediction_market exec -T db sh -c 'psql -U "$POSTGRES_USER" -d restore_check -c "select count(*) from market_trader"'
docker compose -p prediction_market exec -T db sh -c 'dropdb -U "$POSTGRES_USER" restore_check'
```

Восстановление рабочей базы затирает текущие данные. Сначала сделайте свежий бэкап, затем на сервере:

```bash
cd /opt/prediction_market/app
systemctl stop pm-web pm-worker pm-bot pm-bot-jobs pm-premoderation pm-moderation-bot
docker compose -p prediction_market exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < /var/backups/prediction_market/db-<дата>.dump
tar -xzf /var/backups/prediction_market/media-<дата>.tar.gz -C /opt/prediction_market && chown -R pm:pm /opt/prediction_market/media
bash deploy/server-apply.sh 2-56-179-137.sslip.io
```

### Типовые сбои

| Что видно | Где смотреть | Что делать |
| --- | --- | --- |
| `/app/` отвечает 502 | `journalctl -u pm-web -n 50 --no-pager` | Исправить причину из лога, `systemctl restart pm-web`. Данные не теряются: состояние только в PostgreSQL |
| Бот не отвечает | `journalctl -u pm-bot -n 50 --no-pager` | «Conflict» — где-то ещё запущен бот с тем же токеном, остановить его. Иначе `systemctl restart pm-bot` |
| Не приходят графики и сообщения об итоге | Состояние `BotJob` (см. «Задержки Telegram и очередь бота» ниже) | Задачи ждут в базе: `systemctl restart pm-bot-jobs`, они уйдут сами |
| Рынки не закрываются, нет выплат | `journalctl -u pm-worker -n 50 --no-pager` | `systemctl restart pm-worker`: следующий проход доделает пропущенное, повтор выплат исключён |
| Новые рынки ленты висят «на проверке» | `journalctl -u pm-premoderation -n 50 --no-pager` | Нет ключа модели или она недоступна: рынки ждут модератора и сами не публикуются. Решить в боте модерации или админке |
| Ошибка после выкатки | `REVISION`, логи юнитов | Откат: `bash deploy/deploy-server.sh <прошлый тег или коммит>`; если менялась схема — восстановление из `predeploy-*.dump` |

## CI в GitLab

Проверки запускаются в GitLab Т‑Образования: `https://gitlab.t-education.com/spbu-mkn/guess`, ветка `main`. GitLab открывается только из сети Т‑Образования (или через VPN). Выкладки на сервер в пайплайне нет — выкатка описана выше.

```bash
git remote add spirit https://gitlab.t-education.com/spbu-mkn/guess.git   # один раз
git push spirit main
```

Пайплайн описан в `.gitlab-ci.yml` и запускается на `main`, в merge request и кнопкой **Build → Pipelines → Run pipeline**. Он собирает Mini App (`npm ci`, vitest, `npm run build`), проверяет бэкенд (`manage.py check`, отсутствие несозданных миграций, pytest на SQLite и на PostgreSQL 17) и выполняет `collectstatic`. Готовые `miniapp/dist/` и `staticfiles/` сохраняются как artifacts задач `miniapp:build` и `backend:static`. Секреты пайплайну не нужны.

Те же проверки локально (Windows — `.\.venv\Scripts\python.exe` вместо `.venv/bin/python`):

```bash
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run --settings=config.test_settings
.venv/bin/python -m pytest --ds=config.test_settings -q
cd miniapp
npm ci
npm test -- --run
npm run build
cd ..
```

Если пайплайн висит в `pending`, у проекта нет подходящего раннера: **Settings → CI/CD → Runners** — нужен включённый instance- или group-раннер в статусе online с исполнителем docker.

## Рассылка по базе

Одно сообщение всем, у кого есть бот (спека E12.6). Запускать **только по явной просьбе** владельца проекта, с заранее утверждённым текстом, после проверки фаз 3d и 3e в настоящем Telegram (T33) и когда в ленте не меньше 10 открытых рынков.

Сообщения встают в очередь бота и уходят с воркером (`pm-worker`): тихие часы 23:00–09:00 и лимит 5 сообщений в день соблюдаются, тихий режим и кнопка «Не присылать» исключают человека. Не больше 20 сообщений в секунду; кто заблокировал бота, второй раз не получит. Имя рассылки — латиница, цифры и дефис; повтор с тем же именем никому не пишет дважды, новое имя — новая рассылка. `--market <id>` ведёт кнопку в открытый рынок общей ленты, без него — в ленту.

На сервере (в Windows локально — `.\.venv\Scripts\python.exe manage.py broadcast ...`):

```bash
cd /opt/prediction_market/app
# 1. Пробный запуск: только печатает, скольким уйдёт
sudo -u pm /opt/prediction_market/venv/bin/python manage.py broadcast --name back-1 --text-file /tmp/back-1.txt --market 42 --dry-run
# 2. Себе, чтобы посмотреть текст и кнопки в Telegram (придёт с ближайшим проходом воркера)
sudo -u pm /opt/prediction_market/venv/bin/python manage.py broadcast --name back-1 --text-file /tmp/back-1.txt --market 42 --only <ваш Telegram ID>
# 3. Настоящая рассылка
sudo -u pm /opt/prediction_market/venv/bin/python manage.py broadcast --name back-1 --text-file /tmp/back-1.txt --market 42
```

Сколько отправлено, отказалось и вернулось — события `broadcast_queued`, `broadcast_sent`, `broadcast_optout`, `broadcast_open`.

## Кружок в канал

Telegram снимает кружки только с камеры, готовое видео кружком публикует бот (`sendVideoNote`). Бот должен быть админом канала с правом публиковать сообщения. Видео — квадратный MP4 (H.264), до 60 секунд; образец — `docs/promo/channel/circle.mp4` (собирает `docs/promo/channel/make_assets.py`).

```bash
scp docs/promo/channel/circle.mp4 root@2.56.179.137:/tmp/circle.mp4
ssh root@2.56.179.137 'chmod 644 /tmp/circle.mp4 && cd /opt/prediction_market/app && sudo -u pm /opt/prediction_market/venv/bin/python manage.py send_video_note --chat @имя_канала --file /tmp/circle.mp4 --duration 8 --dry-run'
```

Без `--dry-run` — публикация; `--silent` — без уведомления подписчикам.

## Пак эмодзи из папки

Бот сам создаёт пак кастомных эмодзи (`createNewStickerSet`) из папки PNG/WEBP — не нужно загружать по одной в @Stickers. Картинки берутся по порядку имён и подгоняются под 100×100; эмодзи для каждой — из файла со строками `01_orb.png — 🔮` (`--map`). Пак называется `<имя>_by_PredictsMarketBot`, владелец (`--owner`, его Telegram ID) должен хотя бы раз написать боту. Образцы — `docs/promo/channel/emoji/` и `mosaic/` (собирает `make_assets.py`).

```bash
scp -r docs/promo/channel/emoji root@2.56.179.137:/tmp/emoji
ssh root@2.56.179.137 'chmod -R a+rX /tmp/emoji && cd /opt/prediction_market/app && sudo -u pm /opt/prediction_market/venv/bin/python manage.py emoji_pack --owner <ваш Telegram ID> --name chutye --title "Чутьё" --dir /tmp/emoji --map /tmp/emoji/README.txt --pixel --dry-run'
```

Без `--dry-run` — создание; `--add` — дописать картинки в уже созданный пак. Плитки мозаики — то же с `--dir /tmp/mosaic` и своим `--name`.

## Живой стикерпак рынков

Бот держит пак `chutye_markets_by_PredictsMarketBot`: стикер на каждый открытый рынок общей ленты (до 40 самых людных) — вопрос, шанс ДА, недельный график. Шаг в `run_premoderation` раз в 20 минут перерисовывает стикер при сдвиге цены на 1 п.п. (или раз в сутки), добавляет новые рынки, закрытым на сутки ставит «ИТОГ», отменённые убирает; не больше 6 изменений за раз. Отправленный стикер — снимок своего момента, обновляется сам пак. Включается в `.env` сервера:

```
MARKET_STICKERS_ENABLED=1
MARKET_STICKERS_OWNER=<Telegram ID владельца, писавшего боту>
```

Вручную: `manage.py market_stickers --dry-run` — план, `--preview /tmp/s` — нарисовать карточки, без флагов — один проход сейчас (`--limit 40` — всё разом). Ссылка на пак: `https://t.me/addstickers/chutye_markets_by_PredictsMarketBot`.

## Дашборд в Metabase

Дашборд для команды (спека, E7) — [Metabase](https://www.metabase.com) в Docker. Он читает только схему `analytics`: представления без имён, псевдонимов, username, Telegram ID и фото. Схему создаёт миграция (только в PostgreSQL), роль `metabase_ro` может читать её и больше ничего.

1. В `.env` задайте `METABASE_DB_PASSWORD` (любой длинный пароль) и при желании `METABASE_PORT`.
2. Запустите базу и Metabase, примените миграции и создайте роль:

```powershell
docker compose --profile metabase up -d
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_metabase_role
```

   `setup_metabase_role` можно запускать повторно: он обновляет пароль и права. Запустите его снова после миграций, которые добавляют представления.
3. Откройте `http://127.0.0.1:3000` (или ваш `METABASE_PORT`), создайте администратора и добавьте базу: тип PostgreSQL, хост `db`, порт `5432`, имя базы — `POSTGRES_DB` из `.env`, пользователь `metabase_ro`, пароль — `METABASE_DB_PASSWORD`. В настройках подключения ограничьте схемы схемой `analytics`.

Без `--profile metabase` команда `docker compose up -d --wait` по-прежнему запускает только PostgreSQL. Данные Metabase (вопросы, дашборды) лежат в томе `metabase_data`.

| Дашборд | Представления `analytics` |
| --- | --- |
| Аудитория: DAU / WAU / MAU, удержание 1/7/30 дней | `active_users`, `retention` (когорты по дню регистрации), `activity`, `signups` |
| Воронка: открыл → первый прогноз → вернулся на следующий день → создал рынок, отдельно для пришедших по приглашению | `funnel` (колонка `referred`), `funnel_users` — для фильтра по дате регистрации |
| Экономика: монеты появились и сгорели за день, всего монет, доля балансов меньше 100 | `economy_daily` |
| Рынки: создано / разрешено / отменено / оспорено, часы от даты итога до разрешения | `markets_daily`, `market_resolution_delays` |
| Свои графики | `traders`, `markets`, `trades`, `ledger`, `events`, `disputes` |

Дни считаются по Москве. «Сгорело» — то, что ушло из оборота на завершённых в этот день рынках: половина комиссии, потерянная подписка создателя, проигранные споры.

На сервере Metabase не запускается сам (`pm-db` поднимает только базу). Чтобы включить, добавьте `METABASE_DB_PASSWORD` в `/opt/prediction_market/app/.env` и выполните `cd /opt/prediction_market/app && docker compose -p prediction_market --profile metabase up -d`, затем `sudo -u pm /opt/prediction_market/venv/bin/python manage.py setup_metabase_role`. Порт открыт только на `127.0.0.1`, поэтому заходите через SSH-туннель: `ssh -L 3000:127.0.0.1:3000 root@<ip>` и `http://127.0.0.1:3000`.

## Локальный Prometheus + Grafana

Изолированный стек с демоданными и готовым дашбордом: [запуск и определения метрик](observability.md).

```bash
docker compose -f compose.observability.yaml up -d --build
```

Grafana: [бизнес](http://localhost:13000/d/prediction-market) · [техника](http://localhost:13000/d/prediction-market-technical). Вход: `admin` / `local-observability`.

Развёртывание мониторинга на VPS с systemd: [серверная инструкция](observability-server.md).

## Задержки Telegram и очередь бота

Основной транспорт Telegram использует IPv4: на VPS IPv6-подключения периодически
зависают до TCP-таймаута. HTTPS по-прежнему проверяет сертификат и имя хоста.
Соединения переиспользуются; connect timeout — до 3 с на IPv4-адрес (без времени DNS), read timeout — отдельно
(40 с для обычных вызовов/long polling, 60 с для загрузки). Транспорт Telegram
не использует proxy/netrc из окружения; другие HTTP-клиенты не меняются.

`run_telegram_bot` принимает команды. Графики и уведомления участникам об указанном
итоге записываются в `BotJob`; отдельный `run_bot_jobs` обрабатывает их без минутной
паузы `run_worker` (проверка пустой очереди раз в секунду). Подтверждение кнопки
в диалоге итога отправляется до выполнения операции. Сообщения об ошибках шага
теперь приходят в чат; лишние краткие подтверждения успешных шагов убраны.

После миграции `0033_botjob` нужны **оба** процесса: poller и `run_bot_jobs`.
`deploy/server-apply.sh` устанавливает, включает и перезапускает `pm-bot-jobs` при наличии
основного токена. Это не второй poller, конфликтов `getUpdates` он не создаёт.
Для локального запуска: `python manage.py run_bot_jobs`; для одного прохода:
`python manage.py run_bot_jobs --once`. Без worker задачи сохраняются, но не отправляются.

Каждый получатель имеет отдельную задачу; повтор подтверждения не создаёт дублей.
Неуспешные задачи повторяются через 5/30 секунд, максимум три попытки. Аренда задачи
на 15 минут восстанавливает работу после падения процесса; второй worker не забирает
живую аренду. Проверяются текущая привязка Telegram и доступ к рынку перед отправкой.
Пользовательские настройки обычных уведомлений, лимиты и тихие часы остаются в прежней
очереди `BotMessage`, на явно запрошенные графики и доказательства итога не распространяются.
Telegram не поддерживает идемпотентную отправку: при потере ответа после принятого
сообщения либо падении между отправкой и записью результата возможен дубль.

Диагностика: `journalctl -u pm-bot -u pm-bot-jobs -n 100 --no-pager`.
Состояния очереди: `python manage.py shell -c "from market.models import BotJob; from django.db.models import Count; print(list(BotJob.objects.values('status').annotate(count=Count('id'))))"`.
Задачи `failed` сохраняются для расследования; автоматические повторы исчерпаны.
Перед откатом на код без очереди остановите poller и дождитесь завершения очереди;
не откатывайте миграцию с неотправленными задачами.
