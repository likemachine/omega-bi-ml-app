"""Schema-agnostic pure-Python AutoML engine with datetime feature engineering & dynamic presets."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import html
import json
import math
import random
import re
import urllib.request
from typing import Any


ID_LIKE_NAMES = {"id", "uuid", "guid"}
ID_LIKE_SUFFIXES = ("_id", "_uuid", "_guid")
NUMERIC_PG_TYPES = {
    "integer",
    "bigint",
    "smallint",
    "numeric",
    "double precision",
    "real",
    "decimal",
}
TIME_PG_TYPES = {
    "timestamp without time zone",
    "timestamp with time zone",
    "date",
}

# Universal Russian-to-English semantic stems for matching user queries to DB columns
_SEMANTIC_HINTS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("заказ", "order"), ("order",)),
    (("колич", "числ", "кол-во", "штук", "сколько", "count", "qty"), ("count", "qty", "quantity", "cnt", "num")),
    (("доход", "выручк", "зарплат", "прибыл", "income", "revenue"), ("income", "revenue", "salary", "profit", "sales")),
    (("расход", "затрат", "трат", "издерж", "expense", "cost"), ("expense", "cost", "spend")),
    (("цен", "стоим", "чек", "сумм", "price", "amount"), ("price", "amount", "total", "cost", "sum")),
    (("отток", "уход", "уйд", "churn"), ("churn",)),
    (("статус", "состоян", "status", "state"), ("status", "state")),
    (("возраст", "age"), ("age",)),
    (("просто", "downtime", "idle"), ("downtime", "idle", "stop")),
    (("ошибк", "сбой", "отказ", "авар", "брак", "fail", "error", "fault"), ("fail", "error", "fault", "defect", "alarm")),
    (("выпуск", "произв", "объем", "объём", "output", "prod"), ("output", "prod", "volume", "yield")),
    (("эффектив", "загруз", "oee", "util"), ("oee", "util", "load", "eff")),
]

_FORECAST_QUERY_HINTS = (
    "дальнейш",
    "будущ",
    "динамик",
    "тренд",
    "вперёд",
    "вперед",
    "на следующ",
    "на месяц",
    "на недел",
    "на квартал",
    "на год",
    "по дням",
    "по неделям",
    "по месяцам",
    "forecast",
    "future",
    "trend",
    "time series",
    "next month",
    "next week",
    "спрогнозируй количество",
    "прогноз количества",
    "прогноз заказов",
    "прогноз продаж",
    "прогноз выручки",
    "прогноз простоев",
)


def _score_column_semantic(col_name: str, query_low: str) -> int:
    """Score how well a column name matches Russian or English words in the user query."""
    cname = col_name.lower()
    score = 0
    if len(cname) >= 3 and cname in query_low:
        score += 6
    parts = [p for p in re.split(r"[_\W]+", cname) if len(p) >= 3]
    for p in parts:
        if p in query_low:
            score += 3
    for ru_stems, en_stems in _SEMANTIC_HINTS:
        if any(rs in query_low for rs in ru_stems):
            if any(es in cname for es in en_stems):
                score += 3
    return score


def _extract_horizon_from_query(query_low: str) -> tuple[int | None, str | None]:
    """Extract optional forecast horizon and unit hint from query (e.g. 'на 6 месяцев')."""
    m = re.search(r"на\s+(\d+)\s*(дн|ден|нед|мес|кварт)", query_low)
    if not m:
        m = re.search(r"next\s+(\d+)\s*(day|week|month)", query_low)
    if not m:
        return None, None
    val = max(1, min(24, int(m.group(1))))
    u = m.group(2)
    if u.startswith(("д", "day")):
        return val, "day"
    if u.startswith(("нед", "week")):
        return val, "week"
    if u.startswith("кварт"):
        return min(12, val * 3), "month"
    return val, "month"


def _has_temporal_col(cols_meta: list[dict[str, Any]]) -> str | None:
    for c in cols_meta:
        if c.get("type") in TIME_PG_TYPES:
            return c["name"]
    return None


def _has_numeric_target(cols_meta: list[dict[str, Any]]) -> bool:
    return any(
        not _is_id_col(c["name"]) and c.get("type") in NUMERIC_PG_TYPES
        for c in cols_meta
    )


def _is_id_col(name: str) -> bool:
    low = name.lower()
    return low in ID_LIKE_NAMES or any(low.endswith(suf) for suf in ID_LIKE_SUFFIXES)


def _ollama_chat(
    ollama_url: str,
    model: str,
    messages: list[dict[str, str]],
    expect_json: bool = False,
    timeout: int = 35,
) -> str | None:
    """Call local Ollama /api/chat and return assistant text, or None on error."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.1},
    }
    if expect_json:
        payload["format"] = "json"
    req = urllib.request.Request(
        f"{ollama_url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("message", {}).get("content")
    except Exception:
        return None


def _is_numeric_value(v: Any) -> bool:
    if isinstance(v, bool) or v is None:
        return False
    try:
        fv = float(v)
        return math.isfinite(fv)
    except Exception:
        return False


def _parse_temporal(v: Any) -> tuple[datetime, bool] | None:
    """Parse datetime/date objects or ISO date strings into (datetime, has_time)."""
    if isinstance(v, datetime):
        return v, True
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day), False
    if isinstance(v, str):
        s = v.strip()
        if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                return dt, ("T" in s or ":" in s)
            except Exception:
                return None
    return None


def _detect_column_roles(
    col_names: list[str], rows: list[dict[str, Any]]
) -> tuple[list[str], list[str], list[str]]:
    """Split columns into numeric, temporal, and categorical roles."""
    numeric_cols: list[str] = []
    temporal_cols: list[str] = []
    categorical_cols: list[str] = []
    sample = rows[: min(100, len(rows))]

    for col in col_names:
        if _is_id_col(col):
            continue
        vals = [r.get(col) for r in sample if r.get(col) is not None]
        if not vals:
            continue
        num_ratio = sum(1 for v in vals if _is_numeric_value(v)) / len(vals)
        if num_ratio >= 0.85:
            numeric_cols.append(col)
            continue
        temp_ratio = sum(1 for v in vals if _parse_temporal(v) is not None) / len(vals)
        if temp_ratio >= 0.85:
            temporal_cols.append(col)
            continue
        categorical_cols.append(col)
    return numeric_cols, temporal_cols, categorical_cols


def _short_tbl(name: str) -> str:
    return name.split(".", 1)[-1]


def _match_table_ref(requested: str | None, valid_tables: dict[str, dict[str, Any]]) -> str | None:
    """Match '<schema>.<table>' or bare '<table>' against schema_info."""
    if not requested:
        return None
    if requested in valid_tables:
        return requested
    for full in valid_tables:
        if _short_tbl(full) == requested:
            return full
    return None


def _pick_target_generic(
    cols_meta: list[dict[str, Any]],
    task_type: str,
    query_low: str,
) -> str | None:
    """Choose a suitable target column from semantic query overlap, types, and distinct counts."""
    non_id = [c for c in cols_meta if not _is_id_col(c["name"])]
    if task_type == "clustering" or not non_id:
        return None

    # 1. Semantic match between query tokens (RU/EN) and column names
    scored: list[tuple[int, dict[str, Any]]] = []
    for c in non_id:
        sc = _score_column_semantic(c["name"], query_low)
        if sc <= 0:
            continue
        if task_type in {"regression", "forecast"} and c["type"] in NUMERIC_PG_TYPES:
            scored.append((sc, c))
        elif task_type == "classification":
            scored.append((sc, c))
    if scored:
        scored.sort(key=lambda x: (x[0], x[1].get("distinct_est") or 0), reverse=True)
        return scored[0][1]["name"]

    if task_type == "classification":
        bool_cols = [c for c in non_id if c["type"] == "boolean"]
        if bool_cols:
            return bool_cols[0]["name"]
        low_card = [
            c
            for c in non_id
            if c.get("distinct_est") is not None and 2 <= int(c["distinct_est"]) <= 10
        ]
        low_card.sort(
            key=lambda c: (
                0 if c["type"] in {"smallint", "integer", "boolean"} else 1,
                int(c["distinct_est"]),
            )
        )
        if low_card:
            return low_card[0]["name"]
        text_cols = [c for c in non_id if c["type"] in {"text", "character varying", "varchar"}]
        if text_cols:
            return text_cols[-1]["name"]
        num_cols = [c for c in non_id if c["type"] in NUMERIC_PG_TYPES]
        return num_cols[-1]["name"] if num_cols else non_id[-1]["name"]

    # Regression / Forecast target: numeric non-ID column
    num_cols = [c for c in non_id if c["type"] in NUMERIC_PG_TYPES]
    if not num_cols:
        # For forecast, None means COUNT(*) records per time period!
        return None
    if task_type == "forecast" and any(k in query_low for k in ("заказ", "колич", "числ", "сколько", "count")):
        # Prefer count/quantity column if present
        cnt_cols = [c for c in num_cols if any(k in c["name"].lower() for k in ("count", "qty", "quantity", "order", "cnt"))]
        if cnt_cols:
            return cnt_cols[0]["name"]
    num_cols.sort(
        key=lambda c: (
            1 if (c.get("distinct_est") or 0) > 10 else 0,
            1 if c["type"] in {"numeric", "double precision", "real", "decimal"} else 0,
            c.get("distinct_est") or 0,
        ),
        reverse=True,
    )
    return num_cols[0]["name"]


def _fallback_plan(
    user_query: str,
    schema_info: list[dict[str, Any]],
    forced_task_type: str | None = None,
    forced_table: str | None = None,
    forced_target_col: str | None = None,
    forced_k: int | None = None,
) -> dict[str, Any]:
    """Universal heuristic planner with RU/EN semantic matching and zero-crash target guards."""
    q = user_query.lower()
    valid_map = {t["table"]: t for t in schema_info}
    chosen_table = _match_table_ref(forced_table, valid_map)
    horizon_val, horizon_unit = _extract_horizon_from_query(q)

    wants_forecast = any(k in q for k in _FORECAST_QUERY_HINTS) or horizon_val is not None

    if not chosen_table and schema_info:
        want_join = any(k in q for k in ("join", "объедин", "связ"))

        def _table_score(t: dict[str, Any]) -> tuple[int, int, int, int]:
            is_j = bool(t.get("is_virtual_join"))
            t_short = _short_tbl(t["table"]).replace("__joined", "").lower()
            cols_m = t.get("columns", [])
            t_hit = _score_column_semantic(t_short, q)
            col_hits = sum(
                _score_column_semantic(c["name"], q)
                for c in cols_m
                if not _is_id_col(c["name"])
            )
            has_time = 1 if _has_temporal_col(cols_m) else 0
            has_num = 1 if _has_numeric_target(cols_m) else 0
            join_bonus = 1 if (want_join and is_j) else (0 if not is_j else -1)
            # Prefer tables with a matching numeric column & time column for forecasts
            fit_bonus = (2 if (wants_forecast and has_time) else 0) + (1 if has_num else 0)
            return (t_hit + col_hits, fit_bonus, join_bonus, int(t.get("rows_est") or 0))

        chosen_table = max(schema_info, key=_table_score)["table"]

    table_meta = valid_map.get(chosen_table or "", {"columns": []})
    cols_meta = table_meta.get("columns", [])
    cols = [c["name"] for c in cols_meta]
    time_col = _has_temporal_col(cols_meta)

    valid_tasks = {"forecast", "regression", "classification", "clustering"}
    task_type = forced_task_type if forced_task_type in valid_tasks else None
    if not task_type:
        if any(k in q for k in ("кластер", "сегмент", "групп", "профил", "cluster", "segment")):
            task_type = "clustering"
        elif any(k in q for k in ("класс", "вероятност", "отток", "состояни", "отказ", "сбой", "статус", "категор", "classif", "status", "state", "anomaly", "churn")):
            task_type = "classification"
        elif wants_forecast and time_col:
            task_type = "forecast"
        elif any(k in q for k in ("прогноз", "предскаж", "оцени", "регресс", "значение", "параметр", "regress", "predict")):
            task_type = "forecast" if (time_col and not _has_numeric_target(cols_meta)) else "regression"
        else:
            has_low_card = any(
                not _is_id_col(c["name"]) and c.get("distinct_est") is not None and 2 <= int(c["distinct_est"]) <= 8
                for c in cols_meta
            )
            task_type = "classification" if has_low_card else ("forecast" if time_col and not _has_numeric_target(cols_meta) else "regression")

    if forced_target_col and forced_target_col in cols and task_type != "clustering":
        target_col: str | None = forced_target_col
    else:
        target_col = _pick_target_generic(cols_meta, task_type, q)

    # Zero-crash guard: never leave regression with target_col=None
    if task_type == "regression" and target_col is None:
        if time_col and not forced_task_type:
            task_type = "forecast"
        elif not forced_table:
            num_tables = [t for t in schema_info if _has_numeric_target(t.get("columns", []))]
            if num_tables:
                alt = max(
                    num_tables,
                    key=lambda t: (
                        sum(_score_column_semantic(c["name"], q) for c in t["columns"] if not _is_id_col(c["name"])),
                        int(t.get("rows_est") or 0),
                    ),
                )
                chosen_table = alt["table"]
                cols_meta = alt["columns"]
                time_col = _has_temporal_col(cols_meta)
                target_col = _pick_target_generic(cols_meta, "regression", q)
        if task_type == "regression" and target_col is None and not forced_task_type:
            task_type = "classification"
            target_col = _pick_target_generic(cols_meta, "classification", q)

    feature_cols = [
        c["name"]
        for c in cols_meta
        if not _is_id_col(c["name"]) and c["name"] != target_col
    ]
    return {
        "task_type": task_type,
        "table": chosen_table or "",
        "target_col": target_col,
        "time_col": time_col,
        "horizon": horizon_val,
        "horizon_unit": horizon_unit,
        "feature_cols": feature_cols,
        "k_clusters": forced_k,
        "dashboard_title": f"Прогноз: {user_query.strip()[:48]}" if task_type == "forecast" else f"Анализ: {user_query.strip()[:48]}",
    }


def plan_ml_task(
    user_query: str,
    schema_info: list[dict[str, Any]],
    ollama_url: str,
    ollama_model: str,
    forced_task_type: str | None = None,
    forced_table: str | None = None,
    forced_target_col: str | None = None,
    forced_k: int | None = None,
) -> dict[str, Any]:
    """Use Ollama to pick task_type (incl. future forecast), table, target_col, and features."""
    fallback = _fallback_plan(
        user_query,
        schema_info,
        forced_task_type=forced_task_type,
        forced_table=forced_table,
        forced_target_col=forced_target_col,
        forced_k=forced_k,
    )
    if not schema_info:
        return fallback

    schema_brief = [
        {
            "table": t["table"],
            "rows_est": t["rows_est"],
            "is_fk_join": bool(t.get("is_virtual_join")),
            "columns": [
                f"{c['name']}:{c['type']}"
                + (f"(uniq~{c['distinct_est']})" if c.get("distinct_est") is not None else "")
                for c in t["columns"]
            ],
        }
        for t in schema_info[:12]
    ]
    hints = []
    if forced_task_type:
        hints.append(f"task_type={forced_task_type}")
    if forced_table:
        hints.append(f"table={fallback['table']}")
    if forced_target_col:
        hints.append(f"target_col={forced_target_col}")
    prompt = (
        "You are an analytics task planner for PostgreSQL.\n"
        "Tables ending with '__joined' are auto-generated Foreign-Key JOIN views.\n"
        "Choose task_type carefully:\n"
        "- 'forecast': when the user asks about future values/orders/sales/volume/trends over time "
        "(e.g. 'дальнейшие', 'будущие', 'прогноз количества заказов', 'динамика', 'на следующие месяцы/недели') "
        "and the table has a date/timestamp column. Set target_col to the matching numeric metric "
        "(e.g. orders_count for 'количество заказов', monthly_income for 'доход', quantity for 'количество'), "
        "OR null if the table has no numeric metric (to forecast record COUNT per period).\n"
        "- 'regression': when predicting a numeric column from other attributes (NOT future time horizon). "
        "NEVER choose 'regression' on a table without non-ID numeric columns.\n"
        "- 'classification': when predicting a category/status/boolean/churn.\n"
        "- 'clustering': when segmenting/grouping records into clusters.\n"
        f"Available tables:\n{json.dumps(schema_brief, ensure_ascii=False)}\n\n"
        f"User query: {user_query}\n"
        + (f"User overrides (MUST respect): {', '.join(hints)}\n" if hints else "")
        + "Return strictly valid JSON with keys:\n"
        '{"task_type": "forecast|regression|classification|clustering", '
        '"table": "schema.table_name", '
        '"target_col": "column_name_or_null", '
        '"feature_cols": ["numeric_temporal_or_categorical_cols"], '
        '"horizon": null, '
        '"k_clusters": null, '
        '"dashboard_title": "short clear Russian business title up to 55 chars"}'
    )
    raw = _ollama_chat(
        ollama_url,
        ollama_model,
        [{"role": "user", "content": prompt}],
        expect_json=True,
        timeout=25,
    )
    if not raw:
        return fallback

    try:
        parsed = json.loads(raw)
    except Exception:
        return fallback

    valid_map = {t["table"]: t for t in schema_info}
    table = (
        fallback["table"]
        if forced_table
        else _match_table_ref(parsed.get("table"), valid_map)
    )
    if not table:
        return fallback

    cols_meta = valid_map[table].get("columns", [])
    tcols = {c["name"] for c in cols_meta}
    time_col = _has_temporal_col(cols_meta)

    valid_tasks = {"forecast", "regression", "classification", "clustering"}
    task_type = forced_task_type or parsed.get("task_type")
    if task_type not in valid_tasks:
        task_type = fallback["task_type"]

    # If user query clearly asks for a future forecast and table has a date column, prefer forecast
    if (
        not forced_task_type
        and task_type == "regression"
        and fallback["task_type"] == "forecast"
        and time_col
    ):
        task_type = "forecast"

    # If forecast selected on a table without any date/time column, fall back cleanly
    if task_type == "forecast" and not time_col:
        task_type = "regression" if _has_numeric_target(cols_meta) else "classification"

    if task_type == "clustering":
        target_col: str | None = None
    elif forced_target_col and forced_target_col in tcols:
        target_col = forced_target_col
    else:
        parsed_target = parsed.get("target_col")
        semantic_pick = _pick_target_generic(cols_meta, task_type, user_query.lower())
        if parsed_target in tcols and not _is_id_col(str(parsed_target)):
            p_meta = next((c for c in cols_meta if c["name"] == parsed_target), None)
            if task_type in {"regression", "forecast"} and p_meta and p_meta["type"] not in NUMERIC_PG_TYPES:
                target_col = semantic_pick
            else:
                # If semantic match is much stronger than LLM's pick (e.g. 'количество заказов' -> orders_count vs monthly_income), prefer semantic_pick
                p_score = _score_column_semantic(str(parsed_target), user_query.lower())
                s_score = _score_column_semantic(str(semantic_pick), user_query.lower()) if semantic_pick else 0
                target_col = semantic_pick if (semantic_pick and s_score >= p_score + 3) else parsed_target
        else:
            # For forecast on a table with no numeric columns (e.g. public.orders), allow None (= COUNT(*))
            target_col = None if (task_type == "forecast" and not _has_numeric_target(cols_meta)) else semantic_pick

    # Final zero-crash guard for regression with no numeric target
    if task_type == "regression" and target_col is None:
        if time_col and not forced_task_type:
            task_type = "forecast"
        else:
            return fallback

    features = [c for c in (parsed.get("feature_cols") or []) if c in tcols and c != target_col]
    if not features:
        features = [c for c in tcols if not _is_id_col(c) and c != target_col]

    k_val: int | None = forced_k
    if k_val is None and parsed.get("k_clusters") is not None:
        try:
            k_val = max(2, min(6, int(parsed["k_clusters"])))
        except Exception:
            k_val = None

    horizon_val = fallback.get("horizon")
    if horizon_val is None and parsed.get("horizon") is not None:
        try:
            horizon_val = max(1, min(24, int(parsed["horizon"])))
        except Exception:
            horizon_val = None

    title = str(parsed.get("dashboard_title") or fallback["dashboard_title"]).strip()[:55]
    return {
        "task_type": task_type,
        "table": table,
        "target_col": target_col,
        "time_col": time_col,
        "horizon": horizon_val,
        "horizon_unit": fallback.get("horizon_unit"),
        "feature_cols": features,
        "k_clusters": k_val,
        "dashboard_title": title or fallback["dashboard_title"],
    }


def build_suggested_presets(schema_info: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dynamically synthesize up to 4 query presets tailored to the connected DB schema."""
    base_tables = [t for t in schema_info if not t.get("is_virtual_join") and t.get("columns")]
    join_tables = [t for t in schema_info if t.get("is_virtual_join") and t.get("columns")]
    ranked = sorted(base_tables, key=lambda t: -(t.get("rows_est") or 0))
    if not ranked:
        return []

    presets: list[dict[str, Any]] = []

    # 1. Classification preset: first table with a non-ID low-cardinality column (2..10 values)
    for t in ranked:
        low_col = next(
            (
                c for c in t["columns"]
                if not _is_id_col(c["name"])
                and c.get("distinct_est") is not None
                and 2 <= int(c["distinct_est"]) <= 10
            ),
            None,
        )
        if low_col:
            short = _short_tbl(t["table"])
            presets.append({
                "label": f"Классификация: {short}.{low_col['name']}",
                "task_type": "classification",
                "table": t["table"],
                "target_col": low_col["name"],
                "query": f"Предскажи значение {low_col['name']} в таблице {t['table']} и определи главные факторы",
            })
            break

    # 2. Regression preset: first table with a continuous numeric column
    for t in ranked:
        num_col = next(
            (
                c for c in sorted(
                    t["columns"],
                    key=lambda x: (x.get("distinct_est") or 0),
                    reverse=True,
                )
                if not _is_id_col(c["name"])
                and c["type"] in NUMERIC_PG_TYPES
                and (c.get("distinct_est") is None or int(c["distinct_est"]) > 5)
            ),
            None,
        )
        if num_col:
            short = _short_tbl(t["table"])
            presets.append({
                "label": f"Регрессия: {short}.{num_col['name']}",
                "task_type": "regression",
                "table": t["table"],
                "target_col": num_col["name"],
                "query": f"Построй прогноз показателя {num_col['name']} по данным таблицы {t['table']}",
            })
            break

    # 3. Clustering preset: first table with >= 2 numeric columns
    for t in ranked:
        num_cols = [
            c["name"] for c in t["columns"]
            if not _is_id_col(c["name"]) and c["type"] in NUMERIC_PG_TYPES
        ]
        if len(num_cols) >= 2:
            short = _short_tbl(t["table"])
            presets.append({
                "label": f"Кластеризация: {short}",
                "task_type": "clustering",
                "table": t["table"],
                "target_col": "",
                "query": f"Разбей записи таблицы {t['table']} на кластеры (авто-k) и опиши их профили",
            })
            break

    # 4. Dynamic FK-JOIN preset if pg_constraint discovered a multi-table join view
    for jt in sorted(join_tables, key=lambda t: -(t.get("rows_est") or 0)):
        num_col = next(
            (
                c for c in jt["columns"]
                if not _is_id_col(c["name"]) and c["type"] in NUMERIC_PG_TYPES
            ),
            None,
        )
        if num_col:
            short = _short_tbl(jt["table"])
            presets.append({
                "label": f"Auto-JOIN: {short}",
                "task_type": "regression",
                "table": jt["table"],
                "target_col": num_col["name"],
                "query": f"Проанализируй объединённую таблицу {jt['table']} и предскажи {num_col['name']}",
            })
            break

    return presets[:4]


def _build_design_matrix(
    rows: list[dict[str, Any]],
    feature_cols: list[str],
    temporal_cols: list[str],
    cat_cols: list[str],
    max_cats_per_col: int = 5,
) -> tuple[list[list[float]], list[str]]:
    """Build numeric feature matrix with datetime expansion and one-hot encoding."""
    active_cats: list[tuple[str, list[str]]] = []
    for c in cat_cols:
        if c not in feature_cols:
            continue
        counts: dict[str, int] = {}
        for r in rows:
            val = r.get(c)
            if val is not None:
                s = str(val)
                counts[s] = counts.get(s, 0) + 1
        if 2 <= len(counts) <= 12:
            top = [k for k, _ in sorted(counts.items(), key=lambda x: -x[1])[:max_cats_per_col]]
            active_cats.append((c, top))

    active_temps = [c for c in temporal_cols if c in feature_cols]
    temp_specs: list[tuple[str, str, list[float | None]]] = []
    for c in active_temps:
        parsed = [_parse_temporal(r.get(c)) for r in rows]
        dow_vals = [float(p[0].weekday()) if p else None for p in parsed]
        wk_vals = [1.0 if (p and p[0].weekday() >= 5) else (0.0 if p else None) for p in parsed]
        mon_vals = [float(p[0].month) if p else None for p in parsed]
        hr_vals = [float(p[0].hour) if (p and p[1]) else None for p in parsed]
        for suffix, series in (
            ("dow", dow_vals),
            ("is_weekend", wk_vals),
            ("month", mon_vals),
            ("hour", hr_vals),
        ):
            distinct = {v for v in series if v is not None}
            if len(distinct) >= 2:
                temp_specs.append((c, suffix, series))

    cat_set = {ac[0] for ac in active_cats}
    temp_set = set(active_temps)
    num_feats = [c for c in feature_cols if c not in cat_set and c not in temp_set]

    expanded_names = list(num_feats)
    for c, suffix, _ in temp_specs:
        expanded_names.append(f"{c}__{suffix}")
    for c, vals in active_cats:
        for v in vals:
            expanded_names.append(f"{c}={v}")

    medians: dict[str, float] = {}
    for c in num_feats:
        col_vals = sorted(float(r[c]) for r in rows if _is_numeric_value(r.get(c)))
        medians[c] = col_vals[len(col_vals) // 2] if col_vals else 0.0

    temp_medians: list[float] = []
    for _, _, series in temp_specs:
        non_null = sorted(v for v in series if v is not None)
        temp_medians.append(non_null[len(non_null) // 2] if non_null else 0.0)

    matrix: list[list[float]] = []
    for idx, r in enumerate(rows):
        vec = [
            float(r[c]) if _is_numeric_value(r.get(c)) else medians[c]
            for c in num_feats
        ]
        for t_idx, (_, _, series) in enumerate(temp_specs):
            val = series[idx]
            vec.append(val if val is not None else temp_medians[t_idx])
        for c, vals in active_cats:
            rv = str(r.get(c)) if r.get(c) is not None else ""
            for v in vals:
                vec.append(1.0 if rv == v else 0.0)
        matrix.append(vec)
    return matrix, expanded_names


def _standardize(
    matrix: list[list[float]],
    means: list[float] | None = None,
    stds: list[float] | None = None,
) -> tuple[list[list[float]], list[float], list[float]]:
    n = len(matrix)
    d = len(matrix[0]) if n else 0
    if means is None or stds is None:
        means = [sum(row[j] for row in matrix) / max(1, n) for j in range(d)]
        stds = []
        for j in range(d):
            var = sum((row[j] - means[j]) ** 2 for row in matrix) / max(1, n)
            s = math.sqrt(var)
            stds.append(s if s > 1e-9 else 1.0)
    scaled = [[(row[j] - means[j]) / stds[j] for j in range(d)] for row in matrix]
    return scaled, means, stds


def _solve_linear_system(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve Ax = b via Gaussian elimination with partial pivoting."""
    n = len(b)
    mat = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(mat[r][col]))
        mat[col], mat[piv] = mat[piv], mat[col]
        denom = mat[col][col] if abs(mat[col][col]) > 1e-12 else 1e-12
        for r in range(col + 1, n):
            factor = mat[r][col] / denom
            for c in range(col, n + 1):
                mat[r][c] -= factor * mat[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        denom = mat[r][r] if abs(mat[r][r]) > 1e-12 else 1e-12
        x[r] = (mat[r][n] - sum(mat[r][c] * x[c] for c in range(r + 1, n))) / denom
    return x


def _split_indices(n: int, test_ratio: float = 0.2, seed: int = 42) -> tuple[list[int], list[int]]:
    idx = list(range(n))
    rng = random.Random(seed)
    rng.shuffle(idx)
    cut = max(1, int(n * (1.0 - test_ratio)))
    if cut >= n:
        cut = max(1, n - 1)
    return idx[:cut], idx[cut:]


def _normalize_importances(names: list[str], weights: list[float]) -> list[dict[str, Any]]:
    total = sum(abs(w) for w in weights) or 1.0
    items = [
        {
            "feature": name,
            "importance": round(abs(w) / total, 4),
            "direction": "positive" if w >= 0 else "negative",
        }
        for name, w in zip(names, weights)
    ]
    items.sort(key=lambda x: -x["importance"])
    return items[:10]


def _pick_label_col(
    col_names: list[str],
    temporal_cols: list[str],
    cat_cols: list[str],
) -> str | None:
    if cat_cols:
        return cat_cols[0]
    if temporal_cols:
        return temporal_cols[0]
    return col_names[0] if col_names else None


def _fit_ridge(x_train: list[list[float]], y_train: list[float], lam: float = 1.0) -> tuple[float, list[float]]:
    y_mean = sum(y_train) / len(y_train)
    y_centered = [y - y_mean for y in y_train]
    d = len(x_train[0])
    xtx = [[0.0] * d for _ in range(d)]
    xty = [0.0] * d
    for row, y in zip(x_train, y_centered):
        for i in range(d):
            xty[i] += row[i] * y
            ri = row[i]
            for j in range(i, d):
                xtx[i][j] += ri * row[j]
    for i in range(d):
        xtx[i][i] += lam
        for j in range(i):
            xtx[i][j] = xtx[j][i]
    return y_mean, _solve_linear_system(xtx, xty)


class _CARTTree:
    """Lightweight pure-Python CART Decision Tree for regression and weighted classification."""

    def __init__(self, mode: str, max_depth: int = 5, min_samples_leaf: int = 8) -> None:
        self.mode = mode
        self.max_depth = max_depth
        self.min_samples_leaf = min_samples_leaf
        self.tree: dict[str, Any] = {}
        self.feature_gains: list[float] = []

    def fit(
        self,
        x: list[list[float]],
        y: list[Any],
        weights: list[float] | None = None,
        classes: list[str] | None = None,
    ) -> None:
        d = len(x[0]) if x else 0
        self.feature_gains = [0.0] * d
        w = weights if weights is not None else [1.0] * len(y)
        self._classes = classes or []
        indices = list(range(len(x)))
        self.tree = self._build(x, y, w, indices, depth=0)

    def _leaf_value(self, y: list[Any], w: list[float], idx: list[int]) -> Any:
        if self.mode == "regression":
            tot_w = sum(w[i] for i in idx) or 1.0
            return sum(y[i] * w[i] for i in idx) / tot_w
        counts = {c: 0.0 for c in self._classes}
        for i in idx:
            counts[y[i]] = counts.get(y[i], 0.0) + w[i]
        tot = sum(counts.values()) or 1.0
        best_c = max(counts, key=counts.get)
        return {"label": best_c, "prob": counts[best_c] / tot}

    def _node_impurity(self, y: list[Any], w: list[float], idx: list[int]) -> float:
        if self.mode == "regression":
            tot_w = sum(w[i] for i in idx) or 1.0
            mean = sum(y[i] * w[i] for i in idx) / tot_w
            return sum(w[i] * (y[i] - mean) ** 2 for i in idx)
        counts: dict[str, float] = {}
        tot_w = 0.0
        for i in idx:
            counts[y[i]] = counts.get(y[i], 0.0) + w[i]
            tot_w += w[i]
        if tot_w <= 0:
            return 0.0
        gini = 1.0 - sum((c / tot_w) ** 2 for c in counts.values())
        return tot_w * gini

    def _build(
        self, x: list[list[float]], y: list[Any], w: list[float], idx: list[int], depth: int
    ) -> dict[str, Any]:
        if depth >= self.max_depth or len(idx) < 2 * self.min_samples_leaf:
            return {"leaf": True, "val": self._leaf_value(y, w, idx)}
        if len({y[i] for i in idx}) <= 1:
            return {"leaf": True, "val": self._leaf_value(y, w, idx)}

        parent_imp = self._node_impurity(y, w, idx)
        best_gain = 0.0
        best_feat = -1
        best_thresh = 0.0
        best_left: list[int] = []
        best_right: list[int] = []
        d = len(x[0])

        for j in range(d):
            vals = sorted({x[i][j] for i in idx})
            if len(vals) <= 1:
                continue
            step = max(1, len(vals) // 16)
            candidates = [0.5 * (vals[k] + vals[k + 1]) for k in range(0, len(vals) - 1, step)]
            for thresh in candidates:
                left = [i for i in idx if x[i][j] <= thresh]
                right = [i for i in idx if x[i][j] > thresh]
                if len(left) < self.min_samples_leaf or len(right) < self.min_samples_leaf:
                    continue
                child_imp = self._node_impurity(y, w, left) + self._node_impurity(y, w, right)
                gain = parent_imp - child_imp
                if gain > best_gain:
                    best_gain = gain
                    best_feat = j
                    best_thresh = thresh
                    best_left = left
                    best_right = right

        if best_feat < 0 or best_gain <= 1e-9:
            return {"leaf": True, "val": self._leaf_value(y, w, idx)}

        self.feature_gains[best_feat] += best_gain
        return {
            "leaf": False,
            "feat": best_feat,
            "thresh": best_thresh,
            "left": self._build(x, y, w, best_left, depth + 1),
            "right": self._build(x, y, w, best_right, depth + 1),
        }

    def predict_one(self, row: list[float]) -> Any:
        node = self.tree
        while not node["leaf"]:
            node = node["left"] if row[node["feat"]] <= node["thresh"] else node["right"]
        return node["val"]


def run_regression(
    rows: list[dict[str, Any]],
    col_names: list[str],
    target_col: str,
    feature_cols: list[str],
) -> dict[str, Any]:
    """Mini-AutoML for regression: compares Ridge, Poly2-Ridge, and CART Decision Tree."""
    valid_rows = [r for r in rows if _is_numeric_value(r.get(target_col))]
    if len(valid_rows) < 10:
        raise ValueError(f"Not enough numeric rows for target '{target_col}'")

    num_cols, temp_cols, cat_cols = _detect_column_roles(col_names, valid_rows)
    if not feature_cols:
        feature_cols = [c for c in num_cols + temp_cols + cat_cols[:2] if c != target_col]
    feature_cols = [c for c in feature_cols if c != target_col]
    if not feature_cols:
        raise ValueError("No usable feature columns found for regression")

    x_raw, feat_names = _build_design_matrix(valid_rows, feature_cols, temp_cols, cat_cols)
    if not feat_names:
        raise ValueError("No non-constant engineered features found for regression")
    y_all = [float(r[target_col]) for r in valid_rows]

    train_idx, test_idx = _split_indices(len(valid_rows))
    x_train_raw = [x_raw[i] for i in train_idx]
    x_test_raw = [x_raw[i] for i in test_idx]
    y_train = [y_all[i] for i in train_idx]
    y_test = [y_all[i] for i in test_idx]

    x_train, means, stds = _standardize(x_train_raw)
    x_test, _, _ = _standardize(x_test_raw, means, stds)

    y_test_mean = sum(y_test) / len(y_test)
    ss_tot = sum((yt - y_test_mean) ** 2 for yt in y_test) or 1e-9

    def _eval_reg(preds: list[float]) -> tuple[float, float, float]:
        ss_res = sum((yt - yp) ** 2 for yt, yp in zip(y_test, preds))
        return (
            1.0 - ss_res / ss_tot,
            math.sqrt(ss_res / len(y_test)),
            sum(abs(yt - yp) for yt, yp in zip(y_test, preds)) / len(y_test),
        )

    candidates: list[dict[str, Any]] = []

    ym1, w1 = _fit_ridge(x_train, y_train, lam=1.0)
    preds1 = [ym1 + sum(w * x for w, x in zip(w1, row)) for row in x_test]
    r2_1, rmse_1, mae_1 = _eval_reg(preds1)
    candidates.append({
        "model": "RidgeRegression (L2)",
        "R2": round(r2_1, 4),
        "RMSE": round(rmse_1, 2),
        "MAE": round(mae_1, 2),
        "preds": preds1,
        "imp": _normalize_importances(feat_names, w1),
    })

    poly_k = min(4, len(feat_names))
    x_tr_p = [r + [r[j] ** 2 for j in range(poly_k)] for r in x_train]
    x_te_p = [r + [r[j] ** 2 for j in range(poly_k)] for r in x_test]
    ym2, w2 = _fit_ridge(x_tr_p, y_train, lam=3.0)
    preds2 = [ym2 + sum(w * x for w, x in zip(w2, row)) for row in x_te_p]
    r2_2, rmse_2, mae_2 = _eval_reg(preds2)
    collapsed_w2 = [w2[j] + (w2[len(feat_names) + j] if j < poly_k else 0.0) for j in range(len(feat_names))]
    candidates.append({
        "model": "Poly2-RidgeRegression",
        "R2": round(r2_2, 4),
        "RMSE": round(rmse_2, 2),
        "MAE": round(mae_2, 2),
        "preds": preds2,
        "imp": _normalize_importances(feat_names, collapsed_w2),
    })

    tree = _CARTTree(mode="regression", max_depth=5, min_samples_leaf=8)
    tree.fit(x_train_raw, y_train)
    preds3 = [float(tree.predict_one(row)) for row in x_test_raw]
    r2_3, rmse_3, mae_3 = _eval_reg(preds3)
    candidates.append({
        "model": "DecisionTreeRegressor (depth=5)",
        "R2": round(r2_3, 4),
        "RMSE": round(rmse_3, 2),
        "MAE": round(mae_3, 2),
        "preds": preds3,
        "imp": _normalize_importances(feat_names, tree.feature_gains),
    })

    winner = max(candidates, key=lambda c: c["R2"])
    label_col = _pick_label_col(col_names, temp_cols, cat_cols)
    group_col = next((c for c in cat_cols if c != target_col and c != label_col), "")

    showcase = []
    for order, (idx, yt, yp) in enumerate(zip(test_idx[:80], y_test[:80], winner["preds"][:80]), start=1):
        row = valid_rows[idx]
        lbl = str(row.get(label_col) or f"row_{idx}") if label_col else f"row_{idx}"
        showcase.append(
            {
                "point_order": order,
                "entity_label": lbl,
                "actual_val": round(yt, 3),
                "predicted_val": round(yp, 3),
                "residual": round(yt - yp, 3),
                "group_label": str(row.get(group_col) or "") if group_col else "",
            }
        )

    # Business-readable prediction summary & top categorical group breakdown
    pred_vals = winner["preds"]
    pred_summary = {
        "actual_mean": round(sum(y_test) / max(1, len(y_test)), 2),
        "predicted_mean": round(sum(pred_vals) / max(1, len(pred_vals)), 2),
        "predicted_min": round(min(pred_vals), 2) if pred_vals else 0.0,
        "predicted_max": round(max(pred_vals), 2) if pred_vals else 0.0,
        "accuracy_pct": round(max(0.0, min(100.0, winner["R2"] * 100.0)), 1),
        "avg_error": winner["MAE"],
    }
    group_averages: list[dict[str, Any]] = []
    group_by_col_name: str | None = None
    for cc in cat_cols:
        if cc == target_col:
            continue
        buckets: dict[str, list[float]] = {}
        for idx, yp in zip(test_idx, pred_vals):
            gv = valid_rows[idx].get(cc)
            if gv is not None and str(gv).strip():
                buckets.setdefault(str(gv), []).append(yp)
        if 2 <= len(buckets) <= 8:
            group_by_col_name = cc
            group_averages = [
                {
                    "group": k,
                    "avg_predicted": round(sum(v) / len(v), 2),
                    "count": len(v),
                }
                for k, v in sorted(buckets.items(), key=lambda x: -(sum(x[1]) / len(x[1])))
            ]
            break

    return {
        "task_type": "regression",
        "model_name": winner["model"],
        "target_col": target_col,
        "sample_count": len(valid_rows),
        "metrics": [("R2", winner["R2"]), ("RMSE", winner["RMSE"])],
        "extra_metrics": {
            "MAE": winner["MAE"],
            "test_samples": len(y_test),
            "prediction_summary": pred_summary,
            "group_by_col": group_by_col_name,
            "group_averages": group_averages,
            "model_comparison": [
                {"model": c["model"], "R2": c["R2"], "RMSE": c["RMSE"]} for c in candidates
            ],
        },
        "feature_importance": winner["imp"],
        "showcase_rows": showcase,
    }


def _sigmoid(z: float) -> float:
    if z >= 0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _eval_cls_metrics(classes: list[str], y_true: list[str], y_pred: list[str]) -> tuple[float, float]:
    acc = sum(1 for yt, yp in zip(y_true, y_pred) if yt == yp) / max(1, len(y_true))
    f1s: list[float] = []
    for cls in classes:
        tp = sum(1 for yt, yp in zip(y_true, y_pred) if yt == cls and yp == cls)
        fp = sum(1 for yt, yp in zip(y_true, y_pred) if yt != cls and yp == cls)
        fn = sum(1 for yt, yp in zip(y_true, y_pred) if yt == cls and yp != cls)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append((2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0)
    return acc, sum(f1s) / len(f1s)


def run_classification(
    rows: list[dict[str, Any]],
    col_names: list[str],
    target_col: str,
    feature_cols: list[str],
) -> dict[str, Any]:
    """Mini-AutoML for classification: compares Balanced LogisticRegression (+threshold tuning) and CART Tree."""
    valid_rows = [r for r in rows if r.get(target_col) is not None]
    classes = sorted({str(r[target_col]) for r in valid_rows})
    if len(classes) < 2 or len(classes) > 12:
        raise ValueError(
            f"Target '{target_col}' has {len(classes)} unique values; expected 2..12 for classification"
        )

    num_cols, temp_cols, cat_cols = _detect_column_roles(col_names, valid_rows)
    if not feature_cols:
        feature_cols = [c for c in num_cols + temp_cols + cat_cols[:2] if c != target_col]
    feature_cols = [c for c in feature_cols if c != target_col]

    x_raw, feat_names = _build_design_matrix(valid_rows, feature_cols, temp_cols, cat_cols)
    if not feat_names:
        raise ValueError("No non-constant engineered features found for classification")
    y_labels = [str(r[target_col]) for r in valid_rows]

    train_idx, test_idx = _split_indices(len(valid_rows))
    x_train_raw = [x_raw[i] for i in train_idx]
    x_test_raw = [x_raw[i] for i in test_idx]
    x_train, means, stds = _standardize(x_train_raw)
    x_test, _, _ = _standardize(x_test_raw, means, stds)
    y_train = [y_labels[i] for i in train_idx]
    y_test = [y_labels[i] for i in test_idx]

    d = len(feat_names)
    lr = 0.25
    l2 = 0.01
    epochs = 220

    classifiers: dict[str, tuple[list[float], float]] = {}
    for cls in classes:
        w = [0.0] * d
        b = 0.0
        targets = [1.0 if yt == cls else 0.0 for yt in y_train]
        n_tr = max(1, len(x_train))
        n_pos = sum(1 for yt in targets if yt > 0.5)
        pos_weight = min(6.0, max(1.0, (n_tr - n_pos) / max(1, n_pos))) if 0 < n_pos < n_tr else 1.0
        for _ in range(epochs):
            gw = [0.0] * d
            gb = 0.0
            for row, yt in zip(x_train, targets):
                p = _sigmoid(b + sum(wi * xi for wi, xi in zip(w, row)))
                sample_w = pos_weight if yt > 0.5 else 1.0
                err = (p - yt) * sample_w
                gb += err
                for j in range(d):
                    gw[j] += err * row[j]
            b -= lr * (gb / n_tr)
            for j in range(d):
                w[j] -= lr * (gw[j] / n_tr + l2 * w[j])
        classifiers[cls] = (w, b)

    best_thresh = 0.5
    if len(classes) == 2:
        w_pos, b_pos = classifiers[classes[1]]
        tr_probs = [_sigmoid(b_pos + sum(wi * xi for wi, xi in zip(w_pos, row))) for row in x_train]
        best_tr_f1 = -1.0
        for step in range(30, 76, 5):
            th = step / 100.0
            preds_tr = [classes[1] if p >= th else classes[0] for p in tr_probs]
            _, f1_tr = _eval_cls_metrics(classes, y_train, preds_tr)
            if f1_tr > best_tr_f1:
                best_tr_f1 = f1_tr
                best_thresh = th

        y_pred_lr: list[str] = []
        probs_lr: list[float] = []
        for row in x_test:
            p1 = _sigmoid(b_pos + sum(wi * xi for wi, xi in zip(w_pos, row)))
            if p1 >= best_thresh:
                y_pred_lr.append(classes[1])
                probs_lr.append(p1)
            else:
                y_pred_lr.append(classes[0])
                probs_lr.append(1.0 - p1)
        agg_w_lr = w_pos
    else:
        y_pred_lr = []
        probs_lr = []
        for row in x_test:
            scores = {
                cls: _sigmoid(b + sum(wi * xi for wi, xi in zip(w, row)))
                for cls, (w, b) in classifiers.items()
            }
            best_cls = max(scores, key=scores.get)
            total_s = sum(scores.values()) or 1.0
            y_pred_lr.append(best_cls)
            probs_lr.append(scores[best_cls] / total_s)
        agg_w_lr = [sum(abs(classifiers[c][0][j]) for c in classes) / len(classes) for j in range(d)]

    acc_lr, f1_lr = _eval_cls_metrics(classes, y_test, y_pred_lr)
    candidates: list[dict[str, Any]] = [
        {
            "model": f"LogisticRegression (th={best_thresh:.2f})" if len(classes) == 2 else "LogisticRegression (OvR L2)",
            "Accuracy": round(acc_lr, 4),
            "F1_macro": round(f1_lr, 4),
            "y_pred": y_pred_lr,
            "probs": probs_lr,
            "imp": _normalize_importances(feat_names, agg_w_lr),
        }
    ]

    n_tr = max(1, len(y_train))
    class_cnt = {c: max(1, y_train.count(c)) for c in classes}
    cls_weights = [min(6.0, n_tr / (len(classes) * class_cnt[yt])) for yt in y_train]
    tree_cls = _CARTTree(mode="classification", max_depth=5, min_samples_leaf=8)
    tree_cls.fit(x_train_raw, y_train, weights=cls_weights, classes=classes)
    y_pred_tree: list[str] = []
    probs_tree: list[float] = []
    for row in x_test_raw:
        pred = tree_cls.predict_one(row)
        y_pred_tree.append(pred["label"])
        probs_tree.append(pred["prob"])
    acc_tr, f1_tr = _eval_cls_metrics(classes, y_test, y_pred_tree)
    candidates.append(
        {
            "model": "DecisionTreeClassifier (Gini depth=5)",
            "Accuracy": round(acc_tr, 4),
            "F1_macro": round(f1_tr, 4),
            "y_pred": y_pred_tree,
            "probs": probs_tree,
            "imp": _normalize_importances(feat_names, tree_cls.feature_gains),
        }
    )

    winner = max(candidates, key=lambda c: c["F1_macro"])
    cm_counts: dict[tuple[str, str], list[float]] = {}
    for yt, yp, pr in zip(y_test, winner["y_pred"], winner["probs"]):
        cm_counts.setdefault((yt, yp), []).append(pr)

    showcase = []
    for actual_c in classes:
        for pred_c in classes:
            probs = cm_counts.get((actual_c, pred_c), [])
            showcase.append(
                {
                    "actual_class": actual_c,
                    "predicted_class": pred_c,
                    "cnt": len(probs),
                    "prob_avg": round(sum(probs) / len(probs), 4) if probs else 0.0,
                }
            )

    class_dist = []
    tot_test = max(1, len(y_test))
    for cls in classes:
        pred_cnt = sum(1 for yp in winner["y_pred"] if yp == cls)
        actual_cnt = sum(1 for yt in y_test if yt == cls)
        class_dist.append(
            {
                "class": cls,
                "predicted_count": pred_cnt,
                "predicted_share_pct": round(100.0 * pred_cnt / tot_test, 1),
                "actual_count": actual_cnt,
            }
        )

    return {
        "task_type": "classification",
        "model_name": winner["model"],
        "target_col": target_col,
        "sample_count": len(valid_rows),
        "metrics": [("Accuracy", winner["Accuracy"]), ("F1_macro", winner["F1_macro"])],
        "extra_metrics": {
            "classes": classes,
            "test_samples": len(y_test),
            "accuracy_pct": round(winner["Accuracy"] * 100.0, 1),
            "class_distribution": class_dist,
            "model_comparison": [
                {"model": c["model"], "Accuracy": c["Accuracy"], "F1_macro": c["F1_macro"]}
                for c in candidates
            ],
        },
        "feature_importance": winner["imp"],
        "showcase_rows": showcase,
    }


def _sq_dist(a: list[float], b: list[float]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b))


def _kmeans(data: list[list[float]], k: int, seed: int = 42, max_iter: int = 35) -> tuple[list[int], list[list[float]], float]:
    """K-Means++ clustering in pure Python."""
    rng = random.Random(seed)
    n = len(data)
    d = len(data[0])
    centroids = [data[rng.randrange(n)][:]]
    for _ in range(1, k):
        dists = [min(_sq_dist(p, c) for c in centroids) for p in data]
        total = sum(dists) or 1.0
        r = rng.random() * total
        acc = 0.0
        chosen = 0
        for idx, dist in enumerate(dists):
            acc += dist
            if acc >= r:
                chosen = idx
                break
        centroids.append(data[chosen][:])

    labels = [0] * n
    for _ in range(max_iter):
        changed = False
        for i, p in enumerate(data):
            best = min(range(k), key=lambda c: _sq_dist(p, centroids[c]))
            if best != labels[i]:
                labels[i] = best
                changed = True
        sums = [[0.0] * d for _ in range(k)]
        counts = [0] * k
        for i, lbl in enumerate(labels):
            counts[lbl] += 1
            for j in range(d):
                sums[lbl][j] += data[i][j]
        for c in range(k):
            if counts[c]:
                centroids[c] = [sums[c][j] / counts[c] for j in range(d)]
        if not changed:
            break

    inertia = sum(_sq_dist(data[i], centroids[labels[i]]) for i in range(n))
    return labels, centroids, inertia


def _power_top2_pca(data: list[list[float]]) -> list[tuple[float, float]]:
    """Project standardized points to 2D via covariance power iteration."""
    n = len(data)
    d = len(data[0])
    if d == 1:
        return [(row[0], 0.0) for row in data]

    cov = [[0.0] * d for _ in range(d)]
    for row in data:
        for i in range(d):
            for j in range(i, d):
                cov[i][j] += row[i] * row[j]
    for i in range(d):
        for j in range(i, d):
            cov[i][j] /= max(1, n)
            cov[j][i] = cov[i][j]

    def _top_eig(mat: list[list[float]], seed_offset: int) -> tuple[list[float], float]:
        v = [math.cos(j + seed_offset) + 1.0 for j in range(d)]
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        v = [x / norm for x in v]
        eigval = 0.0
        for _ in range(40):
            mv = [sum(mat[i][j] * v[j] for j in range(d)) for i in range(d)]
            norm = math.sqrt(sum(x * x for x in mv)) or 1.0
            v = [x / norm for x in mv]
            eigval = norm
        return v, eigval

    v1, l1 = _top_eig(cov, 1)
    cov_deflated = [[cov[i][j] - l1 * v1[i] * v1[j] for j in range(d)] for i in range(d)]
    v2, _ = _top_eig(cov_deflated, 3)

    return [
        (sum(row[j] * v1[j] for j in range(d)), sum(row[j] * v2[j] for j in range(d)))
        for row in data
    ]


def _silhouette_approx(data: list[list[float]], labels: list[int], k: int, max_sample: int = 250) -> float:
    step = max(1, len(data) // max_sample)
    sub_idx = list(range(0, len(data), step))
    scores: list[float] = []
    for i in sub_idx:
        li = labels[i]
        same = [math.sqrt(_sq_dist(data[i], data[j])) for j in sub_idx if j != i and labels[j] == li]
        a_i = sum(same) / len(same) if same else 0.0
        b_vals = []
        for c in range(k):
            if c == li:
                continue
            other = [math.sqrt(_sq_dist(data[i], data[j])) for j in sub_idx if labels[j] == c]
            if other:
                b_vals.append(sum(other) / len(other))
        b_i = min(b_vals) if b_vals else 0.0
        denom = max(a_i, b_i)
        scores.append((b_i - a_i) / denom if denom > 1e-9 else 0.0)
    return sum(scores) / max(1, len(scores))


def run_clustering(
    rows: list[dict[str, Any]],
    col_names: list[str],
    feature_cols: list[str],
    k_clusters: int | None = None,
) -> dict[str, Any]:
    """AutoML clustering: sweeps k=2..6 by Silhouette unless k_clusters is given, builds profiles."""
    num_cols, temp_cols, cat_cols = _detect_column_roles(col_names, rows)
    chosen_feats = [c for c in feature_cols if c in num_cols or c in temp_cols]
    if len(chosen_feats) < 2:
        chosen_feats = num_cols + temp_cols
    if not chosen_feats:
        raise ValueError("No numeric or temporal columns available for clustering")

    x_raw, feat_names = _build_design_matrix(rows, chosen_feats, temp_cols, [])
    if not feat_names:
        raise ValueError("No non-constant features available for clustering")
    x_std, _, _ = _standardize(x_raw)

    k_candidates = [k_clusters] if k_clusters is not None else [2, 3, 4, 5, 6]
    runs: list[dict[str, Any]] = []
    for k in k_candidates:
        labels_k, _, inertia_k = _kmeans(x_std, k=k)
        sil_k = _silhouette_approx(x_std, labels_k, k)
        runs.append({"k": k, "labels": labels_k, "inertia": inertia_k, "sil": sil_k})

    best_run = max(runs, key=lambda r: r["sil"])
    k_opt = best_run["k"]
    labels = best_run["labels"]
    sil = best_run["sil"]
    inertia = best_run["inertia"]
    pca_coords = _power_top2_pca(x_std)

    f1_name = feat_names[0]
    f2_name = feat_names[1] if len(feat_names) > 1 else feat_names[0]
    label_col = _pick_label_col(col_names, temp_cols, cat_cols)

    cluster_counts = {c: labels.count(c) for c in range(k_opt)}
    cluster_profiles: list[dict[str, Any]] = []
    top_profile_feats = feat_names[:4]
    for c in range(k_opt):
        idx_c = [i for i in range(len(rows)) if labels[i] == c]
        prof: dict[str, Any] = {
            "cluster": f"Кластер {c + 1}",
            "count": len(idx_c),
            "share_pct": round(100.0 * len(idx_c) / max(1, len(rows)), 1),
        }
        for j, fn in enumerate(top_profile_feats):
            vals_j = [x_raw[i][j] for i in idx_c]
            prof[fn] = round(sum(vals_j) / len(vals_j), 1) if vals_j else 0.0
        cluster_profiles.append(prof)

    cent_imp = []
    for j, name in enumerate(feat_names):
        c_means = [
            sum(x_std[i][j] for i in range(len(rows)) if labels[i] == c) / max(1, cluster_counts[c])
            for c in range(k_opt)
        ]
        cent_imp.append((name, max(c_means) - min(c_means)))
    feat_imp = _normalize_importances([x[0] for x in cent_imp], [x[1] for x in cent_imp])

    step = max(1, len(rows) // 200)
    showcase = []
    for i in range(0, len(rows), step):
        c = labels[i]
        row = rows[i]
        eid = str(row.get(label_col) or f"id_{i}") if label_col else f"id_{i}"
        showcase.append(
            {
                "entity_id": eid,
                "cluster_id": c,
                "cluster_name": f"Кластер {c + 1} (n={cluster_counts[c]})",
                "pca_x": round(pca_coords[i][0], 4),
                "pca_y": round(pca_coords[i][1], 4),
                "size_val": round(x_raw[i][0], 2),
                "feature_1": round(x_raw[i][0], 2),
                "feature_2": round(x_raw[i][1] if len(feat_names) > 1 else x_raw[i][0], 2),
                "feature_1_name": f1_name,
                "feature_2_name": f2_name,
            }
        )

    return {
        "task_type": "clustering",
        "model_name": f"K-Means++ (auto k={k_opt})" if k_clusters is None else f"K-Means++ (k={k_opt})",
        "target_col": None,
        "sample_count": len(rows),
        "metrics": [("Silhouette", round(sil, 4)), ("Clusters", float(k_opt))],
        "extra_metrics": {
            "inertia": round(inertia, 1),
            "cluster_profiles": cluster_profiles,
            "model_comparison": [
                {"model": f"K-Means++ (k={r['k']})", "Silhouette": round(r["sil"], 4), "Inertia": round(r["inertia"], 1)}
                for r in runs
            ],
        },
        "feature_importance": feat_imp,
        "showcase_rows": showcase[:200],
    }


def _next_period_keys(last_dt: datetime, granularity: str, horizon: int) -> list[tuple[datetime, str]]:
    """Generate `horizon` future chronological periods after `last_dt`."""
    out: list[tuple[datetime, str]] = []
    y, m = last_dt.year, last_dt.month
    cur = last_dt
    for i in range(1, horizon + 1):
        if granularity == "month":
            m += 1
            if m > 12:
                m = 1
                y += 1
            dt = datetime(y, m, 1)
            out.append((dt, f"{y:04d}-{m:02d}"))
        elif granularity == "week":
            cur = cur + timedelta(days=7)
            out.append((cur, cur.strftime("%Y-%m-%d")))
        else:
            cur = cur + timedelta(days=1)
            out.append((cur, cur.strftime("%Y-%m-%d")))
    return out


def _smape(actuals: list[float], preds: list[float]) -> float:
    if not actuals:
        return 0.0
    vals = []
    for a, p in zip(actuals, preds):
        denom = (abs(a) + abs(p)) / 2.0
        vals.append(abs(a - p) / denom if denom > 1e-9 else 0.0)
    return 100.0 * sum(vals) / len(vals)


def _forecast_holt_damped(series: list[float], steps: int, alpha: float = 0.35, beta: float = 0.15, phi: float = 0.85) -> list[float]:
    if not series:
        return [0.0] * steps
    if len(series) == 1:
        return [series[0]] * steps
    level = series[0]
    trend = series[1] - series[0]
    for y in series[1:]:
        prev_level = level
        level = alpha * y + (1.0 - alpha) * (prev_level + phi * trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend
    preds = []
    phi_acc = 0.0
    for h in range(1, steps + 1):
        phi_acc += phi ** h
        preds.append(level + phi_acc * trend)
    return preds


def _forecast_seasonal_ridge(series: list[float], steps: int, period: int) -> list[float]:
    n = len(series)
    if n < 3:
        avg = sum(series) / max(1, n)
        return [avg] * steps

    def _feat(t: int) -> list[float]:
        ang = 2.0 * math.pi * (t % period) / max(2, period)
        return [t / max(1.0, float(n)), math.sin(ang), math.cos(ang)]

    x_tr = [_feat(i) for i in range(n)]
    x_tr_s, means, stds = _standardize(x_tr)
    ym, w = _fit_ridge(x_tr_s, series, lam=2.5)
    x_fut = [_feat(n + h) for h in range(steps)]
    x_fut_s, _, _ = _standardize(x_fut, means, stds)
    return [ym + sum(wi * xi for wi, xi in zip(w, row)) for row in x_fut_s]


def _forecast_moving_avg_trend(series: list[float], steps: int) -> list[float]:
    n = len(series)
    if n == 0:
        return [0.0] * steps
    win = min(4, n)
    recent_avg = sum(series[-win:]) / win
    if n >= 2 * win:
        prev_avg = sum(series[-2 * win : -win]) / win
        slope = (recent_avg - prev_avg) / win
    elif n >= 2:
        slope = (series[-1] - series[0]) / max(1, n - 1)
    else:
        slope = 0.0
    # Damp slope to prevent runaway extrapolation
    return [recent_avg + slope * (0.75 ** h) * h for h in range(1, steps + 1)]


def run_forecast(
    rows: list[dict[str, Any]],
    col_names: list[str],
    target_col: str | None = None,
    time_col: str | None = None,
    horizon: int | None = None,
    horizon_unit: str | None = None,
) -> dict[str, Any]:
    """
    Time-series future forecasting engine (pure Python):
    Aggregates historical rows by month/week/day, compares 3 forecasting models on chronological
    holdout, refits the winner on 100% of history, and projects future periods where actuals=None.
    """
    num_cols, temp_cols, cat_cols = _detect_column_roles(col_names, rows)
    chosen_time = time_col if (time_col and time_col in col_names) else (temp_cols[0] if temp_cols else None)
    if not chosen_time:
        raise ValueError("В таблице не найден столбец с датой/временем для прогноза на будущее")

    # Parse (datetime, numeric_val_or_1, row)
    use_count = target_col is None or target_col not in col_names
    parsed_items: list[tuple[datetime, float, dict[str, Any]]] = []
    for r in rows:
        pt = _parse_temporal(r.get(chosen_time))
        if not pt:
            continue
        dt = pt[0].replace(tzinfo=None)
        if use_count:
            parsed_items.append((dt, 1.0, r))
        else:
            if _is_numeric_value(r.get(target_col)):
                parsed_items.append((dt, float(r[target_col]), r))

    if len(parsed_items) < 4:
        raise ValueError(f"Недостаточно записей с корректной датой в столбце '{chosen_time}' для прогноза")

    parsed_items.sort(key=lambda x: x[0])
    min_dt, max_dt = parsed_items[0][0], parsed_items[-1][0]
    span_days = max(1, (max_dt - min_dt).days)
    distinct_months = {(dt.year, dt.month) for dt, _, _ in parsed_items}

    # Pick granularity (honoring user hint if data span supports it)
    if horizon_unit == "month" and len(distinct_months) >= 4:
        granularity = "month"
    elif horizon_unit == "week" and span_days >= 21:
        granularity = "week"
    elif horizon_unit == "day" and span_days >= 5:
        granularity = "day"
    elif len(distinct_months) >= 8:
        granularity = "month"
    elif span_days >= 45:
        granularity = "week"
    else:
        granularity = "day"

    default_h = 3 if granularity == "month" else (6 if granularity == "week" else 7)
    h_steps = max(1, min(18, int(horizon))) if horizon else default_h
    gran_ru = {"month": "мес.", "week": "нед.", "day": "дн."}[granularity]
    season_p = {"month": 12, "week": 4, "day": 7}[granularity]

    # Decide aggregation mode: count / sum / avg
    if use_count:
        agg_mode = "count"
        agg_label_ru = "Количество записей"
    else:
        tlow = str(target_col).lower()
        avg_hints = ("price", "rate", "pct", "percent", "avg", "mean", "temp", "oee", "age", "score", "ratio")
        agg_mode = "avg" if any(k in tlow for k in avg_hints) else "sum"
        agg_label_ru = f"Среднее {target_col}" if agg_mode == "avg" else f"Сумма {target_col}"

    # Aggregate into chronological buckets and track observed date coverage per bucket
    buckets: dict[str, tuple[datetime, list[float], datetime, datetime]] = {}
    for dt, val, _ in parsed_items:
        if granularity == "month":
            b_dt = datetime(dt.year, dt.month, 1)
            key = f"{dt.year:04d}-{dt.month:02d}"
        elif granularity == "week":
            b_dt = datetime(dt.year, dt.month, dt.day) - timedelta(days=dt.weekday())
            key = b_dt.strftime("%Y-%m-%d")
        else:
            b_dt = datetime(dt.year, dt.month, dt.day)
            key = b_dt.strftime("%Y-%m-%d")
        if key not in buckets:
            buckets[key] = (b_dt, [val], dt, dt)
        else:
            prev_bdt, vals_list, prev_min, prev_max = buckets[key]
            vals_list.append(val)
            buckets[key] = (
                prev_bdt,
                vals_list,
                dt if dt < prev_min else prev_min,
                dt if dt > prev_max else prev_max,
            )

    ordered_keys = sorted(buckets.keys())
    hist_dts = [buckets[k][0] for k in ordered_keys]
    hist_spans = [(buckets[k][3].date() - buckets[k][2].date()).days + 1 for k in ordered_keys]
    hist_vals: list[float] = []
    for k in ordered_keys:
        vs = buckets[k][1]
        if agg_mode == "avg":
            hist_vals.append(round(sum(vs) / len(vs), 2))
        else:
            hist_vals.append(round(sum(vs), 2))

    # Schema-agnostic incomplete trailing bucket filter:
    # Only drop the trailing bucket for additive metrics (sum/count) when:
    # 1) Typical interior buckets actually span >= 3 calendar days (protects 1st-of-month snapshot tables
    #    and Mon-Fri business schedules where all full weeks have identical span),
    # 2) The last bucket covers < 65% of that typical active span (e.g. Mon-Wed = 3d vs typical 7d), AND
    # 3) Its volume is < 70% of the historical median (never drops a real high-volume surge).
    dropped_partial_period: str | None = None
    if agg_mode in {"sum", "count"} and len(hist_vals) >= 5:
        interior_spans = sorted(hist_spans[1:-1])
        typical_span = interior_spans[len(interior_spans) // 2]
        med_val = sorted(hist_vals[:-1])[len(hist_vals[:-1]) // 2]
        last_span = hist_spans[-1]
        is_partial_span = typical_span >= 3 and last_span < 0.65 * typical_span
        is_partial_vol = med_val > 0 and hist_vals[-1] < 0.70 * med_val
        if (is_partial_span and is_partial_vol) or (med_val > 0 and hist_vals[-1] < 0.25 * med_val):
            dropped_partial_period = ordered_keys.pop()
            hist_dts.pop()
            hist_spans.pop()
            hist_vals.pop()

    n_hist = len(hist_vals)
    if n_hist < 3:
        raise ValueError("Слишком мало временных периодов для построения прогноза (нужно минимум 3)")

    non_neg = all(v >= 0 for v in hist_vals)
    val_len = max(1, min(4, n_hist // 4))
    train_s = hist_vals[:-val_len]
    val_s = hist_vals[-val_len:]

    def _clamp(seq: list[float]) -> list[float]:
        return [round(max(0.0, v) if non_neg else v, 2) for v in seq]

    model_fns = [
        ("Trend+Seasonal Ridge", lambda s, st: _clamp(_forecast_seasonal_ridge(s, st, season_p))),
        ("Holt Damped Trend", lambda s, st: _clamp(_forecast_holt_damped(s, st))),
        ("MovingAvg+Trend", lambda s, st: _clamp(_forecast_moving_avg_trend(s, st))),
    ]
    candidates: list[dict[str, Any]] = []
    for mname, mfn in model_fns:
        val_preds = mfn(train_s, val_len)
        sm = _smape(val_s, val_preds)
        rmse = math.sqrt(sum((a - p) ** 2 for a, p in zip(val_s, val_preds)) / val_len)
        acc_pct = round(max(0.0, min(99.5, 100.0 - sm)), 1)
        candidates.append(
            {
                "model": mname,
                "Accuracy_pct": acc_pct,
                "SMAPE": round(sm, 2),
                "RMSE": round(rmse, 2),
                "fn": mfn,
            }
        )

    winner = min(candidates, key=lambda c: c["SMAPE"])
    future_preds = winner["fn"](hist_vals, h_steps)
    future_periods = _next_period_keys(hist_dts[-1], granularity, h_steps)
    err_band = max(winner["RMSE"], abs(sum(hist_vals) / n_hist) * 0.05)

    # Build showcase rows: History (actual_val set, predicted_val=None except last bridge point) + Future (actual_val=None, predicted_val set!)
    showcase: list[dict[str, Any]] = []
    # Keep at most 24 most recent historical periods on chart for readability
    hist_offset = max(0, n_hist - 24)
    for idx_h in range(hist_offset, n_hist):
        is_last_hist = idx_h == n_hist - 1
        val = hist_vals[idx_h]
        showcase.append(
            {
                "point_order": len(showcase) + 1,
                "period_label": ordered_keys[idx_h],
                "is_future": False,
                "actual_val": val,
                "predicted_val": val if is_last_hist else None,
                "lower_val": None,
                "upper_val": None,
            }
        )
    for (_, p_lbl), fval in zip(future_periods, future_preds):
        lo = round(max(0.0, fval - err_band) if non_neg else (fval - err_band), 2)
        hi = round(fval + err_band, 2)
        showcase.append(
            {
                "point_order": len(showcase) + 1,
                "period_label": p_lbl,
                "is_future": True,
                "actual_val": None,
                "predicted_val": fval,
                "lower_val": lo,
                "upper_val": hi,
            }
        )

    hist_avg = round(sum(hist_vals) / n_hist, 2)
    recent_win = min(h_steps, n_hist)
    recent_avg = round(sum(hist_vals[-recent_win:]) / recent_win, 2)
    fc_total = round(sum(future_preds), 2)
    fc_avg = round(fc_total / max(1, len(future_preds)), 2)
    change_pct = round(100.0 * (fc_avg - recent_avg) / recent_avg, 1) if abs(recent_avg) > 1e-9 else 0.0

    # Group breakdown (projected share by top categorical column if present)
    group_breakdown: list[dict[str, Any]] = []
    group_by_col_name: str | None = None
    for cc in cat_cols:
        if cc == target_col or cc == chosen_time:
            continue
        g_sums: dict[str, float] = {}
        for _, val, r in parsed_items:
            gv = r.get(cc)
            if gv is not None and str(gv).strip():
                g_sums[str(gv)] = g_sums.get(str(gv), 0.0) + val
        if 2 <= len(g_sums) <= 8:
            group_by_col_name = cc
            tot_g = sum(g_sums.values()) or 1.0
            group_breakdown = [
                {
                    "group": k,
                    "share_pct": round(100.0 * v / tot_g, 1),
                    "projected_total": round(fc_total * (v / tot_g), 1) if agg_mode != "avg" else round(v / max(1, sum(1 for _, _, r in parsed_items if str(r.get(cc)) == k)), 2),
                }
                for k, v in sorted(g_sums.items(), key=lambda x: -x[1])
            ]
            break

    # Feature importance: categorical group shares or period variability
    feat_imp = [
        {"feature": f"{group_by_col_name}={g['group']}", "importance": round(g["share_pct"] / 100.0, 4), "direction": "positive"}
        for g in group_breakdown[:8]
    ]

    forecast_summary = {
        "metric_label": agg_label_ru,
        "time_col": chosen_time,
        "granularity": granularity,
        "granularity_ru": gran_ru,
        "agg_mode": agg_mode,
        "history_periods": n_hist,
        "history_start": ordered_keys[0],
        "history_end": ordered_keys[-1],
        "history_avg_per_period": hist_avg,
        "recent_avg_per_period": recent_avg,
        "last_period_label": ordered_keys[-1],
        "last_period_val": hist_vals[-1],
        "forecast_horizon": h_steps,
        "forecast_start": future_periods[0][1],
        "forecast_end": future_periods[-1][1],
        "forecast_total": fc_total,
        "forecast_avg_per_period": fc_avg,
        "change_vs_recent_pct": change_pct,
        "accuracy_pct": winner["Accuracy_pct"],
        "future_points": [
            {"period": p_lbl, "forecast": fval, "range": f"{round(max(0.0, fval - err_band) if non_neg else fval - err_band, 1)}–{round(fval + err_band, 1)}"}
            for (_, p_lbl), fval in zip(future_periods, future_preds)
        ],
    }

    return {
        "task_type": "forecast",
        "model_name": winner["model"],
        "target_col": target_col or "__count__",
        "sample_count": len(parsed_items),
        "metrics": [("Accuracy_pct", winner["Accuracy_pct"]), ("Forecast_Total", fc_total)],
        "extra_metrics": {
            "RMSE": winner["RMSE"],
            "SMAPE": winner["SMAPE"],
            "forecast_summary": forecast_summary,
            "group_by_col": group_by_col_name,
            "group_breakdown": group_breakdown,
            "model_comparison": [
                {"model": c["model"], "Accuracy_pct": c["Accuracy_pct"], "SMAPE": c["SMAPE"]}
                for c in candidates
            ],
        },
        "feature_importance": feat_imp,
        "showcase_rows": showcase,
    }


def execute_ml_pipeline(
    rows: list[dict[str, Any]],
    col_names: list[str],
    plan: dict[str, Any],
) -> dict[str, Any]:
    """Dispatch ML execution based on planner decision."""
    task_type = plan["task_type"]
    if task_type == "forecast":
        return run_forecast(
            rows,
            col_names,
            target_col=plan.get("target_col"),
            time_col=plan.get("time_col"),
            horizon=plan.get("horizon"),
            horizon_unit=plan.get("horizon_unit"),
        )
    if task_type == "regression":
        return run_regression(rows, col_names, plan["target_col"], plan["feature_cols"])
    if task_type == "classification":
        return run_classification(rows, col_names, plan["target_col"], plan["feature_cols"])
    if task_type == "clustering":
        return run_clustering(rows, col_names, plan["feature_cols"], plan.get("k_clusters"))
    raise ValueError(f"Unknown task_type: {task_type}")


def generate_llm_summary(
    user_query: str,
    source_table: str,
    ml_result: dict[str, Any],
    ollama_url: str,
    ollama_model: str,
) -> tuple[str, str]:
    """Generate business-focused Russian answer & recommendations (zero ML jargon) + HTML card."""
    task_type = ml_result["task_type"]
    extra = ml_result.get("extra_metrics") or {}
    target_col = ml_result.get("target_col")
    top_feats_list = ml_result.get("feature_importance", [])[:5]
    top_feats_str = ", ".join(
        f"{f['feature']} ({int(round(f['importance'] * 100))}%)"
        for f in top_feats_list[:3]
    )

    # Prepare strictly business-relevant facts (omit internal algorithm names so LLM stays on-topic)
    if task_type == "forecast":
        fs = extra.get("forecast_summary") or {}
        facts: dict[str, Any] = {
            "вопрос_пользователя": user_query,
            "таблица": source_table,
            "прогнозируемый_показатель": fs.get("metric_label"),
            "период_истории": f"{fs.get('history_start')} — {fs.get('history_end')} ({fs.get('history_periods')} {fs.get('granularity_ru')})",
            "среднее_в_истории_за_период": fs.get("history_avg_per_period"),
            "последний_фактический_период": f"{fs.get('last_period_label')}: {fs.get('last_period_val')}",
            "горизонт_прогноза": f"{fs.get('forecast_horizon')} {fs.get('granularity_ru')} ({fs.get('forecast_start')} — {fs.get('forecast_end')})",
            "прогноз_по_периодам": fs.get("future_points"),
            "итого_прогноз_за_весь_горизонт": fs.get("forecast_total"),
            "средний_прогноз_за_период": fs.get("forecast_avg_per_period"),
            "изменение_к_недавней_истории_проц": fs.get("change_vs_recent_pct"),
            "точность_прогноза_проц": fs.get("accuracy_pct"),
            "разбивка_по_группам": extra.get("group_breakdown") or [],
        }
        header_title = f"Прогноз: {fs.get('metric_label', target_col or 'показатель')}"
        header_sub = (
            f"Горизонт: <b>+{fs.get('forecast_horizon')} {fs.get('granularity_ru')}</b> "
            f"({fs.get('forecast_start')} — {fs.get('forecast_end')}) &nbsp;|&nbsp; "
            f"Ожидаемый итог: <b>{fs.get('forecast_total')}</b> "
            f"(среднее: <b>{fs.get('forecast_avg_per_period')}/{fs.get('granularity_ru')}</b>, "
            f"{'+' if (fs.get('change_vs_recent_pct') or 0) >= 0 else ''}{fs.get('change_vs_recent_pct')}%) &nbsp;|&nbsp; "
            f"Точность: <b>{fs.get('accuracy_pct')}%</b>"
        )
    elif task_type == "regression":
        ps = extra.get("prediction_summary") or {}
        facts = {
            "вопрос_пользователя": user_query,
            "таблица": source_table,
            "показатель": target_col,
            "записей_проанализировано": ml_result["sample_count"],
            "средний_прогноз": ps.get("predicted_mean"),
            "диапазон_прогноза": f"{ps.get('predicted_min')} — {ps.get('predicted_max')}",
            "точность_прогноза_проц": ps.get("accuracy_pct"),
            "среднее_отклонение": ps.get("avg_error"),
            "средний_прогноз_по_группам": extra.get("group_averages") or [],
            "главные_факторы_влияния": [
                {
                    "фактор": f["feature"],
                    "вклад_проц": int(round(f["importance"] * 100)),
                    "влияние": "повышает показатель" if f.get("direction") == "positive" else "снижает показатель",
                }
                for f in top_feats_list
            ],
        }
        header_title = f"Аналитический вывод по показателю «{target_col}»"
        header_sub = (
            f"Средний прогноз: <b>{ps.get('predicted_mean')}</b> "
            f"(диапазон: {ps.get('predicted_min')} – {ps.get('predicted_max')}) &nbsp;|&nbsp; "
            f"Точность: <b>{ps.get('accuracy_pct')}%</b> &nbsp;|&nbsp; "
            f"Записей: <b>{ml_result['sample_count']}</b>"
        )
    elif task_type == "classification":
        facts = {
            "вопрос_пользователя": user_query,
            "таблица": source_table,
            "целевой_признак": target_col,
            "записей_проанализировано": ml_result["sample_count"],
            "точность_прогноза_проц": extra.get("accuracy_pct"),
            "распределение_классов": extra.get("class_distribution") or [],
            "главные_факторы_влияния": [
                {"фактор": f["feature"], "вклад_проц": int(round(f["importance"] * 100))}
                for f in top_feats_list
            ],
        }
        header_title = f"Прогноз категорий по «{target_col}»"
        header_sub = (
            f"Точность: <b>{extra.get('accuracy_pct')}%</b> &nbsp;|&nbsp; "
            f"Записей: <b>{ml_result['sample_count']}</b> &nbsp;|&nbsp; "
            f"Главные факторы: {html.escape(top_feats_str or '-')}"
        )
    else:
        facts = {
            "вопрос_пользователя": user_query,
            "таблица": source_table,
            "записей_проанализировано": ml_result["sample_count"],
            "число_групп": int(ml_result["metrics"][1][1]),
            "профили_групп": extra.get("cluster_profiles") or [],
            "главные_различающие_признаки": [
                {"фактор": f["feature"], "вклад_проц": int(round(f["importance"] * 100))}
                for f in top_feats_list
            ],
        }
        header_title = f"Сегментация данных ({int(ml_result['metrics'][1][1])} групп)"
        header_sub = (
            f"Записей: <b>{ml_result['sample_count']}</b> &nbsp;|&nbsp; "
            f"Ключевые признаки разделения: {html.escape(top_feats_str or '-')}"
        )

    prompt = (
        "Ты опытный бизнес-аналитик. Ответь пользователю НА РУССКОМ ЯЗЫКЕ прямо на его вопрос "
        "простым, живым и понятным деловым языком, опираясь СТРОГО на переданные факты.\n"
        "ЖЁСТКИЕ ПРАВИЛА:\n"
        "1. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО писать про обучение ML-моделей, гиперпараметры, переобучение, "
        "регуляризацию, полиномы, R2/RMSE/F1/SMAPE или названия алгоритмов (Ridge, Poly2, CART, Holt, K-Means).\n"
        "2. В первом абзаце (2-3 предложения) дай ПРЯМОЙ ответ на вопрос пользователя с конкретными "
        "прогнозными цифрами, периодами, долями или группами из фактов.\n"
        "3. Затем напиши 3 короткие практические БИЗНЕС-рекомендации (что делать с заказами, клиентами, "
        "сегментами или процессами — не с моделью!).\n"
        f"Факты:\n{json.dumps(facts, ensure_ascii=False)}"
    )
    text = _ollama_chat(
        ollama_url,
        ollama_model,
        [{"role": "user", "content": prompt}],
        expect_json=False,
        timeout=35,
    )
    if not text:
        if task_type == "forecast":
            fs = extra.get("forecast_summary") or {}
            pts_txt = ", ".join(f"{p['period']}: {p['forecast']}" for p in (fs.get("future_points") or [])[:4])
            text = (
                f"По показателю «{fs.get('metric_label')}» на горизонт {fs.get('forecast_horizon')} {fs.get('granularity_ru')} "
                f"({fs.get('forecast_start')} — {fs.get('forecast_end')}) ожидается итог {fs.get('forecast_total')} "
                f"(в среднем {fs.get('forecast_avg_per_period')} за {fs.get('granularity_ru')}, изменение к недавнему уровню: {fs.get('change_vs_recent_pct')}%).\n"
                f"Прогноз по ближайшим периодам: {pts_txt}."
            )
        elif task_type == "regression":
            ps = extra.get("prediction_summary") or {}
            text = (
                f"По показателю «{target_col}» (выборка {ml_result['sample_count']} записей) средний прогнозируемый уровень составляет "
                f"{ps.get('predicted_mean')} (диапазон {ps.get('predicted_min')} – {ps.get('predicted_max')}, точность {ps.get('accuracy_pct')}%). "
                f"Наибольшее влияние оказывают факторы: {top_feats_str or 'не выделены'}."
            )
        else:
            text = (
                f"Проанализировано {ml_result['sample_count']} записей из таблицы {source_table}. "
                f"Ключевые факторы влияния: {top_feats_str or 'не выделены'}."
            )

    def _fmt_line(raw_line: str) -> str:
        escaped = html.escape(raw_line.strip())
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)

    lines_html = "".join(
        f"<p style='margin:6px 0;'>{_fmt_line(line)}</p>"
        for line in text.strip().splitlines()
        if line.strip()
    )
    summary_html = (
        "<div style='font-family:sans-serif;text-align:left;padding:8px 12px;line-height:1.48;'>"
        f"<div style='font-size:15px;font-weight:700;margin-bottom:6px;'>{html.escape(header_title)}</div>"
        f"<div style='font-size:12px;opacity:0.8;margin-bottom:10px;'>{header_sub}</div>"
        f"<div style='font-size:13px;'>{lines_html}</div>"
        "</div>"
    )
    return text.strip(), summary_html
