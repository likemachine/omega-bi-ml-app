# OmegaBI AI Аналитика (Web Window + Standalone MCP + LMOS Agent)

Универсальная платформа для интеллектуальной аналитики и автоматического построения дашбордов в **OmegaBI** поверх любой базы данных **PostgreSQL**:

- **Веб-окно (`app/web_app.py`, порт `8890`)** — подключение к любой схеме PostgreSQL, пошаговый SSE-прогресс, динамические примеры запросов под реальную схему, сравнение AutoML-моделей, текстовый вывод локальной LLM (Ollama) и открытие готового дашборда в OmegaBI.
- **Отдельный MCP-сервер (`omega-bi-mcp/`, порт `8891` или `--stdio`)** — самостоятельный FastMCP-сервер, который можно установить отдельно от всего проекта.
- **LMOS-агент (`app/omega_lmos_agent.py`, порт `8892`)** — GraphQL-over-WebSocket (`graphql-transport-ws`) и HTTP (`/ask`, `/health`) агент для интеграции с Eclipse LMOS в Kubernetes/K3s.

---

## Структура репозитория

```text
omega-bi-ml-app/
├── omega-bi-mcp/          # Самостоятельный пакет MCP-сервера и REST-клиента OmegaBI
│   ├── omega_bi_mcp/
│   │   ├── config.py
│   │   ├── omega_client.py
│   │   └── server.py
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── README.md
├── app/                   # Веб-окно, AutoML-движок, БД-инспектор и LMOS-агент
│   ├── db_store.py        # Сканирование всех схем, авто-JOIN по pg_constraint, витрины ml_*
│   ├── ml_engine.py       # Pure-Python AutoML (Ridge, Poly2, CART, LogReg, K-Means++ auto-k) + даты
│   ├── web_app.py         # Starlette + SSE веб-интерфейс
│   └── omega_lmos_agent.py
├── docs/                  # Подробная документация (архитектура, ML, MCP-инструменты, настройка)
└── deploy/                # Шаблоны systemd-юнитов и манифест для K3s/LMOS
    ├── k8s/omega-bi-agent.yaml
    └── systemd/
```

---

## Варианты установки

### Вариант 1. Проект целиком (Веб-окно + AutoML + MCP + LMOS)

```bash
git clone https://github.com/likemachine/omega-bi-ml-app.git
cd omega-bi-ml-app
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Отредактируйте .env (логин/пароль OmegaBI, PostgreSQL DSN, адрес Ollama)
```

Запуск вручную (в разных терминалах или через `deploy/systemd/run_services.sh`):
```bash
PYTHONPATH=.:omega-bi-mcp python app/web_app.py             # :8890
PYTHONPATH=.:omega-bi-mcp python -m omega_bi_mcp.server       # :8891/mcp
PYTHONPATH=.:omega-bi-mcp python app/omega_lmos_agent.py      # :8892
```

### Вариант 2. Только MCP-сервер (`omega-bi-mcp`)

Подробная инструкция приведена в [omega-bi-mcp/README.md](omega-bi-mcp/README.md). Быстрая установка без скачивания веб-части:
```bash
pip install "git+https://github.com/likemachine/omega-bi-ml-app.git#subdirectory=omega-bi-mcp"
```
Или через `git sparse-checkout set omega-bi-mcp`.

---

## Возможности

- **Работа с любой PostgreSQL-БД (без хардкода таблиц):** сканируются все пользовательские схемы, вычисляются примерные кардинальности колонок, а внешние ключи из `pg_constraint` автоматически собираются в виртуальные объединения `<schema>.<table>__joined`.
- **Автоматическая работа с датами и временем:** при наличии `timestamp` / `date` выборка сортируется от самых свежих записей (`ORDER BY ... DESC NULLS LAST`), а модель автоматически получает признаки `dow`, `is_weekend`, `month`, `hour`.
- **Мини-AutoML на чистом Python (без тяжёлых ML-зависимостей):**
  - *Регрессия:* сравнение `RidgeRegression (L2)`, `Poly2-RidgeRegression` и `DecisionTreeRegressor (depth=5)` по `R²`.
  - *Классификация:* `LogisticRegression (OvR L2)` с балансировкой классов и подбором порога vs `DecisionTreeClassifier (Gini depth=5)` по `F1_macro`.
  - *Кластеризация:* перебор `k = 2..6` в `K-Means++` по `Silhouette Score` + 2D PCA + передача профилей кластеров в LLM.
- **Ленивое создание витрин:** таблицы `ml_runs`, `ml_feature_importance`, `ml_regression`, `ml_classification`, `ml_clustering` создаются автоматически по мере запросов (`run_id`).

---

## Подключение к OmegaBI через обратный SSH-туннель

Если сервер с приложением находится в изолированной подсети и не видит хост OmegaBI напрямую, но доступ к OmegaBI есть с клиентской машины (например, через VPN), поднимите обратный проброс:

```bash
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -R 127.0.0.1:18443:<OMEGA_IP>:443 <USER>@<SERVER_IP>
```

В `.env` при этом задаётся:
- `OMEGA_BASE_URL=https://127.0.0.1:18443`
- `OMEGA_HOST_HEADER=omega`
- `OMEGA_PUBLIC_URL=https://omega`

---

## Деплой через systemd и LMOS (Kubernetes / K3s)

- Юниты `systemd` и скрипт установки лежат в `deploy/systemd/`.
- Манифест `Service` + `Endpoints` + `Agent` (`lmos.eclipse/v1`) находится в `deploy/k8s/omega-bi-agent.yaml`. Перед применением укажите IP хоста в `Endpoints` и при необходимости добавьте capability `omegabi-ml-dashboards` в ваш `Channel`.

---

## Документация

Подробное описание архитектуры, этапов работы ML/LLM, всех инструментов MCP-сервера и параметров настройки вынесено в каталог [docs/](docs/README.md):

- [docs/README.md](docs/README.md) — оглавление и общая схема взаимодействия компонентов
- [docs/architecture.md](docs/architecture.md) — как работает приложение (5 этапов, Auto-JOIN, витрины `ml_*`, API)
- [docs/ml-pipeline.md](docs/ml-pipeline.md) — на каких этапах задействованы Ollama LLM и pure-Python AutoML
- [docs/mcp-server.md](docs/mcp-server.md) — устройство MCP-сервера (`Standalone` / `Full`) и описание всех 8 инструментов
- [docs/configuration.md](docs/configuration.md) — переменные `.env`, права PostgreSQL, SSH-туннель, `systemd` и K3s/LMOS
