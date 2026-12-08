# SkuPulse — статус разработки

Спецификация v1.1. Обновлено 2026-12-08T10:02:53Z (UTC). В исходной папке был только файл спецификации. Команда `git status --short` подтвердила отсутствие Git-репозитория.

| Этап | Статус | Выполненные ID |
| --- | --- | --- |
| 1. Foundation & UI Shell | DONE | S01.1, S01.2, S01.3, S01.4, S01.5 |
| 2. Data contracts, Import & Catalog | DONE | S02.1, S02.2, S02.3, S02.4, S02.5 |
| 3. Inventory | DONE | S03.1, S03.2, S03.3, S03.4, S03.5 |
| 4. Incident Engine | DONE | S04.1, S04.2, S04.3, S04.4 |
| 5. Jira Integration | DONE | S05.1, S05.2, S05.3, S05.4, S05.5 |
| 6. AI Intelligence & Digest | DONE | S06.1, S06.2, S06.3, S06.4, S06.5 |
| 7. Sales, Ads & Finance | DONE | S07.1, S07.2, S07.3, S07.4 |
| 8. Pricing, Fees & Compliance | DONE | S08.1, S08.2, S08.3, S08.4 |
| 9. Simulator & UX | DONE | S09.1, S09.2, S09.3, S09.4 |
| 10. R1 Hardening & Portfolio | DONE | S10.1, S10.2, S10.3, S10.4, S10.5 |
| 11. Shopify live | BLOCKED | — |
| 12. Amazon live | BLOCKED | — |

## Проверка спецификации

**PASS.** `SkuPulse_AI_SPEC_v1.1.md` переименован в `SPEC.md`. SHA-256 оригинала и итогового файла совпадает:

`7D2A0E7E485B76A3F002EDB1E81B532601646372FFC91A205692C044EE61A2C0`

Разбор неоднозначностей импорта, ETA, повторов и ручного закрытия инцидентов зафиксирован в [docs/spec-review.md](docs/spec-review.md). Для этапа 1 применён порядок §18. Тесты проверяют часы, даты и границы DST. DATA_STALE в рабочем пайплайне и восстановление lease проверяются на этапе 3.

## Приёмка этапа 1

| Команда или проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint` | PASS | Ruff check и format, ESLint, актуальность OpenAPI |
| `make test-unit` | PASS | 41 тест Python, включая 07:59/08:00 UTC, DST и раздельный ход бизнес- и технических часов |
| `make frontend-check` | PASS | Сверка TypeScript с OpenAPI, typecheck, 3 теста Vitest/React Testing Library и сборка Vite |
| `make test-integration` | PASS | 4 теста на PostgreSQL 16 в отдельных тестовых БД. Fresh upgrade и повтор миграции, сверка Alembic с ORM, 503 до миграции, 200 после неё, 401 без входа, изоляция workspace, истечение и отзыв сессии, ошибки Origin/CSRF, cookie HttpOnly/SameSite/TTL и Secure для HTTP/HTTPS согласно APP_BASE_URL |
| `docker compose config --quiet`; `docker compose -f compose.test.yaml config --quiet` | PASS | Проверены обе конфигурации |
| `make e2e` | PASS | Два чистых `docker compose up --build --wait` с отдельными томами, в demo и local. Оба health endpoints ответили 200, web опубликован на loopback. 2 теста Playwright в Microsoft Edge. Проверены 360 px, демовход и Refresh, отклонение неверного пароля, локальные вход и выход, отсутствие тестовых секретов в JS и запрет встраивания страницы. Повтор миграции и рестарт сохранили единственный workspace, изменённый demo clock и текущую демосессию |
| `make check-stage-1` | PASS | Итоговый совокупный прогон завершился с кодом 0, 50 тестов |
| GitHub Actions, удалённый запуск | SKIP | Workflow добавлен. Его проверки выполнены локально через `make check-stage-1`. Публикация Git для этого этапа не выполнялась |

Среда проверки: Windows, Docker Desktop 4.97, Docker Engine 29.9.2, Compose 5.6.1, GNU Make 4.3 через WSL, Python 3.12.12, Node 24.18.0. Первое создание тестовой сети завершилось ошибкой исчерпания стандартного пула Docker. Итоговый прогон использовал `SKU_STAGE1_NETWORK_POOL=10.231.235.0/24` только для изолированных проектов приёмки. Существующие сети и настройки Docker сохранены. Тестовые проекты и тома удалены после проверки.

## Реализация и файлы

| ID | Изменения |
| --- | --- |
| S01.1 | `SPEC.md`, `AGENTS.md`, `DEVELOPMENT_STATUS.md`, `.gitignore`, `.env.example`, `backend/pyproject.toml`, `backend/requirements.lock`, `frontend/package.json`, `frontend/package-lock.json`, `docs/adr/001-foundation.md` |
| S01.2 | `backend/app/config.py`, `db.py`, `main.py`, `logging.py`, `bootstrap.py`, `workspaces.py`, `app/domain/clock.py`, `app/jobs/worker.py`, `app/models/foundation.py`, `app/api/system.py`, `app/api/errors.py`, `backend/alembic.ini` и миграция `backend/migrations/versions/0001_foundation.py` для `workspaces` и `sessions` |
| S01.3 | `compose.yaml`, Dockerfile для backend и frontend, `frontend/nginx.conf`, React shell Workspace в `frontend/src/`, `docs/architecture.md` |
| S01.4 | `backend/app/api/auth.py` и `dependencies.py`, `backend/app/workspaces.py`, сценарии проверки в `backend/tests/integration/` |
| S01.5 | `frontend/src/api/`, виджеты состояния, `frontend/tests/`, `backend/tests/`, `compose.test.yaml`, `scripts/check_stage1.py`, `Makefile`, `.github/workflows/ci.yml`, `README.md`, генератор и контракт `docs/openapi.json` |

Открытые дефекты этапа 1 — отсутствуют по проверенным критериям. Интеграционный раннер выдал неблокирующие предупреждения об адаптере Starlette TestClient и недоступном для записи кэше Pytest внутри контейнера.

Этап 2 запущен по отдельной команде пользователя.

## Реализация этапа 2

| ID | Изменения |
| --- | --- |
| S02.1 | `backend/migrations/versions/0002_catalog_create_catalog_and_import_tables.py` (ревизия `0002_catalog` поверх `0001_foundation`), `backend/app/models/catalog.py`, `backend/app/repositories/catalog.py`, DTO аккаунта и ограничения workspace на уровне PostgreSQL. |
| S02.2 | `backend/app/domain/data.py`, `backend/app/connectors/contracts.py`, `csv.py`, `imports.py`. Контракт коннекторов, проверка CSV/ZIP, SHA-256, покрытие, построчные ошибки, атомарное сохранение и история отклонений. |
| S02.3 | `backend/app/connectors/synthetic.py`, `backend/app/bootstrap.py`, `backend/app/data_cli.py`, семь файлов в `samples/canonical/`. Два демоаккаунта, 25 товаров и листингов, 60 закрытых локальных дат на листинг, FX, целевые SKU, входящие поставки и комиссии. |
| S02.4 | `backend/app/api/catalog.py`, `backend/app/api/imports.py`, `frontend/src/pages/catalog.tsx`, `frontend/src/pages/data-settings.tsx`, `frontend/src/pages/app.tsx`, `frontend/src/api/client.ts` и `frontend/nginx.conf`. Каталог, поиск, пагинация, создание аккаунта, просмотр возможностей, предпросмотр, подтверждение и история импорта. |
| S02.5 | `docs/data-contract.md`, `docs/openapi.json`, сгенерированные типы, README, обновлённые lock-файл backend, Compose test, `Makefile`, `scripts/check_stage1.py`, GitHub Actions и тесты в `backend/tests/` и `frontend/tests/`. |

По §6.1 пустая `own_price` хранится как `NULL`. Для будущих источников БД поддерживает неизвестную ETA. Канонический CSV требует `expected_date`. Решения описаны в [контракте данных](docs/data-contract.md). SHA-256 `SPEC.md` совпадает с исходным.

## Приёмка этапа 2

| Команда или проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint`, `make frontend-check` | PASS | Ruff, ESLint, OpenAPI и TypeScript, 5 тестов Vitest, сборка Vite. |
| `make test-unit` | PASS | 56 тестов Python. Границы дат и воспроизводимость коннектора, строгие типы CSV, сумма строк, лимит ошибок, вложенные архивы, пути и ссылки в ZIP. |
| `make test-integration` | PASS | 11 тестов на PostgreSQL 16. Проверены fresh/upgrade, повторная миграция, соответствие DDL модели, стабильность seed, 2 аккаунта и 25/25/1500 записей товаров, листингов и метрик. Предпросмотр без записи, конкурирующий повтор того же хэша с единым ID, исправление по естественному ключу, атомарное отклонение неверной строки, ссылки или ZIP, различие SQL NULL и нуля, лимиты загрузки, область workspace и CSRF. |
| `python -m app.data_cli seed/validate/import` | PASS | Команды выполнены на временном PostgreSQL 16. Валидный образец импортирован, повтор вернул исходный ID. Все семь канонических файлов также проверены совместно интеграционным тестом. |
| `docker compose config --quiet` и `docker compose -f compose.test.yaml config --quiet` | PASS | Проверены обе конфигурации. |
| `make e2e-stage-2` | PASS | 3 теста Playwright в Microsoft Edge через Nginx и реальный API. Успешны чистый старт demo/local, регрессия входа/выхода и сохранения workspace, часов и сессии. Каталог проверен на поиске и пагинации. Браузер создал CSV-аккаунт, увидел ошибку конкретной строки, успешно импортировал товар и листинг и прочитал историю и обновлённый каталог. |
| `make check-stage-2` | PASS | Код завершения 0, 75 тестов вместе с регрессией этапа 1. |
| GitHub Actions, удалённый запуск | SKIP | Workflow обновлён. Его проверки выполнены локально. Публикация Git для этапа не выполнялась. |

Прогон выполнен на Windows с GNU Make через WSL и Docker Desktop. Для изолированных тестов использована свободная подсеть `10.231.235.0/24` из-за исчерпания стандартного пула Docker. Тестовые проекты и тома удалены. Сквозные прогоны обнаружили ошибки выбора полей в тесте и маршрутизации загрузки и истории импорта в Nginx. Исправления подтверждены итоговым прогоном.

Открытые дефекты этапа 2 — отсутствуют по проверенным критериям. В контейнере интеграционных тестов сохраняются неблокирующие предупреждения Starlette TestClient и кэша Pytest.

Этап 3 запущен по отдельной команде пользователя.

## Реализация этапа 3

| ID | Изменения |
| --- | --- |
| S03.1 | `backend/app/domain/inventory.py`, `backend/app/analytics/inventory.py`, `backend/app/analytics/rules.py`. Локальные окна спроса, прогноз на дни 0–90, ETA, риск, объём заказа, экспедирование и оценка потерь. |
| S03.2 | `backend/app/models/inventory.py`, ревизия `0003_inventory` поверх `0002_catalog`, `backend/app/jobs/{queue,pipeline,scheduler,worker}.py`. Таблицы `rule_configs`, `sync_runs`, `analytics_results`, `jobs`, `simulator_runs`, `audit_events`. Персистентные результаты, уникальный активный слот, lease и токен владельца, повтор, расписание только в worker. |
| S03.3 | `backend/app/api/{inventory,jobs,system}.py`, `docs/openapi.json`. Scoped Inventory Runway, forecast, минимальный Overview, sync/job, версии правил и настройки workspace. |
| S03.4 | `frontend/src/pages/{overview,inventory-runway,inventory-settings,app,data-settings}.tsx`, `frontend/src/lib/inventory.ts`, типизированный API. Фильтры, раскрытие прогноза с графиком, рекомендации, качество данных и опрос задания каждые 2 секунды. |
| S03.5 | `backend/app/simulator/scenarios.py`, тесты Python/Vitest/Playwright, `Makefile`, `scripts/check_stage1.py`, Compose и CI, `docs/inventory.md` и фактический [снимок прогноза](docs/images/stage-3-inventory.png). |

День 0 берётся из снимка, подтверждённая поставка на будущий день учитывается до спроса. Оставшаяся поставка с ETA сегодня получает предупреждение. Три попытки включают первую попытку и два повтора с задержками 2 и 10 секунд с джиттером. Бизнес-время движется на минуту после каждого успешно применённого сценария, сброс возвращает настроенный начальный момент и изменения синтетических наблюдений. Эти решения описаны в [документации прогноза](docs/inventory.md). Контрольная сумма `SPEC.md` совпадает с исходной.

## Приёмка этапа 3

| Команда или проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint`, `make frontend-check` | PASS | Ruff, ESLint, сверка OpenAPI и типов, TypeScript, 6 тестов Vitest/React Testing Library, сборка Vite. |
| `make test-unit` | PASS | 63 теста Python. База 240/10 = 24 и дефицит на день 25. Для 200/20 дефицит на день 11, с поставкой +500 на день 3 — на день 36. FLASH даёт дефицит на день 9. Контрольный заказ 42, проверены MOQ, pack, дата получения, OOS, ноль, неизвестный спрос и полнота затрат. |
| `make test-integration` | PASS | 17 тестов на PostgreSQL 16. Fresh/upgrade, DDL-модель, дубликат правила при NULL, гонка одинаковых ключей, конфликт активного запуска, повтор без повторной мутации, проверка новых и истёкших lease, защита от завершения старым токеном, максимум три попытки. Проход +72 часов по техническому времени сохранил свежесть демо, +37 часов симуляции дали DATA_STALE. Проверены частичный sync по аккаунту, версия правил, сохранение CSV-импорта при сбросе, аудит и запрет симулятора в local. |
| `make e2e-stage-3` | PASS | 4 теста Playwright в Microsoft Edge против чистых Compose-стеков. Reset → Healthy 240 / DoS 24 → FLASH_SALE / Critical 130 / Day 9 → повтор sync → RESTOCK / Healthy 1 030. Реальный график виден, снимок сохранён. Проверены регрессии каталога, импорта, авторизации и перезапуска. В браузерном сценарии запросы шли только к локальному приложению. |
| `docker compose config --quiet` и `docker compose -f compose.test.yaml config --quiet` | PASS | Проверены обе конфигурации. |
| `make check-stage-3` | PASS | Код завершения 0, **90 тестов** вместе с регрессиями этапов 1 и 2. |
| GitHub Actions, удалённый запуск | SKIP | Workflow обновлён, все его проверки выполнены локально. Публикация Git не выполнялась. |

Замер на 25 листингах от браузерной команды до первого подтверждённого терминального состояния задания: сброс 0,50 с, FLASH_SALE 1,04 с, обычный sync 0,21 с, RESTOCK 0,98 с. Среда — Windows, GNU Make через WSL, Docker Desktop и PostgreSQL 16, выделенная тестовая подсеть `10.231.235.0/24`. Тестовые проекты, тома и временный PostgreSQL удалены. Неблокирующие предупреждения Vite о размере JS-чанка и тестового раннера Python сохранены в журналах проверок.

Открытые дефекты этапа 3 — отсутствуют по проверенным критериям. Контрольная точка R0.1 достигнута. Возобновление после отдельной команды на этап 4 — прочитать `SPEC.md`, `AGENTS.md` и этот статус, сверить файлы проекта и начать S04.1.

## Реализация этапа 4

| ID | Изменения |
| --- | --- |
| S04.1 | Ревизия `0004_incidents` поверх `0003_inventory` в `backend/migrations/versions/0004_incidents.py`. Модели `backend/app/models/incidents.py`: эпизоды, события, outbox, scoped FK и частичный уникальный индекс активного отпечатка. |
| S04.2 | `backend/app/domain/incidents.py`, `backend/app/incidents/service.py`. Жизненный цикл, две различные здоровые точки как переиспользуемая политика, дедупликация фактов, транзакционные события и outbox, аудит, версии, сроки и эскалация. Доставка `NOT_CONFIGURED`. |
| S04.3 | `backend/app/jobs/pipeline.py`, `backend/app/analytics/rules.py`, `backend/app/api/{incidents,inventory}.py`, подключение в `backend/app/main.py`. Обычный sync и симулятор оценивают реальные инциденты. API отдаёт список, детали, таймлайн и действия, Overview считает активные эпизоды, Inventory связывает их с листингами. |
| S04.4 | `frontend/src/pages/incidents.tsx`, навигация, Overview, Inventory Runway, API-клиент, OpenAPI и TS-типы. Тесты Python, Vitest и Playwright, `Makefile`, раннер Compose, CI, README, `docs/incidents.md`, `docs/architecture.md`, `docs/inventory.md` и `docs/spec-review.md`. |

Пользователь согласовал `CLOSE_WORKFLOW` с обязательной причиной. Действие переводит workflow в `DONE` и сохраняет запись в таймлайне и аудит. Бизнес-состояние `ACTIVE` сохраняется до подтверждённого восстановления. Решение зафиксировано в [ADR-002](docs/adr/002-incident-workflow-close.md). Контрольная сумма `SPEC.md` совпадает с исходной.

## Приёмка этапа 4

| Команда или проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint`, `make frontend-check` | PASS | Ruff, ESLint, OpenAPI, сверка с типами TypeScript, typecheck, 7 тестов Vitest и сборка Vite. |
| `make test-unit` | PASS | 65 тестов Python. Две разные здоровые точки, повтор той же точки, UNKNOWN между наблюдениями, хэш и область отпечатка. |
| `make test-integration` | PASS | 20 тестов на PostgreSQL 16. Fresh/upgrade до `0004_incidents` и сверка ORM. Конкурентный sync даёт один активный эпизод, частичный индекс отклоняет прямой дубль. Повтор не добавляет событие или outbox. Проверены эскалация, истечение и снятие подавления, UNKNOWN, dismissal, CSRF, изоляция workspace, 409 для устаревшей версии, восстановление lease и API-идемпотентность. FLASH_SALE создаёт эпизод, RESTOCK закрывает тот же эпизод, повторное возникновение создаёт следующий. |
| `make e2e-stage-4` | PASS | 5 тестов Playwright в Microsoft Edge на чистых demo/local Compose-стеках. Браузер прошёл acknowledge → snooze → Close workflow с причиной и сохранил бизнес-состояние Active. Restock записал отдельный Resolved в таймлайне того же эпизода. Проверены ссылка из Inventory, фильтр Resolved на ширине 360 px и отсутствие внешних браузерных запросов. Пройдены регрессии каталога, импорта, прогноза, авторизации и перезапуска. |
| `docker compose config --quiet`, `docker compose -f compose.test.yaml config --quiet` | PASS | Проверены обе конфигурации. |
| `make check-stage-4` | PASS | Итоговый код 0, 97 тестов вместе с регрессиями этапов 1–3. |
| GitHub Actions, удалённый запуск | SKIP | Workflow обновлён. Его проверки выполнены локально. Рабочая папка без Git-метаданных. |

Три диагностических прогона `make check-stage-4` завершились **FAIL** в браузерных сценариях. Исправлены колонка со ссылкой на инцидент, порядок тестов с импортом CSV и локатор Playwright для меню действий. Все сценарии прошли в итоговом прогоне.

Среда — Windows, GNU Make 4.3 в WSL, Docker Engine 29.9.2, PostgreSQL 16, Python 3.12.12, Node 24.18.0, Microsoft Edge. Проверки использовали отдельные Compose-проекты и подсеть `10.231.235.0/24`. Временные контейнеры, сети и тома удалены. Неблокирующие предупреждения Vite о размере чанка и Pytest о TestClient и кэше сохранены в журнале прогона.

`git status --short --branch` вернул `not a git repository`. Исходный `SPEC.md` сверен по SHA-256.

Открытые дефекты этапа 4 по проверенным критериям отсутствуют. Возобновление этапа 5 — после отдельной команды пользователя сверить `SPEC.md`, `AGENTS.md`, текущий статус и начать S05.1.

## Реализация этапа 5

| ID | Изменения |
| --- | --- |
| S05.1 | `backend/migrations/versions/0005_jira.py` поверх `0004_incidents`, `backend/app/models/{jira,incidents,foundation}.py`: связи Jira, подписанные доставки, персистентные dry-run задачи, lease и счётчик сверки outbox. `backend/app/integrations/{tickets,dry_run}.py`: интерфейс, disabled и dry-run. |
| S05.2 | `backend/app/integrations/jira_cloud.py`, `backend/app/config.py`, `.env.example`, `compose.yaml`: Jira Cloud REST v3, Basic Auth, origin, enhanced JQL search, метаданные issue type и priority, ADF, переходы и чтение комментариев. |
| S05.3 | `backend/app/integrations/dispatcher.py`, `backend/app/jobs/{worker,pipeline}.py`, `backend/app/api/{jira,jobs}.py`: отдельный диспетчер, lease, безопасные повторы, dead letter, сверка неопределённых записей, health, retry и проверка связи. |
| S05.4 | `backend/app/api/jira.py`, `backend/app/integrations/dispatcher.py`: HMAC SHA-256 по сырому телу, проект и связь, дедупликация, чтение актуального состояния и периодический опрос, защита от устаревшего статуса. |
| S05.5 | `frontend/src/pages/{incidents,inventory-runway,overview,jira-settings,app}.tsx`, настройки, API-клиент и TS-типы, OpenAPI, тесты Python/Vitest/Playwright, Makefile и CI, `docs/jira-setup.md`, README и уточнения архитектуры. |

## Приёмка этапа 5

| Команда или проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint`, `make frontend-check` | PASS | Ruff, ESLint, OpenAPI, TypeScript, 8 Vitest и сборка Vite. |
| `make test-unit` | PASS | 74 теста Python, включая отдельный прогон после уточнения сообщения при старте live-режима. HTTP-моки Jira REST v3, enhanced JQL, метаданные, ADF, маркеры комментариев, переходы, 401/403/429/5xx, запрет редиректов и явная ошибка отсутствующей live-конфигурации. |
| `make test-integration` | PASS | 24 теста в PostgreSQL 16. Fresh/upgrade до `0005_jira`, соответствие ORM, персистентный dry-run, пропуск устаревших записей этапа 4, сверка неопределённых create/comment без повторной записи, Retry-After, dead letter, retry и подтверждённая привязка, неправильный переход. Подпись webhook, дедупликация, игнорирование более старого наблюдения и Jira Done при бизнес-состоянии Active. |
| `make e2e-stage-5` | PASS | 6 тестов Playwright в Microsoft Edge на изолированных demo/local стэках. Flash sale → один dry-run тикет → повторный sync с тем же ключом → Restock → тот же тикет Done. Регрессии этапов 1–4, повтор миграции и перезапуск прошли. Внешних браузерных запросов в сценарии Jira не было. |
| `docker compose config --quiet`, `docker compose -f compose.test.yaml config --quiet` | PASS | Обе конфигурации валидны. |
| `make check-stage-5` | PASS | Код 0, 111 тестов вместе с регрессиями этапов 1–4. Дополнительный тест сообщения при старте live-режима проверен отдельным `make lint test-unit`. |
| Jira Cloud live smoke | SKIP | Опциональная проверка требует отдельно разрешённого тестового Jira-проекта и доступа. REST-поведение проверено HTTP-моками. |
| GitHub Actions, удалённый запуск | SKIP | Workflow обновлён, обязательные проверки прошли локально. Рабочая папка без Git-метаданных. |

Диагностический интеграционный прогон завершился **FAIL** из-за чтения новой ORM-моделью старой схемы в тесте миграции и проверки прежнего набора полей настроек. Исправлены подготовка данных на старой схеме и проверка расширенного контракта. Повторные полные прогоны подтвердили исправления.

Среда — Windows, GNU Make 4.3 через WSL, Docker Engine 29.9.2, PostgreSQL 16, Python 3.12.12, Node 24.18.0, Microsoft Edge. У тестовых Compose-проектов отдельная подсеть `10.231.235.0/24`. Временные контейнеры, тома и сети удалены. Предупреждения Vite о чанке и Pytest о TestClient и кэше неблокирующие.

Команда `git status --short --branch` вернула `not a git repository`. Контрольная сумма исходного `SPEC.md` подтверждена.

Открытых дефектов по проверенным критериям нет. Точное действие для возобновления — после отдельной команды на этап 6 прочитать `SPEC.md`, `AGENTS.md` и этот статус, сверить состояние проекта и начать S06.1.

## Реализация этапа 6

| ID | Изменения |
| --- | --- |
| S06.1 | `backend/migrations/versions/0006_intelligence.py` поверх `0005_jira`, модели `backend/app/models/intelligence.py`, контракт, версия промпта и детерминированный mock в `backend/app/intelligence/`. |
| S06.2 | `backend/app/intelligence/{providers,grounding,contracts}.py`: OpenAI Responses и Gemini GenerateContent со структурированным ответом, белый список значений, проверки ссылок, детерминированный вывод чисел, timeout, бюджет и fallback. |
| S06.3 | `backend/app/intelligence/{queue,worker}.py`, изменения оценки инцидентов и sync worker. Персистентная очередь с lease и кешем по доказательствам, дайджест по приоритету инцидентов. Опциональная отправка комментария в Jira оставлена выключенной. |
| S06.4 | `backend/app/api/intelligence.py`, расширение incident/job API, OpenAPI и TypeScript, `frontend/src/pages/intelligence.tsx`, Overview, Incidents и Data & Settings. |
| S06.5 | Тесты Pytest, Vitest и Playwright, `make check-stage-6`, CI, README и `docs/ai-walkthrough.md`. |

## Приёмка этапа 6

| Команда или проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint`, `make frontend-check` | PASS | Ruff, ESLint, OpenAPI, TypeScript, 9 Vitest и сборка Vite. |
| `make test-unit` | PASS | 81 тест Python. Детерминированный вывод, очистка входа, проверка схем и ссылок, отказ от выдуманных чисел, HTTP-контракты OpenAI и Gemini, квота, 5xx и неверный JSON. |
| `make test-integration` | PASS | 26 тестов в PostgreSQL 16. Fresh/upgrade до `0006_intelligence`, ORM, кеш анализа, идемпотентный повтор, бюджет, fallback при недостоверной ссылке, пустой дайджест, событие AI без изменения версии, severity или бизнес-состояния. |
| `make e2e-stage-6` | PASS | 7 тестов Playwright в Microsoft Edge на изолированных demo/local стэках. Flash sale → один инцидент и один dry-run Jira тикет → обоснованный черновик и копирование → Restock → тот же эпизод Resolved и тот же тикет Done. Нет внешних браузерных запросов в сценарии. Сохранены [снимок обзора](docs/images/stage-6-analysis-brief.png) и [снимок анализа](docs/images/stage-6-analysis.png). |
| `docker compose config --quiet`, `docker compose -f compose.test.yaml config --quiet` | PASS | Обе конфигурации валидны. |
| `make check-stage-6` | PASS | Код 0, 123 теста с регрессиями этапов 1–5. |
| Live smoke OpenAI/Gemini | SKIP | Опциональная проверка требует разрешённого доступа к платному провайдеру. HTTP-контракт проверен моками. |
| GitHub Actions, удалённый запуск | SKIP | Workflow обновлён. Обязательные проверки прошли локально, рабочая папка без Git-метаданных. |

Первый `make check-stage-6` завершился **FAIL** после lint, unit и frontend из-за остановленного локального Docker Engine. Запуск Docker Desktop восстановил доступность, полный повтор прошёл.

Среда — Windows, GNU Make 4.3 через WSL, Docker Engine 29.9.2, PostgreSQL 16, Python 3.12.12, Node 24.18.0, Microsoft Edge. Использованы отдельные Compose-проекты и подсеть `10.231.235.0/24`. Временные контейнеры, тома и сети удалены. Предупреждения Vite о размере чанка и Pytest о TestClient и кэше неблокирующие.

`git status --short --branch` вернул `not a git repository`. SHA-256 исходного `SPEC.md` совпадает с зафиксированным значением.

Открытых дефектов по проверенным критериям нет. Контрольная точка R0.5 достигнута. Точное действие для возобновления — после отдельной команды на этап 7 сверить `SPEC.md`, `AGENTS.md` и этот статус, затем начать S07.1.

## Реализация этапа 7

| ID | Изменения |
| --- | --- |
| S07.1 | `backend/app/domain/{finance,inventory}.py`, `backend/app/analytics/{finance,anomalies,rules}.py`, `backend/app/jobs/pipeline.py`. Расчёты Decimal, 7 и 30 локальных закрытых дат, версия порогов, полнота и свежесть, снимок прямых курсов, результаты и доказательства трёх правил. |
| S07.2 | `backend/app/incidents/service.py`, `backend/app/integrations/dispatcher.py`, `backend/app/intelligence/{contracts,grounding,providers,queue}.py`. Две разные закрытые здоровые даты для разрешения. Существующий outbox, Jira и анализ с наблюдаемыми величинами и проверяемыми гипотезами. |
| S07.3 | `backend/app/api/inventory.py`, `frontend/src/pages/{overview,finance,inventory-settings,incidents}.tsx`, `frontend/src/styles.css`, API client, `docs/openapi.json` и сгенерированные типы. График, фильтры, охват, отдельные категории риска и переопределение порогов по листингу. |
| S07.4 | `backend/app/{domain,api}/jobs.py`, `backend/app/simulator/scenarios.py`, миграция `0007_financial_rules` поверх `0006_intelligence`, Makefile, раннер и CI. Добавлены тесты `test_finance.py`, `test_finance_stage.py`, `finance.spec.ts`. Документация в `README.md`, `docs/architecture.md` и `docs/finance.md`. |

Снимки финансовых данных и FX используют существующие JSON-поля завершённых запусков. Миграция расширяет ограничения на значения правил и сценариев. Сброс демо восстанавливает рекламные показатели синтетического листинга. Уже активный рекламный инцидент подчиняется правилу двух здоровых дат. Исходный SHA-256 `SPEC.md` подтверждён. `git status --short --branch` вернул `not a git repository`.

Первый `make check-stage-7` завершился **FAIL** на регрессии Jira. Системное время контейнера сместилось назад между завершением sync и опросом outbox, поэтому тест прочитал ещё ожидающее событие. Тест использует фиксированные технические часы. Обе новые интеграционные проверки в этом прогоне прошли.

Второй `make check-stage-7` подтвердил 28 интеграционных тестов, но завершился **FAIL** на неправильно выбранном браузерном локаторе фильтра валюты. Отдельная проверка затем показала, что горизонтальная SVG-линия с нулевой высотой не удовлетворяет `toBeVisible()`. Исправленный тест проверяет доступную роль фильтра, график и его SVG-данные, а также значения в выбранной валюте. Отдельный прогон @stage7 в Edge прошёл и подтвердил сохранение порога по листингу.

## Приёмка этапа 7

| Команда или проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint`, `make frontend-check` | PASS | Ruff, ESLint, актуальность OpenAPI и TypeScript, 9 тестов Vitest и production-сборка Vite. |
| `make test-unit` | PASS | 88 тестов Python. Чистая выручка 850, вклад в прибыль 300, ROAS 4, ACoS 25%, TACoS 100/850 × 100. Проверены отсутствующие затраты, нулевой знаменатель, отношение сумм, FX и три аномалии. |
| `make test-integration` | PASS | 28 тестов PostgreSQL 16. Проверены fresh/upgrade и соответствие ORM, снимок FX, частичное покрытие, версия порога, 18% → 47% ACoS и 290 USD влияния. Повтор сохраняет один эпизод и один dry-run тикет. Только две разные здоровые даты разрешают инцидент. Сброс восстанавливает исходные рекламные показатели и количество заказов. |
| `make e2e-stage-7` | PASS | 8 тестов Playwright в Edge на изолированных demo/local стэках. Проверены график и табличные значения при переключении USD/EUR, период и аккаунт, редактор порога, grounded AI, один Jira-тикет после повтора и регрессии этапов 1–6. Повтор миграции и рестарт сохранили workspace, часы и сессию демо. |
| `docker compose config --quiet`, `docker compose -f compose.test.yaml config --quiet` | PASS | Обе конфигурации валидны. |
| `make check-stage-7` | PASS | Итоговый код 0. Всего 133 теста с регрессиями этапов 1–6. |
| Удалённый запуск GitHub Actions и live smoke платных интеграций | SKIP | Обязательные проверки прошли локально. Для сквозного сценария использованы mock AI и dry-run Jira. |

Среда проверки — Windows, GNU Make 4.3 через WSL, Docker Engine 29.9.2, PostgreSQL 16, Python 3.12.12, Node 24.18.0 и Edge. Для команды `make check-stage-7` использованы Windows Python и npm из WSL, `SKU_STAGE1_NETWORK_POOL=10.231.235.0/24` и `SKU_E2E_BROWSER_CHANNEL=msedge`. Изолированные тестовые контейнеры, сети и тома удалены. Предупреждения Vite о размере чанка, Starlette TestClient и Pytest cache неблокирующие.

Открытых дефектов по проверенным критериям этапа 7 нет. Точное действие для возобновления — при отдельной команде на этап 8 сверить `AGENTS.md`, `SPEC.md`, этот статус и состояние Git, затем перейти к S08.1.

## Приёмка этапа 8

- **S08.1** Правила `PRICE_MAP`, `OFFER_LOST`, `FEE_VARIANCE`, `SLA_PENALTY`, отдельные суммы за день и разовые начисления. `backend/app/analytics/compliance.py`, пайплайн и миграция `0008_compliance` поверх `0007_financial_rules`.
- **S08.2** `RECONCILE` для начислений с обязательными причиной и ссылкой на источник. Обновлены сервис инцидентов, Jira и AI. Для черновика требуется подтверждённый идентификатор заказа.
- **S08.3** Правила и доказательства в UI, сценарий `FEE_AND_OFFER`, обновлённые OpenAPI и TypeScript.
- **S08.4** `test_compliance.py`, `test_compliance_stage.py`, `compliance.spec.ts`, `docs/compliance.md`, README, Makefile и CI.

| Проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make check-stage-8` | PASS | Код 0. 90 unit Python, 29 PostgreSQL, 9 Vitest и 9 Playwright. Ruff, ESLint, OpenAPI, TypeScript, Vite и обе конфигурации Compose прошли. |
| PostgreSQL 16 и Edge | PASS | Комиссия 1 000 → 1 120 USD дала разовое отклонение 120 USD. Потеря Featured Offer дала отдельную оценку 1 000 USD в день. Созданы два критических эпизода и два dry-run Jira-тикета. Повтор не создал дубликатов. Проверены отказ при сверке без основания, черновик и восстановление предложения. |
| Первый `make check-stage-8` | FAIL | Типы TypeScript отстали от OpenAPI. Типы перегенерированы, null обработан. |
| Удалённый CI и live-интеграции | SKIP | Проверки пройдены локально на изолированных стеках с mock AI и dry-run Jira. |

Открытых дефектов по критериям этапа 8 нет. `git status --short --branch` вернул `not a git repository`. Возобновление — S09.1.

## Приёмка этапа 9

- **S09.1** Четыре сценария и изолированный сброс. Подтверждённый возврат изменённой самим симулятором рекламной строки помечает разрешение `SIMULATOR_RESET`. Обычная синхронизация продолжает требовать две разные здоровые даты. Сброс и доказательства проходят через существующий пайплайн и аудит.
- **S09.2** Актуальная дата в шапке и проверка четырёх англоязычных экранов на 360 px и с клавиатуры. Показанные данные поступают из API.
- **S09.3** `make demo-check`, `test_simulator_stage.py`, `demo.spec.ts`, раннер и CI. Проверены 401, конфликт 409, CSV-импорт до прогноза, ACK и копирования черновика, повтор, возврат часов и локальные mock/dry-run при заданной live-конфигурации.
- **S09.4** [Сценарии](docs/demo.md), [обзор](docs/images/stage-9-overview.png), [прогноз импортированного SKU](docs/images/stage-9-forecast.png) и README. Миграций нет. Актуальность существующего OpenAPI подтверждена.

| Проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make demo-check` | PASS | 2 теста Edge на чистом демостеке. Все четыре сценария, исходное состояние, CSV → прогноз → ACK → черновик. |
| `make check-stage-9` | PASS | Код 0. 90 unit Python, 30 PostgreSQL, 9 Vitest, 11 Playwright, Ruff, ESLint, OpenAPI, TypeScript, Vite и обе конфигурации Compose. |
| Удалённый CI и live smoke | SKIP | Проверки выполнены локально. Интеграционный тест блокирует создание внешнего HTTP-клиента в демо. |

Открытых дефектов этапа 9 по проверенным критериям нет. `git status --short --branch` вернул `not a git repository`. Возобновление — S10.1.

## Реализация этапа 10

| ID | Изменения |
| --- | --- |
| S10.1 | `backend/app/database_privileges.py`, bootstrap, Alembic env и Compose. Миграции и рабочая роль подключаются отдельно в защищённом профиле. `scripts/scan_secrets.py`, npm audit, pip-audit, репетиция восстановления в отдельной БД. |
| S10.2 | `backend/requirements-check.txt`, Docker test, `test_benchmark.py`, Makefile, CI и раннер. Изменён запрос Overview в `backend/app/api/inventory.py`, чтобы подсчёт риска не повторял тяжёлое соединение. |
| S10.3 | Чистые demo/local установки, регрессии и повтор миграций на изолированных Compose-стеках. |
| S10.4 | Англоязычный README, `docs/api.md`, `docs/operations.md`, `docs/adr/003-runtime-database-role.md`, архитектура и реальные снимки из этапа 9. |
| S10.5 | Пройден итоговый `make check-stage-10` и проверены критерии §19. Миграций схемы нет. |

Первый нагрузочный прогон обнаружил задержку Overview около 9,7 с. Профиль запроса показал узкое место в отдельном SQL-подсчёте рискованных SKU. После объединения агрегатов отдельный `make benchmark` прошёл. Синхронизация 1 000 × 60 заняла 4,793 с. P95 Overview, Incidents и Inventory Runway составил 378,14 / 8,84 / 93,64 мс. Промежуточная проверка покрытия дала 85% backend и 97% для domain/analytics/incidents. Оба сканера зависимостей вернули 0 известных уязвимостей. В следующем прогоне PostgreSQL не смог вывести тип параметра при создании ограниченной роли. Добавлено приведение параметра к `text`. Отдельная проверка защищённых demo/local стеков, повтор миграции и восстановление прошли.

## Приёмка этапа 10

| Проверка | Результат | Фактический результат |
| --- | --- | --- |
| `make lint`, `make frontend-check` | PASS | Ruff, ESLint, OpenAPI, TypeScript, Vite, 9 Vitest. |
| `make security-check` | PASS | 166 исходных файлов, 0 известных уязвимостей по npm audit и pip-audit. |
| `make test-coverage` | PASS | 120 тестов. Покрытие backend 85%, domain/analytics/incidents 97%. Нагрузочный тест исключён из измерения покрытия и выполнен отдельным запуском. |
| `make benchmark` | PASS | 1 000 листингов × 60 дат. Синхронизация 6,128 с. P95 Overview, Incidents и Inventory Runway 387,81 / 10,06 / 95,29 мс по 100 запросам после прогрева. Контейнеры PostgreSQL и теста ограничены суммарно 4 CPU и 8 GiB. |
| `make e2e-stage-10` | PASS | 11 Playwright. Чистые demo/local стеки с отдельными ролями и SCRAM, повтор миграции, перезапуск и сохранение настроек, рабочего времени и демосессии. `pg_dump` и `pg_restore` проверены на отдельной базе с контрольными подсчётами. |
| `docker compose config --quiet`, `docker compose -f compose.test.yaml config --quiet` | PASS | Обе конфигурации валидны. |
| `make check-stage-10` | PASS | Код 0, 141 тест с нагрузкой и регрессиями. |
| Удалённый CI и опциональный live smoke Jira/AI | SKIP | CI проверен локальным эквивалентом. У демо mock AI и dry-run Jira. |

По §19 проверены свежий запуск и миграции, фиксированный seed, CSV, прогноз, финансы и правила, инциденты и восстановление, Jira/AI на тестовых провайдерах, четыре англоязычных экрана и симулятор, доступ и изоляция, покрытие, нагрузка, резервная копия и документация. Подтверждены реальные снимки и воспроизводимый сценарий. SHA-256 `SPEC.md` совпадает с исходным. Открытых дефектов по критериям R1 нет. Возобновление — S11.1 и отдельно S12.1 при наличии проверяемого разрешённого доступа.

## Этап 11 — Shopify live read-only

**S11.1 выполнен частично.** По официальным источникам проверены стабильная версия Admin GraphQL 2026-10, scopes `read_products`, `read_inventory`, `read_orders`, ограничение периода, пагинация, бюджет запросов и требования к offline-токенам новых приложений. См. [условия подключения Shopify](docs/live-connectors.md#shopify).

| Проверка | Результат | Причина |
| --- | --- | --- |
| Документация и проверка конфигурации окружения | PASS | Публичный контракт проверен. Проверка имён переменных и файлов окружения не выявила настроенного Shopify-подключения. |
| Авторизованное чтение, S11.2–S11.3 и `make check-stage-11` | SKIP | Нет разрешённого тестового магазина с настроенной авторизацией. Проверка scopes и сверка реальных данных невозможны. Адаптер и обязательный live gate зависят от S11.1. |

Возобновление — предоставить доступ к установленному тестовому приложению через защищённое локальное окружение, проверить фактические scopes, вариант, остаток по локации и заказ с возвратом, затем завершить S11.2–S11.3.

## Этап 12 — Amazon live read-only

**S12.1 выполнен частично.** По официальным источникам проверены FBA Inventory v1, разрешающие роли и пагинация, требования к одному из источников продаж и отдельное одобрение Amazon Ads. См. [условия подключения Amazon](docs/live-connectors.md#amazon).

| Проверка | Результат | Причина |
| --- | --- | --- |
| Документация и проверка конфигурации окружения | PASS | Публичный контракт проверен. Проверка имён переменных и файлов окружения не выявила настроенных подключений SP-API или Amazon Ads. |
| Авторизованные чтения, S12.2–S12.3 и `make check-stage-12` | SKIP | Нет разрешённого продавца SP-API, подтверждённых отчётов и одобренного профиля Ads. Реальные данные и возможности требуют сверки до включения адаптера. |

Возобновление — настроить разрешённый SP-API для тестового продавца и marketplace, подтвердить роли и доступный отчёт продаж, отдельно подтвердить профиль Ads, затем выполнить live-чтение и сверку. На этапах 11–12 изменены только документация и этот статус. Миграций и изменений OpenAPI нет.

Повторная проверка 2026-12-08T10:02:53Z (UTC): доступ к Shopify, Amazon SP-API и Amazon Ads проверен по именам переменных окружения и локальным файлам конфигурации. В проекте присутствует только шаблон окружения. Авторизованные чтения S11.1 и S12.1 остаются заблокированы. Live-проверки имеют статус SKIP до появления разрешённого подключения.
