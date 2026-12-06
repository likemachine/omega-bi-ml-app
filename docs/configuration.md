# Настройка, запуск и развёртывание приложения

Ниже описаны все параметры конфигурации, требования к правам PostgreSQL, варианты локального и серверного запуска (включая работу через обратный SSH-туннель, `systemd` и **Eclipse LMOS** в Kubernetes/K3s).

---

## 1. Требования к окружению

- **Python:** `3.10+` (проверено на `3.11`).
- **OmegaBI:** Release `3.3.0+` с учётной записью, имеющей доступ к `service-auth`, `service-datasources`, `service-data-models`, `service-applications-dashboards`, `service-widgets`.
- **Для полного режима (`app/`):**
  - **PostgreSQL** (`psycopg >= 3.2`): одна или две БД — источник данных (`DEFAULT_SOURCE_PG_DSN`) и база хранения витрин (`RESULTS_PG_DSN`).
  - **Ollama** (опционально, но рекомендуется): локальный HTTP-сервер (`OLLAMA_BASE_URL`) со скачанной моделью, например `qwen2.5-coder:7b`. Без Ollama сработает встроенный fallback планирования и генерации текста.

---

## 2. Справочник переменных окружения (`.env`)

Модуль `omega_bi_mcp/config.py` ищет `.env` автоматически в следующем порядке (используется первое найденное значение без перезаписи уже выставленных переменных окружения):
1. текущая рабочая директория (`./.env`),
2. корень пакета MCP (`omega-bi-mcp/.env`),
3. корень монорепозитория (`../.env`).

### Подключение к OmegaBI

| Переменная | Обязательна | По умолчанию | Описание |
| --- | --- | --- | --- |
| `OMEGA_BASE_URL` | Да | `https://127.0.0.1:18443` | Базовый URL API OmegaBI (напрямую `https://omega` или локальный порт SSH-туннеля `https://127.0.0.1:18443`). |
| `OMEGA_PUBLIC_URL` | Желательно | `https://omega` | Публичный URL, подставляемый в ссылки на дашборды (удобно, когда бэкенд ходит через `127.0.0.1:18443`, а пользователь открывает `https://omega` в браузере). |
| `OMEGA_HOST_HEADER` | При туннеле | `""` | Явный HTTP-заголовок `Host` (например, `omega`), необходимый при пробросе HTTPS-трафика на `127.0.0.1`. |
| `OMEGA_USERNAME` | Да | `""` | Логин пользователя в OmegaBI. |
| `OMEGA_PASSWORD` | Да | `""` | Пароль пользователя в OmegaBI. |
| `OMEGA_REALM` | Желательно | `""` | Имя или `presentation_name` области (realm) в OmegaBI; если пусто, берётся первый доступный realm. |

### Системные GUID OmegaBI (опционально — для Live SQL и ETL)

| Переменная | Описание |
| --- | --- |
| `OMEGA_EXTERNAL_DS_GUID` | GUID внешнего источника данных в OmegaBI (используется методом `load_external_datasource_objects`). |
| `OMEGA_ETL_STORAGE_GUID` | GUID системного ETL-хранилища в OmegaBI (для автоматического создания модели `ml_analytics_model`). |
| `OMEGA_ETL_SCHEMA_GUID` | GUID схемы в системном ETL-хранилище, куда синхронизируются таблицы `ml_*`. |
| `OMEGA_ETL_TASK_GUID` | GUID ETL-задачи для синхронизации `ml_*` из внешнего PostgreSQL в ETL-хранилище (`trigger_etl_task`). |

### PostgreSQL, Ollama и порты сервисов

| Переменная | По умолчанию | Описание |
| --- | --- | --- |
| `DEFAULT_SOURCE_PG_DSN` | `""` | Libpq DSN для чтения анализируемых таблиц, например `host=127.0.0.1 port=5432 dbname=analytics user=analytics_readonly password=your_password`. Используется по умолчанию в веб-окне, MCP (`run_ml_and_build_dashboard`) и LMOS-агенте. |
| `RESULTS_PG_DSN` | `""` | Libpq DSN для записи результатов (`ml_runs`, `ml_feature_importance`, `ml_regression`, `ml_classification`, `ml_clustering`). Учётная запись должна иметь право создавать таблицы и индексы в схеме `public`. |
| `RESULTS_READONLY_ROLE` | `""` | Опциональное имя read-only роли PostgreSQL (например, роли внешнего источника OmegaBI). Если задано, при ленивом создании таблиц `ml_*` им автоматически выдаётся `GRANT SELECT`. |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Адрес API Ollama. |
| `OLLAMA_MODEL` | `qwen2.5-coder:7b` | Имя модели в Ollama. |
| `APP_PORT` | `8890` | Порт веб-окна (`app/web_app.py`). |
| `MCP_PORT` | `8891` | HTTP-порт MCP-сервера (`omega_bi_mcp.server`). |
| `LMOS_AGENT_PORT` | `8892` | Порт LMOS-агента (`app/omega_lmos_agent.py`). |
| `LMOS_MCP_PUBLIC_URL` | `http://127.0.0.1:8891/mcp` | URL MCP-сервера, возвращаемый в `/health` LMOS-агента. |

---

## 3. Подготовка ролей в PostgreSQL

Рекомендуется разделять права на чтение исходных данных и запись витрин ML:

```sql
-- 1. Роль только для чтения исходных таблиц (DEFAULT_SOURCE_PG_DSN)
CREATE ROLE analytics_readonly WITH LOGIN PASSWORD 'your_readonly_password';
GRANT CONNECT ON DATABASE analytics TO analytics_readonly;
GRANT USAGE ON SCHEMA public TO analytics_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analytics_readonly;

-- 2. Роль для сохранения ML-витрин (RESULTS_PG_DSN)
CREATE ROLE analytics_writer WITH LOGIN PASSWORD 'your_writer_password';
GRANT CONNECT ON DATABASE analytics TO analytics_writer;
GRANT USAGE, CREATE ON SCHEMA public TO analytics_writer;
```

> Если в одном проекте источник и результаты находятся в одной базе, укажите `RESULTS_READONLY_ROLE=analytics_readonly`, чтобы при ленивом создании таблиц `ml_*` внешний источник OmegaBI сразу получал право чтения.

---

## 4. Установка и ручной запуск

### Вариант A. Установка всего монорепозитория
```bash
git clone https://github.com/likemachine/omega-bi-ml-app.git
cd omega-bi-ml-app
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Заполните .env реальными доступами
```

Запуск всех трёх процессов вручную в отдельных терминалах:
```bash
PYTHONPATH=.:omega-bi-mcp python app/web_app.py             # Веб-окно :8890
PYTHONPATH=.:omega-bi-mcp python -m omega_bi_mcp.server       # MCP HTTP :8891/mcp
PYTHONPATH=.:omega-bi-mcp python app/omega_lmos_agent.py      # LMOS агент :8892
```

Либо запуск всех трёх сервисов в фоне одним скриптом:
```bash
bash deploy/systemd/run_services.sh
```
Логи сохраняются в каталог `logs/` (`web_app.log`, `mcp_server.log`, `lmos_agent.log`). Если виртуальное окружение находится вне `.venv`, можно передать переменную `PYTHON_BIN=/path/to/python`.

### Вариант B. Установка только MCP-сервера (`omega-bi-mcp`)
```bash
pip install "git+https://github.com/likemachine/omega-bi-ml-app.git#subdirectory=omega-bi-mcp"
# Скопируйте omega-bi-mcp/.env.example в .env текущей директории и заполните OMEGA_*
omega-bi-mcp            # Streamable HTTP :8891/mcp
# или
omega-bi-mcp --stdio    # STDIO для локального клиента
```

---

## 5. Настройка обратного SSH-туннеля к OmegaBI

Используется в сценарии, когда сервер с приложением находится в изолированной подсети и не видит адрес OmegaBI напрямую, а клиентская рабочая станция имеет к нему доступ (например, через корпоративный VPN):

1. В `.env` на сервере задайте:
   ```dotenv
   OMEGA_BASE_URL=https://127.0.0.1:18443
   OMEGA_PUBLIC_URL=https://omega
   OMEGA_HOST_HEADER=omega
   ```
2. На клиентской машине поднимите устойчивый обратный туннель:
   ```bash
   ssh -N \
     -o ExitOnForwardFailure=yes \
     -o ServerAliveInterval=30 \
     -o ServerAliveCountMax=3 \
     -R 127.0.0.1:18443:<OMEGA_IP>:443 <USER>@<SERVER_IP>
   ```
   - `ExitOnForwardFailure=yes` гарантирует немедленный выход, если порт `18443` на сервере уже занят.
   - `ServerAliveInterval=30` и `ServerAliveCountMax=3` предотвращают «зависание» мёртвого сокета на сервере после обрыва сети или сна ноутбука.

---

## 6. Развёртывание через `systemd`

В каталоге `deploy/systemd/` находятся три юнита:
- `omega-ml-web.service` (порт `8890`),
- `omega-bi-mcp.service` (порт `8891`),
- `omega-lmos-agent.service` (порт `8892`).

### Пользовательские юниты (`systemd --user`, без root)
По умолчанию в файлах указан путь `/opt/omega-bi-ml-assistant`. Скопируйте юниты в `~/.config/systemd/user/`, поправьте пути под вашу директорию установки и активируйте:
```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/*.service ~/.config/systemd/user/
# Отредактируйте WorkingDirectory / PYTHONPATH / ExecStart при отличии пути от /opt/omega-bi-ml-assistant
systemctl --user daemon-reload
systemctl --user enable --now omega-ml-web.service omega-bi-mcp.service omega-lmos-agent.service
```

### Системные юниты с автозапуском при загрузке ОС (`sudo`)
Скрипт `deploy/systemd/install_system_systemd.sh` автоматически отключает user-юниты, прописывает `User=$SERVICE_USER` и устанавливает сервисы в `/etc/systemd/system/`:
```bash
APP_DIR=/opt/omega-bi-ml-assistant SERVICE_USER=aiuser bash deploy/systemd/install_system_systemd.sh
```

---

## 7. Интеграция с Eclipse LMOS в Kubernetes / K3s

Файл `deploy/k8s/omega-bi-agent.yaml` описывает три ресурса: `Service/omega-bi-agent`, `Endpoints/omega-bi-agent` и `Agent/omega-bi-agent` (`apiVersion: lmos.eclipse/v1`).

1. Откройте `deploy/k8s/omega-bi-agent.yaml` и замените `127.0.0.1` в секции `Endpoints.subsets[0].addresses[0].ip` на реальный IP хоста (доступный из подов Kubernetes), где слушает порт `8892`:
   ```yaml
   subsets:
     - addresses:
         - ip: <HOST_IP_REACHABLE_FROM_PODS>
       ports:
         - name: http
           port: 8892
   ```
2. Примените манифест:
   ```bash
   kubectl apply -f deploy/k8s/omega-bi-agent.yaml
   ```
3. Добавьте capability `omegabi-ml-dashboards` (`version: 1.0.0`) в `spec.requiredCapabilities` вашего ресурса `Channel` (например, `Channel/web`), чтобы роутер LMOS начал направлять аналитические запросы на `omega-bi-agent`.

---

## 8. Проверка работоспособности и диагностика

```bash
# 1. Комплексная проверка веб-окна (Postgres, Ollama, OmegaBI)
curl -s http://127.0.0.1:8890/api/health | python3 -m json.tool

# 2. Проверка LMOS-агента
curl -s http://127.0.0.1:8892/health | python3 -m json.tool

# 3. Проверка доступности MCP HTTP-транспорта (ожидается HTTP 200 / 406 или инициализация SSE)
curl -i -s http://127.0.0.1:8891/mcp | head -n 10
```

### Частые проблемы
- **Баннер «Туннель до OmegaBI (порт 18443) не обнаружен»:** проверьте, запущен ли обратный `ssh -R` и не остался ли на сервере зависший процесс `sshd`, удерживающий `127.0.0.1:18443`. Расчёт AutoML и сохранение в PostgreSQL при этом продолжают работать.
- **Нет пресетов или таблиц в веб-окне:** нажмите «Проверить БД и таблицы» — проверьте DSN, сетевую доступность PostgreSQL и права `SELECT` для пользователя чтения.
- **Ошибка создания таблиц `ml_*`:** убедитесь, что пользователь из `RESULTS_PG_DSN` имеет право `CREATE` на схему `public`.
- **Дашборд строится в виде карточек вместо графиков `XY_Column`:** это штатный автономный режим (`has_live_ml_tables = false`), пока таблицы `ml_*` не синхронизированы в системное ETL-хранилище и не добавлены в выбранную модель данных OmegaBI.
