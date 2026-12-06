#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT_DIR"
mkdir -p logs

PY="${PYTHON_BIN:-$ROOT_DIR/.venv/bin/python}"
export PYTHONPATH="${ROOT_DIR}:${ROOT_DIR}/omega-bi-mcp"

pkill -f "app/web_app.py" || true
pkill -f "omega_bi_mcp.server" || true
pkill -f "app/omega_lmos_agent.py" || true
sleep 1

nohup "$PY" "$ROOT_DIR/app/web_app.py" </dev/null >logs/web_app.log 2>&1 &
nohup "$PY" -m omega_bi_mcp.server </dev/null >logs/mcp_server.log 2>&1 &
nohup "$PY" "$ROOT_DIR/app/omega_lmos_agent.py" </dev/null >logs/lmos_agent.log 2>&1 &
sleep 2

ss -tlnp 2>/dev/null | grep -E ':(8890|8891|8892)' || true
