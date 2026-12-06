# Архитектура и принцип работы приложения

Приложение спроектировано по **schema-agnostic** принципу: в коде нет привязки к конкретным таблицам, доменам или названиям столбцов. Оно подключается к произвольной базе данных **PostgreSQL**, само находит пользовательские схемы и связи между таблицами, подбирает ML-задачу, обучает несколько алгоритмов на чистом Python и публикует результат в **OmegaBI**.

---

## 1. Модули репозитория

| Модуль | Назначение |
| --- | --- |
| `app/db_store.py` | Инспекция всех несистемных схем PostgreSQL, оценка кардинальности колонок, поиск внешних ключей через `pg_constraint` и построение виртуальных объединений `<table>__joined`, ленивое создание и заполнение ML-витрин (`ml_*`). |
| `app/ml_engine.py` | Планировщик ML-задач (через Ollama с детерминированным fallback), динамический генератор пресетов для UI, извлечение признаков (включая временные и One-Hot), pure-Python AutoML для регрессии, классификации и кластеризации, генератор бизнес-выводов через Ollama. |
| `app/web_app.py` | Starlette-приложение (порт `8890`) с одностраничным интерфейсом, проверкой здоровья сервисов, SSE-стримингом прогресса (`/api/analyze-stream`) и журналом прошлых запусков (`/api/runs`). |
| `app/omega_lmos_agent.py` | Адаптер под протокол Eclipse LMOS (`graphql-transport-ws` на `/subscriptions` + HTTP `/ask`, `/health`, `/actuator/health`, `/.well-known/agent-description`), маршрутизирующий текстовые запросы на управление OmegaBI или запуск AutoML. |
| `omega-bi-mcp/omega_bi_mcp/config.py` | Загрузчик конфигурации из `.env` и переменных окружения в immutable `Settings`. |
| `omega-bi-mcp/omega_bi_mcp/omega_client.py` | Клиент REST API OmegaBI Release 3.3.0: авторизация, управление списком моделей/дашбордов, создание/обновление дашбордов в 36-колоночной сетке, работа с внешними источниками и запуск ETL-задач. |
| `omega-bi-mcp/omega_bi_mcp/server.py` | FastMCP-сервер с 6 встроенными инструментами OmegaBI и 2 дополнительными ML-инструментами при наличии пакета `app/`. |

---

## 2. Сквозной сценарий работы (5 этапов)

```mermaid
sequenceDiagram
    autonumber
    actor User as "Пользователь / Агент"
    participant API as "web_app / MCP / LMOS"
    participant DB as "db_store (PostgreSQL)"
    participant ML as "ml_engine (Ollama + AutoML)"
    participant Omega as "OmegaBIClient (OmegaBI)"

    User->>API: "Аналитический запрос (+ параметры БД / фильтры)"
    API->>DB: "1. inspect_source_db (схемы, distinct_est, FK Auto-JOIN)"
    DB-->>API: "Список таблиц и виртуальных <table>__joined"
    API->>ML: "2. plan_ml_task (Ollama JSON / эвристический fallback)"
    ML-->>API: "План: task_type, table, target_col, feature_cols, title"
    API->>DB: "3. fetch_table_rows (до 5000 свежих строк по timestamp/date)"
    DB-->>API: "col_names, rows"
    API->>ML: "3. execute_ml_pipeline (AutoML сравнение моделей)"
    ML-->>API: "Модель-победитель, метрики, важность признаков, showcase_rows"
    API->>ML: "4. generate_llm_summary (Ollama текст + HTML)"
    ML-->>API: "summary_text, summary_html"
    API->>DB: "4. save_ml_run (ленивое создание ml_* по run_id)"
    API->>Omega: "5. create_ml_dashboard (block -> PATCH widgets/batch -> unblock)"
    Omega-->>API: "dashboard_guid, url"
    API->>DB: "update_run_dashboard (привязка GUID и URL к run_id)"
    API-->>User: "Метрики, сравнение моделей, вывод и ссылка на дашборд"
```

### Этап 1. Инспекция БД и автоматический Foreign-Key JOIN (`db_store.py`)
1. `inspect_source_db` читает `information_schema.tables` и `information_schema.columns`, исключая системные схемы (`pg_catalog`, `information_schema`, `pg_toast*`) и собственные витрины (`public.ml_*`), чтобы модель не обучалась на собственных прошлых запусках. При указании `schema_filter` сканируется только выбранная схема.
2. На до 8 самых крупных таблицах (по `pg_stat_user_tables.n_live_tup`) выполняется быстрая выборка `LIMIT 200` внутри `SAVEPOINT` для оценки количества уникальных значений в каждом столбце (`distinct_est`). Это позволяет позже автоматически отличать категориальные/бинарные цели (для классификации) от непрерывных числовых (для регрессии).
3. `_discover_foreign_keys` обращается напрямую к системным таблицам `pg_constraint`, `pg_class`, `pg_namespace` и `pg_attribute` (работает даже под read-only ролью, в отличие от некоторых представлений `information_schema`).
4. Для таблиц с одноколоночными внешними ключами `_build_join_plan` строит обход в ширину (**BFS** до `max_hops=2`, до `max_joins=5` связей `LEFT JOIN`) и регистрирует виртуальную сущность `<schema>.<table>__joined` с безопасными алиасами столбцов (`<parent_table>_<column>`).
5. При загрузке данных в `fetch_table_rows` (лимит `5000` строк) система ищет столбец типа `timestamp without time zone`, `timestamp with time zone` или `date` и добавляет сортировку `ORDER BY t0.<time_col> DESC NULLS LAST`, чтобы AutoML всегда обучался на наиболее свежих данных.

### Этап 2. Планирование ML-задачи (`ml_engine.plan_ml_task`)
- Передаёт в локальную **Ollama** компактную сводку до `12` таблиц с типами колонок и `distinct_est`, запрашивая строгий JSON (`task_type`, `table`, `target_col`, `feature_cols`, `k_clusters`, `dashboard_title`).
- Если пользователь или MCP-вызов передал явные параметры (`forced_task_type`, `forced_table`, `forced_target_col`), они имеют высший приоритет и принудительно применяются.
- При недоступности Ollama или некорректном JSON включается детерминированный планировщик `_fallback_plan`.

### Этап 3. Инженерия признаков и AutoML (`ml_engine.execute_ml_pipeline`)
- Из набора данных автоматически исключаются ID-колонки (`id`, `uuid`, `guid`, `*_id`, `*_uuid`, `*_guid`).
- Разделяются числовые, временные и категориальные признаки, разворачиваются календарные/часовые признаки и One-Hot кодирование, после чего запускается сравнение нескольких алгоритмов в чистом Python без внешних ML-библиотек. Подробнее — в [ml-pipeline.md](ml-pipeline.md).

### Этап 4. Бизнес-вывод и ленивое сохранение в PostgreSQL
- `generate_llm_summary` отправляет в Ollama только фактические числа расчёта (метрики, сравнение кандидатов, топ-5 факторов, профили кластеров) и формирует структурированный текст на русском + HTML-карточку.
- Генерируется уникальный идентификатор запуска `run_YYYYMMDD_HHMMSS_<6 hex>`.
- `save_ml_run` лениво создаёт (`CREATE TABLE IF NOT EXISTS`) общие и профильные витрины в схеме `public` базы результатов (`RESULTS_PG_DSN`), записывает все строки под этим `run_id`, а если задана переменная `RESULTS_READONLY_ROLE`, выдаёт на них `GRANT SELECT`.

### Этап 5. Сборка дашборда в OmegaBI (`OmegaBIClient.create_ml_dashboard`)
1. Находит или создаёт приложение **`AI ML Dashboards`** в OmegaBI.
2. Выбирает модель данных (`preferred_model_guid` → модель `ml_analytics_model` → автосоздание модели из объектов ETL-хранилища → первая доступная модель в realm).
3. Если передан `existing_dashboard_guid`, загружает список его текущих виджетов для полной замены, иначе создаёт новый дашборд.
4. Переводит дашборд в режим редактирования (`GET /gateway/service-applications-dashboards/api/dashboards/{guid}/block`).
5. Формирует сетку шириной **36 колонок** (desktop):
   - Строка 1 (`y=0, width=36, height=11`): аналитический вывод модели (`CustomCard_base`).
   - Строка 2 (`y=11, width=18+18, height=5`): две KPI-карточки с главными метриками (`R2`/`RMSE`, `Accuracy`/`F1_macro` или `Silhouette`/`Clusters`).
   - Строка 3 (`y=16, width=18+18, height=9`): либо Live SQL графики (`XY_Column`), либо автономные HTML-карточки с Unicode-прогресс-барами важности факторов и таблицей сравнения моделей / матрицей ошибок / прогнозами / профилями кластеров.
6. Отправляет все виджеты одним запросом `PATCH /gateway/service-widgets/api/widgets/batch` и в блоке `finally` всегда снимает блокировку (`GET .../unblock`).

---

## 3. Два режима визуализации в OmegaBI

| Характеристика | Автономный режим (`CustomCard_base`) | Live SQL режим (`XY_Column` + привязка `ml_runs`) |
| --- | --- | --- |
| **Когда включается** | По умолчанию, когда в выбранной модели данных OmegaBI нет синхронизированной таблицы `ml_runs`. | Когда выбрана модель `ml_analytics_model` (или иная модель на базе системного ETL-хранилища, где уже присутствуют таблицы `ml_runs`, `ml_feature_importance`, `ml_*`). |
| **Требования к ETL** | Не требует настройки ETL-задачи или загрузки таблиц в DWH OmegaBI (достаточно любой существующей модели данных в realm как «несущей» привязки). | Требуются заданные `OMEGA_ETL_STORAGE_GUID`, `OMEGA_ETL_SCHEMA_GUID`, `OMEGA_ETL_TASK_GUID` и регулярная синхронизация таблиц `ml_*` в системное хранилище OmegaBI. |
| **Что отображается в строке 3** | Карточка с таблицей важности факторов (Unicode-полосы `█`/`░`) и детальная карточка задачи (сравнение моделей, фактические vs предсказанные значения, матрица ошибок или профили кластеров). | Нативные графики `XY_Column` с прямым запросом (`use_direct_query: true`) и фильтром `WHERE run_id = <run_id>`, а верхняя карточка вывода привязывается к `{llm_summary_html}`. |

---

## 4. Схема ленивых ML-витрин в PostgreSQL

Таблицы создаются только при первом запуске соответствующего типа задачи в базе `RESULTS_PG_DSN`:

| Таблица | Когда создаётся | Ключевые поля |
| --- | --- | --- |
| `public.ml_runs` | При любом запуске | `run_id` (PK), `created_at`, `user_query`, `source_table`, `task_type`, `model_name`, `target_col`, `metric_1_name/val`, `metric_2_name/val`, `sample_count`, `dashboard_title`, `omega_dashboard_guid`, `omega_dashboard_url`, `llm_summary_html` |
| `public.ml_feature_importance` | При любом запуске | `run_id`, `feature_name`, `importance`, `direction` (`positive` / `negative` / `neutral`) |
| `public.ml_regression` | `task_type = regression` | `run_id`, `point_order`, `entity_label`, `actual_val`, `predicted_val`, `residual`, `group_label` (до 80 точек тестовой выборки) |
| `public.ml_classification` | `task_type = classification` | `run_id`, `actual_class`, `predicted_class`, `cnt`, `prob_avg` (ячейки матрицы ошибок) |
| `public.ml_clustering` | `task_type = clustering` | `run_id`, `entity_id`, `cluster_id`, `cluster_name`, `pca_x`, `pca_y`, `size_val`, `feature_1`, `feature_2`, `feature_1_name`, `feature_2_name` (подвыборка до 200 точек) |

---

## 5. HTTP и WebSocket API сервисов

### Веб-окно (`app/web_app.py`, порт `8890`)

| Метод и путь | Назначение |
| --- | --- |
| `GET /` | Отдаёт HTML/JS интерфейс аналитического окна. |
| `GET /api/health` | Проверяет доступность PostgreSQL по умолчанию, Ollama (`/api/tags`) и вход в OmegaBI. |
| `GET /api/omega-models` | Возвращает список моделей данных OmegaBI и дашбордов приложения `AI ML Dashboards`. |
| `POST /api/inspect-db` | Принимает параметры подключения (или берёт из `.env`), возвращает таблицы, виртуальные `*_joined` и до 4 динамических пресетов запросов. |
| `POST /api/analyze` | Синхронный запуск полного 5-этапного пайплайна (возвращает итоговый JSON). |
| `POST /api/analyze-stream` | Запуск полного пайплайна со стримингом прогресса в формате **Server-Sent Events** (`event: step` с шагами `1..5` и `pct` `15→35→58→78→92`, затем `event: result` или `event: error`). |
| `GET /api/runs` | Возвращает до 15 последних запусков из `public.ml_runs`. |

### LMOS-агент (`app/omega_lmos_agent.py`, порт `8892`)

| Метод и путь | Назначение |
| --- | --- |
| `GET /health` | Статус сервиса, используемая модель Ollama и URL MCP-сервера. |
| `GET /actuator/health` | Spring-совместимая проверка живости (`{"status": "UP", ...}`). |
| `GET /.well-known/agent-description` | JSON-LD описание агента (`schema.org/SoftwareApplication`). |
| `POST /ask` | Принимает `{"question": "..."}` или `{"messages": [...]}` и возвращает текстовый ответ. |
| `WS /subscriptions` | Подписки **GraphQL-over-WebSocket** (`graphql-transport-ws`: `connection_init` → `connection_ack`, `ping` → `pong`, `subscribe` → `next` + `complete`) для маршрутизатора Eclipse LMOS. |
