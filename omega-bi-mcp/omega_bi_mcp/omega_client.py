"""OmegaBI Release 3.3.0 REST API client (supports HTTPS + SSH tunnel Host override)."""

from __future__ import annotations

import http.client
import json
import ssl
import uuid
from typing import Any
from urllib.parse import urlparse

from omega_bi_mcp.config import Settings


class OmegaClientError(RuntimeError):
    """Raised when an OmegaBI API request fails."""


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
        """Find or create the host OmegaBI Application for dynamic ML dashboards."""
        apps = self.list_applications()
        for app in apps:
            if app.get("name") == name:
                return app
        created = self._api(
            "POST",
            "/gateway/service-applications-dashboards/api/applications",
            body={
                "name": name,
                "description": "Автоматические ML-дашборды (регрессия, классификация, кластеризация)",
            },
        )
        if created:
            return created
        for app in self.list_applications():
            if app.get("name") == name:
                return app
        raise OmegaClientError(f"Failed to create or locate OmegaBI application '{name}'")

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

        # Check if ETL storage has ml_runs synced via ETL task -> create ml_analytics_model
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

        raise OmegaClientError("No Data Models found in OmegaBI realm 'students'")

    def _pick_dummy_field_binding(self, model_detail: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """Pick an existing table + varchar/any field on the resolved model for static CustomCard queries."""
        tables = model_detail.get("tables", [])
        if not tables:
            raise OmegaClientError("Resolved Data Model contains no tables")
        tbl = tables[0]
        fields = tbl.get("fields", [])
        if not fields:
            raise OmegaClientError("Resolved Data Model table contains no fields")
        chosen = next((f for f in fields if "char" in f.get("type", "") or "text" in f.get("type", "")), fields[0])
        return tbl, chosen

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
    ) -> dict[str, Any]:
        """Construct an OmegaBI CustomCard_base widget matching Release 3.3.0 schema."""
        tbl = bound_table
        fld = bound_field
        if tbl is None or fld is None:
            tbl, fld = self._pick_dummy_field_binding(model_detail)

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
            "show_name": False,
            "drill_down_levels": [],
            "use_direct_query": False,
            "description": None,
            "breakpoints": {
                "desktop": dict(pos),
                "tablet": {"x": pos["x"], "y": pos["y"], "width": min(24, pos["width"]), "height": pos["height"]},
                "mobile": {"x": 0, "y": pos["y"], "width": 12, "height": pos["height"]},
            },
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
                        "havingConditions": [
                            {"boolOperation": "and", "id": str(uuid.uuid4()), "items": []}
                        ],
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
                        "whereConditions": [
                            {"boolOperation": "and", "id": str(uuid.uuid4()), "items": where_items}
                        ],
                    },
                }
            ],
        }

    def _build_xy_column_widget(
        self,
        dashboard_guid: str,
        model_detail: dict[str, Any],
        tbl: dict[str, Any],
        x_field: dict[str, Any],
        y_field: dict[str, Any],
        name: str,
        pos: dict[str, int],
        run_id: str,
    ) -> dict[str, Any]:
        """Build a live-SQL categorical XY Column chart filtered by run_id."""
        ds_guid = model_detail["datasource"]
        schema_name = tbl.get("schema") or "public"
        tbl_name = tbl["name"]
        xf = x_field["name"]
        yf = y_field["name"]
        qualified_from = f"{ds_guid}.{schema_name}.{tbl_name}"

        query_obj = {
            "from": qualified_from,
            "select": [
                {"name": xf, "value": f"{schema_name}.{tbl_name}.{xf}"},
                {"name": yf, "value": {"avg": f"{schema_name}.{tbl_name}.{yf}"}},
            ],
            "groupby": [{"value": f"{schema_name}.{tbl_name}.{xf}"}],
            "orderby": [{"sort": "desc", "value": yf}],
            "where": {"and": [{"=": [f"{schema_name}.{tbl_name}.run_id", run_id]}]},
        }
        x_id = str(uuid.uuid4())
        y_id = str(uuid.uuid4())
        return {
            "guid": str(uuid.uuid4()),
            "name": name,
            "dashboard": dashboard_guid,
            "data_model": model_detail["guid"],
            "datasource": ds_guid,
            "is_exclude": False,
            "preview": "",
            "show_name": True,
            "drill_down_levels": [],
            "use_direct_query": True,
            "description": None,
            "breakpoints": {
                "desktop": dict(pos),
                "tablet": {"x": pos["x"], "y": pos["y"], "width": min(24, pos["width"]), "height": pos["height"]},
                "mobile": {"x": 0, "y": pos["y"], "width": 12, "height": pos["height"]},
            },
            "settings": {
                "drillDownAreas": [],
                "groupType": "XY_Column",
                "template": "XY_column_simple",
                "themes": ["system"],
                "type": "XY",
                "mapping": [
                    {"alias": xf, "mappingType": "categoryX", "order": 0},
                    {"alias": yf, "mappingType": "valueY", "order": 0},
                ],
                "series": [
                    {
                        "type": "ColumnSeries",
                        "name": yf,
                        "dataFields": {"categoryX": xf, "valueY": yf},
                        "columns": {
                            "template": {
                                "type": "Column",
                                "colorsList": "FROM_THEME",
                                "fillType": "SEQUENTIAL_COLORS",
                                "tooltipText": "{categoryX}: {valueY}",
                            }
                        },
                    }
                ],
                "xAxes": [{"type": "CategoryAxis", "renderer": {"minGridDistance": 20}}],
                "yAxes": [{"type": "ValueAxis", "min": 0}],
            },
            "queries": [
                {
                    "_id": 1,
                    "mode": "LITE",
                    "tables": [tbl["guid"]],
                    "fields": [x_field["guid"], y_field["guid"]],
                    "query": query_obj,
                    "query_ui_options": {
                        "excludeSystemFields": True,
                        "fields": [x_field["guid"], y_field["guid"]],
                        "groupingCols": [
                            {"id": x_id, "isField": False, "type": "group"},
                            {"id": y_id, "isField": False, "type": "avg"},
                        ],
                        "isDistinct": False,
                        "isGroupOthers": False,
                        "isLimit": False,
                        "joins": [],
                        "limitValue": 0,
                        "objects": [tbl["guid"]],
                        "orderingCols": [{"id": y_id, "isField": False, "order": 0, "type": "desc"}],
                        "pickedCols": [
                            {
                                "alias": xf,
                                "id": x_id,
                                "presentation_alias": xf,
                                "type": "field",
                                "field": {
                                    "guid": x_field["guid"],
                                    "name": xf,
                                    "presentation_name": xf,
                                    "type": x_field.get("type", "varchar"),
                                    "object_guid": tbl["guid"],
                                },
                            },
                            {
                                "alias": yf,
                                "id": y_id,
                                "presentation_alias": yf,
                                "type": "field",
                                "field": {
                                    "guid": y_field["guid"],
                                    "name": yf,
                                    "presentation_name": yf,
                                    "type": y_field.get("type", "double"),
                                    "object_guid": tbl["guid"],
                                },
                            },
                        ],
                        "query": query_obj,
                        "queryDbType": "POSTGRES",
                        "queryDmGuid": model_detail["guid"],
                        "queryDsGuid": ds_guid,
                        "queryIsCustom": False,
                        "querySchemaGuid": self.settings.omega_etl_schema_guid,
                        "queryType": "query",
                        "queryUseDirect": True,
                        "relations": [],
                        "targetQuery": query_obj,
                        "whereConditions": [
                            {
                                "boolOperation": "and",
                                "id": str(uuid.uuid4()),
                                "items": [
                                    {
                                        "id": str(uuid.uuid4()),
                                        "col": f"{schema_name}.{tbl_name}.run_id",
                                        "op": "=",
                                        "val": run_id,
                                    }
                                ],
                            }
                        ],
                    },
                }
            ],
        }

    @staticmethod
    def _build_task_detail_card_html(
        task_type: str,
        extra_metrics: dict[str, Any],
        showcase_rows: list[dict[str, Any]],
    ) -> tuple[str, str]:
        """Build rich task-specific HTML table (Confusion Matrix / Forecast vs Actual / Cluster Profiles)."""
        comp = extra_metrics.get("model_comparison") or []
        comp_html = ""
        if comp:
            cols = list(comp[0].keys())
            ths = "".join(f"<th style='padding:4px 8px;border-bottom:1px solid #cbd5e1;text-align:left;'>{c}</th>" for c in cols)
            trs = "".join(
                "<tr>" + "".join(f"<td style='padding:4px 8px;border-bottom:1px solid #eef2f7;'>{r.get(c, '')}</td>" for c in cols) + "</tr>"
                for r in comp
            )
            comp_html = (
                "<div style='margin-bottom:12px;'>"
                "<div style='font-size:13px;font-weight:700;margin-bottom:4px;'>Сравнение моделей (AutoML)</div>"
                f"<table style='width:100%;border-collapse:collapse;font-size:12px;'><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>"
                "</div>"
            )

        if task_type == "classification":
            classes = extra_metrics.get("classes") or []
            lookup = {(str(r["actual_class"]), str(r["predicted_class"])): r["cnt"] for r in showcase_rows}
            ths = "<th style='padding:5px 8px;border:1px solid #cbd5e1;background:#f8fafc;'>Факт \\ Прогноз</th>" + "".join(
                f"<th style='padding:5px 8px;border:1px solid #cbd5e1;background:#f8fafc;'>Класс {c}</th>" for c in classes
            )
            trs = ""
            for ac in classes:
                tds = f"<td style='padding:5px 8px;border:1px solid #cbd5e1;font-weight:700;'>Класс {ac}</td>"
                for pc in classes:
                    val = lookup.get((str(ac), str(pc)), 0)
                    bg = "#dcfce7" if str(ac) == str(pc) else ("#fee2e2" if val > 0 else "#ffffff")
                    tds += f"<td style='padding:5px 8px;border:1px solid #cbd5e1;text-align:center;background:{bg};'><b>{val}</b></td>"
                trs += f"<tr>{tds}</tr>"
            body = f"<table style='width:100%;border-collapse:collapse;font-size:12px;'><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>"
            title = "AutoML и матрица ошибок (Confusion Matrix)"
        elif task_type == "clustering":
            profiles = extra_metrics.get("cluster_profiles") or []
            if profiles:
                cols = list(profiles[0].keys())
                ths = "".join(f"<th style='padding:4px 8px;border-bottom:1px solid #cbd5e1;text-align:left;'>{c}</th>" for c in cols)
                trs = "".join(
                    "<tr>" + "".join(f"<td style='padding:4px 8px;border-bottom:1px solid #eef2f7;'>{p.get(c, '')}</td>" for c in cols) + "</tr>"
                    for p in profiles
                )
                body = f"<table style='width:100%;border-collapse:collapse;font-size:12px;'><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>"
            else:
                body = "<div>Нет профилей кластеров</div>"
            title = "AutoML и профили кластеров"
        else:
            sample = showcase_rows[:8]
            if sample:
                trs = "".join(
                    "<tr>"
                    f"<td style='padding:4px 8px;border-bottom:1px solid #eef2f7;'>{r.get('entity_label', '')}</td>"
                    f"<td style='padding:4px 8px;border-bottom:1px solid #eef2f7;'>{r.get('actual_val', '')}</td>"
                    f"<td style='padding:4px 8px;border-bottom:1px solid #eef2f7;'><b>{r.get('predicted_val', '')}</b></td>"
                    f"<td style='padding:4px 8px;border-bottom:1px solid #eef2f7;'>{r.get('residual', '')}</td>"
                    "</tr>"
                    for r in sample
                )
                body = (
                    "<table style='width:100%;border-collapse:collapse;font-size:12px;'>"
                    "<thead><tr><th style='padding:4px 8px;border-bottom:1px solid #cbd5e1;text-align:left;'>Объект</th>"
                    "<th style='padding:4px 8px;border-bottom:1px solid #cbd5e1;text-align:left;'>Факт</th>"
                    "<th style='padding:4px 8px;border-bottom:1px solid #cbd5e1;text-align:left;'>Прогноз</th>"
                    "<th style='padding:4px 8px;border-bottom:1px solid #cbd5e1;text-align:left;'>Отклонение</th></tr></thead>"
                    f"<tbody>{trs}</tbody></table>"
                )
            else:
                body = "<div>Нет точек прогноза</div>"
            title = "AutoML и сравнение Факт / Прогноз"

        full_html = (
            "<div style='font-family:sans-serif;padding:8px 12px;width:100%;'>"
            f"<div style='font-size:15px;font-weight:700;margin-bottom:8px;'>{title}</div>"
            f"{comp_html}{body}</div>"
        )
        return title, full_html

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
        """Create or update an OmegaBI dashboard with KPI cards, LLM summary, and charts."""
        if self.settings.omega_etl_task_guid:
            self.trigger_etl_task()

        app = self.ensure_application(app_name)
        model_detail, has_live_ml_tables = self.resolve_model_for_dashboard(preferred_model_guid)

        removed_widget_guids: list[str] = []
        if existing_dashboard_guid:
            dash_guid = existing_dashboard_guid
            dash = self._api(
                "GET",
                f"/gateway/service-applications-dashboards/api/dashboards/{dash_guid}",
            )
            existing_items = (
                self._api(
                    "GET",
                    f"/gateway/service-widgets/api/widgets/dashboard/{dash_guid}",
                )
                or {}
            )
            removed_widget_guids = [
                w["guid"] for w in existing_items.get("charts", []) if w.get("guid")
            ]
        else:
            dash = self._api(
                "POST",
                "/gateway/service-applications-dashboards/api/dashboards",
                body={
                    "name": f"{title[:42]} [{run_id[-6:]}]",
                    "description": f"Task: {task_type} | Model: {model_name} | Run: {run_id}",
                    "application": app["guid"],
                },
            )
            dash_guid = dash["guid"]

        # Acquire edit lock required before saving widgets, then always unblock
        self._api(
            "GET",
            f"/gateway/service-applications-dashboards/api/dashboards/{dash_guid}/block",
        )
        try:
            m1_name, m1_val = metrics[0]
            m2_name, m2_val = metrics[1]
            kpi1_html = (
                "<div style='text-align:center;padding:10px;'>"
                f"<div style='font-size:13px;color:#666;'>{m1_name} ({model_name})</div>"
                f"<div style='font-size:32px;font-weight:700;color:#1f4b99;margin-top:6px;'>{m1_val}</div>"
                "</div>"
            )
            kpi2_html = (
                "<div style='text-align:center;padding:10px;'>"
                f"<div style='font-size:13px;color:#666;'>{m2_name} ({task_type})</div>"
                f"<div style='font-size:32px;font-weight:700;color:#0e7a57;margin-top:6px;'>{m2_val}</div>"
                "</div>"
            )

            tables_by_name = {t["name"]: t for t in model_detail.get("tables", [])}
            charts: list[dict[str, Any]] = []

            if has_live_ml_tables and "ml_runs" in tables_by_name:
                runs_tbl = tables_by_name["ml_runs"]
                runs_fields = {f["name"]: f for f in runs_tbl.get("fields", [])}
                sum_fld = runs_fields.get("llm_summary_html")
                live_sum_html = "{llm_summary_html}" if sum_fld else summary_html
                charts.append(
                    self._build_custom_card_widget(
                        dash_guid,
                        model_detail,
                        "Ответ модели и аналитический вывод",
                        live_sum_html,
                        {"x": 0, "y": 0, "width": 36, "height": 11},
                        bound_table=runs_tbl,
                        bound_field=sum_fld,
                        where_run_id=run_id if sum_fld else None,
                    )
                )
            else:
                charts.append(
                    self._build_custom_card_widget(
                        dash_guid,
                        model_detail,
                        "Ответ модели и аналитический вывод",
                        summary_html,
                        {"x": 0, "y": 0, "width": 36, "height": 11},
                    )
                )

            charts.append(
                self._build_custom_card_widget(
                    dash_guid,
                    model_detail,
                    f"KPI: {m1_name}",
                    kpi1_html,
                    {"x": 0, "y": 11, "width": 18, "height": 5},
                )
            )
            charts.append(
                self._build_custom_card_widget(
                    dash_guid,
                    model_detail,
                    f"KPI: {m2_name}",
                    kpi2_html,
                    {"x": 18, "y": 11, "width": 18, "height": 5},
                )
            )

            # Row 3: Live SQL charts when ETL storage is synced, or rich AutoML + factor importance cards
            if has_live_ml_tables and "ml_feature_importance" in tables_by_name:
                fi_tbl = tables_by_name["ml_feature_importance"]
                fi_fields = {f["name"]: f for f in fi_tbl.get("fields", [])}
                if "feature_name" in fi_fields and "importance" in fi_fields:
                    charts.append(
                        self._build_xy_column_widget(
                            dash_guid,
                            model_detail,
                            fi_tbl,
                            fi_fields["feature_name"],
                            fi_fields["importance"],
                            "Важность признаков (Live SQL)",
                            {"x": 0, "y": 16, "width": 18, "height": 9},
                            run_id=run_id,
                        )
                    )
                task_tbl_name = f"ml_{task_type}"
                if task_tbl_name in tables_by_name:
                    ttbl = tables_by_name[task_tbl_name]
                    tf = {f["name"]: f for f in ttbl.get("fields", [])}
                    if task_type == "regression" and "entity_label" in tf and "predicted_val" in tf:
                        charts.append(
                            self._build_xy_column_widget(
                                dash_guid,
                                model_detail,
                                ttbl,
                                tf["entity_label"],
                                tf["predicted_val"],
                                "Прогноз модели (Live SQL)",
                                {"x": 18, "y": 16, "width": 18, "height": 9},
                                run_id=run_id,
                            )
                        )
                    elif task_type == "classification" and "predicted_class" in tf and "cnt" in tf:
                        charts.append(
                            self._build_xy_column_widget(
                                dash_guid,
                                model_detail,
                                ttbl,
                                tf["predicted_class"],
                                tf["cnt"],
                                "Распределение прогнозов (Live SQL)",
                                {"x": 18, "y": 16, "width": 18, "height": 9},
                                run_id=run_id,
                            )
                        )
                    elif task_type == "clustering" and "cluster_name" in tf and "size_val" in tf:
                        charts.append(
                            self._build_xy_column_widget(
                                dash_guid,
                                model_detail,
                                ttbl,
                                tf["cluster_name"],
                                tf["size_val"],
                                "Размеры и профили кластеров (Live SQL)",
                                {"x": 18, "y": 16, "width": 18, "height": 9},
                                run_id=run_id,
                            )
                        )
            else:
                def _bar_str(imp: float) -> str:
                    filled = max(1, min(20, int(round(imp * 20))))
                    return "█" * filled + "░" * (20 - filled)

                bars = "".join(
                    f"<tr>"
                    f"<td style='padding:4px 8px;font-weight:600;width:220px;'>{f['feature']}</td>"
                    f"<td style='padding:4px 8px;color:#2b6cb0;font-family:monospace;'>{_bar_str(f['importance'])}</td>"
                    f"<td style='padding:4px 8px;text-align:right;width:60px;'><b>{int(round(f['importance'] * 100))}%</b></td>"
                    f"</tr>"
                    for f in feature_importance[:6]
                )
                fi_html = (
                    "<div style='font-family:sans-serif;padding:8px 12px;width:100%;'>"
                    "<div style='font-size:15px;font-weight:700;margin-bottom:8px;'>Важность факторов модели</div>"
                    f"<table style='width:100%;border-collapse:collapse;font-size:13px;'>{bars}</table>"
                    "</div>"
                )
                charts.append(
                    self._build_custom_card_widget(
                        dash_guid,
                        model_detail,
                        "Важность факторов",
                        fi_html,
                        {"x": 0, "y": 16, "width": 18, "height": 9},
                    )
                )
                detail_title, detail_html = self._build_task_detail_card_html(
                    task_type, extra_metrics or {}, showcase_rows or []
                )
                charts.append(
                    self._build_custom_card_widget(
                        dash_guid,
                        model_detail,
                        detail_title,
                        detail_html,
                        {"x": 18, "y": 16, "width": 18, "height": 9},
                    )
                )

            self._api(
                "PATCH",
                "/gateway/service-widgets/api/widgets/batch",
                body={
                    "dashboard_guid": dash_guid,
                    "edited_widgets": [],
                    "added_widgets": charts,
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
            "dashboard_name": dash.get("name"),
            "url": f"{self.public_url}/dashboard/{dash_guid}",
            "app_guid": app["guid"],
            "model_guid": model_detail["guid"],
            "model_name": model_detail.get("name"),
            "has_live_ml_tables": has_live_ml_tables,
            "widgets_created": len(charts),
            "updated_existing": bool(existing_dashboard_guid),
        }
