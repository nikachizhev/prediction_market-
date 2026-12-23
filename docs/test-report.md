# Отчёт о проверках «Чутья» · defence_v2

**23 декабря 2026 года прошли все 9 задач [GitHub Actions № 41](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027).** В Chromium участник вошёл на сайт и купил акции. Для обоих исходов тест подтвердил правильный баланс и защиту от повторной выплаты.

## Версия и доказательства

| Что сверить | Значение |
| --- | --- |
| Версия для защиты | [`defence_v2`](https://github.com/nikachizhev/prediction_market-/tree/defence_v2) → `31067c3cb4275593f84b29ee8c0983e15decca7e` |
| Коммит, на котором запустился CI | [`618888a`](https://github.com/nikachizhev/prediction_market-/commit/618888a2b03fc4635644e5b2cc666ce144fa41d3) в `main` после слияния PR № 65 |
| Содержимое обеих версий | Одинаковый идентификатор дерева Git `8f5e96958e35155adc09f67c34f1e6b3c36f2e73`. Все отслеживаемые файлы совпадают. |
| Среда | Linux, Python 3.12, PostgreSQL 17, Node.js 24, Chromium. [Конфигурация запуска](https://github.com/nikachizhev/prediction_market-/blob/618888a/.github/workflows/ci.yml) |

## Результаты CI

Ссылки в первом столбце открывают журналы задач. Отчёты доступны в разделе Artifacts на странице запуска, пока действует срок их хранения.

| Задача | Результат | Артефакты |
| --- | --- | --- |
| [Django и PostgreSQL](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618385932) | 1 692 теста прошли, 2 пропущены, 1 предупреждение. Проверка миграций не обнаружила изменений моделей без миграции. | `backend-tests` |
| [Сборка Mini App и Vitest](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618385724) | 449 тестов в 27 файлах прошли. Проверка типов и сборка выполнены. | `miniapp-tests`, `miniapp-dist` |
| [Playwright](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618764445) | Прошли 22 браузерных теста. | `playwright-results` |
| [Жизненный цикл рынка](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618764354) | Прошли 2 сценария, с выигрышем и проигрышем. | `market-lifecycle` |
| [Поиск секретов](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618385411) | Пройден | `secrets-report` |
| [Bandit](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618385997) | Пройден | `bandit-report` |
| [Зависимости Python](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618385828) | Проверка пройдена | `python-audit-report` |
| [Зависимости Node.js](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618386082) | Проверка пройдена | `npm-audit-report` |
| [Настройки Django для развёртывания](https://github.com/nikachizhev/prediction_market-/actions/runs/51342880027/job/158618385987) | Проверка пройдена | `django-security-report` |

Предупреждение pytest — `IncompleteFieldDefinitionWarning` в `pydantic_settings` для поля `lifespan`. Причины двух пропусков в кратком выводе pytest не указаны. Для их просмотра при повторном запуске добавьте флаг `-rs`.

Покрытие бэкенда и совместное покрытие Vitest и Playwright опубликованы в Summary запуска. Показатель 27,08% строк в журнале Vitest относится только к модульным тестам фронтенда.

## Сценарии для защиты

### От создания рынка до выплаты

[Сценарий Django и Chromium](../scripts/browser_lifecycle.py) использует два аккаунта. Создатель публикует вопрос через API. Участник входит через браузер и покупает «Да». Тест закрывает торги и предлагает итог через сервисный слой Django. Время переводится за конец окна спора.

| Условие | Что проверили | Результат |
| --- | --- | --- |
| Итог «Да» | Баланс вырос на стоимость выигравших акций с округлением вниз до сотых. В журнале ровно одна выплата. | Подтверждено |
| Итог «Нет» | Баланс после покупки остался прежним. Записей о выплате нет. | Подтверждено |
| Повторное завершение при любом исходе | Второй вызов завершения вернул ошибку. Баланс в ответе `/api/me` совпал с балансом в БД. | Подтверждено |

### Доступ и корректность

| Сценарий | Проверяемое поведение | Тесты |
| --- | --- | --- |
| Отзыв права на файл | Сотрудник с правом `view_question` получает тестовое доказательство и заголовок `private, no-store`. После отзыва права тот же запрос в той же сессии возвращает 403. | [Матрица доступа](../market/tests/test_access_matrix.py#L96-L110) |
| Конкурирующие покупки | Повтор одного ключа не дублирует сделку. Разные ключи позволяют провести две покупки. | [Блокировки PostgreSQL](../market/tests/test_purchase_concurrency.py), [повтор запроса](../market/tests/test_purchase_safety.py) |
| Регистрация и привязка | Регистрация без почты, сохранение баланса, отказ при повторном вводе кода, истечении срока и попытке связать два профиля. | [Веб-аккаунты](../market/tests/test_web_accounts.py) |
| Сессия сайта | Запрос из браузера требует авторизации и CSRF. Клиент сохраняет режим сайта на `/web`, `/web/` и странице рынка. | [Django](../market/tests/test_website.py), [клиент](../miniapp/src/api.test.ts) |
| Доступ через Telegram | Сервер проверяет подпись и возраст данных запуска Mini App. | [Авторизация Mini App](../market/tests/test_miniapp_auth.py) |

## Как повторить

После [настройки окружения](../README.md#попробовать) в чистом клоне получите тег и сравните его с конкретным коммитом CI. При совпадении файлов `git diff` ничего не выводит и возвращает код 0.

```bash
git fetch origin --tags
git diff --exit-code defence_v2 618888a2b03fc4635644e5b2cc666ce144fa41d3
git switch --detach defence_v2
```

Запустите [проверки из README](../README.md#проверки). Для быстрой демонстрации границы доступа и расчёта выполните команды из корня проекта после запуска PostgreSQL, сборки Mini App и установки Playwright с Chromium.

```bash
.venv/bin/python -m pytest --ds=config.postgres_test_settings -v market/tests/test_access_matrix.py::test_view_permission_allows_reading_proof_only
.venv/bin/python -m pytest --ds=config.postgres_test_settings -v scripts/browser_lifecycle.py
```

## Границы проверки

- [Видеообзор](../README.md#демо) показывает интерфейс, создание рынка, ставку и рейтинги. SHA записи не подтверждён. Расчёт проверен отдельно в CI.
- Telegram и внешние модели в тестовых сценариях подменяются. Доставка кода реальным ботом и работа на телефоне требуют отдельного прогона.
- Проверка файла выполняется в Django с временным хранилищем. Доступ через публичный адрес стенда после развёртывания проверяется отдельно.
- Для подтверждения выкатки нужно сверить серверный `REVISION` с версией релиза и приложить результаты проверок после запуска. Практический откат и восстановление из резервной копии для этой версии не подтверждены. [Инструкция по эксплуатации](operations.md#выкатка-и-откат).
- Тесты одновременных сделок не измеряют пропускную способность под массовой нагрузкой.

## Предыдущая версия

[Отчёт для defense-v1](https://github.com/nikachizhev/prediction_market-/blob/bf86980/docs/test-report.md) содержит 17 сценариев, включая ручной запуск, контрольный эксперимент без защиты от повторной покупки и проверку старой выкатки. Эти результаты относятся к предыдущей версии.
