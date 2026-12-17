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
- Есть ли новые миграции: `git diff --stat $(ssh root@2.56.179.137 cut -d' ' -f1 /opt/prediction_market/app/REVISION) main -- '*/migrations/*'`. Если миграции удаляют или переделывают данные — сначала сделай бэкап (раздел 4) и скажи об этом пользователю.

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

- Бэкап базы: `ssh root@2.56.179.137 'cd /opt/prediction_market/app && docker compose -p prediction_market exec -T db pg_dump -U prediction_market -Fc prediction_market' > backup-$(date +%F).dump` — файл не коммитить.
- Поменять секрет: правка `/opt/prediction_market/app/.env` на сервере, затем `ssh root@2.56.179.137 'bash /opt/prediction_market/app/deploy/server-apply.sh 2-56-179-137.sslip.io'`. Бот модерации (`pm-moderation-bot`) стартует, только когда заданы `MODERATION_BOT_TOKEN` и `MODERATION_ADMIN_IDS`.
- Логи: `journalctl -u pm-<имя> -f`. Перезапуск без выкатки: `systemctl restart pm-web pm-worker pm-bot pm-bot-jobs pm-premoderation`.

## 5. Отчёт

Коротко: какой коммит теперь на сервере (`REVISION`), что вошло (`git log --oneline старый..новый`), результат проверок, статус юнитов и `/app/`, что надо сделать руками (BotFather, секреты).
