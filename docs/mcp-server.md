# MCP-сервер (`omega-bi-mcp`): устройство и инструменты

Пакет **`omega-bi-mcp`** реализует сервер по протоколу **Model Context Protocol (MCP)** на базе **FastMCP**. С его помощью ИИ-агенты, IDE (Cursor, Claude Desktop) и внешние оркестраторы (LMOS, OpenWebUI) могут программно исследовать объекты **OmegaBI Release 3.3+**, управлять дашбордами и (в полной сборке) запускать AutoML-пайплайны на PostgreSQL.

---

## 1. Режимы работы: Standalone vs Full

При запуске `omega_bi_mcp/server.py` проверяет, существует ли в корне репозитория каталог `app/` и доступны ли модули `app.db_store` и `app.ml_engine`:

| Режим | Как устанавливается | Зависимости | Доступные инструменты |
| --- | --- | --- | --- |
| **Standalone** (независимый) | `pip install "git+https://github.com/likemachine/omega-bi-ml-app.git#subdirectory=omega-bi-mcp"` или `sparse-checkout` папки `omega-bi-mcp/` | Только `fastmcp`, `python-dotenv`, `pydantic` (без `psycopg`, `starlette`, `uvicorn`) | **11 инструментов** работы с OmegaBI и построения нативных графиков (`list_omega_datasources`, `list_omega_data_models`, `get_omega_model_schema`, `list_omega_applications`, `list_omega_dashboards`, `get_omega_dashboard_widgets`, `list_omega_chart_types`, `create_omega_dashboard`, `add_omega_chart_widget`, `create_omega_chart_dashboard`, `delete_omega_dashboard`). |
| **Full** (полный монорепозиторий) | Полный `git clone` репозитория, запуск с `PYTHONPATH=.:omega-bi-mcp` | Полный набор (`requirements.txt` из корня) | Все **11 инструментов OmegaBI** + **2 AutoML-инструмента** (`ensure_ml_tables`, `run_ml_and_build_dashboard`). |

---

## 2. Транспорты и авторизация в OmegaBI

### Поддерживаемые транспорты (`main()` в `server.py`)
- **Streamable HTTP (по умолчанию):** поднимает эндпоинт `http://<host>:<port>/mcp` (по умолчанию `0.0.0.0:8891`).
  ```bash
  omega-bi-mcp
  # или явно с параметрами:
  python -m omega_bi_mcp.server --host 0.0.0.0 --port 8891
  ```
- **STDIO:** для локального запуска клиентским процессом без открытия сетевого порта:
  ```bash
  omega-bi-mcp --stdio
  ```

### Как `OmegaBIClient` общается с OmegaBI
1. При первом запросе выполняется `POST /gateway/service-auth/auth/login` с `OMEGA_USERNAME` и `OMEGA_PASSWORD`.
2. Из ответа выбирается `access_token` и `guid` области (`OMEGA_REALM` по полю `presentation_name` или `name`; если не найдено — первый доступный realm).
3. Все последующие запросы к `/gateway/...` автоматически отправляют три обязательных заголовка:
   - `Authorization: Bearer <access_token>`
   - `Realm_guid: <realm_guid>`
   - `Session: <uuid4>` (генерируется на экземпляр клиента)
4. Если задан `OMEGA_HOST_HEADER` (например, `omega` при обращении к `https://127.0.0.1:18443` через обратный SSH-туннель), добавляется HTTP-заголовок `Host`.
5. При получении `HTTP 401` клиент автоматически повторяет `login()` и перезапускает запрос.

---

## 3. Подробное описание инструментов MCP

### 1. `list_omega_datasources` *(Standalone & Full)*
Возвращает перечень подключённых источников данных в OmegaBI — как внешних БД, так и системных хранилищ (ETL / DWH).

- **Параметры:** отсутствуют.
- **Что вызывает в OmegaBI:**
  - `GET /gateway/service-datasources/v2/api/external-datasources`
  - `GET /gateway/service-datasources/v2/api/system-datasources?content_access_mode=ANY`
- **Формат ответа:**
  ```json
  {
    "external_datasources": [
      {
        "guid": "...",
        "name": "pg_external",
        "schema": "public",
        "base": "analytics",
        "data_provider": "POSTGRESQL",
        "objects_count": 5
      }
    ],
    "system_datasources": [
      {
        "guid": "...",
        "name": "etl_storage",
        "storage_type": "ETL",
        "base": "...",
        "objects_count": 12
      }
    ]
  }
  ```
- **Когда использовать:** чтобы узнать доступные источники и получить их GUID перед настройкой `OMEGA_EXTERNAL_DS_GUID` / `OMEGA_ETL_STORAGE_GUID`.

---

### 2. `list_omega_data_models` *(Standalone & Full)*
Возвращает список всех **Моделей данных (Data Models)** в текущем realm OmegaBI.

- **Параметры:** отсутствуют.
- **Что вызывает в OmegaBI:** `GET /gateway/service-data-models/api/models`.
- **Формат ответа:** список объектов `[{"guid": "...", "name": "...", "warehouse_type": "ETL|DWH", "datasource": "...", "data_provider_native": ...}]`.
- **Когда использовать:** чтобы агент выбрал подходящую `preferred_model_guid` для построения дашборда или проверил, есть ли уже модель `ml_analytics_model`.

---

### 3. `get_omega_model_schema` *(Standalone & Full)*
Инспектирует внутреннюю структуру конкретной модели данных: таблицы, схемы и поля с типами.

- **Параметры:**
  | Параметр | Тип | По умолчанию | Описание |
  | --- | --- | --- | --- |
  | `model_guid` | `str` | *(обязательный)* | GUID модели данных OmegaBI. |
- **Что вызывает в OmegaBI:** `GET /gateway/service-data-models/api/models/{model_guid}`.
- **Формат ответа:**
  ```json
  {
    "guid": "...",
    "name": "ml_analytics_model",
    "datasource": "...",
    "tables": [
      {
        "guid": "...",
        "name": "ml_runs",
        "schema": "public",
        "fields": [
          {"guid": "...", "name": "run_id", "type": "varchar"}
        ]
      }
    ]
  }
  ```
- **Когда использовать:** чтобы убедиться, какие таблицы и поля реально присутствуют в модели перед сборкой дашборда.

---

### 4. `list_omega_applications` *(Standalone & Full)*
Возвращает список **Приложений (Applications)** в OmegaBI и количество дашбордов в каждом.

- **Параметры:** отсутствуют.
- **Что вызывает в OmegaBI:** `GET /gateway/service-applications-dashboards/api/applications`.
- **Формат ответа:** список `[{"guid": "...", "name": "...", "dashboards_count": 3, "is_published": true}]`.
- **Когда использовать:** для обзора приложений или проверки наличия целевого приложения (по умолчанию авто-дашборды создаются в `AI ML Dashboards`).

---

### 5. `list_omega_dashboards` *(Standalone & Full)*
Возвращает список дашбордов внутри указанного приложения OmegaBI и формирует прямые ссылки с учётом `OMEGA_PUBLIC_URL`.

- **Параметры:**
  | Параметр | Тип | По умолчанию | Описание |
  | --- | --- | --- | --- |
  | `app_name` | `str` | `"AI ML Dashboards"` | Имя приложения в OmegaBI. |
- **Что вызывает в OmegaBI:**
  - `GET /gateway/service-applications-dashboards/api/applications` (поиск приложения по имени)
  - `GET /gateway/service-applications-dashboards/api/applications/{app_guid}/dashboards`
- **Формат ответа:** список `[{"guid": "...", "name": "...", "description": "...", "widgets_count": 5, "url": "<OMEGA_PUBLIC_URL>/dashboard/<guid>"}]`. Если приложение не найдено, возвращает `[]`.
- **Когда использовать:** чтобы найти существующий дашборд для обновления (`existing_dashboard_guid`) или устаревший дашборд для удаления.

---

### 6. `get_omega_dashboard_widgets` *(Standalone & Full)*
Возвращает список виджетов, уже размещённых на дашборде (`guid`, `name`, `type`, `group_type`, `template`, `desktop`-позиция на 36-колоночной сетке).

- **Параметры:** `dashboard_guid: str`.
- **Что вызывает в OmegaBI:** `GET /gateway/service-widgets/api/widgets/dashboard/{dashboard_guid}`.

---

### 7. `list_omega_chart_types` *(Standalone & Full)*
Возвращает каталог всех **14 нативных типов виджетов OmegaBI 3.3**, доступных в MCP:

| `chart_type` | Шаблон OmegaBI | Назначение |
| --- | --- | --- |
| `column` | `XY_column` / `XY_column_with_dates` | Вертикальная столбчатая диаграмма (1 или несколько серий) |
| `bar` | `XY_horizontal` | Горизонтальная столбчатая (важность признаков, рейтинги) |
| `line` | `XY_line` / `XY_line_with_dates` | Линейный график (временные ряды, Факт vs Прогноз) |
| `area` | `XY_area` / `XY_area_with_dates` | График с областями |
| `combo` | `XY_columnLine` / `XY_columnLineDates` | Комбинированный: столбцы + линия (`y_field` + `y2_field`) |
| `stacked_column` | `XY_column` (`stacked=true`) | Столбчатая с накоплением (`y_fields`) |
| `scatter` | `XY_bubble` | Точечная диаграмма рассеяния (`x_field`, `y_field`) |
| `bubble` | `XY_bubble` | Пузырьковая диаграмма (2D PCA кластеры + `size_field`, `label_field`) |
| `heatmap` | `XY_heatMap` | Тепловая карта (Confusion Matrix, корреляции, простои) |
| `pie` | `Pie_base` | Круговая диаграмма |
| `donut` | `Pie_donut` | Кольцевая диаграмма (доли кластеров и классов) |
| `gauge` | `Gauge_gradientFillAndCentralLabel` | Индикатор-спидометр KPI (`min_val`, `max_val`) |
| `table` | `DevExTable_base` | Интерактивная таблица DevExtreme с сортировкой и пагинацией |
| `card` | `CustomCard_base` | Текстовая / HTML-карточка |

---

### 8. `create_omega_dashboard` *(Standalone & Full)*
Создаёт пустой дашборд в указанном приложении OmegaBI (при отсутствии приложения создаёт его автоматически).

- **Параметры:** `name: str`, `description: str = ""`, `app_name: str = "AI ML Dashboards"`.
- **Формат ответа:** `{"dashboard_guid": "...", "name": "...", "app_guid": "...", "app_name": "...", "url": "..."}`.

---

### 9. `add_omega_chart_widget` *(Standalone & Full)*
Добавляет (или заменяет через `replace_widget_guid`) один нативный интерактивный график на существующий дашборд OmegaBI.

Поддерживает **3 источника данных**:
1. **`data_rows: list[dict]`** — готовые строки данных, автоматически кодируемые в упорядоченный Trino SQL AST (`mode="SQL"`, с `CAST(... AS DOUBLE)`). Работает мгновенно без ETL.
2. **`table_name`** (таблица из модели данных OmegaBI, `mode="LITE"`) — нативный запрос с `aggregation` (`avg`, `sum`, `count`, `min`, `max`), `where_filters`, `order_by`, `limit`.
3. **`table_name` + `external_ds_guid`** — живой Trino-запрос напрямую к внешнему источнику PostgreSQL в OmegaBI.

- **Ключевые параметры:** `dashboard_guid`, `chart_type`, `name`, `x_field`, `y_field`, `y_fields`, `y2_field`, `value_field`, `size_field`, `label_field`, `columns`, `series_names`, `data_rows`, `table_name`, `external_ds_guid`, `external_schema`, `aggregation`, `where_filters`, `order_by`, `limit`, `x_is_date`, `min_val`, `max_val`, `html_text`, `x`, `y`, `width`, `height`, `model_guid`, `replace_widget_guid`.

---

### 10. `create_omega_chart_dashboard` *(Standalone & Full)*
Создаёт новый (или полностью обновляет существующий через `existing_dashboard_guid`) многовиджетный дашборд за одну транзакцию `block → PATCH /api/widgets/batch → unblock`. Если у виджетов не заданы `x`/`y`, они автоматически раскладываются по 36-колоночной сетке.

- **Параметры:** `title: str`, `widgets: list[dict]`, `description: str = ""`, `app_name: str = "AI ML Dashboards"`, `model_guid: str | None = None`, `existing_dashboard_guid: str | None = None`.

---

### 11. `delete_omega_dashboard` *(Standalone & Full)*
Удаляет дашборд в OmegaBI по его GUID.

- **Параметры:**
  | Параметр | Тип | По умолчанию | Описание |
  | --- | --- | --- | --- |
  | `dashboard_guid` | `str` | *(обязательный)* | GUID удаляемого дашборда. |
- **Что вызывает в OmegaBI:** `DELETE /gateway/service-applications-dashboards/api/dashboards/{dashboard_guid}`.
- **Формат ответа:** `{"deleted": true, "dashboard_guid": "..."}`.

---

### 12. `ensure_ml_tables` *(Только в Full-режиме)*
Лениво создаёт служебные витрины и профильную витрину указанной задачи в целевой базе PostgreSQL (`RESULTS_PG_DSN`), а при заданном `RESULTS_READONLY_ROLE` выдаёт права `SELECT`.

- **Параметры:**
  | Параметр | Тип | По умолчанию | Описание |
  | --- | --- | --- | --- |
  | `task_type` | `str` | `"regression"` | Тип ML-задачи: `"regression"`, `"classification"` или `"clustering"`. |
- **Формат ответа:**
  ```json
  {
    "task_type": "regression",
    "ensured_tables": ["ml_runs", "ml_feature_importance", "ml_regression"]
  }
  ```
- **Когда использовать:** чтобы заранее подготовить таблицы для первичного импорта во внешний источник / ETL-задачу OmegaBI ещё до первого расчёта.

---

### 13. `run_ml_and_build_dashboard` *(Только в Full-режиме)*
Выполняет **полный end-to-end цикл**: сканирует схемы `DEFAULT_SOURCE_PG_DSN` (включая авто-JOIN по `pg_constraint`), планирует задачу, извлекает временные признаки и сравнивает модели AutoML, генерирует бизнес-вывод через Ollama, сохраняет результаты в PostgreSQL под новым `run_id` и создаёт (либо обновляет) дашборд в OmegaBI.

- **Параметры:**
  | Параметр | Тип | По умолчанию | Описание |
  | --- | --- | --- | --- |
  | `user_query` | `str` | *(обязательный)* | Постановка задачи на естественном языке (русский/английский). |
  | `task_type` | `str \| None` | `None` | Принудительный выбор типа: `"regression"`, `"classification"` или `"clustering"`. |
  | `preferred_model_guid` | `str \| None` | `None` | GUID модели данных OmegaBI, на которой разместить дашборд. |
  | `table_name` | `str \| None` | `None` | Конкретная таблица или виртуальный join (`schema.table` или `schema.table__joined`). |
  | `target_col` | `str \| None` | `None` | Имя целевой колонки (для регрессии/классификации). |
  | `existing_dashboard_guid` | `str \| None` | `None` | Если указан — обновляет существующий дашборд вместо создания нового (старые виджеты заменяются новыми). |
  | `schema_name` | `str \| None` | `None` | Ограничить сканирование БД одной схемой PostgreSQL. |
- **Формат ответа:**
  ```json
  {
    "run_id": "run_20261206_170000_a1b2c3",
    "plan": {
      "task_type": "classification",
      "table": "public.orders__joined",
      "target_col": "status",
      "feature_cols": ["amount", "created_at"],
      "k_clusters": null,
      "dashboard_title": "ML: Прогноз статуса заказов"
    },
    "model_name": "LogisticRegression (th=0.45)",
    "metrics": {"Accuracy": 0.84, "F1_macro": 0.81},
    "model_comparison": [...],
    "ensured_tables": ["ml_runs", "ml_feature_importance", "ml_classification"],
    "summary_text": "...",
    "omega_dashboard": {
      "created": true,
      "dashboard_guid": "...",
      "url": "https://omega/dashboard/...",
      "widgets_created": 5,
      "updated_existing": false
    }
  }
  ```
- **Поведение при недоступности OmegaBI:** расчёт AutoML и сохранение в PostgreSQL всё равно завершаются успешно, а в `omega_dashboard` возвращается `{"created": false, "error": "..."}`.

---

## 4. Примеры подключения MCP-клиентов

### Подключение по HTTP (`streamable-http`)
Подходит для серверного деплоя (`systemctl` / `uvicorn`), OpenWebUI, LMOS или удалённых IDE:
```json
{
  "mcpServers": {
    "omega-bi-mcp": {
      "url": "http://<SERVER_IP>:8891/mcp"
    }
  }
}
```

### Подключение по STDIO (локальный Standalone-режим)
После установки `pip install "git+https://github.com/likemachine/omega-bi-ml-app.git#subdirectory=omega-bi-mcp"`:
```json
{
  "mcpServers": {
    "omega-bi-mcp": {
      "command": "omega-bi-mcp",
      "args": ["--stdio"],
      "env": {
        "OMEGA_BASE_URL": "https://omega",
        "OMEGA_PUBLIC_URL": "https://omega",
        "OMEGA_USERNAME": "your_omega_username",
        "OMEGA_PASSWORD": "your_omega_password",
        "OMEGA_REALM": "your_realm_name"
      }
    }
  }
}
```
