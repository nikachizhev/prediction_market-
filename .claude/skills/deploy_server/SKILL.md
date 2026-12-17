---
name: deploy_server
description: Выкатить main (или другую ветку) на наш собственный сервер 2.56.179.137 (https://2-56-179-137.sslip.io) скриптом deploy/deploy-server.sh — проверки, сборка Mini App, копирование кода, миграции, перезапуск веба, воркеров и бота, проверка после. Использовать, когда пользователь просит задеплоить или выкатить «на сервер», «на свой сервер», «в прод», обновить бота или Mini App на сервере. Не для GitLab (это скилл deploy) и не для старого VPS 91.108.241.25.
---

# Выкатка на свой сервер

Сервер — `root@2.56.179.137`, вход по SSH-ключу. Адрес — `https://2-56-179-137.sslip.io` (сертификат Let's Encrypt выпускает и продлевает Caddy). Вызов `/deploy_server` — это и есть явная просьба пользователя выкатить на этот сервер и выполнить на нём команды по SSH.

Как устроено:
- `deploy/deploy-server.sh [ref]` — запускается **локально** (Linux/WSL): берёт закоммиченный `ref` (по умолчанию `main`) через `git archive`, собирает `miniapp/dist`, копирует код `rsync --delete` в `/opt/prediction_market/app` (не трогая `.env`, `media/`, `staticfiles/`), пишет `REVISION` и запускает на сервере `deploy/server-apply.sh`.
- `deploy/server-apply.sh <host>` — на сервере от root: пакеты (docker, caddy, ffmpeg…), пользователь `pm`, `.env` при первом запуске, Caddyfile, юниты `deploy/systemd/pm-*.service`, venv на системном Python 3.14, `migrate`, `collectstatic`, перезапуск сервисов, `setup_bot`, короткий статус. Повторный запуск безопасен.
- PostgreSQL 17 — в Docker (`pm-db`, `compose.yaml`, порт 127.0.0.1:5432), данные в docker-томе `prediction_market_postgres_data`.
- Секреты — только в `/opt/prediction_market/app/.env` на сервере (права 600, владелец `pm`). В репозиторий и в чат их не выводить.

Незакоммиченные изменения скрипт **не** выкатывает — только коммит `ref`.

## 1. Проверки перед выкаткой

- Ветка для выкатки — `main` (другую — только если пользователь назвал). `git status` чистый, иначе спроси, коммитить ли.
- Подтяни, что влила команда: `git fetch origin`; если в `origin/main` есть новое, чего нет в `main`, — покажи и спроси, вливать ли (история `origin/main` могла быть переписана — не мержи вслепую).
- Проверки, как в CI:
  ```bash
  .venv/bin/python manage.py check
  .venv/bin/python manage.py makemigrations --check --dry-run --settings=config.test_settings
  .venv/bin/python -m pytest --ds=config.test_settings -q
  ```
  Если менялся `miniapp/` — ещё `(cd miniapp && npm test -- --run)`. Красное — остановись и скажи.
- Есть ли новые миграции: `git diff --stat $(ssh root@2.56.179.137 cut -d' ' -f1 /opt/prediction_market/app/REVISION) main -- '*/migrations/*'`. Перед `migrate` скрипт сам делает дамп `predeploy-*.dump`; если миграции удаляют или переделывают данные — скажи об этом пользователю и назови этот дамп в отчёте.

## 2. Выкатка

```bash
bash deploy/deploy-server.sh main
```

Идёт пару минут (`npm ci`, `pip install`). Запускай с таймаутом ≥ 10 минут. В конце скрипт печатает статус юнитов (все должны быть `active`), `Revision`, локальный и публичный код ответа `/app/` (ждём 200).

Сменился адрес сервера — `DEPLOY_SERVER=root@<ip> DEPLOY_HOST=<имя> bash deploy/deploy-server.sh main`; новый `.env` создастся сам, `SITE_URL` в старом `.env` поправь руками.

## 3. Проверка после

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://2-56-179-137.sslip.io/app/
ssh root@2.56.179.137 'journalctl -u pm-web -u pm-bot -u pm-bot-jobs -u pm-worker -u pm-premoderation --since "-5min" -p warning --no-pager -o cat | tail -30'
```

- Юнит не `active` — `journalctl -u <юнит> -n 50 --no-pager` и чини; не оставляй бота лежать.
- Бот: `setup_bot` в конце выкатки переставляет кнопку меню на этот сервер — это нормально. Боевой бот @PredictsMarketBot опрашивается только отсюда; **не** запускай с этим токеном `run_telegram_bot` локально (будет Conflict) и не запускай локально `setup_bot`.
- Сам написать боту от имени пользователя ты не можешь — попроси пользователя открыть Mini App и сделать ставку, если менялись деньги или вход.

## 4. Обслуживание (по просьбе)

- Поменять секрет: правка `/opt/prediction_market/app/.env` на сервере, затем `ssh root@2.56.179.137 'bash /opt/prediction_market/app/deploy/server-apply.sh 2-56-179-137.sslip.io'`. Бот модерации (`pm-moderation-bot`) стартует, только когда заданы `MODERATION_BOT_TOKEN` и `MODERATION_ADMIN_IDS`.
- Логи: `journalctl -u pm-<имя> -f`. Перезапуск без выкатки: `systemctl restart pm-web pm-worker pm-bot pm-bot-jobs pm-premoderation`.

## 5. Бэкапы

Бэкапа старого VPS не было, и его данные пропали вместе с сервером — поэтому бэкапы не отключать.

- `pm-backup.timer` каждый день в 03:30 МСК запускает `deploy/backup.sh`: `pg_dump -Fc` базы (проверяется `pg_restore --list`) и `tar.gz` папки `media/` в `/var/backups/prediction_market` (root, 700), хранятся последние 14 штук. Перед каждой выкаткой — `predeploy-*.dump`, последние 5.
- Проверить: `ssh root@2.56.179.137 'systemctl list-timers pm-backup.timer --no-pager; ls -lt /var/backups/prediction_market | head'`. Бэкап вручную: `ssh root@2.56.179.137 systemctl start pm-backup.service`.
- Копия вне сервера: `bash deploy/pull-backups.sh` — докачивает новые файлы в `~/prediction_market-backups` (не в репозиторий). На машине пользователя это делает сам пользовательский таймер `pm-backup-pull.timer` (ставится `bash deploy/install-backup-pull.sh`, Linux): после входа и каждые 6 часов, при неудаче — повтор через 15 минут, уведомление на рабочем столе, если свежей копии базы нет больше 48 часов. Логи: `journalctl --user -u pm-backup-pull -n 20`.
- Восстановление — **только по явной просьбе**, оно затирает текущие данные. Сначала свежий бэкап, затем на сервере:
  ```bash
  cd /opt/prediction_market/app
  systemctl stop pm-web pm-worker pm-bot pm-bot-jobs pm-premoderation pm-moderation-bot
  docker compose -p prediction_market exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < /var/backups/prediction_market/db-<дата>.dump
  tar -xzf /var/backups/prediction_market/media-<дата>.tar.gz -C /opt/prediction_market && chown -R pm:pm /opt/prediction_market/media
  bash deploy/server-apply.sh 2-56-179-137.sslip.io
  ```
  Проверить дамп без риска — восстановить в отдельную базу (`createdb restore_check`, `pg_restore -d restore_check`, `dropdb restore_check`).

## 6. Отчёт

Коротко: какой коммит теперь на сервере (`REVISION`), что вошло (`git log --oneline старый..новый`), результат проверок, статус юнитов и `/app/`, что надо сделать руками (BotFather, секреты).
