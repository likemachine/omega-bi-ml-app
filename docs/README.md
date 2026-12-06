# Документация OmegaBI AI Аналитика

Платформа **OmegaBI AI Аналитика** объединяет три компонента для автоматического анализа данных из **PostgreSQL** и публикации готовых интерактивных дашбордов в **OmegaBI Release 3.3+**:

- **Веб-окно (`app/web_app.py`, порт `8890`)** — браузерный интерфейс со стримингом прогресса (SSE), инспекцией схем БД, динамическими пресетами запросов и запуском AutoML.
- **Standalone / Full MCP-сервер (`omega-bi-mcp/`, порт `8891` или `stdio`)** — FastMCP-сервер для ИИ-агентов и IDE-клиентов (Claude Desktop, Cursor, OpenWebUI, LMOS).
- **LMOS-агент (`app/omega_lmos_agent.py`, порт `8892`)** — GraphQL-over-WebSocket (`graphql-transport-ws`) и HTTP-сервис для интеграции с платформой **Eclipse LMOS** в Kubernetes / K3s.

---

## Общая схема взаимодействия компонентов

```mermaid
flowchart LR
    User["Пользователь / Браузер"] -->|"HTTP / SSE :8890"| Web["Веб-окно (web_app.py)"]
    LMOS["Eclipse LMOS / Channel Web"] -->|"GraphQL WS / POST /ask :8892"| Agent["LMOS-агент (omega_lmos_agent.py)"]
    AIClient["MCP-клиент (Cursor / Claude / LLM)"] -->|"Streamable HTTP :8891/mcp или stdio"| MCP["MCP-сервер (omega-bi-mcp)"]

    Web --> Core["Ядро аналитики (db_store + ml_engine)"]
    Agent --> Core
    MCP -->|"Только при наличии app/ (Full-режим)"| Core

    Core -->|"Чтение схем и данных (psycopg)"| SourcePG[("PostgreSQL (Источник данных)")]
    Core -->|"Запись витрин ml_*"| ResultsPG[("PostgreSQL (Витрины результатов)")]
    Core -->|"Планирование + бизнес-вывод (/api/chat)"| Ollama["Ollama (локальная LLM)"]

    Web --> Client["OmegaBIClient"]
    Agent --> Client
    MCP --> Client
    Client -->|"REST /gateway/... (+ SSH-туннель :18443)"| Omega["OmegaBI 3.3+"]
```

---

## Разделы документации

| Раздел | Файл | Что внутри |
| --- | --- | --- |
| **Архитектура и сценарий работы** | [architecture.md](architecture.md) | Модули проекта, 5 этапов обработки запроса, авто-обнаружение схем и FK Auto-JOIN, ленивые витрины PostgreSQL (`ml_*`), два режима дашбордов OmegaBI и все HTTP/WS эндпоинты. |
| **Роль ML и LLM по этапам** | [ml-pipeline.md](ml-pipeline.md) | На каких шагах задействованы Ollama LLM, чистые эвристики и pure-Python AutoML; инженерия временных и категориальных признаков; сравнение моделей (Ridge, Poly2-Ridge, CART, LogReg OvR, K-Means++ auto-k, PCA); fallback-логика. |
| **MCP-сервер и инструменты** | [mcp-server.md](mcp-server.md) | Standalone vs Full режим, транспорты `streamable-http` и `stdio`, аутентификация `OmegaBIClient`, подробная спецификация всех 8 MCP-инструментов (параметры, форматы ответов) и примеры конфигов для клиентов. |
| **Настройка и развёртывание** | [configuration.md](configuration.md) | Полный справочник `.env`-переменных, права в PostgreSQL, установка целиком и отдельно `omega-bi-mcp`, обратный SSH-туннель к OmegaBI, настройка Live SQL через ETL-хранилище, `systemd` и деплой LMOS в K3s. |
