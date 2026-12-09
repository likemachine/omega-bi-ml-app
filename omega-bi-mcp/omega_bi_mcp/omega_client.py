"""OmegaBI Release 3.3.0 REST API client with native chart builders (amCharts 4 & DevExtreme)."""

from __future__ import annotations

import http.client
import json
import math
import ssl
import uuid
from typing import Any
from urllib.parse import urlparse

from omega_bi_mcp.config import Settings


class OmegaClientError(RuntimeError):
    """Raised when an OmegaBI API request fails."""


# Official OmegaBI Release 3.3.0 chart types supported for BI & ML dashboards
CHART_TYPE_CATALOG: dict[str, dict[str, Any]] = {
    "column": {
        "omega_type": "XY",
        "group_type": "XY_Column",
        "template": "XY_column",
        "date_template": "XY_column_with_dates",
        "title_ru": "Столбчатая диаграмма (вертикальная)",
        "description": "Сравнение категорий, метрик AutoML, показателей по объектам или периодам. Поддерживает 1 или несколько серий (y_fields).",
        "required_fields": ["x_field", "y_field (или y_fields)"],
        "optional_fields": ["x_is_date", "series_names", "aggregation", "order_by", "limit"],
    },
    "bar": {
        "omega_type": "XY",
        "group_type": "XY_Column",
        "template": "XY_horizontal",
        "title_ru": "Горизонтальная столбчатая диаграмма",
        "description": "Рейтинги и важность факторов модели (Feature Importance) с длинными подписями категорий.",
        "required_fields": ["x_field (или category_field)", "y_field (или value_field)"],
        "optional_fields": ["series_names", "aggregation", "order_by", "limit"],
    },
    "line": {
        "omega_type": "XY",
        "group_type": "XY_Line",
        "template": "XY_line",
        "date_template": "XY_line_with_dates",
        "title_ru": "Линейный график",
        "description": "Временные ряды, тренды, сравнение нескольких линий (например, Факт и Прогноз).",
        "required_fields": ["x_field", "y_field (или y_fields)"],
        "optional_fields": ["x_is_date", "series_names", "aggregation", "order_by", "limit"],
    },
    "area": {
        "omega_type": "XY",
        "group_type": "XY_Area",
        "template": "XY_area",
        "date_template": "XY_area_with_dates",
        "title_ru": "График с областями",
        "description": "Накопительные тренды, динамика загрузки оборудования и объёмов во времени.",
        "required_fields": ["x_field", "y_field (или y_fields)"],
        "optional_fields": ["x_is_date", "series_names", "aggregation", "order_by", "limit"],
    },
    "combo": {
        "omega_type": "XY",
        "group_type": "XY_Combo",
        "template": "XY_columnLine",
        "date_template": "XY_columnLineDates",
        "title_ru": "Комбинированный график (Столбцы + Линия)",
        "description": "Сравнение двух рядов на одной оси: столбцы (например, Факт) + линия с точками (Прогноз / План / Тренд).",
        "required_fields": ["x_field", "y_field (столбцы)", "y2_field (или y_fields из 2 колонок — линия)"],
        "optional_fields": ["x_is_date", "series_names", "aggregation", "order_by", "limit"],
    },
    "stacked_column": {
        "omega_type": "XY",
        "group_type": "XY_Column",
        "template": "XY_column",
        "title_ru": "Столбчатая диаграмма с накоплением",
        "description": "Структура нескольких числовых показателей по категориям/сменам/сегментам (передайте y_fields).",
        "required_fields": ["x_field", "y_fields (список >= 2 числовых колонок)"],
        "optional_fields": ["series_names", "aggregation", "order_by", "limit"],
    },
    "scatter": {
        "omega_type": "XY",
        "group_type": "XY_Bubble",
        "template": "XY_bubble",
        "title_ru": "Точечная диаграмма (Scatter Plot)",
        "description": "Диаграмма рассеяния: 2D PCA кластеров, корреляция двух числовых признаков, Факт vs Прогноз.",
        "required_fields": ["x_field", "y_field"],
        "optional_fields": ["size_field", "label_field", "limit"],
    },
    "bubble": {
        "omega_type": "XY",
        "group_type": "XY_Bubble",
        "template": "XY_bubble",
        "title_ru": "Пузырьковая диаграмма (Bubble Chart)",
        "description": "Трёхмерное сравнение точек (X, Y и радиус пузырька по size_field) — идеально для карты кластеров и сегментов.",
        "required_fields": ["x_field", "y_field", "size_field"],
        "optional_fields": ["label_field", "limit"],
    },
    "heatmap": {
        "omega_type": "XY",
        "group_type": "XY_HeatMap",
        "template": "XY_heatMap",
        "title_ru": "Тепловая карта (HeatMap)",
        "description": "Матрица ошибок классификации (Confusion Matrix), матрица корреляций, матрица простоев по часам и дням.",
        "required_fields": ["x_field", "y_field", "value_field"],
        "optional_fields": ["aggregation", "limit"],
    },
    "pie": {
        "omega_type": "Pie",
        "group_type": "Pie",
        "template": "Pie_base",
        "title_ru": "Круговая диаграмма",
        "description": "Доли категорий, классов, статусов оборудования или причин простоев.",
        "required_fields": ["x_field (или category_field)", "y_field (или value_field)"],
        "optional_fields": ["aggregation", "order_by", "limit"],
    },
    "donut": {
        "omega_type": "Pie",
        "group_type": "Pie",
        "template": "Pie_donut",
        "title_ru": "Кольцевая диаграмма",
        "description": "Распределение долей кластеров и баланс классов с аккуратным кольцевым центром.",
        "required_fields": ["x_field (или category_field)", "y_field (или value_field)"],
        "optional_fields": ["aggregation", "order_by", "limit"],
    },
    "gauge": {
        "omega_type": "Gauge",
        "group_type": "Gauge",
        "template": "Gauge_gradientFillAndCentralLabel",
        "title_ru": "Индикатор-спидометр (Gauge)",
        "description": "Визуализация одного KPI на шкале (например, R2 %, Accuracy %, F1 %, OEE %).",
        "required_fields": ["value_field (или y_field)"],
        "optional_fields": ["min_val (по умолч. 0)", "max_val (по умолч. 100)"],
    },
    "table": {
        "omega_type": "DevExTable",
        "group_type": "Table",
        "template": "DevExTable_base",
        "title_ru": "Интерактивная таблица (DevExtreme)",
        "description": "Табличное представление с сортировкой и пагинацией: сравнение моделей, прогнозы, профили кластеров.",
        "required_fields": ["columns (опционально — по умолчанию все колонки запроса)"],
        "optional_fields": ["order_by", "limit"],
    },
    "card": {
        "omega_type": "CustomCard",
        "group_type": "CustomCard",
        "template": "CustomCard_base",
        "title_ru": "Текстовая / HTML-карточка",
        "description": "Текстовый бизнес-вывод LLM, KPI-карточка или поясняющий блок на дашборде.",
        "required_fields": ["html_text"],
        "optional_fields": [],
    },
}

_VALID_AGGS = {"avg", "sum", "count", "min", "max"}


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool) or val is None:
        return False
    if isinstance(val, (int, float)):
        return math.isfinite(float(val))
    return False


def _sanitize_col_alias(name: str, fallback: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in str(name).strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback}_{cleaned}" if cleaned else fallback
    return cleaned


def _build_inline_rows_ast(
    rows: list[dict[str, Any]],
    columns: list[str] | None = None,
    max_rows: int = 120,
) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    """
    Convert a list of Python dicts into an order-preserving Trino mo-sql-parsing JSON AST.

    Every numeric column is explicitly cast to DOUBLE so Trino UNION ALL never fails on
    mixed integer/decimal scales or negative numbers.
    """
    sliced = [r for r in rows[:max_rows] if isinstance(r, dict)]
    if not sliced:
        raise OmegaClientError("data_rows must contain at least one row object")

    if columns:
        col_names = [str(c) for c in columns]
    else:
        seen: list[str] = []
        for r in sliced:
            for k in r.keys():
                ks = str(k)
                if ks not in seen:
                    seen.append(ks)
        col_names = seen

    if not col_names:
        raise OmegaClientError("data_rows rows contain no columns")

    col_types: dict[str, str] = {}
    for c in col_names:
        vals = [r.get(c) for r in sliced if r.get(c) is not None]
        if vals and all(_is_finite_number(v) for v in vals):
            col_types[c] = "number"
        else:
            col_types[c] = "string"

    def _cell_ast(val: Any, ctype: str) -> Any:
        if ctype == "number":
            if val is None or not _is_finite_number(val):
                return {"cast": [{"null": {}}, {"double": {}}]}
            return {"cast": [round(float(val), 6), {"double": {}}]}
        return {"literal": "" if val is None else str(val)}

    if len(sliced) == 1:
        r0 = sliced[0]
        select_items = [
            {"name": c, "value": _cell_ast(r0.get(c), col_types[c])}
            for c in col_names
        ]
        query_ast: dict[str, Any] = {"select": select_items}
        return query_ast, col_names, col_types

    union_branches: list[dict[str, Any]] = []
    for idx, row in enumerate(sliced, start=1):
        branch_select: list[dict[str, Any]] = [{"name": "_row_ord", "value": idx}]
        for c in col_names:
            branch_select.append({"name": c, "value": _cell_ast(row.get(c), col_types[c])})
        union_branches.append({"select": branch_select})

    query_ast = {
        "select": [{"value": c} for c in col_names],
        "from": {"value": {"union_all": union_branches}, "name": "_src_tbl"},
        "orderby": [{"value": "_row_ord", "sort": "asc"}],
    }
    return query_ast, col_names, col_types


class OmegaBIClient:
    """Thread-safe lightweight REST client for OmegaBI /gateway/... endpoints."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = settings.omega_base_url.rstrip("/")
        self.public_url = settings.omega_public_url.rstrip("/")
        self.host_header = settings.omega_host_header
        self._ssl_ctx = ssl._create_unverified_context()
        self._token: str | None = None
        self._realm_guid: str | None = None
        self._session_id: str = str(uuid.uuid4())

    def _raw_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | list[Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = 15,
    ) -> tuple[int, str]:
        parsed = urlparse(self.base_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)

        req_headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.host_header:
            req_headers["Host"] = self.host_header
        if headers:
            req_headers.update(headers)

        payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        kwargs: dict[str, Any] = {"timeout": timeout}
        if parsed.scheme == "https":
            kwargs["context"] = self._ssl_ctx

        conn = conn_cls(host, port, **kwargs)
        try:
            conn.request(method, path, body=payload, headers=req_headers)
            resp = conn.getresponse()
            text = resp.read().decode("utf-8", errors="replace")
            return resp.status, text
        finally:
            conn.close()

    def login(self) -> dict[str, str]:
        """Authenticate against service-auth and cache JWT + Realm_guid."""
        status, text = self._raw_request(
            "POST",
            "/gateway/service-auth/auth/login",
            body={"username": self.settings.omega_username, "password": self.settings.omega_password},
        )
        if status >= 400:
            raise OmegaClientError(f"OmegaBI login failed ({status}): {text[:300]}")

        data = json.loads(text)
        token = data.get("access_token")
        realms = data.get("user", {}).get("realms", [])
        realm_guid = None
        for r in realms:
            if r.get("presentation_name") == self.settings.omega_realm or r.get("name") == self.settings.omega_realm:
                realm_guid = r.get("guid")
                break
        if not realm_guid and realms:
            realm_guid = realms[0].get("guid")

        if not token or not realm_guid:
            raise OmegaClientError("OmegaBI login response missing access_token or realm_guid")

        self._token = token
        self._realm_guid = realm_guid
        return {"realm_guid": realm_guid, "session_id": self._session_id}

    def _api(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | list[Any] | None = None,
        timeout: int = 20,
    ) -> Any:
        if not self._token or not self._realm_guid:
            self.login()

        for attempt in range(2):
            headers = {
                "Authorization": f"Bearer {self._token}",
                "Realm_guid": self._realm_guid or "",
                "Session": self._session_id,
            }
            status, text = self._raw_request(method, path, body=body, headers=headers, timeout=timeout)
            if status == 401 and attempt == 0:
                self.login()
                continue
            if status >= 400:
                raise OmegaClientError(f"{method} {path} -> HTTP {status}: {text[:400]}")
            if not text.strip():
                return None
            return json.loads(text)
        raise OmegaClientError(f"{method} {path} failed after retry")

    def check_health(self) -> dict[str, Any]:
        """Check whether OmegaBI is reachable and credentials authenticate cleanly."""
        try:
            info = self.login()
            return {
                "reachable": True,
                "base_url": self.base_url,
                "realm_guid": info["realm_guid"],
                "error": None,
            }
        except Exception as exc:
            return {
                "reachable": False,
                "base_url": self.base_url,
                "realm_guid": None,
                "error": str(exc),
            }

    @staticmethod
    def list_chart_types() -> list[dict[str, Any]]:
        """Return catalog of all native OmegaBI chart types supported by this client."""
        return [
            {"chart_type": key, **meta}
            for key, meta in CHART_TYPE_CATALOG.items()
        ]

    def list_datasources(self) -> dict[str, list[dict[str, Any]]]:
        """Return both external datasources and system storages (ETL / DWH)."""
        external = self._api("GET", "/gateway/service-datasources/v2/api/external-datasources")
        system = self._api(
            "GET", "/gateway/service-datasources/v2/api/system-datasources?content_access_mode=ANY"
        )
        return {"external_datasources": external or [], "system_datasources": system or []}

    def list_etl_storage_objects(self) -> list[dict[str, Any]]:
        """List registered tables in the configured OmegaBI ETL schema."""
        schema_guid = self.settings.omega_etl_schema_guid
        if not schema_guid:
            return []
        objs = self._api(
            "GET", f"/gateway/service-datasources/v2/api/schemas/{schema_guid}/objects"
        )
        return objs or []

    def list_models(self) -> list[dict[str, Any]]:
        """List available Data Models in OmegaBI."""
        return self._api("GET", "/gateway/service-data-models/api/models") or []

    def get_model(self, model_guid: str) -> dict[str, Any]:
        """Fetch full Data Model definition including tables and fields."""
        return self._api("GET", f"/gateway/service-data-models/api/models/{model_guid}")

    def list_applications(self) -> list[dict[str, Any]]:
        """List OmegaBI Applications."""
        return (
            self._api("GET", "/gateway/service-applications-dashboards/api/applications") or []
        )

    def list_dashboards(self, app_guid: str | None = None, app_name: str = "AI ML Dashboards") -> list[dict[str, Any]]:
        """List dashboards inside a specific application (defaults to AI ML Dashboards)."""
        if not app_guid:
            apps = [a for a in self.list_applications() if a.get("name") == app_name]
            if not apps:
                return []
            app_guid = apps[0]["guid"]
        return (
            self._api(
                "GET",
                f"/gateway/service-applications-dashboards/api/applications/{app_guid}/dashboards",
            )
            or []
        )

    def get_dashboard_widgets(self, dashboard_guid: str) -> list[dict[str, Any]]:
        """List widgets currently placed on a specific OmegaBI dashboard."""
        resp = (
            self._api(
                "GET",
                f"/gateway/service-widgets/api/widgets/dashboard/{dashboard_guid}",
            )
            or {}
        )
        return resp.get("charts", [])

    def get_widget_data(self, widget_guid: str) -> list[dict[str, Any]]:
        """Execute a saved OmegaBI widget's query and return its raw dataset response."""
        return (
            self._api(
                "POST",
                "/gateway/service-widgets/api/widgets/data",
                body={"widget": widget_guid},
            )
            or []
        )

    def delete_dashboard(self, dashboard_guid: str) -> dict[str, Any]:
        """Delete an OmegaBI dashboard by GUID."""
        self._api(
            "DELETE",
            f"/gateway/service-applications-dashboards/api/dashboards/{dashboard_guid}",
        )
        return {"deleted": True, "dashboard_guid": dashboard_guid}

    def load_external_datasource_objects(self, table_names: list[str]) -> dict[str, Any]:
        """Refresh object metadata in the configured OmegaBI external datasource."""
        ds_guid = self.settings.omega_external_ds_guid
        if not ds_guid:
            return {"loaded": False, "error": "OMEGA_EXTERNAL_DS_GUID not configured"}
        try:
            self._api(
                "POST",
                "/gateway/service-datasources/v2/api/external-datasources/load-objects",
                body={
                    "datasource_guid": ds_guid,
                    "schema_name": "public",
                    "objects": table_names,
                },
            )
            return {"loaded": True, "tables": table_names}
        except Exception as exc:
            return {"loaded": False, "error": str(exc)}

    def trigger_etl_task(self, etl_task_guid: str | None = None) -> dict[str, Any]:
        """Trigger configured OmegaBI ETL sync task (external -> ETL storage) if set."""
        task_guid = (etl_task_guid or self.settings.omega_etl_task_guid or "").strip()
        if not task_guid:
            return {"triggered": False, "reason": "OMEGA_ETL_TASK_GUID not configured"}
        last_err = ""
        for path in (
            f"/gateway/service-etl-middleware/api/etl-tasks/{task_guid}/launch",
            f"/gateway/service-etl-middleware/api/etl-tasks/{task_guid}/run",
        ):
            try:
                res = self._api("POST", path, body={})
                return {"triggered": True, "task_guid": task_guid, "response": res}
            except Exception as exc:
                last_err = str(exc)
        return {"triggered": False, "task_guid": task_guid, "error": last_err}

    def ensure_application(self, name: str = "AI ML Dashboards") -> dict[str, Any]:
        """Find or create the host OmegaBI Application for dynamic dashboards."""
        apps = self.list_applications()
        for app in apps:
            if app.get("name") == name:
                return app
        created = self._api(
            "POST",
            "/gateway/service-applications-dashboards/api/applications",
            body={
                "name": name,
                "description": "Автоматические аналитические и ML-дашборды",
            },
        )
        if created:
            return created
        for app in self.list_applications():
            if app.get("name") == name:
                return app
        raise OmegaClientError(f"Failed to create or locate OmegaBI application '{name}'")

    def create_dashboard(
        self,
        name: str,
        description: str = "",
        app_name: str = "AI ML Dashboards",
    ) -> dict[str, Any]:
        """Create an empty OmegaBI dashboard inside the specified application."""
        app = self.ensure_application(app_name)
        dash = self._api(
            "POST",
            "/gateway/service-applications-dashboards/api/dashboards",
            body={
                "name": name[:120],
                "description": description[:400],
                "application": app["guid"],
            },
        )
        dash_guid = dash["guid"]
        return {
            "dashboard_guid": dash_guid,
            "name": dash.get("name", name),
            "app_guid": app["guid"],
            "app_name": app.get("name", app_name),
            "url": f"{self.public_url}/dashboard/{dash_guid}",
        }

    def resolve_model_for_dashboard(
        self, preferred_model_guid: str | None = None
    ) -> tuple[dict[str, Any], bool]:
        """
        Resolve a Data Model on the configured ETL storage.
        Returns (model_detail, has_live_ml_tables).
        """
        if preferred_model_guid:
            detail = self.get_model(preferred_model_guid)
            names = {t.get("name") for t in detail.get("tables", [])}
            return detail, ("ml_runs" in names)

        models = self.list_models()
        for m in models:
            if m.get("name") == "ml_analytics_model":
                detail = self.get_model(m["guid"])
                names = {t.get("name") for t in detail.get("tables", [])}
                return detail, ("ml_runs" in names)

        etl_objs = self.list_etl_storage_objects()
        obj_by_name = {o.get("name"): o for o in etl_objs}
        if "ml_runs" in obj_by_name and self.settings.omega_etl_storage_guid:
            table_names = [
                n
                for n in (
                    "ml_runs",
                    "ml_regression",
                    "ml_classification",
                    "ml_clustering",
                    "ml_feature_importance",
                )
                if n in obj_by_name
            ]
            tables_payload = []
            coords = {}
            for idx, tname in enumerate(table_names):
                obj_guid = obj_by_name[tname]["guid"]
                fields = (
                    self._api(
                        "GET",
                        f"/gateway/service-datasources/v2/api/objects/{obj_guid}/fields",
                    )
                    or []
                )
                tables_payload.append(
                    {
                        "guid": obj_guid,
                        "name": tname,
                        "presentation_name": tname,
                        "description": tname,
                        "schema": "public",
                        "fields": fields,
                        "is_data_origins_exists": True,
                    }
                )
                coords[obj_guid] = {"x": 80 + (idx % 3) * 260, "y": 40 + (idx // 3) * 180, "width": 220, "height": 120}

            created = self._api(
                "POST",
                "/gateway/service-data-models/api/models",
                body={
                    "name": "ml_analytics_model",
                    "warehouse_type": "ETL",
                    "description": "Auto-created ML showcase tables model",
                    "datasource": self.settings.omega_etl_storage_guid,
                    "tables": tables_payload,
                    "relations": [],
                    "coordinates": coords,
                },
            )
            detail = self.get_model(created["guid"])
            return detail, True

        if models:
            detail = self.get_model(models[0]["guid"])
            names = {t.get("name") for t in detail.get("tables", [])}
            return detail, ("ml_runs" in names)

        raise OmegaClientError("No Data Models found in current OmegaBI realm")

    def _pick_carrier_binding(self, model_detail: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """Pick an existing table + field on the resolved model required by service-widgets RBAC lookup."""
        tables = model_detail.get("tables", [])
        if not tables:
            raise OmegaClientError("Resolved Data Model contains no tables")
        tbl = tables[0]
        fields = tbl.get("fields", [])
        if not fields:
            raise OmegaClientError("Resolved Data Model table contains no fields")
        chosen = next(
            (f for f in fields if "char" in str(f.get("type", "")).lower() or "text" in str(f.get("type", "")).lower()),
            fields[0],
        )
        return tbl, chosen

    @staticmethod
    def _make_breakpoints(pos: dict[str, int]) -> dict[str, dict[str, int]]:
        return {
            "desktop": dict(pos),
            "tablet": {
                "x": min(pos["x"], 12),
                "y": pos["y"],
                "width": min(24, pos["width"]),
                "height": pos["height"],
            },
            "mobile": {"x": 0, "y": pos["y"], "width": 12, "height": pos["height"]},
        }

    def _build_query_block(
        self,
        model_detail: dict[str, Any],
        *,
        data_rows: list[dict[str, Any]] | None = None,
        table_name: str | None = None,
        external_ds_guid: str | None = None,
        external_schema: str = "public",
        select_cols: list[str] | None = None,
        agg_cols: dict[str, str] | None = None,
        group_by_cols: list[str] | None = None,
        where_filters: list[dict[str, Any]] | None = None,
        order_by: dict[str, str] | None = None,
        limit: int | None = None,
    ) -> tuple[dict[str, Any], list[str], dict[str, str], bool]:
        """
        Build a valid OmegaBI queries[0] entry supporting 3 data backends:
        1. Inline rows (Trino VALUES/UNION ALL AST, mode='SQL') — works without ETL!
        2. External datasource table via Trino (mode='SQL') — direct live PostgreSQL!
        3. Native Data Model table (mode='LITE') — standard OmegaBI model query!

        Returns (query_entry, resolved_columns, col_types, use_direct_query).
        """
        ds_guid = model_detail["datasource"]
        dm_guid = model_detail["guid"]
        carrier_tbl, carrier_fld = self._pick_carrier_binding(model_detail)
        agg_map = agg_cols or {}

        # --- Backend 1: Inline data_rows via Trino AST ---
        if data_rows is not None:
            q_ast, resolved_cols, col_types = _build_inline_rows_ast(data_rows, columns=select_cols)
            entry = {
                "_id": 1,
                "mode": "SQL",
                "tables": [carrier_tbl["guid"]],
                "fields": [carrier_fld["guid"]],
                "query": q_ast,
                "query_ui_options": {
                    "excludeSystemFields": True,
                    "fields": [carrier_fld["guid"]],
                    "groupingCols": [],
                    "havingConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": []}],
                    "isDistinct": False,
                    "isGroupOthers": False,
                    "isLimit": False,
                    "joins": [],
                    "limitValue": 0,
                    "objects": [carrier_tbl["guid"]],
                    "orderingCols": [],
                    "pickedCols": [],
                    "query": q_ast,
                    "queryDbType": "TRINO",
                    "queryDmGuid": dm_guid,
                    "queryDsGuid": ds_guid,
                    "queryId": None,
                    "queryIsCustom": True,
                    "querySchemaGuid": self.settings.omega_etl_schema_guid,
                    "queryTableMode": None,
                    "queryTargetName": "",
                    "queryTargetPresentationName": "",
                    "queryType": "query",
                    "queryUseDirect": False,
                    "relations": [],
                    "targetQuery": q_ast,
                    "whereConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": []}],
                },
            }
            return entry, resolved_cols, col_types, False

        # --- Backend 2: Live external datasource table via Trino ---
        if external_ds_guid and table_name:
            if "." in table_name:
                sch, tbl_only = table_name.split(".", 1)
            else:
                sch, tbl_only = external_schema or "public", table_name
            if not select_cols:
                raise OmegaClientError("select_cols (or x_field/y_field) required for external datasource query")

            select_items: list[dict[str, Any]] = []
            for col in select_cols:
                qual = f"{sch}.{tbl_only}.{col}"
                agg = agg_map.get(col, "").lower()
                if agg in _VALID_AGGS:
                    select_items.append({"name": col, "value": {agg: qual}})
                else:
                    select_items.append({"name": col, "value": qual})

            q_ast = {
                "from": f"{external_ds_guid}.{sch}.{tbl_only}",
                "select": select_items,
            }
            if group_by_cols:
                q_ast["groupby"] = [{"value": f"{sch}.{tbl_only}.{c}"} for c in group_by_cols]
            if where_filters:
                q_ast["where"] = {
                    "and": [
                        {f.get("op", "="): [f"{sch}.{tbl_only}.{f['col']}", f["val"]]}
                        for f in where_filters
                        if f.get("col")
                    ]
                }
            if order_by and order_by.get("field"):
                q_ast["orderby"] = [{"value": order_by["field"], "sort": order_by.get("sort", "desc")}]
            if limit and int(limit) > 0:
                q_ast["limit"] = int(limit)

            col_types = {c: ("number" if c in agg_map else "string") for c in select_cols}
            entry = {
                "_id": 1,
                "mode": "SQL",
                "tables": [carrier_tbl["guid"]],
                "fields": [carrier_fld["guid"]],
                "query": q_ast,
                "query_ui_options": {
                    "excludeSystemFields": True,
                    "fields": [carrier_fld["guid"]],
                    "groupingCols": [],
                    "havingConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": []}],
                    "isDistinct": False,
                    "isGroupOthers": False,
                    "isLimit": bool(limit),
                    "joins": [],
                    "limitValue": int(limit or 0),
                    "objects": [carrier_tbl["guid"]],
                    "orderingCols": [],
                    "pickedCols": [],
                    "query": q_ast,
                    "queryDbType": "TRINO",
                    "queryDmGuid": dm_guid,
                    "queryDsGuid": ds_guid,
                    "queryId": None,
                    "queryIsCustom": True,
                    "querySchemaGuid": self.settings.omega_etl_schema_guid,
                    "queryTableMode": None,
                    "queryTargetName": "",
                    "queryTargetPresentationName": "",
                    "queryType": "query",
                    "queryUseDirect": False,
                    "relations": [],
                    "targetQuery": q_ast,
                    "whereConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": []}],
                },
            }
            return entry, list(select_cols), col_types, False

        # --- Backend 3: Native Data Model table (mode='LITE') ---
        if not table_name:
            raise OmegaClientError("Provide either 'data_rows' or 'table_name' to build a chart widget")

        bare_tbl = table_name.split(".", 1)[-1]
        tbl_meta = next(
            (t for t in model_detail.get("tables", []) if t.get("name") == bare_tbl or f"{t.get('schema')}.{t.get('name')}" == table_name),
            None,
        )
        if not tbl_meta:
            available = [t.get("name") for t in model_detail.get("tables", [])]
            raise OmegaClientError(f"Table '{table_name}' not found in model '{model_detail.get('name')}'. Available: {available}")

        fields_by_name = {f["name"]: f for f in tbl_meta.get("fields", [])}
        chosen_cols = list(select_cols) if select_cols else list(fields_by_name.keys())[:10]
        missing = [c for c in chosen_cols if c not in fields_by_name]
        if missing:
            raise OmegaClientError(f"Columns {missing} not found in table '{tbl_meta['name']}'. Available: {list(fields_by_name.keys())}")

        sch = tbl_meta.get("schema") or "public"
        tname = tbl_meta["name"]
        qualified_from = f"{ds_guid}.{sch}.{tname}"

        select_items = []
        picked_cols = []
        grouping_ui = []
        col_id_map: dict[str, str] = {}
        col_types = {}

        for col in chosen_cols:
            fmeta = fields_by_name[col]
            cid = str(uuid.uuid4())
            col_id_map[col] = cid
            ftype = str(fmeta.get("type", "varchar")).lower()
            is_num = any(k in ftype for k in ("int", "double", "float", "numeric", "decimal", "real"))
            col_types[col] = "number" if (is_num or col in agg_map) else ("datetime" if "date" in ftype or "time" in ftype else "string")

            qual = f"{sch}.{tname}.{col}"
            agg = agg_map.get(col, "").lower()
            if agg in _VALID_AGGS:
                select_items.append({"name": col, "value": {agg: qual}})
                grouping_ui.append({"id": cid, "isField": False, "type": agg})
            else:
                select_items.append({"name": col, "value": qual})
                if group_by_cols and col in group_by_cols:
                    grouping_ui.append({"id": cid, "isField": False, "type": "group"})

            picked_cols.append(
                {
                    "alias": col,
                    "id": cid,
                    "presentation_alias": fmeta.get("presentation_name") or col,
                    "type": "field",
                    "field": {
                        "guid": fmeta["guid"],
                        "name": col,
                        "presentation_name": fmeta.get("presentation_name") or col,
                        "type": fmeta.get("type", "varchar"),
                        "object_guid": tbl_meta["guid"],
                        "is_nullable": fmeta.get("is_nullable", True),
                        "is_primary_key": fmeta.get("is_primary_key", False),
                        "is_index": fmeta.get("is_index", False),
                    },
                }
            )

        q_ast = {"from": qualified_from, "select": select_items}
        if group_by_cols:
            q_ast["groupby"] = [{"value": f"{sch}.{tname}.{c}"} for c in group_by_cols if c in fields_by_name]

        where_ui_items: list[dict[str, Any]] = []
        if where_filters:
            where_clauses = []
            for f in where_filters:
                col = f.get("col")
                if not col:
                    continue
                op = f.get("op", "=")
                val = f.get("val")
                where_clauses.append({op: [f"{sch}.{tname}.{col}", val]})
                where_ui_items.append({"id": str(uuid.uuid4()), "col": f"{sch}.{tname}.{col}", "op": op, "val": val})
            if where_clauses:
                q_ast["where"] = {"and": where_clauses}

        ordering_ui: list[dict[str, Any]] = []
        if order_by and order_by.get("field"):
            ob_field = order_by["field"]
            ob_sort = order_by.get("sort", "desc")
            q_ast["orderby"] = [{"value": ob_field, "sort": ob_sort}]
            if ob_field in col_id_map:
                ordering_ui.append({"id": col_id_map[ob_field], "isField": False, "order": 0, "type": ob_sort})

        if limit and int(limit) > 0:
            q_ast["limit"] = int(limit)

        field_guids = [fields_by_name[c]["guid"] for c in chosen_cols]
        entry = {
            "_id": 1,
            "mode": "LITE",
            "tables": [tbl_meta["guid"]],
            "fields": field_guids,
            "query": q_ast,
            "query_ui_options": {
                "excludeSystemFields": True,
                "fields": field_guids,
                "groupOthersCategory": None,
                "groupOthersSort": "END",
                "groupingCols": grouping_ui,
                "havingConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": []}],
                "isDistinct": False,
                "isGroupOthers": False,
                "isLimit": bool(limit),
                "joins": [],
                "limitValue": int(limit or 0),
                "objects": [tbl_meta["guid"]],
                "orderingCols": ordering_ui,
                "pickedCols": picked_cols,
                "query": q_ast,
                "queryDbType": "TRINO",
                "queryDmGuid": dm_guid,
                "queryDsGuid": ds_guid,
                "queryId": None,
                "queryIsCustom": False,
                "querySchemaGuid": self.settings.omega_etl_schema_guid,
                "queryTableMode": None,
                "queryTargetName": "",
                "queryTargetPresentationName": "",
                "queryType": "query",
                "queryUseDirect": False,
                "relations": [],
                "targetQuery": q_ast,
                "whereConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": where_ui_items}],
            },
        }
        return entry, chosen_cols, col_types, False

    def _build_custom_card_widget(
        self,
        dashboard_guid: str,
        model_detail: dict[str, Any],
        name: str,
        html_text: str,
        pos: dict[str, int],
        bound_table: dict[str, Any] | None = None,
        bound_field: dict[str, Any] | None = None,
        where_run_id: str | None = None,
        show_name: bool = False,
    ) -> dict[str, Any]:
        """Construct an OmegaBI CustomCard_base widget matching Release 3.3.0 schema."""
        tbl = bound_table
        fld = bound_field
        if tbl is None or fld is None:
            tbl, fld = self._pick_carrier_binding(model_detail)

        ds_guid = model_detail["datasource"]
        schema_name = tbl.get("schema") or "public"
        tbl_name = tbl["name"]
        fld_name = fld["name"]
        qualified_from = f"{ds_guid}.{schema_name}.{tbl_name}"
        qualified_col = f"{schema_name}.{tbl_name}.{fld_name}"

        where_items: list[dict[str, Any]] = []
        if where_run_id:
            where_items.append(
                {
                    "id": str(uuid.uuid4()),
                    "col": f"{schema_name}.{tbl_name}.run_id",
                    "op": "=",
                    "val": where_run_id,
                }
            )

        query_obj: dict[str, Any] = {
            "from": qualified_from,
            "select": [{"name": fld_name, "value": qualified_col}],
        }
        if where_run_id:
            query_obj["where"] = {"and": [{"=": [f"{schema_name}.{tbl_name}.run_id", where_run_id]}]}

        picked_id = str(uuid.uuid4())
        return {
            "guid": str(uuid.uuid4()),
            "name": name,
            "dashboard": dashboard_guid,
            "data_model": model_detail["guid"],
            "datasource": ds_guid,
            "is_exclude": False,
            "preview": "",
            "show_name": show_name,
            "drill_down_levels": [],
            "use_direct_query": False,
            "description": None,
            "breakpoints": self._make_breakpoints(pos),
            "settings": {
                "drillDownAreas": [],
                "groupType": "CustomCard",
                "mapping": [{"alias": fld_name, "mappingType": "value", "order": 0}],
                "template": "CustomCard_base",
                "text": html_text,
                "themes": ["system"],
                "type": "CustomCard",
            },
            "queries": [
                {
                    "_id": 1,
                    "mode": "LITE",
                    "tables": [tbl["guid"]],
                    "fields": [fld["guid"]],
                    "query": query_obj,
                    "query_ui_options": {
                        "excludeSystemFields": True,
                        "fields": [fld["guid"]],
                        "groupOthersCategory": None,
                        "groupOthersSort": "END",
                        "groupingCols": [],
                        "havingConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": []}],
                        "isDistinct": False,
                        "isGroupOthers": False,
                        "isLimit": True,
                        "joins": [],
                        "limitValue": 1,
                        "objects": [tbl["guid"]],
                        "orderingCols": [],
                        "pickedCols": [
                            {
                                "alias": fld_name,
                                "id": picked_id,
                                "presentation_alias": fld_name,
                                "type": "field",
                                "field": {
                                    "guid": fld["guid"],
                                    "name": fld_name,
                                    "presentation_name": fld.get("presentation_name") or fld_name,
                                    "type": fld.get("type", "varchar"),
                                    "object_guid": tbl["guid"],
                                    "is_nullable": fld.get("is_nullable", True),
                                    "is_primary_key": fld.get("is_primary_key", False),
                                    "is_index": fld.get("is_index", False),
                                },
                            }
                        ],
                        "query": query_obj,
                        "queryDbType": "TRINO",
                        "queryDmGuid": model_detail["guid"],
                        "queryDsGuid": ds_guid,
                        "queryId": None,
                        "queryIsCustom": False,
                        "querySchemaGuid": self.settings.omega_etl_schema_guid,
                        "queryTableMode": None,
                        "queryTargetName": "",
                        "queryTargetPresentationName": "",
                        "queryType": "query",
                        "queryUseDirect": False,
                        "relations": [],
                        "targetQuery": query_obj,
                        "whereConditions": [{"boolOperation": "and", "id": str(uuid.uuid4()), "items": where_items}],
                    },
                }
            ],
        }

    def build_chart_widget(
        self,
        dashboard_guid: str,
        model_detail: dict[str, Any],
        spec: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Build any supported native OmegaBI Release 3.3.0 chart widget from a unified spec.

        Supports: column, bar, line, area, combo, stacked_column, scatter, bubble,
        heatmap, pie, donut, gauge, table, card.
        """
        ctype = str(spec.get("chart_type") or "column").strip().lower()
        if ctype not in CHART_TYPE_CATALOG:
            raise OmegaClientError(
                f"Unsupported chart_type '{ctype}'. Supported: {list(CHART_TYPE_CATALOG.keys())}"
            )

        name = str(spec.get("name") or spec.get("title") or CHART_TYPE_CATALOG[ctype]["title_ru"])
        pos = {
            "x": int(spec.get("x", 0)),
            "y": int(spec.get("y", 0)),
            "width": int(spec.get("width", 18)),
            "height": int(spec.get("height", 10)),
        }
        show_name = bool(spec.get("show_name", ctype != "card"))

        if ctype == "card":
            html_text = str(spec.get("html_text") or spec.get("text") or f"<div>{name}</div>")
            return self._build_custom_card_widget(
                dashboard_guid=dashboard_guid,
                model_detail=model_detail,
                name=name,
                html_text=html_text,
                pos=pos,
                show_name=show_name,
            )

        data_rows = spec.get("data_rows")
        table_name = spec.get("table_name")
        external_ds_guid = spec.get("external_ds_guid")
        external_schema = str(spec.get("external_schema") or "public")
        where_filters = spec.get("where_filters")
        order_by = spec.get("order_by")
        limit = spec.get("limit")
        agg_raw = str(spec.get("aggregation") or "").strip().lower()
        x_is_date = bool(spec.get("x_is_date", False))

        x_field = spec.get("x_field") or spec.get("category_field")
        y_field = spec.get("y_field") or spec.get("value_field")
        y_fields_in = spec.get("y_fields") or []
        y2_field = spec.get("y2_field")
        value_field = spec.get("value_field") or y_field
        size_field = spec.get("size_field")
        label_field = spec.get("label_field")
        series_names: list[str] = list(spec.get("series_names") or [])

        # Determine which columns must be selected & how to aggregate when querying a table
        select_cols: list[str] = []
        agg_cols: dict[str, str] = {}
        group_by_cols: list[str] = []

        def _add_col(c: str | None) -> None:
            if c and c not in select_cols:
                select_cols.append(c)

        if ctype == "table":
            if spec.get("columns"):
                select_cols = [str(c) for c in spec["columns"]]
            elif data_rows and isinstance(data_rows, list) and data_rows:
                select_cols = [str(k) for k in data_rows[0].keys()]
        elif ctype == "gauge":
            vf = value_field or "value"
            _add_col(vf)
            if not data_rows and agg_raw in _VALID_AGGS:
                agg_cols[vf] = agg_raw
        elif ctype in ("pie", "donut", "bar"):
            xf = x_field or "category"
            yf = value_field or "value"
            _add_col(xf)
            _add_col(yf)
            if not data_rows and agg_raw in _VALID_AGGS:
                group_by_cols = [xf]
                agg_cols[yf] = agg_raw
        elif ctype == "heatmap":
            xf = x_field or "x"
            yf = spec.get("y_field") or "y"
            vf = spec.get("value_field") or "value"
            _add_col(xf)
            _add_col(yf)
            _add_col(vf)
            if not data_rows and agg_raw in _VALID_AGGS:
                group_by_cols = [xf, yf]
                agg_cols[vf] = agg_raw
        elif ctype in ("scatter", "bubble"):
            xf = x_field or "x"
            yf = spec.get("y_field") or "y"
            _add_col(xf)
            _add_col(yf)
            if size_field:
                _add_col(size_field)
            if label_field:
                _add_col(label_field)
        elif ctype == "combo":
            xf = x_field or "category"
            y_list = list(y_fields_in) if y_fields_in else [c for c in (y_field, y2_field) if c]
            if len(y_list) < 2:
                raise OmegaClientError("chart_type='combo' requires 'y_field' and 'y2_field' (or 2 items in 'y_fields')")
            _add_col(xf)
            for yc in y_list:
                _add_col(yc)
            if not data_rows and agg_raw in _VALID_AGGS:
                group_by_cols = [xf]
                for yc in y_list:
                    agg_cols[yc] = agg_raw
        else:  # column, line, area, stacked_column
            xf = x_field or "category"
            y_list = list(y_fields_in) if y_fields_in else ([y_field] if y_field else [])
            if not y_list:
                raise OmegaClientError(f"chart_type='{ctype}' requires 'y_field' or 'y_fields'")
            _add_col(xf)
            for yc in y_list:
                _add_col(yc)
            if not data_rows and agg_raw in _VALID_AGGS:
                group_by_cols = [xf]
                for yc in y_list:
                    agg_cols[yc] = agg_raw

        # Auto-ensure bubble/scatter has a constant size column if inline data omitted size_field
        effective_rows = data_rows
        if ctype in ("scatter", "bubble") and effective_rows is not None and not size_field:
            size_field = "_size"
            effective_rows = [{**r, "_size": 10.0} for r in effective_rows]
            _add_col("_size")

        query_entry, resolved_cols, col_types, use_direct = self._build_query_block(
            model_detail,
            data_rows=effective_rows,
            table_name=table_name,
            external_ds_guid=external_ds_guid,
            external_schema=external_schema,
            select_cols=select_cols or None,
            agg_cols=agg_cols,
            group_by_cols=group_by_cols,
            where_filters=where_filters,
            order_by=order_by,
            limit=limit,
        )

        # Build chart-specific OmegaBI Release 3.3.0 settings
        settings_obj = self._build_chart_settings(
            ctype=ctype,
            spec=spec,
            resolved_cols=resolved_cols,
            col_types=col_types,
            x_field=x_field,
            y_field=y_field,
            y_fields_in=y_fields_in,
            y2_field=y2_field,
            value_field=value_field,
            size_field=size_field,
            label_field=label_field,
            series_names=series_names,
            x_is_date=x_is_date,
        )

        return {
            "guid": str(uuid.uuid4()),
            "name": name,
            "dashboard": dashboard_guid,
            "data_model": model_detail["guid"],
            "datasource": model_detail["datasource"],
            "is_exclude": False,
            "preview": "",
            "show_name": show_name,
            "drill_down_levels": [],
            "use_direct_query": use_direct,
            "description": spec.get("description"),
            "breakpoints": self._make_breakpoints(pos),
            "settings": settings_obj,
            "queries": [query_entry],
        }

    @staticmethod
    def _build_chart_settings(
        *,
        ctype: str,
        spec: dict[str, Any],
        resolved_cols: list[str],
        col_types: dict[str, str],
        x_field: str | None,
        y_field: str | None,
        y_fields_in: list[str],
        y2_field: str | None,
        value_field: str | None,
        size_field: str | None,
        label_field: str | None,
        series_names: list[str],
        x_is_date: bool,
    ) -> dict[str, Any]:
        """Generate verified amCharts 4 / DevExtreme settings matching OmegaBI useChartTemplatesStore."""
        base_axis_labels = {
            "template": {
                "type": "AxisLabel",
                "valign": "top",
                "maxWidth": 150,
                "autoRotate": True,
                "truncate": True,
                "wrap": False,
            }
        }

        if ctype == "bar":
            xf = x_field or resolved_cols[0]
            yf = value_field or resolved_cols[min(1, len(resolved_cols) - 1)]
            sname = series_names[0] if series_names else yf
            return {
                "crossFilterFields": [{"field": "categoryY", "type": "where"}],
                "drillDownAreas": [],
                "groupType": "XY_Column",
                "template": "XY_horizontal",
                "themes": ["system"],
                "type": "XY",
                "mapping": [
                    {"alias": xf, "mappingType": "categoryY", "order": 0},
                    {"alias": yf, "mappingType": "valueX", "order": 0},
                ],
                "series": [
                    {
                        "type": "ColumnSeries",
                        "name": sname,
                        "dataFields": {"categoryY": xf, "valueX": yf},
                        "sequencedInterpolation": True,
                        "sequencedInterpolationDelay": 80,
                        "columns": {
                            "template": {
                                "type": "Column",
                                "fillType": "SEQUENTIAL_COLORS",
                                "colorsListType": "FROM_THEME",
                                "tooltipText": "{categoryY}: {valueX}",
                            }
                        },
                    }
                ],
                "xAxes": [{"type": "ValueAxis", "min": 0, "renderer": {"maxLabelPosition": 0.98}}],
                "yAxes": [
                    {
                        "type": "CategoryAxis",
                        "dataFields": {"category": xf},
                        "renderer": {
                            "grid": {"template": {"location": 0, "type": "Grid"}},
                            "minGridDistance": 20,
                            "inversed": True,
                        },
                    }
                ],
            }

        if ctype in ("column", "stacked_column"):
            xf = x_field or resolved_cols[0]
            y_list = list(y_fields_in) if y_fields_in else [y_field or resolved_cols[min(1, len(resolved_cols) - 1)]]
            x_key = "dateX" if x_is_date else "categoryX"
            template = "XY_column_with_dates" if x_is_date else "XY_column"
            is_stacked = ctype == "stacked_column"
            series = []
            mapping = [{"alias": xf, "mappingType": x_key, "order": 0}]
            for idx, yc in enumerate(y_list):
                sname = series_names[idx] if idx < len(series_names) else yc
                s_obj: dict[str, Any] = {
                    "type": "ColumnSeries",
                    "name": sname,
                    "dataFields": {x_key: xf, "valueY": yc},
                    "sequencedInterpolation": True,
                    "sequencedInterpolationDelay": 80,
                    "columns": {
                        "template": {
                            "type": "Column",
                            "tooltipText": f"{sname} ({{{x_key}}}): {{valueY}}" if len(y_list) > 1 else f"{{{x_key}}}\n{{valueY}}",
                        }
                    },
                }
                if len(y_list) == 1:
                    s_obj["columns"]["template"]["fillType"] = "SEQUENTIAL_COLORS"
                    s_obj["columns"]["template"]["colorsListType"] = "FROM_THEME"
                if is_stacked:
                    s_obj["stacked"] = True
                series.append(s_obj)
                mapping.append({"alias": yc, "mappingType": "valueY", "order": idx})

            x_axis: dict[str, Any] = {
                "type": "DateAxis" if x_is_date else "CategoryAxis",
                "renderer": {
                    "grid": {"template": {"location": 0, "type": "Grid"}},
                    "minGridDistance": 20,
                    "labels": base_axis_labels,
                },
            }
            if not x_is_date:
                x_axis["dataFields"] = {"category": xf}

            y_axis: dict[str, Any] = {"type": "ValueAxis", "renderer": {"maxLabelPosition": 0.98}}
            if spec.get("min_val") is not None:
                y_axis["min"] = float(spec["min_val"])
            elif len(y_list) == 1 and not spec.get("allow_negative"):
                y_axis["min"] = 0

            res: dict[str, Any] = {
                "crossFilterFields": [{"field": x_key, "type": "where"}],
                "drillDownAreas": [],
                "groupType": "XY_Column",
                "template": template,
                "themes": ["system"],
                "type": "XY",
                "mapping": mapping,
                "series": series,
                "xAxes": [x_axis],
                "yAxes": [y_axis],
            }
            if len(y_list) > 1:
                res["legend"] = {"type": "Legend"}
            return res

        if ctype in ("line", "area"):
            xf = x_field or resolved_cols[0]
            y_list = list(y_fields_in) if y_fields_in else [y_field or resolved_cols[min(1, len(resolved_cols) - 1)]]
            x_key = "dateX" if x_is_date else "categoryX"
            if ctype == "area":
                group_type = "XY_Area"
                template = "XY_area_with_dates" if x_is_date else "XY_area"
            else:
                group_type = "XY_Line"
                template = "XY_line_with_dates" if x_is_date else "XY_line"

            series = []
            mapping = [{"alias": xf, "mappingType": x_key, "order": 0}]
            for idx, yc in enumerate(y_list):
                sname = series_names[idx] if idx < len(series_names) else yc
                s_obj = {
                    "type": "LineSeries",
                    "name": sname,
                    "dataFields": {x_key: xf, "valueY": yc},
                    "strokeWidth": 2.5,
                    "sequencedInterpolation": True,
                    "sequencedInterpolationDelay": 80,
                    "bullets": {
                        "template": {"type": "Bullet"},
                        "values": [{"type": "CircleBullet", "tooltipText": f"{sname} ({{{x_key}}}): {{valueY}}"}],
                    },
                }
                if ctype == "area":
                    s_obj["fillOpacity"] = 0.45
                series.append(s_obj)
                mapping.append({"alias": yc, "mappingType": "valueY", "order": idx})

            x_axis = {
                "type": "DateAxis" if x_is_date else "CategoryAxis",
                "renderer": {
                    "grid": {"template": {"location": 0, "type": "Grid"}},
                    "minGridDistance": 25,
                    "labels": base_axis_labels,
                },
            }
            if not x_is_date:
                x_axis["dataFields"] = {"category": xf}

            res = {
                "crossFilterFields": [{"field": x_key, "type": "where"}],
                "drillDownAreas": [],
                "groupType": group_type,
                "template": template,
                "themes": ["system"],
                "type": "XY",
                "mapping": mapping,
                "series": series,
                "xAxes": [x_axis],
                "yAxes": [{"type": "ValueAxis", "renderer": {"maxLabelPosition": 0.98}}],
            }
            if len(y_list) > 1:
                res["legend"] = {"type": "Legend"}
            return res

        if ctype == "combo":
            xf = x_field or resolved_cols[0]
            y_list = list(y_fields_in) if y_fields_in else [c for c in (y_field, y2_field) if c]
            y1, y2 = y_list[0], y_list[1]
            s1_name = series_names[0] if len(series_names) > 0 else y1
            s2_name = series_names[1] if len(series_names) > 1 else y2
            x_key = "dateX" if x_is_date else "categoryX"
            template = "XY_columnLineDates" if x_is_date else "XY_columnLine"
            x_axis = {
                "type": "DateAxis" if x_is_date else "CategoryAxis",
                "renderer": {
                    "grid": {"template": {"location": 0, "type": "Grid"}},
                    "minGridDistance": 20,
                    "labels": base_axis_labels,
                },
            }
            if not x_is_date:
                x_axis["dataFields"] = {"category": xf}

            return {
                "crossFilterFields": [{"field": x_key, "type": "where"}],
                "drillDownAreas": [],
                "groupType": "XY_Combo",
                "template": template,
                "themes": ["system"],
                "type": "XY",
                "legend": {"type": "Legend"},
                "mapping": [
                    {"alias": xf, "mappingType": x_key, "order": 0},
                    {"alias": y1, "mappingType": "valueY", "order": 0},
                    {"alias": y2, "mappingType": "valueY", "order": 1},
                ],
                "series": [
                    {
                        "type": "ColumnSeries",
                        "name": s1_name,
                        "dataFields": {x_key: xf, "valueY": y1},
                        "sequencedInterpolation": True,
                        "sequencedInterpolationDelay": 80,
                        "columns": {
                            "template": {
                                "type": "Column",
                                "tooltipText": f"{s1_name} ({{{x_key}}}): {{valueY}}",
                            }
                        },
                    },
                    {
                        "type": "LineSeries",
                        "name": s2_name,
                        "dataFields": {x_key: xf, "valueY": y2},
                        "stroke": "#ff9e18",
                        "strokeWidth": 3,
                        "sequencedInterpolation": True,
                        "sequencedInterpolationDelay": 80,
                        "bullets": {
                            "template": {"type": "Bullet"},
                            "values": [
                                {
                                    "type": "CircleBullet",
                                    "fill": "#ff9e18",
                                    "stroke": "#ff9e18",
                                    "tooltipText": f"{s2_name} ({{{x_key}}}): {{valueY}}",
                                }
                            ],
                        },
                    },
                ],
                "xAxes": [x_axis],
                "yAxes": [
                    {
                        "id": "axis1",
                        "type": "ValueAxis",
                        **({"min": 0} if not spec.get("allow_negative") else {}),
                        "renderer": {"maxLabelPosition": 0.98},
                    }
                ],
            }

        if ctype in ("scatter", "bubble"):
            xf = x_field or resolved_cols[0]
            yf = spec.get("y_field") or resolved_cols[min(1, len(resolved_cols) - 1)]
            sf = size_field or yf
            lf = label_field or xf
            data_fields: dict[str, str] = {"valueX": xf, "valueY": yf, "value": sf}
            if label_field:
                data_fields["category"] = lf
            tooltip = (
                f"[bold]{{category}}[/]\n{xf}: {{valueX}}\n{yf}: {{valueY}}"
                + (f"\n{sf}: {{value}}" if size_field and size_field != "_size" else "")
                if label_field
                else f"{xf}: {{valueX}}\n{yf}: {{valueY}}"
            )
            series_obj: dict[str, Any] = {
                "type": "LineSeries",
                "name": series_names[0] if series_names else f"{yf} vs {xf}",
                "strokeOpacity": 0,
                "dataFields": data_fields,
                "bullets": {
                    "template": {"type": "Bullet"},
                    "values": [{"type": "Circle", "radius": 6, "fillOpacity": 0.8, "tooltipText": tooltip}],
                },
            }
            if ctype == "bubble" and size_field and size_field != "_size":
                series_obj["heatRules"] = [
                    {"dataField": "value", "min": 5, "max": 28, "property": "radius", "target": "bullets[0]"}
                ]
            mapping = [
                {"alias": xf, "mappingType": "valueX", "order": 0},
                {"alias": yf, "mappingType": "valueY", "order": 0},
                {"alias": sf, "mappingType": "value", "order": 0},
            ]
            if label_field:
                mapping.append({"alias": lf, "mappingType": "category", "order": 0})
            return {
                "crossFilterFields": [{"field": "category", "type": "where"}] if label_field else [],
                "drillDownAreas": [],
                "groupType": "XY_Bubble",
                "template": "XY_bubble",
                "themes": ["system"],
                "type": "XY",
                "mapping": mapping,
                "series": [series_obj],
                "xAxes": [{"type": "ValueAxis", "renderer": {"axisFills": {"template": {"disabled": True}}, "ticks": {"template": {"disabled": True}}}}],
                "yAxes": [{"type": "ValueAxis", "renderer": {"axisFills": {"template": {"disabled": True}}, "ticks": {"template": {"disabled": True}}}}],
            }

        if ctype == "heatmap":
            xf = x_field or resolved_cols[0]
            yf = spec.get("y_field") or resolved_cols[min(1, len(resolved_cols) - 1)]
            vf = spec.get("value_field") or resolved_cols[min(2, len(resolved_cols) - 1)]
            return {
                "crossFilterFields": [{"field": "categoryX", "type": "where"}, {"field": "categoryY", "type": "where"}],
                "drillDownAreas": [],
                "groupType": "XY_HeatMap",
                "template": "XY_heatMap",
                "themes": ["system"],
                "type": "XY",
                "maskBullets": False,
                "mapping": [
                    {"alias": xf, "mappingType": "categoryX", "order": 0},
                    {"alias": yf, "mappingType": "categoryY", "order": 0},
                    {"alias": vf, "mappingType": "value", "order": 0},
                ],
                "series": [
                    {
                        "id": "s1",
                        "type": "ColumnSeries",
                        "dataFields": {"categoryX": xf, "categoryY": yf, "value": vf},
                        "columns": {
                            "template": {
                                "height": "100%",
                                "width": "100%",
                                "tooltipText": "{categoryY} -> {categoryX}: {value}",
                            }
                        },
                        "bullets": {
                            "values": [
                                {
                                    "type": "LabelBullet",
                                    "locationX": 0.5,
                                    "locationY": 0.5,
                                    "label": {"type": "Label", "text": "{value}", "fill": "#ffffff", "fontWeight": "bold"},
                                }
                            ]
                        },
                        "heatRules": [
                            {
                                "forceCreate": True,
                                "min": "#1e3a8a",
                                "max": "#ff9e18",
                                "property": "fill",
                                "target": "columns.template",
                            }
                        ],
                    }
                ],
                "xAxes": [
                    {
                        "type": "CategoryAxis",
                        "dataFields": {"category": xf},
                        "renderer": {"grid": {"template": {"disabled": True}}, "minGridDistance": 40, "labels": base_axis_labels},
                    }
                ],
                "yAxes": [
                    {
                        "type": "CategoryAxis",
                        "dataFields": {"category": yf},
                        "renderer": {"grid": {"template": {"disabled": True}}, "inversed": True, "minGridDistance": 30},
                    }
                ],
            }

        if ctype in ("pie", "donut"):
            xf = x_field or resolved_cols[0]
            yf = value_field or resolved_cols[min(1, len(resolved_cols) - 1)]
            is_donut = ctype == "donut"
            res = {
                "crossFilterFields": [{"field": "category", "type": "where"}],
                "drillDownAreas": [],
                "groupType": "Pie",
                "template": "Pie_donut" if is_donut else "Pie_base",
                "themes": ["system"],
                "type": "Pie",
                "radius": "68%",
                "legend": {"type": "Legend"},
                "mapping": [
                    {"alias": xf, "mappingType": "category", "order": 0},
                    {"alias": yf, "mappingType": "value", "order": 0},
                ],
                "series": [
                    {
                        "type": "PieSeries",
                        "dataFields": {"category": xf, "value": yf},
                        "slices": {"template": {"type": "Slice", "tooltipText": "{category}: {value} ({value.percent.formatNumber('#.0')}%)"}},
                    }
                ],
            }
            if is_donut:
                res["innerRadius"] = "42%"
            return res

        if ctype == "gauge":
            vf = value_field or resolved_cols[0]
            min_v = float(spec.get("min_val", 0))
            max_v = float(spec.get("max_val", 100))
            return {
                "drillDownAreas": [],
                "groupType": "Gauge",
                "template": "Gauge_gradientFillAndCentralLabel",
                "themes": ["system"],
                "type": "Gauge",
                "mapping": [{"alias": vf, "mappingType": "value", "order": 0}],
                "startAngle": -180,
                "endAngle": 0,
                "innerRadius": -15,
                "centralLabels": [
                    {
                        "type": "dataField",
                        "fontSize": 36,
                        "fill": "#93c5fd",
                        "horizontalCenter": "middle",
                        "dataField": vf,
                        "verticalCenter": "bottom",
                    }
                ],
                "hands": [
                    {
                        "type": "ClockHand",
                        "dataFields": {"value": vf},
                        "fill": "#93c5fd",
                        "stroke": "#93c5fd",
                        "innerRadius": "55%",
                        "radius": "95%",
                        "startWidth": 5,
                        "pin": {"disabled": True},
                    }
                ],
                "xAxes": [
                    {
                        "type": "ValueAxis",
                        "min": min_v,
                        "max": max_v,
                        "strictMinMax": True,
                        "renderer": {
                            "grid": {"template": {"disabled": True}},
                            "line": {
                                "stroke": {
                                    "type": "LinearGradient",
                                    "stops": [
                                        {"color": "#FA3636"},
                                        {"color": "#EDDD8E"},
                                        {"color": "#3FAC6C"},
                                    ],
                                },
                                "strokeOpacity": 1,
                                "strokeWidth": 15,
                            },
                        },
                    }
                ],
            }

        # table (DevExTable_base)
        captions: dict[str, str] = spec.get("column_captions") or {}
        table_columns = [
            {
                "dataField": c,
                "caption": captions.get(c, c),
                "dataType": col_types.get(c, "string"),
            }
            for c in resolved_cols
        ]
        return {
            "drillDownAreas": [],
            "groupType": "Table",
            "template": "DevExTable_base",
            "themes": ["system"],
            "type": "DevExTable",
            "mapping": [
                {"alias": c, "mappingType": "additional", "order": idx}
                for idx, c in enumerate(resolved_cols)
            ],
            "titles": [],
            "columns": table_columns,
            "general": {
                "allowColumnReordering": False,
                "allowGrouping": False,
                "autoExpandAllGroup": True,
                "columnAutoWidth": True,
                "keyExpr": "ID",
                "showBorders": True,
                "showColumnHeaders": True,
                "showColumnLines": True,
                "showFilterRow": False,
                "showHeaderFilter": False,
                "showRowLines": True,
                "wordWrapEnabled": True,
            },
            "pagination": {
                "useServerPagination": False,
                "displayMode": "compact",
                "pageSize": 15,
                "showInfo": True,
                "showNavButtons": True,
                "showPageSizeSelector": False,
                "visible": True,
            },
            "outgoingFiltering": False,
        }

    def add_chart_widget(
        self,
        dashboard_guid: str,
        widget_spec: dict[str, Any],
        model_guid: str | None = None,
        replace_widget_guid: str | None = None,
    ) -> dict[str, Any]:
        """Add (or replace) a single native chart widget on an existing OmegaBI dashboard."""
        model_detail, _ = self.resolve_model_for_dashboard(model_guid)
        widget = self.build_chart_widget(dashboard_guid, model_detail, widget_spec)

        self._api(
            "GET",
            f"/gateway/service-applications-dashboards/api/dashboards/{dashboard_guid}/block",
        )
        try:
            self._api(
                "PATCH",
                "/gateway/service-widgets/api/widgets/batch",
                body={
                    "dashboard_guid": dashboard_guid,
                    "edited_widgets": [],
                    "added_widgets": [widget],
                    "removed_widgets": [replace_widget_guid] if replace_widget_guid else [],
                    "edited_groups": [],
                    "added_groups": [],
                    "removed_groups": [],
                },
            )
        finally:
            try:
                self._api(
                    "GET",
                    f"/gateway/service-applications-dashboards/api/dashboards/{dashboard_guid}/unblock",
                )
            except Exception:
                pass

        return {
            "widget_guid": widget["guid"],
            "name": widget["name"],
            "chart_type": str(widget_spec.get("chart_type") or "column").lower(),
            "template": widget["settings"]["template"],
            "dashboard_guid": dashboard_guid,
            "url": f"{self.public_url}/dashboard/{dashboard_guid}",
        }

    def create_chart_dashboard(
        self,
        title: str,
        widgets: list[dict[str, Any]],
        description: str = "",
        app_name: str = "AI ML Dashboards",
        model_guid: str | None = None,
        existing_dashboard_guid: str | None = None,
    ) -> dict[str, Any]:
        """Create or update a multi-chart OmegaBI dashboard from a list of widget specs."""
        if not widgets:
            raise OmegaClientError("widgets list must contain at least one chart specification")

        app = self.ensure_application(app_name)
        model_detail, _ = self.resolve_model_for_dashboard(model_guid)

        removed_widget_guids: list[str] = []
        if existing_dashboard_guid:
            dash_guid = existing_dashboard_guid
            dash = self._api(
                "GET",
                f"/gateway/service-applications-dashboards/api/dashboards/{dash_guid}",
            )
            existing_items = self.get_dashboard_widgets(dash_guid)
            removed_widget_guids = [w["guid"] for w in existing_items if w.get("guid")]
        else:
            dash = self._api(
                "POST",
                "/gateway/service-applications-dashboards/api/dashboards",
                body={
                    "name": title[:120],
                    "description": description[:400],
                    "application": app["guid"],
                },
            )
            dash_guid = dash["guid"]

        # Auto-layout on 36-col grid when x/y are not explicitly provided
        built_widgets: list[dict[str, Any]] = []
        cursor_x = 0
        cursor_y = 0
        row_h = 0
        for raw_spec in widgets:
            spec = dict(raw_spec)
            w = int(spec.get("width", 18))
            h = int(spec.get("height", 10))
            if "x" not in spec or "y" not in spec:
                if cursor_x + w > 36:
                    cursor_x = 0
                    cursor_y += row_h
                    row_h = 0
                spec["x"] = cursor_x
                spec["y"] = cursor_y
                spec["width"] = w
                spec["height"] = h
                cursor_x += w
                row_h = max(row_h, h)
            built_widgets.append(self.build_chart_widget(dash_guid, model_detail, spec))

        self._api(
            "GET",
            f"/gateway/service-applications-dashboards/api/dashboards/{dash_guid}/block",
        )
        try:
            self._api(
                "PATCH",
                "/gateway/service-widgets/api/widgets/batch",
                body={
                    "dashboard_guid": dash_guid,
                    "edited_widgets": [],
                    "added_widgets": built_widgets,
                    "removed_widgets": removed_widget_guids,
                    "edited_groups": [],
                    "added_groups": [],
                    "removed_groups": [],
                },
            )
        finally:
            try:
                self._api(
                    "GET",
                    f"/gateway/service-applications-dashboards/api/dashboards/{dash_guid}/unblock",
                )
            except Exception:
                pass

        return {
            "dashboard_guid": dash_guid,
            "dashboard_name": dash.get("name", title),
            "url": f"{self.public_url}/dashboard/{dash_guid}",
            "app_guid": app["guid"],
            "model_guid": model_detail["guid"],
            "model_name": model_detail.get("name"),
            "widgets_created": len(built_widgets),
            "widget_guids": [w["guid"] for w in built_widgets],
            "widget_templates": [w["settings"]["template"] for w in built_widgets],
            "updated_existing": bool(existing_dashboard_guid),
        }

    def create_ml_dashboard(
        self,
        task_type: str,
        run_id: str,
        title: str,
        model_name: str,
        metrics: list[tuple[str, float]],
        summary_html: str,
        feature_importance: list[dict[str, Any]],
        preferred_model_guid: str | None = None,
        app_name: str = "AI ML Dashboards",
        extra_metrics: dict[str, Any] | None = None,
        showcase_rows: list[dict[str, Any]] | None = None,
        existing_dashboard_guid: str | None = None,
    ) -> dict[str, Any]:
        """
        Create or update a business-first OmegaBI analytics dashboard with native interactive charts:
        - forecast: LLM business summary + Accuracy Gauge, full-width History vs Future Forecast chart
          (actuals ONLY on past dates, forecast line on future dates), forecast table & group shares.
        - regression: LLM business summary + Accuracy Gauge, top influence factors (↑/↓) +
          average forecast by groups, historical backtest (Actual vs Predicted) & table.
        - classification: LLM summary + Accuracy Gauge, top factors + predicted class shares,
          historical Confusion Matrix HeatMap.
        - clustering: LLM summary + Quality Gauge, 2D PCA cluster map + cluster shares + profiles table.
        """
        if self.settings.omega_etl_task_guid:
            self.trigger_etl_task()

        app = self.ensure_application(app_name)
        model_detail, has_live_ml_tables = self.resolve_model_for_dashboard(preferred_model_guid)
        extra = extra_metrics or {}
        srows = showcase_rows or []

        m1_name, m1_val = metrics[0]
        m2_name, m2_val = metrics[1]

        widget_specs: list[dict[str, Any]] = []

        # --- Row 1 (y=0, h=10): Business Summary + Intuitive Accuracy Gauge ---
        widget_specs.append(
            {
                "chart_type": "card",
                "name": "Вывод и прогноз",
                "html_text": summary_html,
                "show_name": True,
                "x": 0,
                "y": 0,
                "width": 25,
                "height": 10,
            }
        )

        gauge_pct: float | None = None
        gauge_title = ""
        if task_type == "forecast":
            fs = extra.get("forecast_summary") or {}
            acc = float(fs.get("accuracy_pct", m1_val))
            gauge_pct = round(max(0.0, min(100.0, acc)), 1)
            gauge_title = f"Точность прогноза: {gauge_pct}% (Прогноз: {fs.get('forecast_total', m2_val)})"
        elif task_type == "regression" and isinstance(m1_val, (int, float)) and 0.0 <= float(m1_val) <= 1.0:
            gauge_pct = round(float(m1_val) * 100.0, 1)
            ps = extra.get("prediction_summary") or {}
            gauge_title = f"Точность прогноза: {gauge_pct}% (Среднее: {ps.get('predicted_mean', '-')})"
        elif task_type == "classification" and isinstance(m1_val, (int, float)) and 0.0 <= float(m1_val) <= 1.0:
            gauge_pct = round(float(m1_val) * 100.0, 1)
            gauge_title = f"Точность классификации: {gauge_pct}%"
        elif task_type == "clustering" and isinstance(m1_val, (int, float)) and 0.0 <= float(m1_val) <= 1.0:
            gauge_pct = round(float(m1_val) * 100.0, 1)
            gauge_title = f"Качество разделения: {gauge_pct}% (Групп: {int(m2_val)})"

        if gauge_pct is not None:
            widget_specs.append(
                {
                    "chart_type": "gauge",
                    "name": gauge_title,
                    "value_field": "score_pct",
                    "min_val": 0,
                    "max_val": 100,
                    "data_rows": [{"score_pct": gauge_pct}],
                    "x": 25,
                    "y": 0,
                    "width": 11,
                    "height": 10,
                }
            )
        else:
            kpi_html = (
                "<div style='text-align:center;padding:18px 10px;font-family:sans-serif;'>"
                f"<div style='font-size:13px;opacity:0.78;'>{m1_name}</div>"
                f"<div style='font-size:32px;font-weight:700;color:#60a5fa;margin:8px 0 14px;'>{m1_val}</div>"
                f"<div style='font-size:13px;opacity:0.78;'>{m2_name}</div>"
                f"<div style='font-size:26px;font-weight:700;color:#34d399;margin-top:6px;'>{m2_val}</div>"
                "</div>"
            )
            widget_specs.append(
                {
                    "chart_type": "card",
                    "name": "Ключевые показатели",
                    "html_text": kpi_html,
                    "show_name": True,
                    "x": 25,
                    "y": 0,
                    "width": 11,
                    "height": 10,
                }
            )

        # Helper for human-readable feature importance rows with ↑ / ↓ indicator
        fi_rows = [
            {
                "feature": (
                    f"{'↑' if f.get('direction') != 'negative' else '↓'} {str(f['feature'])[:36]}"
                ),
                "importance_pct": round(float(f["importance"]) * 100.0, 1),
            }
            for f in (feature_importance or [])[:8]
        ]

        # === LAYOUT 1: FUTURE TIME-SERIES FORECAST ===
        if task_type == "forecast" and srows:
            fs = extra.get("forecast_summary") or {}
            metric_lbl = fs.get("metric_label") or "Показатель"
            fc_chart_rows = [
                {
                    "period": str(r["period_label"]),
                    "actual": float(r["actual_val"]) if r.get("actual_val") is not None else None,
                    "forecast": float(r["predicted_val"]) if r.get("predicted_val") is not None else None,
                }
                for r in srows
            ]
            # Row 2 (full width): History (actual bars) + Future (forecast line, NO fake actuals!)
            allow_neg_fc = any(
                (r.get("actual") is not None and r["actual"] < 0)
                or (r.get("forecast") is not None and r["forecast"] < 0)
                for r in fc_chart_rows
            )
            widget_specs.append(
                {
                    "chart_type": "combo",
                    "name": f"История (Факт) и Прогноз на будущее — {metric_lbl}",
                    "x_field": "period",
                    "y_field": "actual",
                    "y2_field": "forecast",
                    "series_names": ["Факт (история)", "Прогноз (будущее)"],
                    "allow_negative": allow_neg_fc,
                    "data_rows": fc_chart_rows,
                    "x": 0,
                    "y": 10,
                    "width": 36,
                    "height": 12,
                }
            )

            # Row 3: Forecast period table + Group share donut (if available)
            tbl_rows = []
            for r in srows:
                is_f = bool(r.get("is_future"))
                if is_f:
                    lo = r.get("lower_val")
                    hi = r.get("upper_val")
                    rng = f"{lo} – {hi}" if (lo is not None and hi is not None) else ""
                    tbl_rows.append(
                        {
                            "period": str(r["period_label"]),
                            "kind": "Прогноз",
                            "value": float(r["predicted_val"]) if r.get("predicted_val") is not None else 0.0,
                            "range": rng,
                        }
                    )
            # Also include last 5 historical periods for immediate comparison
            hist_tail = [r for r in srows if not r.get("is_future")][-5:]
            for r in reversed(hist_tail):
                tbl_rows.append(
                    {
                        "period": str(r["period_label"]),
                        "kind": "Факт (история)",
                        "value": float(r["actual_val"]) if r.get("actual_val") is not None else 0.0,
                        "range": "—",
                    }
                )

            g_break = extra.get("group_breakdown") or []
            g_col = extra.get("group_by_col") or "группам"
            widget_specs.append(
                {
                    "chart_type": "table",
                    "name": "Таблица прогноза по периодам (будущее и недавний факт)",
                    "columns": ["period", "kind", "value", "range"],
                    "column_captions": {
                        "period": "Период",
                        "kind": "Тип",
                        "value": "Значение",
                        "range": "Ориентир. диапазон",
                    },
                    "data_rows": tbl_rows,
                    "x": 0,
                    "y": 22,
                    "width": 20 if g_break else 36,
                    "height": 10,
                }
            )
            if g_break:
                donut_rows = [
                    {"group": str(g["group"]), "projected": float(g["projected_total"])}
                    for g in g_break
                ]
                widget_specs.append(
                    {
                        "chart_type": "donut",
                        "name": f"Ожидаемый прогноз по «{g_col}»",
                        "x_field": "group",
                        "y_field": "projected",
                        "data_rows": donut_rows,
                        "x": 20,
                        "y": 22,
                        "width": 16,
                        "height": 10,
                    }
                )

        # === LAYOUT 2: TABULAR REGRESSION ===
        elif task_type == "regression":
            group_avgs = extra.get("group_averages") or []
            group_col = extra.get("group_by_col") or "группам"
            if fi_rows:
                widget_specs.append(
                    {
                        "chart_type": "bar",
                        "name": "Что сильнее всего влияет на показатель (%, ↑ рост / ↓ снижение)",
                        "x_field": "feature",
                        "y_field": "importance_pct",
                        "series_names": ["Вклад (%)"],
                        "data_rows": fi_rows,
                        "x": 0,
                        "y": 10,
                        "width": 18 if group_avgs else 36,
                        "height": 10,
                    }
                )
            if group_avgs:
                widget_specs.append(
                    {
                        "chart_type": "column",
                        "name": f"Средний прогноз по «{group_col}»",
                        "x_field": "group",
                        "y_field": "avg_predicted",
                        "series_names": ["Средний прогноз"],
                        "data_rows": [
                            {"group": str(g["group"]), "avg_predicted": float(g["avg_predicted"])}
                            for g in group_avgs
                        ],
                        "x": 18 if fi_rows else 0,
                        "y": 10,
                        "width": 18 if fi_rows else 36,
                        "height": 10,
                    }
                )

            if srows:
                pts = srows[:25]
                reg_chart_rows = [
                    {
                        "point": f"#{r.get('point_order', i + 1)} {str(r.get('entity_label', ''))[:14]}".strip(),
                        "actual": float(r["actual_val"]),
                        "predicted": float(r["predicted_val"]),
                    }
                    for i, r in enumerate(pts)
                ]
                allow_neg_reg = any(
                    r["actual"] < 0 or r["predicted"] < 0 for r in reg_chart_rows
                )
                widget_specs.append(
                    {
                        "chart_type": "combo",
                        "name": "Проверка на исторических данных: Факт vs Прогноз",
                        "x_field": "point",
                        "y_field": "actual",
                        "y2_field": "predicted",
                        "series_names": ["Факт (история)", "Прогноз модели"],
                        "allow_negative": allow_neg_reg,
                        "data_rows": reg_chart_rows,
                        "x": 0,
                        "y": 20,
                        "width": 22,
                        "height": 11,
                    }
                )
                reg_tbl_rows = [
                    {
                        "entity": str(r.get("entity_label", "")),
                        "actual": float(r["actual_val"]),
                        "predicted": float(r["predicted_val"]),
                        "residual": float(r["residual"]),
                    }
                    for r in srows[:30]
                ]
                widget_specs.append(
                    {
                        "chart_type": "table",
                        "name": "Детальная таблица проверки (Факт / Прогноз / Отклонение)",
                        "columns": ["entity", "actual", "predicted", "residual"],
                        "column_captions": {
                            "entity": "Объект",
                            "actual": "Факт",
                            "predicted": "Прогноз",
                            "residual": "Отклонение",
                        },
                        "data_rows": reg_tbl_rows,
                        "x": 22,
                        "y": 20,
                        "width": 14,
                        "height": 11,
                    }
                )

        # === LAYOUT 3: CLASSIFICATION ===
        elif task_type == "classification":
            by_pred: dict[str, int] = {}
            for r in srows:
                pc = f"Класс {r['predicted_class']}"
                by_pred[pc] = by_pred.get(pc, 0) + int(r["cnt"])
            donut_rows = [{"cls": k, "cnt": v} for k, v in by_pred.items() if v > 0]

            if fi_rows:
                widget_specs.append(
                    {
                        "chart_type": "bar",
                        "name": "Главные факторы влияния (%)",
                        "x_field": "feature",
                        "y_field": "importance_pct",
                        "series_names": ["Вклад (%)"],
                        "data_rows": fi_rows,
                        "x": 0,
                        "y": 10,
                        "width": 18 if donut_rows else 36,
                        "height": 10,
                    }
                )
            if donut_rows:
                widget_specs.append(
                    {
                        "chart_type": "donut",
                        "name": "Распределение прогнозов по классам",
                        "x_field": "cls",
                        "y_field": "cnt",
                        "data_rows": donut_rows,
                        "x": 18 if fi_rows else 0,
                        "y": 10,
                        "width": 18 if fi_rows else 36,
                        "height": 10,
                    }
                )
            if srows:
                hm_rows = [
                    {
                        "actual": f"Факт: {r['actual_class']}",
                        "predicted": f"Прогноз: {r['predicted_class']}",
                        "cnt": int(r["cnt"]),
                    }
                    for r in srows
                ]
                widget_specs.append(
                    {
                        "chart_type": "heatmap",
                        "name": "Проверка точности на истории (Матрица совпадений)",
                        "x_field": "predicted",
                        "y_field": "actual",
                        "value_field": "cnt",
                        "data_rows": hm_rows,
                        "x": 0,
                        "y": 20,
                        "width": 36,
                        "height": 11,
                    }
                )

        # === LAYOUT 4: CLUSTERING ===
        else:
            profiles = extra.get("cluster_profiles") or []
            if srows:
                scatter_rows = [
                    {
                        "pca_x": float(r["pca_x"]),
                        "pca_y": float(r["pca_y"]),
                        "size_val": max(1.0, abs(float(r.get("size_val", 10.0)))),
                        "cluster": str(r.get("cluster_name", f"Кластер {r.get('cluster_id', 0) + 1}")),
                    }
                    for r in srows[:70]
                ]
                widget_specs.append(
                    {
                        "chart_type": "bubble",
                        "name": "Карта сегментов (кластеров)",
                        "x_field": "pca_x",
                        "y_field": "pca_y",
                        "size_field": "size_val",
                        "label_field": "cluster",
                        "data_rows": scatter_rows,
                        "x": 0,
                        "y": 10,
                        "width": 22 if profiles else 36,
                        "height": 11,
                    }
                )
            if profiles:
                share_rows = [
                    {"cluster": str(p["cluster"]), "count": int(p["count"])}
                    for p in profiles
                ]
                widget_specs.append(
                    {
                        "chart_type": "donut",
                        "name": "Распределение объектов по группам",
                        "x_field": "cluster",
                        "y_field": "count",
                        "data_rows": share_rows,
                        "x": 22 if srows else 0,
                        "y": 10,
                        "width": 14 if srows else 36,
                        "height": 11,
                    }
                )
                widget_specs.append(
                    {
                        "chart_type": "table",
                        "name": "Профили найденных групп (средние значения)",
                        "data_rows": profiles,
                        "x": 0,
                        "y": 21,
                        "width": 36,
                        "height": 10,
                    }
                )

        dash_title = f"{title[:44]} [{run_id[-6:]}]"
        dash_desc = f"Task: {task_type} | Run: {run_id}"
        res = self.create_chart_dashboard(
            title=dash_title,
            widgets=widget_specs,
            description=dash_desc,
            app_name=app.get("name", app_name),
            model_guid=model_detail["guid"],
            existing_dashboard_guid=existing_dashboard_guid,
        )
        res["has_live_ml_tables"] = has_live_ml_tables
        return res
