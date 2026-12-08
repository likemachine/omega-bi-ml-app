"""Standalone FastMCP server for OmegaBI (with native chart builders + optional AutoML tools)."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import uuid
from typing import Any

from fastmcp import FastMCP

from omega_bi_mcp.config import get_settings
from omega_bi_mcp.omega_client import OmegaBIClient

# Optional full-repo ML integration: standalone install works without 'app' or 'psycopg'
_REPO_ROOT = Path(__file__).resolve().parents[2]
if (_REPO_ROOT / "app").is_dir() and str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:
    from app import db_store, ml_engine

    _HAS_AUTOML = True
except ImportError:
    db_store = None  # type: ignore[assignment]
    ml_engine = None  # type: ignore[assignment]
    _HAS_AUTOML = False


settings = get_settings()
_EXTRA_DESC = (
    " Also includes PostgreSQL multi-schema inspection, Foreign-Key Auto-JOIN, "
    "and AutoML dashboard generation with native charts."
    if _HAS_AUTOML
    else " Running in standalone OmegaBI-only mode with full native chart building."
)
mcp = FastMCP(
    name="omega-bi-mcp",
    instructions=(
        "High-level MCP server for OmegaBI analytics. Lets agents discover OmegaBI "
        "datasources, data models, applications, dashboards, and supported native chart types; "
        "create or update dashboards; add interactive charts (column, bar, line, area, combo, "
        "stacked_column, scatter, bubble, heatmap, pie, donut, gauge, table, card) backed by "
        "OmegaBI Data Models, external datasources via Trino, or inline data rows; "
        "and delete obsolete dashboards." + _EXTRA_DESC
    ),
)


@mcp.tool()
def list_omega_datasources() -> dict[str, Any]:
    """List external datasources and system ETL/DWH storages configured in OmegaBI."""
    client = OmegaBIClient(settings)
    data = client.list_datasources()
    return {
        "external_datasources": [
            {
                "guid": d.get("guid"),
                "name": d.get("name"),
                "schema": d.get("schema"),
                "base": d.get("base"),
                "data_provider": d.get("data_provider"),
                "objects_count": d.get("objects_count"),
            }
            for d in data["external_datasources"]
        ],
        "system_datasources": [
            {
                "guid": d.get("guid"),
                "name": d.get("name"),
                "storage_type": d.get("storage_type"),
                "base": d.get("base"),
                "objects_count": d.get("objects_count"),
            }
            for d in data["system_datasources"]
        ],
    }


@mcp.tool()
def list_omega_data_models() -> list[dict[str, Any]]:
    """List Data Models registered in OmegaBI so an agent can select the right model."""
    client = OmegaBIClient(settings)
    return [
        {
            "guid": m.get("guid"),
            "name": m.get("name"),
            "warehouse_type": m.get("warehouse_type"),
            "datasource": m.get("datasource"),
            "data_provider_native": m.get("data_provider_native"),
        }
        for m in client.list_models()
    ]


@mcp.tool()
def get_omega_model_schema(model_guid: str) -> dict[str, Any]:
    """Inspect tables and fields inside a specific OmegaBI Data Model."""
    client = OmegaBIClient(settings)
    detail = client.get_model(model_guid)
    return {
        "guid": detail.get("guid"),
        "name": detail.get("name"),
        "datasource": detail.get("datasource"),
        "tables": [
            {
                "guid": t.get("guid"),
                "name": t.get("name"),
                "schema": t.get("schema"),
                "fields": [
                    {"guid": f.get("guid"), "name": f.get("name"), "type": f.get("type")}
                    for f in t.get("fields", [])
                ],
            }
            for t in detail.get("tables", [])
        ],
    }


@mcp.tool()
def list_omega_applications() -> list[dict[str, Any]]:
    """List OmegaBI Applications and their dashboard counts."""
    client = OmegaBIClient(settings)
    return [
        {
            "guid": a.get("guid"),
            "name": a.get("name"),
            "dashboards_count": a.get("dashboards_count"),
            "is_published": a.get("is_published"),
        }
        for a in client.list_applications()
    ]


@mcp.tool()
def list_omega_dashboards(app_name: str = "AI ML Dashboards") -> list[dict[str, Any]]:
    """List dashboards in an OmegaBI Application (defaults to 'AI ML Dashboards')."""
    client = OmegaBIClient(settings)
    return [
        {
            "guid": d.get("guid"),
            "name": d.get("name"),
            "description": d.get("description"),
            "widgets_count": d.get("widgets_count"),
            "url": f"{settings.omega_public_url}/dashboard/{d.get('guid')}",
        }
        for d in client.list_dashboards(app_name=app_name)
    ]


@mcp.tool()
def get_omega_dashboard_widgets(dashboard_guid: str) -> list[dict[str, Any]]:
    """List widgets currently placed on a specific OmegaBI dashboard (type, template, grid position)."""
    client = OmegaBIClient(settings)
    widgets = client.get_dashboard_widgets(dashboard_guid)
    return [
        {
            "guid": w.get("guid"),
            "name": w.get("name"),
            "type": (w.get("settings") or {}).get("type"),
            "group_type": (w.get("settings") or {}).get("groupType"),
            "template": (w.get("settings") or {}).get("template"),
            "desktop": (w.get("breakpoints") or {}).get("desktop"),
        }
        for w in widgets
    ]


@mcp.tool()
def list_omega_chart_types() -> list[dict[str, Any]]:
    """
    List all native OmegaBI chart types supported by add_omega_chart_widget and
    create_omega_chart_dashboard (column, bar, line, area, combo, stacked_column,
    scatter, bubble, heatmap, pie, donut, gauge, table, card).
    """
    return OmegaBIClient.list_chart_types()


@mcp.tool()
def create_omega_dashboard(
    name: str,
    description: str = "",
    app_name: str = "AI ML Dashboards",
) -> dict[str, Any]:
    """Create a new empty OmegaBI dashboard in the given application and return its GUID and URL."""
    client = OmegaBIClient(settings)
    return client.create_dashboard(name=name, description=description, app_name=app_name)


@mcp.tool()
def add_omega_chart_widget(
    dashboard_guid: str,
    chart_type: str,
    name: str,
    x_field: str | None = None,
    y_field: str | None = None,
    y_fields: list[str] | None = None,
    y2_field: str | None = None,
    value_field: str | None = None,
    size_field: str | None = None,
    label_field: str | None = None,
    columns: list[str] | None = None,
    series_names: list[str] | None = None,
    data_rows: list[dict[str, Any]] | None = None,
    table_name: str | None = None,
    external_ds_guid: str | None = None,
    external_schema: str = "public",
    aggregation: str | None = None,
    where_filters: list[dict[str, Any]] | None = None,
    order_by: dict[str, str] | None = None,
    limit: int | None = None,
    x_is_date: bool = False,
    min_val: float | None = None,
    max_val: float | None = None,
    html_text: str | None = None,
    x: int = 0,
    y: int = 0,
    width: int = 18,
    height: int = 10,
    model_guid: str | None = None,
    replace_widget_guid: str | None = None,
) -> dict[str, Any]:
    """
    Add a native interactive OmegaBI chart widget to an existing dashboard.

    Supported chart_type values: column, bar, line, area, combo, stacked_column,
    scatter, bubble, heatmap, pie, donut, gauge, table, card.

    Data source (choose one):
    1. data_rows: list of dicts rendered via Trino inline query (works without ETL sync).
    2. table_name (with model_guid or default model): live query on an OmegaBI Data Model table.
    3. table_name + external_ds_guid: live Trino query on an OmegaBI external datasource table.

    Desktop grid is 36 columns wide (e.g. width=18 for half-width, width=36 for full-width).
    """
    spec: dict[str, Any] = {
        "chart_type": chart_type,
        "name": name,
        "x_field": x_field,
        "y_field": y_field,
        "y_fields": y_fields,
        "y2_field": y2_field,
        "value_field": value_field,
        "size_field": size_field,
        "label_field": label_field,
        "columns": columns,
        "series_names": series_names,
        "data_rows": data_rows,
        "table_name": table_name,
        "external_ds_guid": external_ds_guid,
        "external_schema": external_schema,
        "aggregation": aggregation,
        "where_filters": where_filters,
        "order_by": order_by,
        "limit": limit,
        "x_is_date": x_is_date,
        "min_val": min_val,
        "max_val": max_val,
        "html_text": html_text,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }
    client = OmegaBIClient(settings)
    return client.add_chart_widget(
        dashboard_guid=dashboard_guid,
        widget_spec=spec,
        model_guid=model_guid,
        replace_widget_guid=replace_widget_guid,
    )


@mcp.tool()
def create_omega_chart_dashboard(
    title: str,
    widgets: list[dict[str, Any]],
    description: str = "",
    app_name: str = "AI ML Dashboards",
    model_guid: str | None = None,
    existing_dashboard_guid: str | None = None,
) -> dict[str, Any]:
    """
    Create or replace a complete multi-chart OmegaBI dashboard in a single batch transaction.

    Each item in `widgets` is a dict matching `add_omega_chart_widget` fields (at minimum
    `chart_type`, `name`, field mappings, and either `data_rows` or `table_name`). If `x`/`y`
    are omitted on widgets, they are laid out automatically on the 36-column desktop grid.
    """
    client = OmegaBIClient(settings)
    return client.create_chart_dashboard(
        title=title,
        widgets=widgets,
        description=description,
        app_name=app_name,
        model_guid=model_guid,
        existing_dashboard_guid=existing_dashboard_guid,
    )


@mcp.tool()
def delete_omega_dashboard(dashboard_guid: str) -> dict[str, Any]:
    """Delete an OmegaBI dashboard by its GUID."""
    client = OmegaBIClient(settings)
    return client.delete_dashboard(dashboard_guid)


if _HAS_AUTOML:

    @mcp.tool()
    def ensure_ml_tables(task_type: str = "regression") -> dict[str, Any]:
        """Lazily ensure ml_runs, ml_feature_importance, and task showcase table exist in PostgreSQL."""
        ensured = db_store.ensure_tables(task_type, settings.results_pg_dsn)
        return {"task_type": task_type, "ensured_tables": ensured}

    @mcp.tool()
    def run_ml_and_build_dashboard(
        user_query: str,
        task_type: str | None = None,
        preferred_model_guid: str | None = None,
        table_name: str | None = None,
        target_col: str | None = None,
        existing_dashboard_guid: str | None = None,
        schema_name: str | None = None,
    ) -> dict[str, Any]:
        """
        Execute an end-to-end AutoML workflow (inspect source Postgres across schemas,
        extract datetime features, compare models, lazily save run_id results, generate
        Russian LLM summary, and create or update an OmegaBI dashboard with native charts).
        """
        schema_info = db_store.inspect_source_db(
            settings.default_source_pg_dsn, schema_filter=schema_name
        )
        plan = ml_engine.plan_ml_task(
            user_query=user_query,
            schema_info=schema_info,
            ollama_url=settings.ollama_base_url,
            ollama_model=settings.ollama_model,
            forced_task_type=task_type,
            forced_table=table_name,
            forced_target_col=target_col,
        )
        col_names, rows = db_store.fetch_table_rows(settings.default_source_pg_dsn, plan["table"])
        ml_result = ml_engine.execute_ml_pipeline(rows, col_names, plan)
        summary_text, summary_html = ml_engine.generate_llm_summary(
            user_query=user_query,
            source_table=plan["table"],
            ml_result=ml_result,
            ollama_url=settings.ollama_base_url,
            ollama_model=settings.ollama_model,
        )

        run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        ensured_tables = db_store.save_ml_run(
            results_dsn=settings.results_pg_dsn,
            run_id=run_id,
            user_query=user_query,
            source_table=plan["table"],
            ml_result=ml_result,
            llm_summary_html=summary_html,
            dashboard_title=plan["dashboard_title"],
        )

        client = OmegaBIClient(settings)
        omega_info: dict[str, Any] = {"created": False}
        try:
            dash = client.create_ml_dashboard(
                task_type=ml_result["task_type"],
                run_id=run_id,
                title=plan["dashboard_title"],
                model_name=ml_result["model_name"],
                metrics=ml_result["metrics"],
                summary_html=summary_html,
                feature_importance=ml_result["feature_importance"],
                preferred_model_guid=preferred_model_guid,
                extra_metrics=ml_result.get("extra_metrics"),
                showcase_rows=ml_result.get("showcase_rows"),
                existing_dashboard_guid=existing_dashboard_guid,
            )
            db_store.update_run_dashboard(
                settings.results_pg_dsn, run_id, dash["dashboard_guid"], dash["url"]
            )
            omega_info = {"created": True, **dash}
        except Exception as exc:
            omega_info = {"created": False, "error": str(exc)}

        return {
            "run_id": run_id,
            "plan": plan,
            "model_name": ml_result["model_name"],
            "metrics": dict(ml_result["metrics"]),
            "model_comparison": ml_result.get("extra_metrics", {}).get("model_comparison", []),
            "ensured_tables": ensured_tables,
            "summary_text": summary_text,
            "omega_dashboard": omega_info,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run standalone or full omega-bi-mcp server")
    parser.add_argument("--stdio", action="store_true", help="Run over stdio instead of HTTP")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=settings.mcp_port)
    args = parser.parse_args()

    if args.stdio:
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
