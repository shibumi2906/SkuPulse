# SkuPulse AI — спецификация разработки v1.1

Дата: 06.12.2026. Ревизия 1.1: вертикальные функциональные модули, ранний UI, единый источник бизнес-времени и уточнённые критерии приёмки. Статус: нормативное ТЗ для Codex. Язык UI, кода, README и сообщений интеграций — английский; настоящее ТЗ — русский. Основано на Draft v0.1 и его техническом аудите.

## 1. Продукт и границы

SkuPulse AI — E-commerce Operations Incident Management: обнаруживает риски товарного дефицита, неэффективности рекламы, ценовых отклонений и комиссий, оценивает последствия, создаёт сопровождаемые инциденты и проверяет устранение проблемы. Jira — опциональный канал исполнения, а не источник истины. LLM объясняет факты и готовит черновики, но не принимает финансовых решений.

Целевые рынки: Израиль, США, Канада, ЕС/UK. Целевые пользователи — операционные команды продавцов, агентства, дистрибьюторы. Amazon, Shopify, ERP и иные каналы имеют разные возможности. География не должна быть зашита в алгоритмы.

### 1.1 Релизы и контрольные точки
- **R0.1 (после этапа 3):** работающий прототип — каталог, прогноз запасов, FLASH_SALE и RESTOCK в интерфейсе; инциденты ещё не создаются.
- **R0.5 (после этапа 6):** портфельный MVP — полный цикл дефицита от данных до инцидента, Jira и AI, с проверкой восстановления.
- **R1.0 (после этапа 10):** полный портфельный продукт, включая рекламу, финансы, цены, комиссии и все проверки.
Контрольные точки не меняют объём R1 и не подразумевают автоматического коммерческого запуска. Каждый этап с UI сохраняет рабочие экраны предыдущих этапов.
- **R1 (этапы 1–10, полный портфельный релиз):** локальный модульный монолит, 25 SKU и 60 дней воспроизводимой истории, канонический CSV-импорт реальных обезличенных данных, полноценная аналитика и управление инцидентами, Jira dry-run + настоящий Jira клиент, Mock LLM + OpenAI/Gemini, англоязычный UI, симулятор, автоматические тесты. Работает без внешних ключей.
- **R2 (этап 11, отдельно по команде):** один реальный read-only Shopify-коннектор при наличии разрешённого тестового магазина. Без него R1 считается завершённым.
- **R3 (этап 12, отдельно по команде):** Amazon SP-API и Ads API при предоставлении разрешений и тестовых данных. Отдельные проверки возможностей; не обещать доступ к любым штрафам, ценам конкурентов или рекламной детализации.
- **Коммерческий продукт (после R3, отдельное ТЗ):** полноценный многопользовательский SaaS, OAuth onboarding, биллинг, RBAC, управление ключами клиентов, юридическая проверка MAP по регионам, резервирование и SLA. Не реализовывать сейчас. Walmart, bol.com, Zalando, Priority ERP API, NetSuite, Odoo — будущие адаптеры после проверки документации. В R1 — только универсальный импорт, а не заявление о нативной поддержке ERP.

Не входит: автоматическая отправка заказа поставщику, изменение цены, рекламной ставки, подача апелляции, хранение персональных данных покупателей, бухгалтерский/налоговый учёт, доказательство причинности через LLM, скрейпинг площадок. Система read-only к торговым источникам. Разрешены автоматические действия только в настроенной Jira и локальной БД.

## 2. Протокол работы Codex (обязателен)

Файл положить в корень репозитория как SPEC.md. Нумерация v1.1 заменяет порядок v1.0; для нового репозитория применять только v1.1. Если реализация v1.0 уже начата, сначала сверить фактические deliverables и тесты с v1.1, документировать сопоставление в DEVELOPMENT_STATUS.md; не переносить DONE автоматически. На этапе 1 создать AGENTS.md (короткая ссылка на SPEC.md, правила работы из этого раздела), DEVELOPMENT_STATUS.md и Makefile.

Команды пользователя:
- «Сделай этап N» — выполнить только этап N согласно §18, если все его зависимости DONE.
- «Сделай следующий этап» — выбрать минимальный номер этапа 1–10, чей статус не DONE, и выполнить его. Если он BLOCKED, сначала попытаться устранить блокер в рамках этого этапа; если не получилось, не пропускать. После 10 сообщить R1 завершён; не начинать 11 автоматически.
- «Проверь этап N» — повторить проверки, не менять функциональность сверх исправления подтверждённых дефектов этого этапа.
- «Продолжи этап N» — возобновить IN_PROGRESS/BLOCKED этап, предварительно проверив фактическое состояние репозитория.

Перед началом: прочитать SPEC.md, AGENTS.md, DEVELOPMENT_STATUS.md, git status; не перетирать чужие изменения. Проверить зависимости и ранее выполненные тесты. Если статус отсутствует, сверить реальные файлы, а не выдумывать историю. При незавершённых зависимостях остановиться с их номерами; не выполнять их молча.

DEVELOPMENT_STATUS.md: таблица для 1–12 (PENDING / IN_PROGRESS / BLOCKED / DONE), версия ТЗ, дата изменения UTC, выполненные checklist ID, команды проверок, фактические результаты (PASS/FAIL/SKIP и причина), список файлов/миграций, открытые дефекты, точное действие для возобновления. Отмечать IN_PROGRESS до правок. DONE только после всех обязательных критериев, включая регрессии; отсутствие внешнего ключа допускается лишь для явно опциональных live smoke tests. Не подменять настоящие тесты mock-тестом для R2/R3. Если среда не позволяет выполнить обязательный тест, статус BLOCKED. Не заявлять о прохождении невыполненного теста.

Каждый этап: реализовать задачи по порядку, обновить документацию/API, добавить тесты, выполнить команды проверок, исправить дефекты, записать результаты и остановиться. Не переходить на следующий этап без команды. Не коммитить/пушить/деплоить без отдельного разрешения. Не удалять реальные данные; миграции не редактировать после применения, добавлять новые. Не менять стек без согласования. При неоднозначности использовать явно заданные defaults; существенные изменения scope записывать в ADR и согласовывать.

## 3. Стек и структура

Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic, httpx, APScheduler 3.x (закрепить совместимую версию), PostgreSQL 16. React + TypeScript + Vite, Tailwind, shadcn/ui, Recharts, Lucide. Pytest, Ruff, Vitest, React Testing Library, Playwright, GitHub Actions. Docker Compose. Node LTS с фиксированной версией. Lock-файлы backend и frontend обязательны. Не применять Kafka, Redis, микросервисы, LangChain, векторную БД в R1.

Модульный монолит с отдельными процессами API и worker из одного backend-образа. Worker единственный планировщик; API не запускает APScheduler. Nginx в frontend-контейнере отдаёт SPA и проксирует /api, same-origin. PostgreSQL — очередь задач и outbox, транзакции и блокировки. Docker services: db, migrate (одноразовый), api, worker, web. Порт web 8080, bind localhost по умолчанию; db не публикуется. Health dependencies; миграции завершаются до запуска API/worker.

```text
SPEC.md
AGENTS.md
DEVELOPMENT_STATUS.md
README.md
.env.example
compose.yaml
Makefile
.github/workflows/ci.yml
backend/
  pyproject.toml
  requirements.lock
  alembic.ini
  migrations/
  app/
    main.py
    config.py
    db.py
    api/             # routers, DTO, auth, errors
    domain/          # enums, pure calculations, contracts
    models/          # ORM
    repositories/    # tenant-scoped queries
    connectors/      # base, csv, synthetic, future shopify/amazon
    analytics/       # inventory, finance, anomaly, rules
    incidents/       # state machine, service
    integrations/    # jira, dispatcher, webhooks
    intelligence/    # prompt, schema, providers
    jobs/            # worker, scheduler, outbox
    simulator/
  tests/{unit,integration,fixtures}/
frontend/
  src/{api,components,pages,types,lib}/
  tests/
  package.json
  package-lock.json
docs/
  architecture.md
  data-contract.md
  operations.md
  jira-setup.md
  demo.md
  adr/
samples/
  canonical/
```

Зависимости: domain не импортирует ORM/HTTP/LLM; analytics получает нормализованные DTO и возвращает результаты; incidents вызывается application service; integrations работают с outbox, не изменяют метрики. API — тонкие endpoints. Все вычисления повторяемы на одинаковом снимке, версии правил и as_of.

## 4. Конфигурация, режимы и доступ

Обязательные настройки:
- APP_MODE=demo|local (default demo); DATABASE_URL; APP_BASE_URL=http://localhost:8080; APP_TIMEZONE=UTC; BASE_CURRENCY=USD; DEMO_SEED=42; DEMO_AS_OF=2026-12-06T08:00:00Z.
- SESSION_SECRET, ADMIN_PASSWORD: обязательны в local; в demo автоматически сгенерировать секрет при первом старте, сохранить в volume вне Git; демо доступ только с localhost. Для публичного показа требуются local mode, TLS и пароль. Не использовать предсказуемый пароль.
- JIRA_MODE=disabled|dry_run|live (default dry_run), JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY, JIRA_ISSUE_TYPE=Task, JIRA_WEBHOOK_SECRET, JIRA_SYNC_INTERVAL_SECONDS=300, JIRA_AUTO_CLOSE=false.
- LLM_PROVIDER=mock|openai|gemini (default mock), LLM_MODEL, OPENAI_API_KEY, GEMINI_API_KEY, LLM_TIMEOUT_SECONDS=20, LLM_MAX_CALLS_PER_RUN=20, LLM_MAX_OUTPUT_TOKENS=1500.
- SYNC_CRON=0 8 * * *, DATA_STALE_HOURS=36, JOB_TIMEOUT_SECONDS=300, MAX_IMPORT_BYTES=10485760, MAX_IMPORT_ROWS=100000, LOG_LEVEL=INFO.
- API secrets only backend, never VITE_*. Invalid settings fail startup with sanitized message. External calls off by default. .env ignored; .env.example placeholders only.

R1: один workspace на установку, один оператор; workspace_id на бизнес-сущностях с первого дня. Логин по локальному паролю (Argon2 hash, rate limit 5 попыток/мин/IP), подписанная/серверная сессия cookie HttpOnly, SameSite=Strict, Secure=true только при URL scheme=https в доверенном APP_BASE_URL, иначе false (локальный HTTP); не выводить этот флаг из недоверенного X-Forwarded-Proto; при внешнем доступе обязателен HTTPS, TTL 8h; logout revokes session. CSRF token + проверка Origin для изменяющих запросов, кроме подписанного Jira webhook. В demo автоматическая локальная авторизация только при localhost bind. API никогда не доверяет workspace ID от клиента; derives from session/config. Все запросы ограничены workspace. Тесты изоляции даже при отсутствии UI multi-tenant. Новые роли, self-registration и billing отложены.

### 4.1 Единый источник времени

В этапе 1 реализовать Clock Protocol с now() -> timezone-aware UTC datetime; SystemClock для local, SimulationClock с сохранённым в БД as_of для demo, FrozenClock для тестов. DEMO_AS_OF используется только при первоначальном seed/reset; при restart сохранить текущее simulation time. Бизнес-время применяется к прогнозу, свежести DATA_STALE, датам отчётов, инцидентам, snooze и событиям симуляции. Время leases, retry/backoff, HTTP timeout, cookie TTL, webhook receipt и технических логов — реальное UTC/monotonic, независимо от бизнес-часов. Каждый run фиксирует одно as_of, передаёт его всем вычислениям; запрещены прямые datetime.now() в бизнес-логике. Scheduler запускается по реальному времени, но в demo оценивает зафиксированный as_of без автоматического старения.

Закрытая дата = local_date(as_of, channel_account.timezone) минус один календарный день; окна 7/14/30/60 — локальные календарные дни, не интервалы UTC по 24 часа. Для FX и ETA применять локальную дату соответствующего аккаунта. Для account-level отчётов хранить business_date исходного аккаунта; сводка объединяет одинаковые локальные ярлыки дат и явно это указывает. Тесты: 2026-12-06T07:59Z (Los Angeles 05.12, последний закрытый 04.12; Jerusalem 06.12, последний закрытый 05.12), 08:00Z (оба 06.12), переходы DST весной/осенью, demo после 72h wall time не создаёт ложный DATA_STALE; advance simulation clock на 37h без refresh создаёт stale; lease expiry действует независимо от frozen clock.

## 5. Модель данных

UUID PK для внутренних сущностей; timestamptz UTC; даты бизнеса — local date аккаунта с IANA timezone; денежные величины NUMERIC(20,6), курсы NUMERIC(20,10), quantities integer >=0; расчёты Decimal, округление только при показе (ISO currency minor units). NULL = неизвестно/неприменимо, не ноль. JSONB для версионированных evidence и payload; schema validation. Foreign keys и индексы обязательны. Все таблицы ниже имеют id, workspace_id (кроме workspaces), created_at, а изменяемые — updated_at.

| Таблица | Поля, ограничения / уникальность |
|---|---|
| workspaces | name, base_currency, timezone, demo_as_of nullable (persistent simulation clock) |
| sessions | token_hash unique, expires_at, revoked_at |
| channel_accounts | channel enum SYNTHETIC/CSV/SHOPIFY/AMAZON, external_account_id, marketplace_code, timezone, currency, capabilities JSON, enabled; unique workspace/channel/external_account_id/marketplace_code |
| products | sku, title, category, priority bool, active; unique workspace/sku |
| listings | product_id, account_id, external_listing_id, warehouse_code, lead_time_days>=1, safety_buffer_days>=0, target_cover_days>=1, min_order_qty>=1, pack_size>=1, map_price nullable, map_currency nullable; unique account/external_listing_id/warehouse_code |
| suppliers | name, contact_label (business-only, optional) |
| inbound_shipments | listing_id, external_shipment_id, supplier_id nullable, expected_date, remaining_qty, status PLANNED/CONFIRMED/RECEIVED/CANCELLED; unique listing/external_shipment_id |
| inventory_snapshots | listing_id, observed_at, available_qty, reserved_qty nullable, inbound_qty_reported nullable, own_price, currency, has_buy_box nullable, comparable_offer_price nullable, source_import_id; unique listing/observed_at |
| daily_metrics | listing_id, business_date, currency, units_sold, orders, gross_revenue_ex_tax, discounts_ex_tax, refunds_ex_tax, cogs_net, marketplace_fees, fulfillment_cost, ad_spend, ad_revenue, returns_count, sessions, clicks, data_final, in_stock nullable, source_import_id; unique listing/business_date |
| fee_events | listing_id, external_event_id, business_date, order_ref opaque nullable, type FEE/PENALTY, actual_amount, expected_amount nullable, currency, reason_code, source_import_id; unique listing/external_event_id |
| exchange_rates | rate_date, from_currency, to_currency, rate>0, source; unique workspace/date/from/to |
| data_imports | source, content_sha256, schema_version, status, row_count, error_count, coverage JSON, errors JSON, completed_at; unique workspace/source/hash |
| rule_configs | listing_id nullable (workspace default), rule_type, enabled, params JSON, version; UNIQUE NULLS NOT DISTINCT (workspace_id, listing_id, rule_type), PostgreSQL 16; явно в Alembic (DDL или dialect option), тест дубля workspace default при listing_id=NULL |
| sync_runs | mode, as_of, status, source_summary JSON, rule_version, started_at, finished_at, error_code |
| analytics_results | run_id, listing_id, metrics JSON, quality JSON, forecast JSON; unique run/listing |
| incidents | listing_id nullable for account-level, account_id, rule_type, fingerprint, episode_no, business_state, workflow_state, severity, impact_kind, impact_amount nullable, currency nullable, evidence JSON, evidence_hash, last_seen_at, first_seen_at, resolved_at, last_evaluated_run_id, version; unique workspace/fingerprint/episode_no; partial unique fingerprint per workspace while business_state ACTIVE |
| incident_events | incident_id, run_id nullable, type, actor, old_state, new_state, evidence JSON; append-only |
| jira_links | incident_id unique, mode, issue_key, issue_url, external_status_id, sync_state, last_synced_at, correlation_id unique; unique workspace/mode/issue_key |
| ai_analyses | incident_id, evidence_hash, provider, model, prompt_version, output JSON, status, created_at; unique incident/evidence_hash/prompt_version |
| ai_digests | business_date, run_id unique, provider, output JSON, quality |
| jobs | kind, workspace, payload JSON, idempotency_key, status, attempts, available_at, lease_until, error; unique workspace/idempotency_key |
| outbox_events | event_key unique within workspace, incident_id, action, payload JSON, status, attempts, available_at, lease_until, last_error |
| webhook_receipts | provider, delivery_id, payload_hash, received_at, processed_at; unique workspace/provider/delivery_id |
| audit_events | actor, event_type, correlation_id, resource_id, metadata JSON; append-only, no secrets/PII |
| simulator_runs | scenario, baseline_id, idempotency_key unique within workspace, status, as_of, run_id |

listing_id distinguishes warehouse-specific stock; a shared physical stock pool must be mapped once, not summed across sales channels. R1 assumes distinct stock pools per listing; CSV rejects duplicates for same pool, shared-stock allocation deferred. Every business FK validated within same workspace (composite FK or scoped validation + integration tests). Indexes: daily_metrics(listing_id,business_date desc), snapshots(listing_id,observed_at desc), incidents(workspace_id,business_state,severity), jobs/outbox(status,available_at) (outbox index from stage4), incident_events(incident_id,created_at). Migrations additive. No production cleanup by cascade reset.

## 6. Connector and import contracts

```python
class BaseChannelConnector(Protocol):
    def capabilities(self) -> ConnectorCapabilities: ...
    async def fetch(self, request: FetchRequest) -> NormalizedBatch: ...
```

FetchRequest = account_id, as_of UTC, date_from/date_to inclusive, cursor optional. NormalizedBatch = schema_version, account_id, fetched_at, coverage (dataset status COMPLETE/PARTIAL/UNSUPPORTED/FAILED, business dates and watermark), products/listings/snapshots/metrics/shipments/fee_events/fx_rates arrays and next_cursor. Capabilities boolean for INVENTORY, SALES, ADS, PRICING, FEATURED_OFFER, FEES, PENALTIES, INBOUND. Unsupported != zero. Errors: retryable, permanent, unauthorized, rate_limited; no silent fake data. Pagination, dedup based on external key, rate limiting, timeout; no external mutations. All normalization before persistence.

### 6.1 CSV v1 (canonical, independent of vendor)
Upload ZIP containing named UTF-8 comma-separated CSV files, or single CSV with dataset query parameter. ZIP extraction in memory, reject path traversal, nested archives, absolute names, duplicates, symlinks, expanded size > 20MB, >100k combined rows. ZIP required for demo full imports; single file permits incremental refresh. Header exact; order may vary; empty optional fields mean NULL. Decimals dot, booleans true/false, date YYYY-MM-DD, ISO timestamps with offset, ISO currency codes. Keys refer to existing rows or rows in same batch. Account configuration is created by admin/seed; not implicitly inferred.

| File | Columns (suffix ? optional) |
|---|---|
| products.csv | sku,title,category?,priority,active |
| listings.csv | sku,external_listing_id,warehouse_code,lead_time_days,safety_buffer_days,target_cover_days,min_order_qty,pack_size,map_price?,map_currency? |
| inventory.csv | external_listing_id,warehouse_code,observed_at,available_qty,reserved_qty?,inbound_qty_reported?,own_price?,currency,has_buy_box?,comparable_offer_price? |
| daily_metrics.csv | external_listing_id,warehouse_code,business_date,currency,units_sold,orders,gross_revenue_ex_tax,discounts_ex_tax,refunds_ex_tax,cogs_net?,marketplace_fees?,fulfillment_cost?,ad_spend?,ad_revenue?,returns_count?,sessions?,clicks?,data_final,in_stock? |
| inbound.csv | external_listing_id,warehouse_code,external_shipment_id,expected_date,remaining_qty,status,supplier_name? |
| fees.csv | external_listing_id,warehouse_code,external_event_id,business_date,order_ref?,type,actual_amount,expected_amount?,currency,reason_code? |
| fx.csv | rate_date,from_currency,to_currency,rate,source |

Import preview validates entire batch without writes and returns counts, warnings and max 100 row errors (file,row,column,code,message). Commit reruns validation, all-or-nothing transaction; record rejected imports separately; no partial updates. Natural-key upsert, repeat identical payload returns previous successful import id; changed payload permits correction only for same natural key and explicit import commit. Missing files do not delete data; mark coverage partial. Reject duplicate natural keys within batch and conflicting currency/invalid timestamps/future snapshot beyond as_of for simulation. Record source and import ID. CSV mapping of actual Priority/Shopify exports is a separate human-confirmed transformation, not claimed native format. Provide samples, schema doc, and CLI validate/import. No PII fields allowed.

## 7. Inventory intelligence

Calculations per listing/stock pool, only historical closed business dates preceding as_of. Default window 7/30 days. Eligible days = complete, in_stock=true; missing/unknown/out-of-stock days excluded. Minimum 5 eligible days in last 7 and 20 in last 30; if only 30 sufficient use Avg30 with LOW_CONFIDENCE; otherwise insufficient. Demand = sold units, not order count. velocity = 0.6*Avg7 + 0.4*Avg30 when both sufficient. No arbitrary smoothing for R1. velocity=0 with sufficient data => DoS=null reason NO_DEMAND, no stockout risk unless known backorders (not modeled in R1). Unknown demand => UNKNOWN. Positive velocity and available=0 => DoS=0. available_qty already excludes reserved; never subtract reserved twice.

### 7.1 Projection
DoS = available_qty / velocity (fractional), display 1 decimal. Compute 90 days projection day-by-day starting day 0: stock on opening day includes dated CONFIRMED remaining inbound arriving by that day; overdue confirmed shipments not counted until ETA corrected; PLANNED/unknown ETA not counted, raise data warning; exclude RECEIVED/CANCELLED. Never add reported inbound aggregate on top of shipments. For each future day: projected signed balance = previous balance + confirmed receipts - forecast demand; projected unmet demand = max(0,demand - max(0,opening balance)); for physical stock use max(0,opening balance-demand), no carry of lost sales; signed balance only separate diagnostic if needed. Day 0 uses snapshot as opening stock and forecast begins day 1; zero stock today is immediate depletion. ETA day 1 receipt before demand; document this assumption. first_shortage_day = first day unmet >0 (or 0 if available=0). first_buffer_breach_day = first closing stock <= velocity*safety_buffer_days. No shortage within 90d => null + HORIZON_LIMIT.

Risk: CRITICAL if first_shortage_day <= lead_time_days; WARNING if no critical and shortage within lead_time+safety_buffer OR safety stock breached before lead_time; HEALTHY otherwise. UNKNOWN if metrics or snapshots stale/missing, do not auto-resolve. lead_time+safety_buffer+target_cover must <=90 days in R1. Stockout incident on WARNING/CRITICAL regardless of financial estimate.

Reorder target at day L = velocity*(target_cover_days+safety_buffer_days). Use signed net expected through L for deficit including lost demand only as planning signal; actual reorder uses physical projected stock at L (post demand). Include confirmed future receipts within cover window by daily projection: quantity = max(0, maximum cumulative demand plus safety stock minus projected available at L minus cumulative confirmed receipts for each day L..L+target_cover (at day L cumulative future demand and receipts are zero)); round positive quantity up to pack multiple and MOQ. If shortage on or before L, flag expedite required; normal order cannot prevent prior shortage. Zero recommendation if no gap and no buffer breach. No automatic PO submission.

Evidence: as_of, windows eligible counts, velocity, available, receipt dates/quantities, thresholds, projection, confidence, recommendation; persist rule version. Financial exposure = estimated unmet units on first shortage day * average realized net unit revenue (30d, valid data, positive units), profit estimate only if complete contribution data. Label estimates and do not aggregate incompatible impact types.

## 8. Financial analytics and anomalies

Daily numbers excluding sales tax/VAT from normalized inputs; no tax advice or imputation. Net Revenue = gross_revenue_ex_tax - discounts_ex_tax - refunds_ex_tax. COGS net must already include returned inventory adjustment; no subtraction of returns count. Contribution Profit = Net Revenue - cogs_net - marketplace_fees - fulfillment_cost - ad_spend. Contribution Margin % = profit/net revenue*100 only net revenue>0. ROAS=ad_revenue/ad_spend; ACOS=100*ad_spend/ad_revenue; TACoS=100*ad_spend/net_revenue; denominator <=0 => null reason ZERO_DENOMINATOR. Conversion = orders/sessions where known and positive. Returns rate=returns_count/units_sold where known (events may belong to older orders; label period ratio). All financial KPIs null if required inputs incomplete; display coverage and do not treat missing ad data as zero. Aggregate ratios from summed numerators/denominators; never average ratios. No double count fee_events in financial aggregates (daily_metrics is reporting source; fee_events evidence only).

FX: use exact date from/to rate, or latest preceding rate no older than 7 calendar days; same currency rate=1; no automatic triangulation in R1. Missing FX => exclude affected values from consolidated totals and mark PARTIAL with excluded currency/count. Original amounts retained. Currency options USD/EUR/ILS/CAD/GBP; fixtures provide all needed pairs; manual import, no external rate API in R1. Use business_date for historical amounts, as_of local date for impact estimates.

Anomaly detection: use preceding 14 complete daily observations (date window 14 calendar days excluding evaluation day), minimum 10; population σ, z=(current-mean)/σ; zero σ => z null, relative/absolute threshold still evaluated; baseline zero => relative null. Current must be finalized and fresh. ACOS spike default: ACOS rises >=30% relative AND >=5 percentage points versus baseline, ad_spend >=50 original currency units, current ad revenue <=110% baseline ad revenue. If σ>0 additionally z>=2; σ=0 use thresholds alone. Conversion drop: current <=70% baseline, >=2pp drop, sessions>=100, z<=-2 if σ>0. Returns anomaly: rate rises >=50% AND >=3pp, units_sold>=20, z>=2 if σ>0. Require denominators valid; no incident when insufficient. Discrete thresholds configurable per listing; workspace defaults fallback. Threshold values in original listing currency, not USD unless account USD. Reports display data quality.

## 9. Rule catalogue and outcomes

Реестр правил подключается поэтапно: INV_STOCKOUT и DATA_STALE (3–4; stale только inventory/sales prerequisites), ADS_ACOS/SALES_CONVERSION/SALES_RETURNS (7), PRICE_MAP/OFFER_LOST/FEE_VARIANCE/SLA_PENALTY (8). Ни одна отсутствующая capability не считается устаревшей. All rules run on latest eligible data, return RuleResult(rule_type, scope, condition TRUE/FALSE/UNKNOWN, severity, evidence, impact kind/amount/currency, evaluated_at, version). FALSE is only emitted when necessary data is complete, current and condition is confirmed absent. UNKNOWN cannot resolve existing incidents. Rule disabled => suppress future evaluations, no implicit resolve.

| ID | Trigger | Severity | Impact / resolution |
|---|---|---|---|
| INV_STOCKOUT | §7 WARNING or CRITICAL | same | REVENUE_AT_RISK; healthy fresh projection resolves |
| ADS_ACOS | §8 ACOS spike | WARNING; CRITICAL if excess spend >=250 | EXCESS_AD_SPEND=max(0,spend-baseline ACOS fraction*ad revenue); two distinct finalized healthy business days resolve |
| SALES_CONVERSION | §8 conversion drop | WARNING | no reliable loss estimate; two healthy days |
| SALES_RETURNS | §8 returns anomaly | WARNING | no reliable loss estimate; two healthy days |
| PRICE_MAP | configured MAP price and comparable advertised offer in same currency below MAP; if no comparable offer => UNKNOWN | WARNING | no automatic violation/legal judgment; two distinct healthy snapshots resolve |
| OFFER_LOST | prior distinct snapshot true, current false; once active, condition remains TRUE while has_buy_box=false; resolves when fresh true | CRITICAL | REVENUE_AT_RISK=velocity*net unit revenue, assumption all expected sales exposed; recovery on fresh true |
| FEE_VARIANCE | expected>0 and (actual-expected)/expected>5%, same currency; group by stable fee event | WARNING; CRITICAL if excess>=100 account currency | ACTUAL_CHARGE_VARIANCE=actual-expected (one-time, not daily); resolve when corrected or manually confirmed reconciled |
| SLA_PENALTY | explicit penalty event amount>0 | CRITICAL | CONFIRMED_CHARGE amount, one-time; resolve only correction or documented manual reconciliation |
| DATA_STALE | last successful complete data past DATA_STALE_HOURS or missing | WARNING | none; fresh required data resolves |

Rule scope: listing for inventory/ads/sales/price/offer; fee/penalty fingerprint includes external_event_id; data stale scope account+dataset. Multiple active rules may coexist, never add all impact values into protected margin. Financial impact amount may null; priority: CRITICAL first, then WARNING, then comparable impact amount converted with FX, then first_seen_at/id. Dashboard reports separate exposure types; no claim of saved money. MAP is an observed price-policy deviation, not determination of wrongdoing or recommendation to enforce an unlawful agreement.

## 10. Incident management

Fingerprint SHA256 canonical tuple workspace, account, listing or account scope, rule type, fee event/dataset when applicable. One active episode per fingerprint enforced at DB level (partial unique index + conflict retry). New occurrence after RESOLVED => episode_no+1 and new task; no reuse of closed Jira ticket. Same evidence hash => no new comment or analysis. Canonical evidence hash excludes run_id/evaluation timestamp, includes underlying observation IDs, rules and relevant values. Rule evaluations transactional with state/event/outbox; lock by fingerprint or serialize workspace sync. Repeat run has no duplicate state event.

Business state ACTIVE/RESOLVED. Workflow state OPEN/ACKNOWLEDGED/IN_PROGRESS/SNOOZED/DISMISSED/DONE. Separate Jira sync state NOT_CONFIGURED/PENDING/SYNCED/ERROR/UNKNOWN_REMOTE. On TRUE create ACTIVE/OPEN; update evidence/severity on active; meaningful change threshold DoS drop >=2 days, severity changed, impact changed >=20% and >=10 currency units, or new fee correction. Update evidence every fresh run; only meaningful changes enqueue comment. On FALSE evaluate resolution count; repeated same observation does not increment; UNKNOWN preserves status and adds quality warning. Resolved records timestamp, workflow DONE unless dismissed; no reactivation of episode. Manual dismissal records reason, operator, expiry optional; does not change business state, suppresses notifications until expiration or severity escalation. Snooze until timestamp, same behavior. ACK/IN_PROGRESS manual actions require current version (optimistic concurrency). Fee reconciliation requires explanation and evidence reference, sets resolved reason MANUAL_RECONCILIATION; audit persists. Other manual close is workflow only, never claims business recovery. If Jira manually Done while risk active, show mismatch and allow explicit reopen/request; do not create duplicate or silently override user. Auto-close only product-confirmed resolution and enabled policy.

Events: DETECTED, EVIDENCE_UPDATED, SEVERITY_CHANGED, ACKNOWLEDGED, SNOOZED, DISMISSED, RESOLVED, JIRA_LINKED, JIRA_STATUS_CHANGED, JIRA_SYNC_FAILED, AI_GENERATED. Append-only. Status change via service, not direct ORM updates from connectors.

## 11. Jobs, scheduler, reliable side effects

API POST sync enqueue returns 202 and job_id; worker executes. Single active sync per workspace across scheduled/manual/simulator, database advisory lock or unique active slot. POST duplicate Idempotency-Key with different payload => 409; same payload => same job. Scheduled key workspace+local scheduled UTC instant; missed run coalesce, max 1 catch-up. Jobs PENDING/RUNNING/SUCCEEDED/PARTIAL/FAILED, lease heartbeat every 15s and reclaim expired after 60s; max 3 attempts; exponential backoff 2/10/30s with jitter and Retry-After. DB SELECT FOR UPDATE SKIP LOCKED claim. Stop graceful on SIGTERM. Job timeout 300s; retry persisted stage checkpoints or repeat deterministic transactional computation; external actions separate. Stale worker must not mark newer lease successful (lease token check).

For SYNTHETIC accounts, seed once and subsequent syncs read persisted scenario inputs without overwriting them; all demo evaluations use stored demo clock, not wall clock. CSV sync evaluates last committed data without reimport. Pipeline выполняет только доступные на текущем этапе модули: stage 3 through persisted inventory analytics (no incident), stage 4 adds incidents/outbox, stage 5 dispatch Jira, stage 6 AI/digest, stage 7/8 extend rules. No fake calls for absent modules. Pipeline: ingest/normalize → coverage validation → persist snapshot → analytics/results → evaluate rules → incident/events/outbox transaction → generate AI jobs for meaningful evidence changes → dispatch Jira → digest. LLM/Jira outage does not block deterministic results; pipeline PARTIAL with visible reason if external action pending. No external HTTP inside business transaction. Stage 3 has no outbox table/dispatcher: jobs finish after persisted analytics; stage 4 stores outbox without dispatch until stage 5. Stage 5 dispatcher reconciles queued events against current episode state before first send: if episode already resolved and no remote issue, mark obsolete create/update/resolve as skipped; never create a stale ticket merely because integration was added later. Worker outbox separate polling; event keys deterministic by episode/action/evidence_hash. Bounded concurrency 4 external requests, retry transient errors, permanent 4xx except 429 => ERROR. 429 Retry-After honored, 401/403 visible configuration error. Network timeout after non-idempotent Jira create => UNKNOWN_REMOTE, reconcile before retry (see §12). No blind retry. Dead letter after 3 safe attempts; operator retry only after issue fix.

## 12. Jira connector

TicketProvider: create_ticket, find_by_correlation, add_comment, get_ticket, get_transitions, transition. Implement Disabled, DryRun (persistent fake remote state, keys DEMO-1...), Live (httpx Jira Cloud REST v3). Basic Auth email/API token for single installation. HTTPS configured host allowlist, no redirects, no user-provided target URL. Validate project/issue type/required fields using metadata, status and priority mapping by IDs. Missing mapping => error.

- Create POST /rest/api/3/issue with project, issue type, summary, ADF version 1 description, labels skupulse and ska-<correlation hash>. Include rule, evidence, quality, financial estimate, action draft if available, backlink /incidents/{id}.
- Search by correlation label in configured project before create, using currently supported JQL endpoint. One result => link; multiple => conflict. Zero => create only if no previous ambiguous attempt. After timeout/crash following request mark UNKNOWN_REMOTE, reconcile via search after 15/60/300s; if still unknown, require operator manual reconciliation. Never blindly retry create. Stable correlation persists across restart.
- POST comments with deterministic event marker; after ambiguous result search comments before retry; otherwise manual reconciliation.
- GET transitions, use configured transition/status IDs only, POST transition only when needed. Default JIRA_AUTO_CLOSE=false; isolated demo enables it internally. No remote ticket deletions. AI draft generated later added once with deterministic marker.
- Poll linked issues every 300s; map external status IDs, ignore older observations; manual Done updates workflow only, show mismatch while business active. Missing issue => ERROR, not recreation.
- Optional manually configured admin webhook on public HTTPS: verify raw-body HMAC using Jira documented signature header, constant-time, reject missing/invalid signature, validate project and mapped issue, dedup delivery ID or payload hash, enqueue fetch of current status (not blindly trust payload); 202 quickly. Polling fallback. Basic Auth cannot register dynamic webhooks. No automatic tunnels.
- DryRun simulates 429, timeout, invalid transition, manual Done; no network. Simulator never contacts live Jira. Optional actual Jira smoke with authorized test project: create labeled test issue, comment, read, transition only if permitted. Otherwise record SKIP. Contract tests mandatory.
- Official references: https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/ ; https://developer.atlassian.com/cloud/jira/software/webhooks/ ; https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-webhooks/ . Verify current search, metadata, ADF, signature details before implementation.

## 13. AI intelligence

Provider protocol async generate(task,evidence,schema,request_id). Mock deterministic templates; OpenAI/Gemini official structured output API, configured model, no hardcoded model name. Timeout 20s, max 1 retry, budget per run; fallback mock flagged FALLBACK. Cache by incident/evidence_hash/prompt_version; do not overwrite successful output with failure. Status PENDING/READY/FALLBACK/FAILED; source/model/prompt version/date recorded. AI advisory only; copy draft, never send it.

Input whitelist: rule ID, anonymized listing reference, dates, computed metrics, evidence IDs, missing fields, supplier display label, verified order references; no secrets, raw CSV, PII. Treat imported texts as untrusted. No tools, URL fetching, arbitrary prompt input. Pydantic extra=forbid, bounded strings/arrays; reference IDs must exist. Numeric claims inserted by deterministic rendering, not freely generated. Invalid references/schema => retry/fallback.

Incident schema:
- facts 1..10 objects {evidence_id,explanation<=300 chars}
- hypotheses 0..5 {description<=300,evidence_ids[],confidence LOW/MEDIUM/HIGH,missing_data[]}; HIGH only direct evidence
- recommended_actions 1..5 {action_type REVIEW/EXPEDITE/REORDER/CHECK_ADS/CHECK_FEES/CHECK_OFFER/REQUEST_DATA,explanation<=300,evidence_ids[]}
- draft null or {kind PO_REQUEST/FEE_DISPUTE,subject<=150,body<=2000,evidence_ids[]}; quantity and ETA deterministic, dispute only verified fee evidence/order refs, no guaranteed refund
- limitations 0..5 strings <=200.

Daily digest up to 5 entries, fewer when insufficient data: {incident_id,evidence_ids,headline,explanation,recommended_action}; priority sorted before model, data coverage and timestamp mandatory. No incidents => clear message, not fabricated insights. AI failures do not change severity or resolution.

## 14. REST API

Prefix /api/v1; UUID strings; Decimal/money serialized as strings; ISO UTC timestamps; X-Request-ID. Error envelope {error:{code,message,details:[]},request_id}. 401 unauthenticated,403 CSRF/forbidden,404 unknown/scoped out,409 conflict,413 too large,422 invalid,429 throttled,503 unavailable. Pagination {items,total,limit,offset}, default 50 max 200; stable sort with ID tiebreak. Export docs/openapi.json upon changes.

| Method/path | Request | Response |
|---|---|---|
| GET /health/live | none | process alive |
| GET /health/ready | none | DB/migrations ready; external providers not blocker |
| POST /auth/login | password | cookie, csrf_token |
| GET /auth/session | none | mode, csrf_token |
| POST /auth/logout | csrf | 204 |
| GET /settings | none | timezone,currency,rule/integration health; no secrets |
| PATCH /settings | timezone?,base_currency?,jira_auto_close? | updated; live auto close also requires env opt-in |
| GET /accounts | pagination | accounts/capabilities/coverage |
| GET /catalog/listings | account_id?,q?,pagination | listing_id,sku,title,account,warehouse,priority,active |
| POST /accounts | name,channel=CSV,external_account_id,marketplace_code,timezone,currency | 201 |
| GET /rules | listing_id? | effective rule configs |
| PUT /rules/{rule_type} | listing_id?,enabled,params,expected_version | updated or 409 |
| POST /imports/preview | multipart account_id,dataset?,file | validation report, hash |
| POST /imports/commit | same + expected_hash | 201/200 duplicate/422 rejected |
| GET /imports | pagination | history |
| POST /sync/run | account_ids?, Idempotency-Key | 202 job_id, conflicting active run 409 |
| GET /jobs/{id} | none | status,stage,progress,error,run_id |
| GET /dashboard/overview | currency,days=7/30,account_id? | totals,coverage,series,counts,impact by kind,as_of |
| GET /dashboard/digest/latest | none | latest digest or null |
| GET /inventory/runway | account_id?,risk?,priority?,q?,pagination | listing,stock,velocity,dos,shortage,risk,reorder,quality,incident nullable until stage4 |
| GET /inventory/{listing_id}/forecast | none | 90-day curve, receipts, evidence |
| GET /incidents | business_state?,workflow_state?,severity?,rule_type?,account_id?,pagination | summaries |
| GET /incidents/{id} | none | evidence,impact,states,AI,Jira |
| GET /incidents/{id}/events | pagination | timeline |
| POST /incidents/{id}/actions | action ACK/START/SNOOZE/DISMISS/UNSNOOZE/RECONCILE,expected_version,reason?,until? | updated or 409/422 |
| POST /incidents/{id}/jira/retry | expected_version | 202; safe reconciliation only for UNKNOWN_REMOTE |
| POST /incidents/{id}/jira/link | issue_key,expected_version | verified project/correlation link |
| POST /simulator/trigger | scenario,Idempotency-Key | 202 demo-only |
| POST /simulator/reset | confirm:true,Idempotency-Key | 202 demo-only; active job 409 |
| POST /webhooks/jira | raw signed payload | 202/200 duplicate/401 invalid |

Common DTO: quality {status COMPLETE/PARTIAL/STALE/UNKNOWN,reasons[],coverage_percent nullable,as_of nullable}; money {amount nullable,currency}; impact {kind,amount,currency,period DAILY/ONE_TIME/NONE,estimated,assumptions[]}; forecast point {day,date,opening_qty,receipts,demand,closing_qty,unmet_qty}; progress 0..100. Read APIs use persisted latest completed run, not recompute. Empty returns arrays/null. Typed frontend contracts generated from OpenAPI or checked against it.

## 15. UI

Вертикальный rollout: shell/login (1), каталог и импорт (2), Inventory Runway + минимальный Overview и два demo действия (3), Incidents (4), Jira статусы (5), AI и digest (6), finance dashboard (7), pricing/fee evidence (8), полный UI и сценарии (9). До соответствующего этапа не показывать пустые нефункциональные кнопки/ссылки; поля ещё не реализованной аналитики отсутствуют либо явно обозначены Not available in this release. Никаких frontend-заглушек, имитирующих результат API.

English, responsive 1280px/360px, accessible keyboard and labels, loading/empty/error states. Header mode badge DEMO/LOCAL, data timestamp, sync, Refresh, date/currency; sidebar. No frontend fabricated data.

- Overview: Net Revenue, TACoS, At-Risk SKUs, Active Incidents cards; Contribution Profit separately. Revenue/Ad Spend/Contribution Profit time series (null gaps), digest, quality warning, exposure categories apart. Account/currency/range filters.
- Inventory Runway: account/risk/priority/search, severity then shortage sort, SKU/channel/stock/velocity/DoS/shortage/lead/reorder/quality/Jira. Forecast drawer with receipt markers, assumptions and confidence. Unknown N/A.
- Incidents: filter type/states/severity, detail /incidents/:id, separate business/workflow/Jira badges, evidence, estimated impact, AI facts/hypotheses/draft copy, timeline, manual actions with reason/version, mismatch and retry. Fake Jira badge not clickable real link.
- Data & Settings: accounts/capabilities, upload preview/errors/commit/history, rule edit, timezone/currency, integration health; no secret input in R1.
- Login local mode; simulator panel demo only, reset confirmation; poll active jobs every 2s until terminal, disable controls during conflict. Request ID in error toast, preserve last data.

## 16. Crisis Simulator

Isolated demo workspace; prohibited local mode. Seed 25 products/listings, 2 accounts Amazon-like USD and Shopify-like EUR, 60 closed dates before DEMO_AS_OF, fixed seed/IDs and clock, complete FX, baseline all supported rules healthy; unsupported capabilities => UNKNOWN, not DATA_STALE; DATA_STALE applies only to supported required datasets. All simulator calls mock LLM and dry-run Jira regardless live config. Reset only demo records, transactionally; reject while jobs active, never delete remote issues. Same idempotency key no change; same scenario with different key while already activated => 409. Scenario mutates inputs then runs ordinary pipeline, never inserts fabricated incidents. В этапе 3 доступны только FLASH_SALE и RESTOCK: проверяется риск и прогноз, без инцидентов/Jira; RESTOCK требует ранее применённый FLASH_SALE, а не ещё не существующий incident. Этап 4 добавляет создание/resolve реального локального инцидента тем же pipeline; этап 5 добавляет dry-run Jira; этап 6 — AI. Этапы 7/8 добавляют AD_BURN и FEE_AND_OFFER соответственно, этап 9 проверяет весь набор. До этапа 5 никаких внешних Jira вызовов, до этапа 6 никаких AI вызовов; API schema допускает отсутствующие links/analysis. В demo simulator endpoints используют исключительно mock/dry-run, не live.

| Scenario | Fixture mutation | Expected |
|---|---|---|
| FLASH_SALE | FLASH-001 baseline available240, lead12, buffer3, velocity10; replace latest two days sold 10→40, available130, no inbound | velocity=0.6*(130/7)+0.4*(360/30)=15.942857..., shortage day9, critical, one issue, expedite |
| AD_BURN | ADS-001 14 prior days ad revenue1000/spend180; current revenue1000/spend470; unchanged orders | ACOS18→47, critical, excess290, one issue |
| FEE_AND_OFFER | FEE-001 Buy Box true→false; same-currency fee expected1000 actual1120 USD | two critical incidents, two issues, daily exposure vs one-time variance |
| RESTOCK | after FLASH_SALE, add900 to available130, fresh snapshot, no double counted shipment | healthy, original episode resolved, same dry-run Jira Done |

Baseline stock DoS 24, first shortage day25. Other inputs unchanged to avoid unexpected rules. Audit mutations and run ID. make demo-check: reset→flash→repeat sync→restock→reset→ads→reset→fee/offer; assert counts and no live network. Local 25-listing processing target <=3s with mock (advisory; external latency not guaranteed).

## 17. Quality, security, operations

- Unit tests pure calculations, Decimal, date boundaries, missing/zero denominators, ETA ordering, rule thresholds, state and AI grounding.
- Integration real PostgreSQL 16, not SQLite: migrations, unique constraints, transactional import, scoped queries, leases, outbox recovery, webhook signature/dedup/order, mocked HTTP errors, auth/CSRF.
- Frontend Vitest/React Testing Library and Playwright against Compose. No paid keys in CI. Explicit optional live smoke tests with reason.
- CI Ruff format/check, Pytest, npm ci, lint/typecheck/unit/build, e2e, compose config. Coverage >=85% domain/analytics/incidents and >=75% backend overall by stage10.
- Reference 4 vCPU/8GB RAM; 1000 listings × 60 records rules run <=60s mock/disabled providers; P95 overview/list <=500ms across 100 local requests after warmup. Report environment and measurements. Avoid N+1; advisory demo <=3s.
- Auth/CSRF/tenant filters, CSP/frame-ancestors deny, same-origin CORS, sanitize logs, payload limits, dependency/secret scans, least DB privileges, external host validation, no secrets sent to LLM. No automatic cloud deployment.
- JSON logs event/run_id/request_id/incident_id/elapsed/status/error; last sync/queue age/failures/provider health. Audit retention 90d target, manual cleanup documented; no automatic deletion real data. pg_dump/restore rehearsal on test DB. Document stop of outbound worker and graceful shutdown; already sent requests cannot be recalled.

## 18. Нормативный план разработки

Все задачи обязательны кроме прямо обозначенных optional. Номера неизменны в рамках v1.1. Каждый этап 1–9 включает unit/DB migration/regression и UI tests для добавленной функциональности; финальные coverage/benchmark/backup остаются на этапе 10. Зависимости 1–10 строго последовательные; 11 и 12 зависят от 10, запускаются только явно. Каждый этап заканчивается проверкой, обновлением DEVELOPMENT_STATUS.md и остановкой. Makefile: up/down/migrate/lint/test-unit/test-integration/frontend-check/e2e/demo-check/check-stage-N. Каждый check-stage-N выполняет обязательные проверки текущего и предыдущих завершённых этапов; добавлять команды по мере реализации. Не подменять тесты echo. Использовать отдельную тестовую БД.

### Этап 1 — Foundation & UI Shell (S01, зависимости нет)
- S01.1 Структура §3, AGENTS.md, DEVELOPMENT_STATUS.md, gitignore/env.example, lock-файлы, ADR-001, lint.
- S01.2 Settings, async DB, API/worker entrypoint, Alembic workspaces/sessions (demo_as_of), health, request ID/error/logging, Clock Protocol и реализации §4.1.
- S01.3 Compose db/migrate/api/worker/web, nginx, health deps, persistent volume, localhost binding; англоязычный shell с навигацией только по готовым экранам, API health и mode.
- S01.4 Auth/CSRF/session/scoped dependency §4, login/logout/session, trusted APP_BASE_URL cookie Secure; seed workspace only if missing.
- S01.5 Typed API client/error handling, reusable loading/error/empty widgets, CI base lint/unit/build, Makefile, README, миграционные и auth-тесты.
Приёмка: clean docker compose up --build, live/ready 200, повтор миграции безопасен, restart сохраняет workspace/clock; local protected endpoint 401, CSRF reject, cookie HTTP/HTTPS flags verified, UI connected/login works, no secrets; timezone/DST and clock separation unit tests §4.1 (actual worker lease recovery tested stage3). make check-stage-1.

### Этап 2 — Data contracts, Import & Catalog (S02, зависит 1)
- S02.1 Миграции §5 channel_accounts–data_imports, scoped repos, constraints/indexes, account DTO.
- S02.2 Connector protocol/capabilities, CSV/ZIP parser, preview/commit, checksum, coverage, atomic validation/errors §6.
- S02.3 Synthetic fixtures 25 listings×60 local closed dates, two accounts, rates, target SKU, inbound/fees; CLI seed/validate/import, canonical samples.
- S02.4 Accounts/imports APIs; добавить GET /catalog/listings (account_id?, q?, pagination; listing_id,sku,title,account,warehouse,priority,active). UI Data & Settings: accounts/capabilities, upload preview/commit/errors/history; read-only Catalog table showing actual backend data.
- S02.5 data-contract.md, OpenAPI, backend tests and UI import/catalog tests.
Приёмка: 25 products/listings, 1500 daily rows; stable seed; identical hash idempotent; invalid row/FK/archive traversal rejects all writes; NULL distinct from zero; workspace isolation; fresh/upgrade migration; browser displays catalogue and validated CSV import with row errors. make check-stage-2.

### Этап 3 — Inventory вертикальный модуль (S03, зависит 2; R0.1)
- S03.1 Pure eligible windows, velocity, confidence, DoS §7; 90d projection, ETA, reorder MOQ/pack, impact and expedite.
- S03.2 Migrate rule_configs (NULLS NOT DISTINCT), sync_runs, analytics_results, jobs, simulator_runs, audit_events. Реализовать базовый durable worker/scheduler §11: leases, idempotency, retries, single active workspace run, snapshot/analytics persistence, sync/job endpoints. Пока нет incidents/outbox; не создавать фиктивные записи. Rule registry INV_STOCKOUT/DATA_STALE; сохранять results/evidence, не создавать инциденты.
- S03.3 Inventory APIs, minimal GET /dashboard/overview with At-Risk SKUs/quality/as_of, finance and incident metrics absent; settings/rules API для inventory, forecast and evidence.
- S03.4 Inventory Runway UI, forecast drawer, filters, reorder/quality; minimal Overview with stock risk, refresh, progress, timestamps. Реальный API без frontend fake data.
- S03.5 Simulator endpoints FLASH_SALE/RESTOCK/reset, persistent demo clock, isolated reset, ordinary pipeline, idempotency; UI buttons and progress. Other scenario names return 422 NOT_AVAILABLE_IN_RELEASE. RESTOCK requires applied flash, no incident prerequisite. Run tests and actual browser flow.
Приёмка: baseline 240/10=24 healthy; 200/20 +500 receipt day3 no shortage before day20; without receipt first shortage day11; FLASH day9 critical; reorder lead2,demand10,available20,target3,safety1,MOQ12,pack6 =>42; unknown not healthy; ETA/zero/OOS/missing data and no double counting tested; default rule duplicate rejected even NULL listing; 72h wall time no false stale and 37h simulated advance stale; leases recover. Browser reset→flash→critical forecast→restock→healthy; no external requests or fake ticket. make check-stage-3. R0.1: usable inventory prototype; capture actual screenshot.

### Этап 4 — Incident Engine вертикальный модуль (S04, зависит 3)
- S04.1 Migrate incidents/events/outbox; fingerprint, partial unique, business/workflow/delivery states/version; audit and jobs continued from stage3.
- S04.2 §10 state machine, observation dedup, atomic events/outbox create/update/resolve, snooze/dismiss expiry/escalation, recurrence, optimistic concurrency. Dispatcher not yet active, NOT_CONFIGURED. Implement two-observation resolution as generic reusable policy, fee reconciliation validation reserved until fee rules stage8.
- S04.3 Extend stage 3 worker pipeline after rules to incident evaluation; retain leases/idempotency and existing endpoints; incident list/detail/events/actions APIs, overview Active Incidents, incident links inventory.
- S04.4 Incidents list/detail/evidence/timeline/actions UI; separate statuses, unavailable Jira/AI sections hidden; inventory badges. Simulator ordinary pipeline now creates/resolves real local incident; update tests/docs.
Приёмка: concurrent sync no duplicate active incident; replay no new event/outbox; severity escalation update; UNKNOWN never resolves; flash creates one active incident, restock resolves same episode, recurrence new episode; two-observation policy unit test (same observation never increments); dismissal not resolution; stale version409; lease recovery and API idempotency regression; browser acknowledge/snooze/resolve timeline works. make check-stage-4. No Jira or LLM yet.

### Этап 5 — Jira Integration вертикальный модуль (S05, зависит 4)
- S05.1 Migrate jira_links/webhook_receipts; TicketProvider/Disabled/persistent DryRun.
- S05.2 Live REST v3 adapter §12 metadata/auth/ADF/search/create/comment/transition/polling, configured host.
- S05.3 Dispatcher retries/dead letter/UNKNOWN_REMOTE reconciliation, health, retry/link endpoints; ensure stage4 queued events consumed once; optional live writes explicitly authorized.
- S05.4 HMAC webhook/dedup/out-of-order, status mapping/mismatch, polling fallback.
- S05.5 Jira badges/detail/link/retry and mismatch UI, integration health/settings; simulator dry-run auto close, safe isolation; HTTP mocks and setup docs; optional live smoke.
Приёмка: browser flash→incident→one dry-run issue→restock→same issue Done; no duplicate replay; timeout after create/comment no blind retry; invalid signature reject, duplicate ignored; manual Jira Done not business resolved; 401/403/429/5xx/invalid transition covered; live missing config explicit error; optional live SKIP reason. make check-stage-5.

### Этап 6 — AI Intelligence & Digest вертикальный модуль (S06, зависит 5; R0.5)
- S06.1 Migrate ai_analyses/digests, provider protocol/schemas/prompt version, deterministic mock.
- S06.2 OpenAI/Gemini adapters §13 structured outputs, budget, timeout/fallback, evidence/numeric validation.
- S06.3 AI jobs on evidence change, digest, optional dedup Jira draft comment. Initially inventory recommendations/PO draft; generic contract supports fee draft, activated stage8. No AI authority to change state.
- S06.4 Digest API/Overview brief and incident AI facts/hypotheses/action draft/copy UI, provider health, fallback labels.
- S06.5 Tests malicious strings, invalid JSON/refs, outage/quota/replay; full browser inventory cycle plus AI; docs.
Приёмка: deterministic mock, valid evidence, no invented incidents, fallback on invalid output, cache no duplicate jobs, secrets absent, AI doesn't change severity/state; no default network; optional actual provider smoke. Browser flash→one incident→one Jira dry-run issue→AI draft→restock→resolved; screenshots and short reproducible walkthrough; make check-stage-6. R0.5 ready for portfolio.

### Этап 7 — Sales, Ads & Finance вертикальный модуль (S07, зависит 6)
- S07.1 §8 formulas, FX/coverage, anomaly engine, ADS_ACOS/SALES_CONVERSION/SALES_RETURNS, typed versioned thresholds and stale datasets; persisted results/evidence/impact.
- S07.2 Extend existing incident + Jira + AI workflow to new rules; two distinct finalized healthy days resolution; ad evidence hypotheses; no unsupported causality.
- S07.3 Full overview financial cards/charts, currency/date/account filters, rules editing; incident evidence for ads/sales, quality and exposure categories.
- S07.4 Enable AD_BURN scenario through existing pipeline/UI; tests numeric cases, missing FX, aggregation, regression.
Приёмка: net revenue1000-50-100=850; COGS300 fees100 fulfillment50 ads100 => contribution300; revenue400/spend100 (ad revenue) => ROAS4,ACOS25%,TACoS100/850*100; zero denominator null; missing costs null; ratio of sums; FX partial; ACOS18→47 excess290 and one critical incident/issue; repeat no duplicate; two distinct healthy days required; currency switch updates real charts; make check-stage-7.

### Этап 8 — Pricing, Fees & Compliance вертикальный модуль (S08, зависит 7)
- S08.1 PRICE_MAP/OFFER_LOST/FEE_VARIANCE/SLA_PENALTY §9, evidence and distinct daily/one-time impacts; enabled capabilities only, no fabricated penalties.
- S08.2 Connect to incidents/AI/Jira; fee/penalty manual reconciliation with reason and evidence; confirmed fee dispute drafts; no external commercial action.
- S08.3 UI rule configuration and incident details for pricing/fees, evidence and impact types; data quality, filter/sort. Enable FEE_AND_OFFER scenario through ordinary pipeline/UI.
- S08.4 Contract/unit/DB/UI tests, docs and regression.
Приёмка: 1000→1120 fee yields120 one-time; lost Buy Box transition produces separate daily exposure; exactly two critical incidents/issues on combined scenario; no duplicate; unsupported capabilities no false incident; fee reconcile requires reason; fresh true resolves lost offer; MAP observed not legal conclusion; draft evidence validated; make check-stage-8.

### Этап 9 — Integrated Simulator & UX Polish (S09, зависит 8)
- S09.1 Verify all four scenarios and isolated reset, persistent clock, idempotency, audit, no live effects; consolidate earlier implementation, do not rewrite.
- S09.2 Complete four English screens §15, all filters, responsive 360/1280, keyboard, errors/loading/empty/quality, job progress, real backend; remove only obsolete temporary catalog navigation if functionality preserved.
- S09.3 E2E full suite: login/import→sync→forecast→ack→AI draft copy, scenario resets and repeat/restart, invalid import row error, 401/409, currency filters. Add make demo-check.
- S09.4 docs/demo.md, actual screenshots; final polish before hardening.
Приёмка: baseline healthy, flash one critical issue, repeat no dup, restock same episode and fake issue Done, ads one critical, fee/offer two; reset reproducible; local simulator403; no live calls even configured; conflict while active; all four screens API-backed, mobile/keyboard verified. make check-stage-9.

### Этап 10 — R1 Hardening & Portfolio (S10, зависит 9)
- S10.1 Security review §17, scan, tenant boundary, backup/test restore, error recovery.
- S10.2 Full CI, coverage thresholds, benchmark1000×60 and P95; record setup/results.
- S10.3 Clean install and upgrade, no paid keys, all demos and regression; explicitly report optional live smoke.
- S10.4 English README business problem/architecture/stack/quickstart/screenshots/modes/data/formulas/limits/tests; actual 45-second demo recording if available, else real screenshots + reproducible walkthrough. No fake screenshots. Complete architecture/data/API/operations/Jira/ADR docs.
- S10.5 Final check §19; no TODO/stubs in scope; release R1 ready, 11/12 pending; tag only with user authorization.
Приёмка: make check-stage-10; mandatory tests/coverage/performance pass, no critical/high unresolved security defects unless user accepts; clean local deployment. No automatic publication.

### Этап 11 — Shopify live read-only (S11, зависит 10, отдельная команда)
- S11.1 Verify current GraphQL Admin API version, authorized store/scopes read_inventory/read_orders and required product access; document history limits/pagination/rate.
- S11.2 Read-only adapter variants/inventory per location, order line units, revenue/refunds normalization, currency/timezone, coverage. Ads/BuyBox/penalties unsupported unless verified. No PII.
- S11.3 Contract fixtures + actual authorized read smoke, reconcile exported inventory/sales totals, retry/rate limit, config docs.
Приёмка: actual permitted listing/snapshot/order observations persisted and reconciled, no mutations, unsupported no false alerts; missing credentials => BLOCKED, not fake DONE. make check-stage-11. Official docs https://shopify.dev/docs/api/admin-graphql/latest/objects/InventoryLevel ; https://shopify.dev/docs/api/admin-graphql/latest/objects/Order .

### Этап 12 — Amazon live read-only (S12, зависит 10, отдельная команда)
- S12.1 Verify permitted SP-API seller/test access, roles/marketplace/report types/FBA inventory; separately Ads API approval and coverage. Missing access recorded.
- S12.2 Read-only FBA inventory and sales reports adapter, mapping listing/region/warehouse/currency, bounded report polling/token refresh, no PII. Pricing/Featured Offer and fees/penalties only verified fields. Ads independent client with documented attribution windows.
- S12.3 Mock fixtures and actual authorized smoke per capability, reconcile data with source; throttle/retry/partial coverage docs.
Приёмка: actual inventory/sales fetch, every implemented capability verified; no mutations; lack of Ads approval => BLOCKED full R3, record completed subtasks; R1 unaffected. make check-stage-12. Official docs https://developer-docs.amazon.com/sp-api/docs/onboarding-overview ; https://developer-docs.amazon.com/sp-api/docs/fba-inventory-api ; https://advertising.amazon.com/about-api .

## 19. Release R1 acceptance checklist

- [ ] Clean start, migrations, persistence, no paid keys.
- [ ] 25 listings×60 dates, two accounts, reproducible seed.
- [ ] CSV validation and atomic import, correct missing/unsupported values.
- [ ] Forecast ETA, demand, reorder, confidence.
- [ ] Finance/Ads/price/fee rules and regression.
- [ ] Incident lifecycle, dedup, concurrency, lease recovery and audit.
- [ ] Jira dry-run/contract tests, live optional reported.
- [ ] AI mock/real adapters, validation and fallback.
- [ ] Four English screens, accessible, responsive, API-backed.
- [ ] Four simulator scenarios, isolation, no external calls.
- [ ] Auth/CSRF/workspace scope, secrets and input limits.
- [ ] CI, mandatory tests, coverage, benchmark, backup/restore.
- [ ] README, OpenAPI, architecture/data/operations/Jira/demo docs.
- [ ] Truthful DEVELOPMENT_STATUS, all 1–10 DONE, no fake live support.

## 20. Limitations and decisions

Changelog v1.1: порядок 1–10 заменён вертикальными модулями; R0.1/R0.5 добавлены; early simulator/jobs/UI; explicit NULLS NOT DISTINCT, trusted cookie flag, separate business/technical clocks and local calendar boundaries. Scope R1/R2/R3, formulas, integrations and final quality gates retained. v1.0 remains historical, v1.1 is authoritative.

R1 uses canonical CSV for real data; live marketplace integration is separate. Jira optional; actual writes opt-in. AI advisory, mock acceptable for CI, no autonomous commercial actions. One operator/workspace installation, tenant-ready structures not commercial SaaS. Distinct stock pools; shared allocation deferred. Forecast is heuristic not guaranteed. International demand/profitability not validated. MAP is observation not legal conclusion. Reverify official API docs at implementation. No speculative scope expansion without user approval.

