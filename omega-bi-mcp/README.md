# omega-bi-mcp

Отдельный FastMCP-сервер и лёгкий REST-клиент для **OmegaBI Release 3.3+**.  
Работает **самостоятельно** (без установки веб-приложения, PostgreSQL и Ollama) с **11 инструментами** управления OmegaBI и построения нативных интерактивных графиков (14 типов виджетов amCharts 4 / DevExtreme), а при запуске внутри полного репозитория автоматически подключает ещё 2 ML-инструмента (итого **13 инструментов**).

## Установка только MCP-сервера

### Через `pip` напрямую из подкаталога репозитория
```bash
pip install "git+https://github.com/likemachine/omega-bi-ml-app.git#subdirectory=omega-bi-mcp"
```

### Или через Git sparse-checkout (скачивается только папка `omega-bi-mcp/`)
```bash
git clone --filter=blob:none --sparse https://github.com/likemachine/omega-bi-ml-app.git
cd omega-bi-ml-app
git sparse-checkout set omega-bi-mcp
cd omega-bi-mcp
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

## Настройка

Скопируйте `.env.example` в `.env` и заполните параметры подключения к OmegaBI:
```bash
cp .env.example .env
```

Основные переменные:
- `OMEGA_BASE_URL` — адрес OmegaBI (`https://omega` или `https://127.0.0.1:18443` при работе через SSH-туннель)
- `OMEGA_PUBLIC_URL` — публичный URL, который подставляется в ссылки на дашборды (`https://omega`)
- `OMEGA_HOST_HEADER` — опциональный заголовок `Host` (например `omega`, если обращение идёт через туннель на `127.0.0.1`)
- `OMEGA_USERNAME`, `OMEGA_PASSWORD`, `OMEGA_REALM` — логин, пароль и область (realm) в OmegaBI
- `OMEGA_ETL_STORAGE_GUID`, `OMEGA_ETL_SCHEMA_GUID`, `OMEGA_ETL_TASK_GUID` — опциональные GUID системного ETL-хранилища и ETL-задачи для live-SQL графиков
- `MCP_PORT` — порт HTTP-транспорта (по умолчанию `8891`)

## Запуск

- **Streamable HTTP** (по умолчанию, на `http://0.0.0.0:8891/mcp`):
  ```bash
  omega-bi-mcp
  # или без установки entry point:
  PYTHONPATH=. python -m omega_bi_mcp.server --host 0.0.0.0 --port 8891
  ```
- **STDIO** (для Claude Desktop, Cursor, локальных MCP-хостов):
  ```bash
  omega-bi-mcp --stdio
  ```

## Инструменты MCP

**Доступны всегда (standalone — 11 инструментов):**
1. `list_omega_datasources` — внешние источники и системные ETL/DWH-хранилища OmegaBI
2. `list_omega_data_models` — список моделей данных OmegaBI
3. `get_omega_model_schema(model_guid)` — таблицы и поля конкретной модели
4. `list_omega_applications` — приложения OmegaBI
5. `list_omega_dashboards(app_name)` — дашборды приложения
6. `get_omega_dashboard_widgets(dashboard_guid)` — виджеты и их раскладка на дашборде
7. `list_omega_chart_types()` — каталог поддерживаемых нативных типов графиков (`column`, `bar`, `line`, `area`, `combo`, `stacked_column`, `scatter`, `bubble`, `heatmap`, `pie`, `donut`, `gauge`, `table`, `card`)
8. `create_omega_dashboard(name, description, app_name)` — создание пустого дашборда
9. `add_omega_chart_widget(...)` — добавление одного нативного графика на дашборд (по модели данных OmegaBI, внешнему источнику через Trino или переданным `data_rows`)
10. `create_omega_chart_dashboard(title, widgets, ...)` — пакетное создание/обновление многовиджетного дашборда с авто-раскладкой на 36-колоночной сетке
11. `delete_omega_dashboard(dashboard_guid)` — удаление дашборда по GUID

**Доступны дополнительно при наличии `app/` (полная установка — +2 инструмента):**
12. `ensure_ml_tables(task_type)` — ленивое создание ML-витрин в PostgreSQL
13. `run_ml_and_build_dashboard(...)` — полный цикл AutoML + LLM-вывод + сборка дашборда в OmegaBI с нативными графиками
