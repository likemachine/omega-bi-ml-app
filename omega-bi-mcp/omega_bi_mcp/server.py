"""Standalone FastMCP server for OmegaBI (with optional AutoML+PostgreSQL tools if 'app' is installed)."""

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
    "and AutoML dashboard generation."
    if _HAS_AUTOML
    else " Running in standalone OmegaBI-only mode."
)
mcp = FastMCP(
    name="omega-bi-mcp",
    instructions=(
        "High-level MCP server for OmegaBI analytics. Lets agents discover OmegaBI "
        "datasources, data models, applications, and dashboards, create or update dashboards, "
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
        Russian LLM summary, and create or update an OmegaBI dashboard).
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
