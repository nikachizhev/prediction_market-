---
name: deploy
description: Запушить main в GitLab Т‑Образования (remote spirit, spbu-mkn/guess) и убедиться, что пайплайн .gitlab-ci.yml зелёный. Использовать, когда пользователь просит «отправить в GitLab», запушить в spirit или запустить пайплайн. Выкатка на сервер — скилл deploy_server. Старый VPS 91.108.241.25 этим скиллом не обновляется.
---

# Выкатка в GitLab

Куда и как выкатываем — CLAUDE.md, раздел «Выкатка — через GitLab». Вызов `/deploy` — это и есть явная просьба пользователя запушить `main` в `spirit`. Команда по-прежнему вливает свои ветки в `main` через PR на GitHub (`origin`).

На старый сервер (`root@91.108.241.25`, `deploy/update.sh`, `setup_bot` по SSH) этот скилл **не ходит**. Обновить VPS — только если пользователь отдельно и явно попросит именно сервер.

## 1. Проверки перед выкаткой

- Текущая ветка — `main`, `git status` чистый (иначе — спроси, коммитить ли).
- Подтяни, что влила команда: `git fetch origin` и `git merge-base --is-ancestor origin/main main`. Если команда влила новое — `git pull --no-rebase origin main`, реши конфликты (номера миграций!).
- Проверь, не ушёл ли вперёд GitLab: `git fetch spirit` и `git merge-base --is-ancestor spirit/main main`. Если `spirit/main` не предок `main` — **не форсь**, покажи `git log --oneline main..spirit/main` и спроси пользователя.
- Те же проверки, что в CI (`.gitlab-ci.yml`):
  ```bash
  .venv/bin/python manage.py check
  .venv/bin/python manage.py makemigrations --check --dry-run --settings=config.test_settings
  .venv/bin/python -m pytest --ds=config.test_settings -q
  (cd miniapp && npm ci --no-audit --no-fund && npm test -- --run && npm run build)
  ```
  Тесты на PostgreSQL (`--ds=config.postgres_test_settings`) — если менялись блокировки, сделки или миграции и запущен `docker compose up -d --wait`. Красное — остановись и скажи.
- Есть что выкатывать: `git log --oneline spirit/main..main`.

## 2. Выкатка

```bash
git push spirit main
```

Если менялся `.gitlab-ci.yml` — перед пушем покажи пользователю diff пайплайна.

GitLab доступен только из сети Т‑Образования. Если `git fetch spirit` или `git push spirit` падает с ошибкой TLS (`gnutls_handshake() failed`) или таймаутом — не обходи, а остановись и дай пользователю команду `git push spirit main`, чтобы он запустил её у себя (через VPN или сеть вуза).

Пушить в `origin` (GitHub) этот скилл не обязан — только если пользователь попросил и туда тоже.

## 3. Проверка после

- Коммит дошёл: `git ls-remote spirit refs/heads/main` совпадает с `git rev-parse main`.
- Пайплайн — в GitLab: **Build → Pipelines**, пайплайн для этого коммита на `main`. Задачи: `miniapp:build`, `backend:check`, `backend:test-postgres`, `backend:static`. Из среды агента GitLab обычно недоступен, поэтому статус пайплайна спроси у пользователя, не выдумывай его.
- Пайплайн завис в `pending` — нет подходящего раннера: **Settings → CI/CD → Runners** (instance- или group-раннер online, исполнитель docker; если раннер берёт только задачи с тегами — теги в `default: tags` в `.gitlab-ci.yml`).
- Задача упала — попроси лог задачи и чини локально теми же командами из `.gitlab-ci.yml`.
- Artifacts (`miniapp/dist/`, `staticfiles/`) — у задач `miniapp:build` и `backend:static` или в **Build → Artifacts**.

## 4. Отчёт

Коротко: какой коммит теперь в `spirit/main`, что вошло (`git log --oneline` старый..новый), результат локальных проверок, статус пайплайна (со слов пользователя или «не проверен»), что ещё надо сделать руками.
