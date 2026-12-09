"""Multi-schema PostgreSQL inspection, pg_constraint auto-JOIN, and lazy Option-A ML showcase storage."""

from __future__ import annotations

from collections import deque
import os
from typing import Any
import psycopg
from psycopg import sql


DDL_COMMON_RUNS = """
CREATE TABLE IF NOT EXISTS public.ml_runs (
    run_id TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_query TEXT NOT NULL,
    source_table TEXT NOT NULL,
    task_type TEXT NOT NULL,
    model_name TEXT NOT NULL,
    target_col TEXT,
    metric_1_name TEXT NOT NULL,
    metric_1_val DOUBLE PRECISION,
    metric_2_name TEXT NOT NULL,
    metric_2_val DOUBLE PRECISION,
    sample_count INTEGER NOT NULL,
    dashboard_title TEXT,
    omega_dashboard_guid TEXT,
    omega_dashboard_url TEXT,
    llm_summary_html TEXT NOT NULL
);
"""

DDL_FEATURE_IMPORTANCE = """
CREATE TABLE IF NOT EXISTS public.ml_feature_importance (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    feature_name TEXT NOT NULL,
    importance DOUBLE PRECISION NOT NULL,
    direction TEXT
);
CREATE INDEX IF NOT EXISTS idx_ml_feat_run_id ON public.ml_feature_importance (run_id);
"""

DDL_TASK_TABLES: dict[str, tuple[str, str]] = {
    "regression": (
        "ml_regression",
        """
        CREATE TABLE IF NOT EXISTS public.ml_regression (
            id BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            point_order INTEGER NOT NULL,
            entity_label TEXT NOT NULL,
            actual_val DOUBLE PRECISION NOT NULL,
            predicted_val DOUBLE PRECISION NOT NULL,
            residual DOUBLE PRECISION NOT NULL,
            group_label TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_ml_reg_run_id ON public.ml_regression (run_id);
        """,
    ),
    "classification": (
        "ml_classification",
        """
        CREATE TABLE IF NOT EXISTS public.ml_classification (
            id BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            actual_class TEXT NOT NULL,
            predicted_class TEXT NOT NULL,
            cnt INTEGER NOT NULL,
            prob_avg DOUBLE PRECISION
        );
        CREATE INDEX IF NOT EXISTS idx_ml_cls_run_id ON public.ml_classification (run_id);
        """,
    ),
    "clustering": (
        "ml_clustering",
        """
        CREATE TABLE IF NOT EXISTS public.ml_clustering (
            id BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            cluster_id INTEGER NOT NULL,
            cluster_name TEXT NOT NULL,
            pca_x DOUBLE PRECISION NOT NULL,
            pca_y DOUBLE PRECISION NOT NULL,
            size_val DOUBLE PRECISION,
            feature_1 DOUBLE PRECISION,
            feature_2 DOUBLE PRECISION,
            feature_1_name TEXT,
            feature_2_name TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_ml_clu_run_id ON public.ml_clustering (run_id);
        """,
    ),
    "forecast": (
        "ml_forecast",
        """
        CREATE TABLE IF NOT EXISTS public.ml_forecast (
            id BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            point_order INTEGER NOT NULL,
            period_label TEXT NOT NULL,
            is_future BOOLEAN NOT NULL DEFAULT FALSE,
            actual_val DOUBLE PRECISION,
            predicted_val DOUBLE PRECISION,
            lower_val DOUBLE PRECISION,
            upper_val DOUBLE PRECISION
        );
        CREATE INDEX IF NOT EXISTS idx_ml_fc_run_id ON public.ml_forecast (run_id);
        """,
    ),
}

TIME_DATA_TYPES = {
    "timestamp without time zone",
    "timestamp with time zone",
    "date",
}


def build_dsn(
    host: str,
    port: int | str,
    dbname: str,
    user: str,
    password: str,
) -> str:
    """Build a safe libpq keyword DSN string."""
    parts = [
        f"host={host.strip()}",
        f"port={int(port)}",
        f"dbname={dbname.strip()}",
        f"user={user.strip()}",
        f"password={password}",
    ]
    return " ".join(parts)


def ensure_tables(task_type: str, results_dsn: str) -> list[str]:
    """Lazily create ml_runs, ml_feature_importance, and task showcase table."""
    task_key = task_type.lower().strip()
    if task_key not in DDL_TASK_TABLES:
        raise ValueError(f"Unsupported task_type: {task_type}")

    task_table, task_ddl = DDL_TASK_TABLES[task_key]
    ensured = ["ml_runs", "ml_feature_importance", task_table]
    ro_role = os.getenv("RESULTS_READONLY_ROLE", "").strip()

    with psycopg.connect(results_dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute(DDL_COMMON_RUNS)
            cur.execute(DDL_FEATURE_IMPORTANCE)
            cur.execute(task_ddl)
            if ro_role:
                for tbl in ensured:
                    cur.execute("SAVEPOINT sp_grant")
                    try:
                        cur.execute(
                            sql.SQL("GRANT SELECT ON TABLE public.{} TO {}").format(
                                sql.Identifier(tbl), sql.Identifier(ro_role)
                            )
                        )
                    except psycopg.Error:
                        cur.execute("ROLLBACK TO SAVEPOINT sp_grant")
                    cur.execute("RELEASE SAVEPOINT sp_grant")
        conn.commit()
    return ensured


def _discover_foreign_keys(cur: psycopg.Cursor[Any]) -> dict[tuple[str, str], list[dict[str, str]]]:
    """Read single-column foreign keys via pg_constraint (works for read-only roles)."""
    cur.execute(
        """
        SELECT
            ns1.nspname AS child_schema,
            cl1.relname AS child_table,
            a1.attname AS child_col,
            ns2.nspname AS parent_schema,
            cl2.relname AS parent_table,
            a2.attname AS parent_col
        FROM pg_constraint con
        JOIN pg_class cl1 ON cl1.oid = con.conrelid
        JOIN pg_namespace ns1 ON ns1.oid = cl1.relnamespace
        JOIN pg_class cl2 ON cl2.oid = con.confrelid
        JOIN pg_namespace ns2 ON ns2.oid = cl2.relnamespace
        JOIN unnest(con.conkey, con.confkey) WITH ORDINALITY AS k(attnum1, attnum2, ord) ON true
        JOIN pg_attribute a1 ON a1.attrelid = con.conrelid AND a1.attnum = k.attnum1
        JOIN pg_attribute a2 ON a2.attrelid = con.confrelid AND a2.attnum = k.attnum2
        WHERE con.contype = 'f'
          AND k.ord = 1
          AND array_length(con.conkey, 1) = 1
        ORDER BY child_schema, child_table, child_col
        """
    )
    fks: dict[tuple[str, str], list[dict[str, str]]] = {}
    for c_sch, c_tbl, c_col, p_sch, p_tbl, p_col in cur.fetchall():
        fks.setdefault((c_sch, c_tbl), []).append(
            {
                "child_col": c_col,
                "parent_schema": p_sch,
                "parent_table": p_tbl,
                "parent_col": p_col,
            }
        )
    return fks


def _build_join_plan(
    base_key: tuple[str, str],
    fks: dict[tuple[str, str], list[dict[str, str]]],
    cols_by_table: dict[tuple[str, str], list[dict[str, Any]]],
    max_hops: int = 2,
    max_joins: int = 5,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """BFS up to 2 FK hops from base_key to construct safe LEFT JOIN specs and column projections."""
    base_cols = cols_by_table.get(base_key, [])
    seen_aliases: set[str] = {c["name"] for c in base_cols}
    projections: list[dict[str, Any]] = [
        {
            "src_alias": "t0",
            "src_col": c["name"],
            "out_name": c["name"],
            "type": c["type"],
            "distinct_est": c.get("distinct_est"),
        }
        for c in base_cols
    ]

    visited: set[tuple[str, str]] = {base_key}
    queue: deque[tuple[str, str, int, str]] = deque([(base_key[0], base_key[1], 0, "t0")])
    joins: list[dict[str, Any]] = []

    while queue and len(joins) < max_joins:
        cur_sch, cur_tbl, depth, cur_alias = queue.popleft()
        if depth >= max_hops:
            continue
        for fk in fks.get((cur_sch, cur_tbl), []):
            p_key = (fk["parent_schema"], fk["parent_table"])
            if p_key in visited or p_key not in cols_by_table:
                continue
            visited.add(p_key)
            next_alias = f"t{len(joins) + 1}"
            joins.append(
                {
                    "alias": next_alias,
                    "schema": p_key[0],
                    "table": p_key[1],
                    "left_alias": cur_alias,
                    "left_col": fk["child_col"],
                    "right_col": fk["parent_col"],
                }
            )
            for pc in cols_by_table[p_key]:
                if pc["name"] == fk["parent_col"] or pc["name"] in {"id", "uuid", "guid"}:
                    continue
                candidate = f"{p_key[1]}_{pc['name']}"
                out_name = candidate if candidate not in seen_aliases else f"{candidate}_{next_alias}"
                seen_aliases.add(out_name)
                projections.append(
                    {
                        "src_alias": next_alias,
                        "src_col": pc["name"],
                        "out_name": out_name,
                        "type": pc["type"],
                        "distinct_est": pc.get("distinct_est"),
                    }
                )
            queue.append((p_key[0], p_key[1], depth + 1, next_alias))
            if len(joins) >= max_joins:
                break

    return joins, projections


def inspect_source_db(dsn: str, schema_filter: str | None = None) -> list[dict[str, Any]]:
    """Inspect all non-system PostgreSQL schemas, approximate column cardinalities, and FK auto-JOINs."""
    clean_schema = schema_filter.strip() if schema_filter and schema_filter.strip() else None

    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            schema_clause_t = "AND t.table_schema = %s" if clean_schema else ""
            schema_params: tuple[Any, ...] = (clean_schema,) if clean_schema else ()
            cur.execute(
                f"""
                SELECT
                    t.table_schema,
                    t.table_name,
                    COALESCE(s.n_live_tup, 0)::bigint AS rows_est
                FROM information_schema.tables t
                LEFT JOIN pg_stat_user_tables s
                    ON s.schemaname = t.table_schema AND s.relname = t.table_name
                WHERE t.table_schema NOT IN ('pg_catalog', 'information_schema')
                  AND left(t.table_schema, 8) <> 'pg_toast'
                  AND t.table_type IN ('BASE TABLE', 'VIEW')
                  AND NOT (t.table_schema = 'public' AND left(t.table_name, 3) = 'ml_')
                  {schema_clause_t}
                ORDER BY
                    CASE WHEN t.table_schema = 'public' THEN 0 ELSE 1 END,
                    t.table_schema,
                    t.table_name
                """,
                schema_params,
            )
            table_rows = cur.fetchall()

            schema_clause_c = "AND table_schema = %s" if clean_schema else ""
            cur.execute(
                f"""
                SELECT table_schema, table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                  AND left(table_schema, 8) <> 'pg_toast'
                  {schema_clause_c}
                ORDER BY table_schema, table_name, ordinal_position
                """,
                schema_params,
            )
            cols_by_table: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for sch, tbl, col, dtype in cur.fetchall():
                cols_by_table.setdefault((sch, tbl), []).append(
                    {"name": col, "type": dtype, "distinct_est": None}
                )

            fks = _discover_foreign_keys(cur)

            # Fast cardinality sample on up to 8 largest tables for schema-agnostic AutoML presets
            ranked_tables = sorted(table_rows, key=lambda r: -int(r[2]))[:8]
            for sch, tbl, _ in ranked_tables:
                cur.execute("SAVEPOINT sp_sample")
                try:
                    cur.execute(
                        sql.SQL("SELECT * FROM {}.{} LIMIT 200").format(
                            sql.Identifier(sch), sql.Identifier(tbl)
                        )
                    )
                    sample_names = [d.name for d in cur.description]
                    sample_rows = cur.fetchall()
                    distinct_by_col: dict[str, int] = {}
                    for col_idx, cname in enumerate(sample_names):
                        distinct_by_col[cname] = len(
                            {r[col_idx] for r in sample_rows if r[col_idx] is not None}
                        )
                    for col_meta in cols_by_table.get((sch, tbl), []):
                        col_meta["distinct_est"] = distinct_by_col.get(col_meta["name"])
                except psycopg.Error:
                    cur.execute("ROLLBACK TO SAVEPOINT sp_sample")
                cur.execute("RELEASE SAVEPOINT sp_sample")

    result: list[dict[str, Any]] = []
    for sch, tbl, rows_est in table_rows:
        t_cols = cols_by_table.get((sch, tbl), [])
        full_name = f"{sch}.{tbl}"
        result.append(
            {
                "table": full_name,
                "schema": sch,
                "name": tbl,
                "rows_est": int(rows_est),
                "columns": t_cols,
                "is_virtual_join": False,
            }
        )

    for sch, tbl, rows_est in table_rows:
        base_key = (sch, tbl)
        if base_key not in fks:
            continue
        joins, projections = _build_join_plan(base_key, fks, cols_by_table)
        if not joins:
            continue
        result.append(
            {
                "table": f"{sch}.{tbl}__joined",
                "schema": sch,
                "name": f"{tbl}__joined",
                "rows_est": int(rows_est),
                "columns": [
                    {
                        "name": p["out_name"],
                        "type": p["type"],
                        "distinct_est": p["distinct_est"],
                    }
                    for p in projections
                ],
                "is_virtual_join": True,
                "join_chain": [f"{j['schema']}.{j['table']}" for j in joins],
            }
        )
    return result


def _resolve_table_identifier(
    cur: psycopg.Cursor[Any], table_ref: str
) -> tuple[str, str, bool]:
    """Resolve '<schema>.<table>[__joined]' or bare '<table>[__joined]' against catalog."""
    raw = table_ref.strip()
    is_joined = raw.endswith("__joined")
    base_ref = raw[: -len("__joined")] if is_joined else raw

    if "." in base_ref:
        sch, tbl = base_ref.split(".", 1)
        cur.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema = %s AND table_name = %s
            """,
            (sch, tbl),
        )
        hit = cur.fetchone()
    else:
        cur.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_name = %s
              AND table_schema NOT IN ('pg_catalog', 'information_schema')
            ORDER BY CASE WHEN table_schema = 'public' THEN 0 ELSE 1 END, table_schema
            LIMIT 1
            """,
            (base_ref,),
        )
        hit = cur.fetchone()

    if not hit:
        raise ValueError(f"Table '{table_ref}' does not exist in source DB")
    return hit[0], hit[1], is_joined


def fetch_table_rows(
    dsn: str,
    table: str,
    limit: int = 5000,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Fetch base table or dynamic FK-JOIN rows safely, ordered newest-first if time column exists."""
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            sch, tbl, is_joined = _resolve_table_identifier(cur, table)

            cur.execute(
                """
                SELECT table_schema, table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                  AND left(table_schema, 8) <> 'pg_toast'
                ORDER BY table_schema, table_name, ordinal_position
                """
            )
            cols_by_table: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for s, t, c, dt in cur.fetchall():
                cols_by_table.setdefault((s, t), []).append({"name": c, "type": dt})

            base_cols = cols_by_table.get((sch, tbl), [])
            time_col = next(
                (c["name"] for c in base_cols if c["type"] in TIME_DATA_TYPES),
                None,
            )
            order_clause = (
                sql.SQL(" ORDER BY {}.{} DESC NULLS LAST").format(
                    sql.Identifier("t0"), sql.Identifier(time_col)
                )
                if time_col
                else sql.SQL("")
            )

            if is_joined:
                fks = _discover_foreign_keys(cur)
                joins, projections = _build_join_plan((sch, tbl), fks, cols_by_table)
                if not joins:
                    raise ValueError(f"No foreign keys available to join '{sch}.{tbl}'")

                select_expr = sql.SQL(", ").join(
                    sql.SQL("{}.{} AS {}").format(
                        sql.Identifier(p["src_alias"]),
                        sql.Identifier(p["src_col"]),
                        sql.Identifier(p["out_name"]),
                    )
                    for p in projections
                )
                join_expr = sql.SQL(" ").join(
                    sql.SQL("LEFT JOIN {}.{} AS {} ON {}.{} = {}.{}").format(
                        sql.Identifier(j["schema"]),
                        sql.Identifier(j["table"]),
                        sql.Identifier(j["alias"]),
                        sql.Identifier(j["left_alias"]),
                        sql.Identifier(j["left_col"]),
                        sql.Identifier(j["alias"]),
                        sql.Identifier(j["right_col"]),
                    )
                    for j in joins
                )
                query = sql.SQL("SELECT {} FROM {}.{} AS t0 {} {} LIMIT %s").format(
                    select_expr,
                    sql.Identifier(sch),
                    sql.Identifier(tbl),
                    join_expr,
                    order_clause,
                )
            else:
                query = sql.SQL("SELECT t0.* FROM {}.{} AS t0 {} LIMIT %s").format(
                    sql.Identifier(sch),
                    sql.Identifier(tbl),
                    order_clause,
                )

            cur.execute(query, (limit,))
            col_names = [desc.name for desc in cur.description]
            raw_rows = cur.fetchall()

    rows = [dict(zip(col_names, row)) for row in raw_rows]
    return col_names, rows


def save_ml_run(
    results_dsn: str,
    run_id: str,
    user_query: str,
    source_table: str,
    ml_result: dict[str, Any],
    llm_summary_html: str,
    dashboard_title: str,
    omega_dashboard_guid: str | None = None,
    omega_dashboard_url: str | None = None,
) -> list[str]:
    """Ensure required Option-A showcase tables exist and save ML run results."""
    task_type = ml_result["task_type"]
    ensured = ensure_tables(task_type, results_dsn)
    m1_name, m1_val = ml_result["metrics"][0]
    m2_name, m2_val = ml_result["metrics"][1]

    with psycopg.connect(results_dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.ml_runs (
                    run_id, user_query, source_table, task_type, model_name,
                    target_col, metric_1_name, metric_1_val, metric_2_name, metric_2_val,
                    sample_count, dashboard_title, omega_dashboard_guid,
                    omega_dashboard_url, llm_summary_html
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO UPDATE SET
                    omega_dashboard_guid = EXCLUDED.omega_dashboard_guid,
                    omega_dashboard_url = EXCLUDED.omega_dashboard_url,
                    llm_summary_html = EXCLUDED.llm_summary_html
                """,
                (
                    run_id,
                    user_query,
                    source_table,
                    task_type,
                    ml_result["model_name"],
                    ml_result.get("target_col"),
                    m1_name,
                    float(m1_val),
                    m2_name,
                    float(m2_val),
                    int(ml_result["sample_count"]),
                    dashboard_title,
                    omega_dashboard_guid,
                    omega_dashboard_url,
                    llm_summary_html,
                ),
            )

            for feat in ml_result.get("feature_importance", []):
                cur.execute(
                    """
                    INSERT INTO public.ml_feature_importance
                        (run_id, feature_name, importance, direction)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        run_id,
                        feat["feature"],
                        float(feat["importance"]),
                        feat.get("direction", "neutral"),
                    ),
                )

            rows = ml_result.get("showcase_rows", [])
            if task_type == "regression" and rows:
                cur.executemany(
                    """
                    INSERT INTO public.ml_regression
                        (run_id, point_order, entity_label, actual_val, predicted_val, residual, group_label)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            run_id,
                            int(r["point_order"]),
                            str(r["entity_label"]),
                            float(r["actual_val"]),
                            float(r["predicted_val"]),
                            float(r["residual"]),
                            str(r.get("group_label") or ""),
                        )
                        for r in rows
                    ],
                )
            elif task_type == "classification" and rows:
                cur.executemany(
                    """
                    INSERT INTO public.ml_classification
                        (run_id, actual_class, predicted_class, cnt, prob_avg)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            run_id,
                            str(r["actual_class"]),
                            str(r["predicted_class"]),
                            int(r["cnt"]),
                            float(r.get("prob_avg", 0.0)),
                        )
                        for r in rows
                    ],
                )
            elif task_type == "clustering" and rows:
                cur.executemany(
                    """
                    INSERT INTO public.ml_clustering
                        (run_id, entity_id, cluster_id, cluster_name, pca_x, pca_y,
                         size_val, feature_1, feature_2, feature_1_name, feature_2_name)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            run_id,
                            str(r["entity_id"]),
                            int(r["cluster_id"]),
                            str(r["cluster_name"]),
                            float(r["pca_x"]),
                            float(r["pca_y"]),
                            float(r.get("size_val", 1.0)),
                            float(r.get("feature_1", 0.0)),
                            float(r.get("feature_2", 0.0)),
                            str(r.get("feature_1_name", "")),
                            str(r.get("feature_2_name", "")),
                        )
                        for r in rows
                    ],
                )
            elif task_type == "forecast" and rows:
                cur.executemany(
                    """
                    INSERT INTO public.ml_forecast
                        (run_id, point_order, period_label, is_future,
                         actual_val, predicted_val, lower_val, upper_val)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            run_id,
                            int(r["point_order"]),
                            str(r["period_label"]),
                            bool(r.get("is_future", False)),
                            float(r["actual_val"]) if r.get("actual_val") is not None else None,
                            float(r["predicted_val"]) if r.get("predicted_val") is not None else None,
                            float(r["lower_val"]) if r.get("lower_val") is not None else None,
                            float(r["upper_val"]) if r.get("upper_val") is not None else None,
                        )
                        for r in rows
                    ],
                )
        conn.commit()
    return ensured


def update_run_dashboard(
    results_dsn: str,
    run_id: str,
    dashboard_guid: str | None,
    dashboard_url: str | None,
) -> None:
    """Attach OmegaBI dashboard GUID/URL to an existing ml_runs record."""
    with psycopg.connect(results_dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.ml_runs
                SET omega_dashboard_guid = %s, omega_dashboard_url = %s
                WHERE run_id = %s
                """,
                (dashboard_guid, dashboard_url, run_id),
            )
        conn.commit()


def list_recent_runs(results_dsn: str, limit: int = 15) -> list[dict[str, Any]]:
    """Return recent ML runs if ml_runs already exists, else empty list."""
    with psycopg.connect(results_dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.ml_runs')")
            if not cur.fetchone()[0]:
                return []
            cur.execute(
                """
                SELECT run_id, created_at, user_query, source_table, task_type,
                       model_name, metric_1_name, metric_1_val,
                       metric_2_name, metric_2_val, sample_count,
                       dashboard_title, omega_dashboard_url
                FROM public.ml_runs
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            cols = [d.name for d in cur.description]
            return [
                {
                    **dict(zip(cols, r)),
                    "created_at": r[1].isoformat() if r[1] else None,
                }
                for r in cur.fetchall()
            ]


def clear_runs(results_dsn: str) -> dict[str, int]:
    """Delete all saved run records from existing ML showcase tables."""
    tables = (
        "ml_runs",
        "ml_feature_importance",
        "ml_regression",
        "ml_classification",
        "ml_clustering",
        "ml_forecast",
    )
    deleted: dict[str, int] = {}
    with psycopg.connect(results_dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            for tbl in tables:
                cur.execute("SELECT to_regclass(%s)", (f"public.{tbl}",))
                if not cur.fetchone()[0]:
                    continue
                cur.execute(sql.SQL("DELETE FROM public.{}").format(sql.Identifier(tbl)))
                deleted[tbl] = cur.rowcount if cur.rowcount is not None else 0
        conn.commit()
    return deleted
