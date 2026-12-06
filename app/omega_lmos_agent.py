"""LMOS-compatible GraphQL-over-WebSocket & HTTP agent for OmegaBI ML & Dashboards (port 8892)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid
from datetime import datetime
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
import uvicorn

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MCP_DIR = _REPO_ROOT / "omega-bi-mcp"
for _p in (str(_REPO_ROOT), str(_MCP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app import db_store, ml_engine
from omega_bi_mcp.config import get_settings
from omega_bi_mcp.omega_client import OmegaBIClient


settings = get_settings()
AGENT_PORT = settings.lmos_agent_port
MCP_PUBLIC_URL = os.getenv("LMOS_MCP_PUBLIC_URL", f"http://127.0.0.1:{settings.mcp_port}/mcp")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def _handle_user_prompt(user_prompt: str) -> str:
    """Route natural-language OmegaBI/ML intent to discovery, delete, or full AutoML + dashboard."""
    low = user_prompt.lower()
    client = OmegaBIClient(settings)

    if any(k in low for k in ("удали дашборд", "удалить дашборд", "delete dashboard")):
        m = UUID_RE.search(user_prompt)
        if not m:
            return "Укажите GUID дашборда (UUID), который нужно удалить."
        guid = m.group(0)
        res = client.delete_dashboard(guid)
        return f"Дашборд `{res['dashboard_guid']}` успешно удалён из OmegaBI."

    if any(k in low for k in ("список дашборд", "какие дашборд", "покажи дашборд", "list dashboard")):
        dashes = client.list_dashboards()
        if not dashes:
            return "В приложении 'AI ML Dashboards' пока нет созданных дашбордов."
        lines = [f"- {d.get('name')} (`{d.get('guid')}`): {settings.omega_public_url}/dashboard/{d.get('guid')}" for d in dashes]
        return "Дашборды в OmegaBI (AI ML Dashboards):\n" + "\n".join(lines)

    if any(k in low for k in ("список модел", "какие модел", "модели данных", "источники омег", "omegabi")):
        if any(k in low for k in ("построй", "создай", "сделай", "предскаж", "кластер", "сегмент", "регресс", "классифик")):
            pass
        else:
            models = client.list_models()
            ds = client.list_datasources()
            m_lines = [f"- {m.get('name')} (`{m.get('guid')}`, {m.get('warehouse_type')})" for m in models]
            ext_lines = [f"- [ext] {d.get('name')} (`{d.get('guid')}`)" for d in ds["external_datasources"]]
            sys_lines = [f"- [sys] {d.get('name')} (`{d.get('guid')}`, {d.get('storage_type')})" for d in ds["system_datasources"]]
            return (
                "Модели данных OmegaBI:\n" + ("\n".join(m_lines) or "- нет")
                + "\n\nИсточники данных OmegaBI:\n" + "\n".join(sys_lines + ext_lines)
            )

    schema_info = db_store.inspect_source_db(settings.default_source_pg_dsn)
    plan = ml_engine.plan_ml_task(
        user_query=user_prompt,
        schema_info=schema_info,
        ollama_url=settings.ollama_base_url,
        ollama_model=settings.ollama_model,
    )
    col_names, rows = db_store.fetch_table_rows(settings.default_source_pg_dsn, plan["table"])
    ml_result = ml_engine.execute_ml_pipeline(rows, col_names, plan)
    summary_text, summary_html = ml_engine.generate_llm_summary(
        user_query=user_prompt,
        source_table=plan["table"],
        ml_result=ml_result,
        ollama_url=settings.ollama_base_url,
        ollama_model=settings.ollama_model,
    )

    run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    db_store.save_ml_run(
        results_dsn=settings.results_pg_dsn,
        run_id=run_id,
        user_query=user_prompt,
        source_table=plan["table"],
        ml_result=ml_result,
        llm_summary_html=summary_html,
        dashboard_title=plan["dashboard_title"],
    )

    m1, v1 = ml_result["metrics"][0]
    m2, v2 = ml_result["metrics"][1]
    comp = ml_result.get("extra_metrics", {}).get("model_comparison", [])
    comp_str = "; ".join(
        f"{c['model']}: " + ", ".join(f"{k}={v}" for k, v in c.items() if k != "model")
        for c in comp
    )

    dash_line = ""
    try:
        dash = client.create_ml_dashboard(
            task_type=ml_result["task_type"],
            run_id=run_id,
            title=plan["dashboard_title"],
            model_name=ml_result["model_name"],
            metrics=ml_result["metrics"],
            summary_html=summary_html,
            feature_importance=ml_result["feature_importance"],
            extra_metrics=ml_result.get("extra_metrics"),
            showcase_rows=ml_result.get("showcase_rows"),
        )
        db_store.update_run_dashboard(
            settings.results_pg_dsn, run_id, dash["dashboard_guid"], dash["url"]
        )
        dash_line = f"\nДашборд OmegaBI создан ({dash['widgets_created']} виджета): {dash['url']}"
    except Exception as exc:
        dash_line = f"\nДашборд OmegaBI не создан ({exc}). Результаты сохранены в PostgreSQL ({run_id})."

    return (
        f"Задача: {ml_result['task_type']} | Таблица: {plan['table']} | Модель-победитель: {ml_result['model_name']}\n"
        f"Метрики: {m1}={v1}, {m2}={v2}\n"
        + (f"Сравнение AutoML: {comp_str}\n" if comp_str else "")
        + f"\n{summary_text}\n"
        + dash_line
    )


async def health(_: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "service": "omega-bi-agent",
            "model": settings.ollama_model,
            "port": AGENT_PORT,
            "mcpUrl": MCP_PUBLIC_URL,
        }
    )


async def actuator_health(_: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "UP",
            "service": "omega-bi-agent",
            "model": settings.ollama_model,
            "port": AGENT_PORT,
        }
    )


async def agent_description(_: Request) -> Response:
    doc = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": "omega-bi-agent",
        "description": (
            "OmegaBI and AutoML Analytics Agent: connects to PostgreSQL, compares ML models, "
            "and builds or manages OmegaBI dashboards."
        ),
        "version": "1.0.0",
    }
    return Response(json.dumps(doc, ensure_ascii=False), media_type="application/ld+json")


async def ask(request: Request) -> JSONResponse:
    body = await request.json()
    messages = body.get("messages")
    question = body.get("question")
    if isinstance(messages, list) and messages:
        prompt = next(
            (str(m.get("content", "")) for m in reversed(messages) if m.get("role") == "user"),
            "",
        ).strip()
    elif isinstance(question, str):
        prompt = question.strip()
    else:
        return JSONResponse({"error": "Field 'question' or 'messages' is required"}, status_code=400)

    if not prompt:
        return JSONResponse({"error": "Empty prompt"}, status_code=400)

    t0 = time.monotonic()
    try:
        answer = await asyncio.to_thread(_handle_user_prompt, prompt)
        return JSONResponse(
            {
                "answer": answer,
                "agent": "omega-bi-agent",
                "responseTime": round(time.monotonic() - t0, 2),
            }
        )
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


async def ws_subscriptions(ws: WebSocket) -> None:
    subprotocols = ws.scope.get("subprotocols") or []
    chosen_sub = "graphql-transport-ws" if "graphql-transport-ws" in subprotocols else None
    await ws.accept(subprotocol=chosen_sub)
    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            mtype = msg.get("type")
            if mtype == "connection_init":
                await ws.send_text(json.dumps({"type": "connection_ack"}))
            elif mtype == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
            elif mtype == "subscribe":
                req_id = str(msg.get("id") or "1")
                messages = (
                    (msg.get("payload") or {})
                    .get("variables", {})
                    .get("request", {})
                    .get("messages", [])
                )
                prompt = next(
                    (
                        str(m.get("content", ""))
                        for m in reversed(messages)
                        if m.get("role") == "user"
                    ),
                    "",
                ).strip()
                t0 = time.monotonic()
                if not prompt:
                    answer = "Ошибка: пустой запрос пользователя."
                    status = "ERROR"
                else:
                    try:
                        answer = await asyncio.to_thread(_handle_user_prompt, prompt)
                        status = "OK"
                    except Exception as exc:
                        answer = f"Ошибка выполнения omega-bi-agent: {exc}"
                        status = "ERROR"

                elapsed = round(time.monotonic() - t0, 2)
                await ws.send_text(
                    json.dumps(
                        {
                            "id": req_id,
                            "type": "next",
                            "payload": {
                                "data": {
                                    "agent": {
                                        "status": status,
                                        "type": "MESSAGE",
                                        "responseTime": elapsed,
                                        "toolCalls": [],
                                        "context": [],
                                        "anonymizationEntities": [],
                                        "messages": [
                                            {
                                                "role": "assistant",
                                                "content": answer,
                                                "format": "text",
                                            }
                                        ],
                                    }
                                }
                            },
                        },
                        ensure_ascii=False,
                    )
                )
                await ws.send_text(json.dumps({"id": req_id, "type": "complete"}))
    except WebSocketDisconnect:
        return


app = Starlette(
    routes=[
        Route("/health", health, methods=["GET"]),
        Route("/actuator/health", actuator_health, methods=["GET"]),
        Route("/.well-known/agent-description", agent_description, methods=["GET"]),
        Route("/ask", ask, methods=["POST"]),
        WebSocketRoute("/subscriptions", ws_subscriptions),
    ]
)


def main() -> None:
    uvicorn.run(app, host="0.0.0.0", port=AGENT_PORT)


if __name__ == "__main__":
    main()
