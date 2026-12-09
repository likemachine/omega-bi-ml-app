"""Starlette + Uvicorn web application ("окно") with schema-agnostic UI, multi-schema inspect, and SSE."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import urllib.request
import uuid
from datetime import datetime
from typing import Any, AsyncIterator

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.routing import Route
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


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OmegaBI AI Аналитика — ML Окно</title>
<style>
  :root {
    --bg: #f4f7fb;
    --card: #ffffff;
    --text: #1a2433;
    --muted: #5d6b82;
    --accent: #2356c5;
    --accent-hover: #1a439e;
    --ok: #0e7a57;
    --warn: #b45309;
    --err: #b91c1c;
    --border: #dde4ef;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); }
  .wrap { max-width: 1180px; margin: 24px auto; padding: 0 16px; }
  header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 18px; }
  h1 { font-size: 22px; margin: 0; }
  .badges { display: flex; flex-wrap: wrap; gap: 8px; }
  .badge { font-size: 12px; padding: 5px 10px; border-radius: 999px; border: 1px solid var(--border); background: #fff; }
  .badge.ok { border-color: #a7f3d0; background: #ecfdf5; color: var(--ok); }
  .badge.warn { border-color: #fde68a; background: #fffbeb; color: var(--warn); }
  .badge.err { border-color: #fecaca; background: #fef2f2; color: var(--err); }
  .banner { background: #fffbeb; border: 1px solid #f59e0b; border-radius: 10px; padding: 12px 14px; margin-bottom: 16px; font-size: 13px; display: none; }
  .banner code { background: #fef3c7; padding: 3px 6px; border-radius: 5px; display: inline-block; margin-top: 6px; user-select: all; }
  .grid { display: grid; grid-template-columns: 360px 1fr; gap: 16px; align-items: start; }
  @media (max-width: 900px) { .grid { grid-template-columns: 1fr; } }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; box-shadow: 0 1px 3px rgba(15, 23, 42, .04); margin-bottom: 16px; }
  .card h2 { font-size: 15px; margin: 0 0 12px; display: flex; justify-content: space-between; align-items: center; }
  label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; margin-top: 10px; }
  input[type=text], input[type=password], input:not([type=checkbox]), select, textarea { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px; font-size: 13px; font-family: inherit; }
  textarea { min-height: 82px; resize: vertical; }
  .row2 { display: grid; grid-template-columns: 2fr 1fr; gap: 8px; }
  .row-eq { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .btn { cursor: pointer; border: 0; border-radius: 8px; padding: 9px 14px; font-size: 13px; font-weight: 600; transition: .15s; }
  .btn-sm { padding: 5px 10px; font-size: 12px; }
  .btn-primary { background: var(--accent); color: #fff; }
  .btn-primary:hover { background: var(--accent-hover); }
  .btn-primary:disabled { opacity: .6; cursor: wait; }
  .btn-ghost { background: #edf2fa; color: var(--accent); }
  .btn-ghost:hover { background: #dfe8f7; }
  .btn-success { background: var(--ok); color: #fff; text-decoration: none; display: inline-block; }
  .presets { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 12px; }
  .preset { font-size: 12px; padding: 6px 10px; border-radius: 8px; border: 1px solid var(--border); background: #f8fafd; cursor: pointer; }
  .preset:hover { border-color: var(--accent); color: var(--accent); }
  .tables-box { margin-top: 12px; font-size: 12px; max-height: 220px; overflow: auto; border-top: 1px solid var(--border); padding-top: 8px; }
  .tbl-item { margin-bottom: 8px; }
  .tbl-name { font-weight: 600; }
  .tbl-cols { color: var(--muted); font-size: 11px; }
  .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .metric { background: #f8fafd; border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
  .metric .k { font-size: 11px; color: var(--muted); }
  .metric .v { font-size: 20px; font-weight: 700; color: var(--accent); margin-top: 2px; overflow-wrap: anywhere; word-break: break-word; }
  .summary-box { background: #f8fafd; border: 1px solid var(--border); border-radius: 10px; padding: 12px; margin-bottom: 12px; font-size: 13px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 8px; }
  th, td { border-bottom: 1px solid var(--border); padding: 6px 8px; text-align: left; }
  th { color: var(--muted); font-weight: 600; background: #fafcff; }
  .muted { color: var(--muted); font-size: 12px; }
  .actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 12px; }
  .progress-wrap { display: none; margin-top: 12px; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; background: #f8fafd; }
  .bar-bg { height: 8px; background: #e2e8f0; border-radius: 999px; overflow: hidden; margin-top: 6px; }
  .bar-fill { height: 100%; width: 0%; background: var(--accent); transition: width .25s ease; }
  details { margin-top: 10px; border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; background: #fafcff; }
  summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--accent); }
  .check-line { display: flex; align-items: center; gap: 8px; margin-top: 10px; font-size: 12px; color: var(--text); }
  .check-line input { width: auto; }
  .history-item { padding: 8px 0; border-bottom: 1px solid var(--border); font-size: 12px; }
  .history-item:last-child { border-bottom: 0; }
  .hidden { display: none !important; }
  .row2.single-col { grid-template-columns: 1fr; margin-top: 10px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>OmegaBI AI Аналитика</h1>
    </div>
    <div class="badges" id="healthBadges">
      <span class="badge">Проверка сервисов...</span>
    </div>
  </header>

  <div class="banner" id="tunnelBanner">
    <b>Туннель до OmegaBI (порт 18443) не обнаружен.</b><br>
    <code>ssh -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -R 127.0.0.1:18443:&lt;OMEGA_IP&gt;:443 &lt;USER&gt;@&lt;SERVER_IP&gt;</code>
  </div>

  <div class="grid">
    <div>
      <div class="card">
        <h2>1. БД-источник (PostgreSQL)</h2>
        <div class="row2">
          <div>
            <label>Хост</label>
            <input id="dbHost" value="127.0.0.1">
          </div>
          <div>
            <label>Порт</label>
            <input id="dbPort" value="5432">
          </div>
        </div>
        <div class="row-eq">
          <div>
            <label>База данных</label>
            <input id="dbName" placeholder="analytics">
          </div>
          <div>
            <label>Схема (пусто = все схемы)</label>
            <input id="dbSchema" placeholder="все схемы">
          </div>
        </div>
        <div class="row2">
          <div>
            <label>Пользователь</label>
            <input id="dbUser" placeholder="readonly_user (или .env)">
          </div>
          <div>
            <label>Пароль</label>
            <input id="dbPass" type="password" placeholder="пароль (или .env)">
          </div>
        </div>
        <div class="actions">
          <button class="btn btn-ghost" onclick="inspectDb()">Проверить БД и таблицы</button>
        </div>
        <div class="tables-box" id="tablesBox">
          <span class="muted">Нажмите «Проверить БД и таблицы»...</span>
        </div>
      </div>

      <div class="card">
        <h2>
          История запусков
          <span style="display:flex;gap:6px;">
            <button class="btn btn-ghost btn-sm" onclick="loadRuns()">Обновить</button>
            <button class="btn btn-ghost btn-sm" id="clearRunsBtn" onclick="clearRuns()" style="color:var(--err);">Очистить</button>
          </span>
        </h2>
        <div id="runsBox"><span class="muted">Загрузка...</span></div>
      </div>
    </div>

    <div>
      <div class="card">
        <h2>2. Аналитический запрос</h2>
        <label>Что предсказать или проанализировать?</label>
        <textarea id="queryInput" placeholder="Введите аналитический запрос на русском..."></textarea>

        <div class="presets hidden" id="presetsBox">
          <span class="muted">Примеры запросов появятся после загрузки схемы БД...</span>
        </div>

        <div class="row2 single-col" id="taskActionRow">
          <div id="taskTypeWrap" class="hidden">
            <label>Режим выбора задачи</label>
            <select id="taskType">
              <option value="">Авто (определяет LLM + планировщик)</option>
              <option value="forecast">Прогноз на будущее (временной ряд)</option>
              <option value="classification">Классификация (LogReg vs CART Tree)</option>
              <option value="regression">Регрессия (Ridge vs Poly2 vs CART Tree)</option>
              <option value="clustering">Кластеризация (K-Means++ авто-k)</option>
            </select>
          </div>
          <div style="display:flex;align-items:flex-end;">
            <button class="btn btn-primary" id="runBtn" style="width:100%;" onclick="runAnalysis()">Построить дашборд</button>
          </div>
        </div>

        <details>
          <summary>Расширенные настройки (таблица, целевая колонка, модель и дашборд OmegaBI)</summary>
          <div class="row-eq">
            <div>
              <label>Таблица / Auto-JOIN</label>
              <select id="manualTable" onchange="onTableChange()">
                <option value="">Автовыбор</option>
              </select>
            </div>
            <div>
              <label>Целевая колонка</label>
              <select id="manualTarget">
                <option value="">Автовыбор</option>
              </select>
            </div>
          </div>
          <div class="row-eq">
            <div>
              <label>Модель данных OmegaBI</label>
              <select id="omegaModel">
                <option value="">Автовыбор (ml_analytics_model)</option>
              </select>
            </div>
            <div>
              <label>Обновить существующий дашборд</label>
              <select id="existingDash">
                <option value="">Создать новый дашборд</option>
              </select>
            </div>
          </div>
          <label class="check-line">
            <input type="checkbox" id="autoOpen" checked>
            Сразу открыть готовый дашборд OmegaBI в новой вкладке
          </label>
        </details>

        <div class="progress-wrap" id="progressWrap">
          <div id="progressText" class="muted">Подготовка...</div>
          <div class="bar-bg"><div class="bar-fill" id="progressBar"></div></div>
        </div>
      </div>

      <div class="card" id="resultCard" style="display:none;">
        <h2 id="resTitle">Результат анализа</h2>
        <div class="metrics" id="metricsBox"></div>
        <div id="compareBox" style="margin-bottom:12px;"></div>
        <div class="summary-box" id="summaryBox"></div>
        <div id="omegaBox" style="margin-bottom:12px;"></div>
        <div id="previewBox"></div>
      </div>
    </div>
  </div>
</div>

<script>
const UI_FEATURES = {
  showPresets: false,
  showTaskSelector: false,
  showClearHistory: true,
};

function applyUiFeatures() {
  document.getElementById('presetsBox').classList.toggle('hidden', !UI_FEATURES.showPresets);
  document.getElementById('taskTypeWrap').classList.toggle('hidden', !UI_FEATURES.showTaskSelector);
  document.getElementById('taskActionRow').classList.toggle('single-col', !UI_FEATURES.showTaskSelector);
  document.getElementById('clearRunsBtn').classList.toggle('hidden', !UI_FEATURES.showClearHistory);
}

let cachedTables = [];
let suggestedPresets = [];

async function loadHealth() {
  try {
    const r = await fetch('/api/health');
    const h = await r.json();
    const b = document.getElementById('healthBadges');
    b.innerHTML =
      `<span class="badge ${h.postgres ? 'ok' : 'err'}">PostgreSQL: ${h.postgres ? 'OK' : 'Ошибка'}</span>` +
      `<span class="badge ${h.ollama ? 'ok' : 'err'}">Ollama (${h.ollama_model}): ${h.ollama ? 'OK' : 'Офлайн'}</span>` +
      `<span class="badge ${h.omega?.reachable ? 'ok' : 'warn'}">OmegaBI: ${h.omega?.reachable ? 'Подключена' : 'Нет туннеля 18443'}</span>`;
    document.getElementById('tunnelBanner').style.display = h.omega?.reachable ? 'none' : 'block';
    if (h.omega?.reachable) loadOmegaMeta();
  } catch (e) {}
}

async function loadOmegaMeta() {
  try {
    const r = await fetch('/api/omega-models');
    const d = await r.json();
    const mSel = document.getElementById('omegaModel');
    mSel.innerHTML = '<option value="">Автовыбор (ml_analytics_model)</option>' +
      (d.models || []).map(m => `<option value="${m.guid}">${m.name} (${m.warehouse_type})</option>`).join('');
    const dSel = document.getElementById('existingDash');
    dSel.innerHTML = '<option value="">Создать новый дашборд</option>' +
      (d.dashboards || []).map(x => `<option value="${x.guid}">Обновить: ${x.name}</option>`).join('');
  } catch (e) {}
}

function getDbPayload() {
  return {
    host: document.getElementById('dbHost').value,
    port: Number(document.getElementById('dbPort').value || 5432),
    dbname: document.getElementById('dbName').value,
    schema: document.getElementById('dbSchema').value.trim(),
    user: document.getElementById('dbUser').value,
    password: document.getElementById('dbPass').value,
  };
}

function onTableChange() {
  const tbl = document.getElementById('manualTable').value;
  const tSel = document.getElementById('manualTarget');
  const found = cachedTables.find(t => t.table === tbl);
  if (!found) {
    tSel.innerHTML = '<option value="">Автовыбор</option>';
    return;
  }
  tSel.innerHTML = '<option value="">Автовыбор</option>' +
    found.columns.map(c => `<option value="${c.name}">${c.name} (${c.type})</option>`).join('');
}

function applyPresetIdx(idx) {
  const p = suggestedPresets[idx];
  if (!p) return;
  document.getElementById('taskType').value = p.task_type || '';
  document.getElementById('queryInput').value = p.query || '';
  if (p.table) {
    document.getElementById('manualTable').value = p.table;
    onTableChange();
  }
  if (p.target_col !== undefined) {
    document.getElementById('manualTarget').value = p.target_col || '';
  }
}

function renderPresets() {
  const box = document.getElementById('presetsBox');
  if (!suggestedPresets.length) {
    box.innerHTML = '<span class="muted">Нет таблиц для генерации примеров.</span>';
    return;
  }
  box.innerHTML = suggestedPresets.map((p, i) =>
    `<button class="preset" onclick="applyPresetIdx(${i})">${p.label}</button>`
  ).join('');
  const qi = document.getElementById('queryInput');
  if (UI_FEATURES.showPresets && !qi.value.trim() && suggestedPresets[0]) {
    qi.value = suggestedPresets[0].query;
  }
}

async function inspectDb() {
  const box = document.getElementById('tablesBox');
  box.innerHTML = '<span class="muted">Загрузка схемы...</span>';
  const r = await fetch('/api/inspect-db', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(getDbPayload()),
  });
  const data = await r.json();
  if (!r.ok) {
    box.innerHTML = `<span style="color:#b91c1c;">Ошибка: ${data.error}</span>`;
    return;
  }
  cachedTables = data.tables || [];
  suggestedPresets = data.suggested_presets || [];
  renderPresets();

  box.innerHTML = cachedTables.map(t =>
    `<div class="tbl-item"><div class="tbl-name">${t.table}${t.is_virtual_join ? ' [Auto-JOIN]' : ''} (~${t.rows_est} строк)</div>` +
    `<div class="tbl-cols">${t.columns.map(c => c.name + ':' + c.type).join(', ')}</div></div>`
  ).join('');
  const mTbl = document.getElementById('manualTable');
  const prev = mTbl.value;
  mTbl.innerHTML = '<option value="">Автовыбор</option>' +
    cachedTables.map(t => `<option value="${t.table}">${t.table}${t.is_virtual_join ? ' [Auto-JOIN]' : ''}</option>`).join('');
  if (prev && cachedTables.some(t => t.table === prev)) mTbl.value = prev;
  onTableChange();
}

async function loadRuns() {
  const box = document.getElementById('runsBox');
  try {
    const r = await fetch('/api/runs');
    const d = await r.json();
    const runs = d.runs || [];
    if (!runs.length) {
      box.innerHTML = '<span class="muted">Запусков пока нет</span>';
      return;
    }
    box.innerHTML = runs.slice(0, 8).map(x =>
      `<div class="history-item">` +
      `<div><b>${x.task_type}</b> • ${x.model_name} (${x.metric_1_name}=${x.metric_1_val})</div>` +
      `<div class="muted">${(x.user_query || '').slice(0, 65)}</div>` +
      (x.omega_dashboard_url ? `<a href="${x.omega_dashboard_url}" target="_blank">Открыть дашборд</a>` : `<span class="muted">Только БД (${x.run_id})</span>`) +
      `</div>`
    ).join('');
  } catch (e) {
    box.innerHTML = '<span class="muted">Не удалось загрузить историю</span>';
  }
}

async function clearRuns() {
  if (!confirm('Очистить историю запусков?')) return;
  try {
    const r = await fetch('/api/runs/clear', {method: 'POST'});
    const d = await r.json();
    if (!r.ok) {
      alert('Не удалось очистить историю: ' + (d.error || r.status));
      return;
    }
    loadRuns();
  } catch (e) {
    alert('Ошибка сети при очистке истории');
  }
}

function renderResult(d) {
  const card = document.getElementById('resultCard');
  card.style.display = 'block';
  document.getElementById('resTitle').textContent = `${d.plan.dashboard_title} (${d.run_id})`;
  const mEntries = Object.entries(d.metrics || {});
  document.getElementById('metricsBox').innerHTML = [
    ...mEntries.map(([k, v]) => `<div class="metric"><div class="k">${k}</div><div class="v">${v}</div></div>`),
    `<div class="metric"><div class="k">Победитель AutoML</div><div class="v" style="font-size:14px;">${d.model_name}</div></div>`,
    `<div class="metric"><div class="k">Таблица / Витрины</div><div class="v" style="font-size:12px;">${d.plan.table}<br>${d.ensured_tables.join(', ')}</div></div>`,
  ].join('');

  const comp = d.model_comparison || [];
  if (comp.length) {
    const cols = Object.keys(comp[0]);
    document.getElementById('compareBox').innerHTML =
      `<div class="muted">Сравнение моделей (AutoML):</div>` +
      `<table><thead><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr></thead>` +
      `<tbody>${comp.map(row => `<tr>${cols.map(c => `<td>${row[c]}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  } else {
    document.getElementById('compareBox').innerHTML = '';
  }

  document.getElementById('summaryBox').innerHTML = d.summary_html;

  const ob = document.getElementById('omegaBox');
  if (d.omega_dashboard?.created) {
    ob.innerHTML = `<a class="btn btn-success" href="${d.omega_dashboard.url}" target="_blank">Открыть дашборд в OmegaBI</a> ` +
      `<span class="muted">(${d.omega_dashboard.url} • виджетов: ${d.omega_dashboard.widgets_created})</span>`;
    if (document.getElementById('autoOpen').checked) {
      window.open(d.omega_dashboard.url, '_blank');
    }
  } else {
    ob.innerHTML = `<div class="muted">Дашборд OmegaBI не создан (${d.omega_dashboard?.error || 'туннель 18443 не запущен'}). Результаты сохранены в PostgreSQL под <code>${d.run_id}</code>.</div>`;
  }

  const rows = d.preview_rows || [];
  if (rows.length) {
    const cols = Object.keys(rows[0]);
    document.getElementById('previewBox').innerHTML =
      `<div class="muted">Первые строки витрины (${d.plan.task_type}):</div>` +
      `<table><thead><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr></thead>` +
      `<tbody>${rows.slice(0, 8).map(row => `<tr>${cols.map(c => `<td>${row[c]}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  } else {
    document.getElementById('previewBox').innerHTML = '';
  }
  loadHealth();
  loadRuns();
}

async function runAnalysis() {
  const btn = document.getElementById('runBtn');
  const pWrap = document.getElementById('progressWrap');
  const pText = document.getElementById('progressText');
  const pBar = document.getElementById('progressBar');
  btn.disabled = true;
  btn.textContent = 'Выполняется...';
  pWrap.style.display = 'block';
  pBar.style.width = '8%';
  pText.textContent = 'Запуск анализа...';

  try {
    const resp = await fetch('/api/analyze-stream', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        db: getDbPayload(),
        query: document.getElementById('queryInput').value,
        task_type: document.getElementById('taskType').value || null,
        table_name: document.getElementById('manualTable').value || null,
        target_col: document.getElementById('manualTarget').value || null,
        preferred_model_guid: document.getElementById('omegaModel').value || null,
        existing_dashboard_guid: document.getElementById('existingDash').value || null,
      }),
    });

    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      buf += dec.decode(value, {stream: true});
      const events = buf.split('\n\n');
      buf = events.pop() || '';
      for (const block of events) {
        let evName = 'message';
        let dataStr = '';
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) evName = line.slice(6).trim();
          else if (line.startsWith('data:')) dataStr += line.slice(5).trim();
        }
        if (!dataStr) continue;
        const payload = JSON.parse(dataStr);
        if (evName === 'step') {
          pText.textContent = payload.message;
          pBar.style.width = `${payload.pct || 25}%`;
        } else if (evName === 'result') {
          pBar.style.width = '100%';
          pText.textContent = 'Готово';
          renderResult(payload);
        } else if (evName === 'error') {
          const card = document.getElementById('resultCard');
          card.style.display = 'block';
          document.getElementById('resTitle').textContent = 'Ошибка выполнения';
          document.getElementById('summaryBox').innerHTML = `<span style="color:#b91c1c;">${payload.error}</span>`;
        }
      }
    }
  } finally {
    btn.disabled = false;
    btn.textContent = 'Построить дашборд';
  }
}

applyUiFeatures();
loadHealth();
inspectDb();
loadRuns();
</script>
</body>
</html>
"""


def _extract_source_dsn(body: dict[str, Any]) -> tuple[str, str | None]:
    db_cfg = body.get("db") or {}
    schema_filter = str(db_cfg.get("schema") or "").strip() or None if db_cfg else None
    if not db_cfg or not str(db_cfg.get("dbname") or "").strip() or not str(db_cfg.get("user") or "").strip():
        return settings.default_source_pg_dsn, schema_filter
    dsn = db_store.build_dsn(
        db_cfg.get("host", "127.0.0.1"),
        db_cfg.get("port", 5432),
        db_cfg["dbname"],
        db_cfg["user"],
        db_cfg.get("password", ""),
    )
    return dsn, schema_filter


def _run_pipeline_sync(body: dict[str, Any]) -> dict[str, Any]:
    user_query = str(body.get("query", "")).strip()
    if not user_query:
        raise ValueError("Запрос не должен быть пустым")
    source_dsn, schema_filter = _extract_source_dsn(body)
    schema_info = db_store.inspect_source_db(source_dsn, schema_filter=schema_filter)
    plan = ml_engine.plan_ml_task(
        user_query=user_query,
        schema_info=schema_info,
        ollama_url=settings.ollama_base_url,
        ollama_model=settings.ollama_model,
        forced_task_type=body.get("task_type") or None,
        forced_table=body.get("table_name") or None,
        forced_target_col=body.get("target_col") or None,
    )
    col_names, rows = db_store.fetch_table_rows(source_dsn, plan["table"])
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
    omega_info: dict[str, Any] = {"created": False}
    try:
        dash = OmegaBIClient(settings).create_ml_dashboard(
            task_type=ml_result["task_type"],
            run_id=run_id,
            title=plan["dashboard_title"],
            model_name=ml_result["model_name"],
            metrics=ml_result["metrics"],
            summary_html=summary_html,
            feature_importance=ml_result["feature_importance"],
            preferred_model_guid=body.get("preferred_model_guid") or None,
            extra_metrics=ml_result.get("extra_metrics"),
            showcase_rows=ml_result.get("showcase_rows"),
            existing_dashboard_guid=body.get("existing_dashboard_guid") or None,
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
        "summary_html": summary_html,
        "preview_rows": ml_result["showcase_rows"][:10],
        "omega_dashboard": omega_info,
    }


async def index(_: Request) -> HTMLResponse:
    return HTMLResponse(HTML_PAGE)


async def health(_: Request) -> JSONResponse:
    pg_ok = False
    try:
        db_store.inspect_source_db(settings.default_source_pg_dsn)
        pg_ok = True
    except Exception:
        pg_ok = False

    ollama_ok = False
    try:
        with urllib.request.urlopen(f"{settings.ollama_base_url}/api/tags", timeout=3) as resp:
            ollama_ok = resp.status == 200
    except Exception:
        ollama_ok = False

    omega_status = OmegaBIClient(settings).check_health()
    return JSONResponse(
        {
            "postgres": pg_ok,
            "ollama": ollama_ok,
            "ollama_model": settings.ollama_model,
            "omega": omega_status,
        }
    )


async def omega_models(_: Request) -> JSONResponse:
    try:
        c = OmegaBIClient(settings)
        return JSONResponse(
            {
                "reachable": True,
                "models": [
                    {"guid": m.get("guid"), "name": m.get("name"), "warehouse_type": m.get("warehouse_type")}
                    for m in c.list_models()
                ],
                "dashboards": [
                    {"guid": d.get("guid"), "name": d.get("name")}
                    for d in c.list_dashboards()
                ],
            }
        )
    except Exception as exc:
        return JSONResponse({"reachable": False, "models": [], "dashboards": [], "error": str(exc)})


async def inspect_db(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        dsn, schema_filter = _extract_source_dsn(body)
        tables = db_store.inspect_source_db(dsn, schema_filter=schema_filter)
        presets = ml_engine.build_suggested_presets(tables)
        return JSONResponse({"tables": tables, "suggested_presets": presets})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def analyze(request: Request) -> JSONResponse:
    try:
        body: dict[str, Any] = await request.json()
        return JSONResponse(await asyncio.to_thread(_run_pipeline_sync, body))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


def _sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def analyze_stream(request: Request) -> StreamingResponse:
    body: dict[str, Any] = await request.json()

    async def gen() -> AsyncIterator[str]:
        try:
            user_query = str(body.get("query", "")).strip()
            if not user_query:
                yield _sse("error", {"error": "Запрос не должен быть пустым"})
                return

            source_dsn, schema_filter = _extract_source_dsn(body)
            yield _sse("step", {"step": 1, "pct": 15, "message": "1/5 Чтение схемы БД, связей FK и кардинальностей..."})
            schema_info = await asyncio.to_thread(
                db_store.inspect_source_db, source_dsn, schema_filter
            )

            yield _sse("step", {"step": 2, "pct": 35, "message": "2/5 Планирование ML-задачи и выбор признаков (Ollama)..."})
            plan = await asyncio.to_thread(
                ml_engine.plan_ml_task,
                user_query,
                schema_info,
                settings.ollama_base_url,
                settings.ollama_model,
                body.get("task_type") or None,
                body.get("table_name") or None,
                body.get("target_col") or None,
            )

            yield _sse("step", {"step": 3, "pct": 58, "message": f"3/5 Извлечение признаков и AutoML ({plan['table']})..."})
            col_names, rows = await asyncio.to_thread(db_store.fetch_table_rows, source_dsn, plan["table"])
            ml_result = await asyncio.to_thread(ml_engine.execute_ml_pipeline, rows, col_names, plan)

            yield _sse("step", {"step": 4, "pct": 78, "message": "4/5 Генерация бизнес-вывода (Ollama) и сохранение в PostgreSQL..."})
            summary_text, summary_html = await asyncio.to_thread(
                ml_engine.generate_llm_summary,
                user_query,
                plan["table"],
                ml_result,
                settings.ollama_base_url,
                settings.ollama_model,
            )
            run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
            ensured_tables = await asyncio.to_thread(
                db_store.save_ml_run,
                settings.results_pg_dsn,
                run_id,
                user_query,
                plan["table"],
                ml_result,
                summary_html,
                plan["dashboard_title"],
            )

            yield _sse("step", {"step": 5, "pct": 92, "message": "5/5 Сборка дашборда в OmegaBI..."})
            omega_info: dict[str, Any] = {"created": False}
            try:
                dash = await asyncio.to_thread(
                    OmegaBIClient(settings).create_ml_dashboard,
                    ml_result["task_type"],
                    run_id,
                    plan["dashboard_title"],
                    ml_result["model_name"],
                    ml_result["metrics"],
                    summary_html,
                    ml_result["feature_importance"],
                    body.get("preferred_model_guid") or None,
                    "AI ML Dashboards",
                    ml_result.get("extra_metrics"),
                    ml_result.get("showcase_rows"),
                    body.get("existing_dashboard_guid") or None,
                )
                await asyncio.to_thread(
                    db_store.update_run_dashboard,
                    settings.results_pg_dsn,
                    run_id,
                    dash["dashboard_guid"],
                    dash["url"],
                )
                omega_info = {"created": True, **dash}
            except Exception as exc:
                omega_info = {"created": False, "error": str(exc)}

            yield _sse(
                "result",
                {
                    "run_id": run_id,
                    "plan": plan,
                    "model_name": ml_result["model_name"],
                    "metrics": dict(ml_result["metrics"]),
                    "model_comparison": ml_result.get("extra_metrics", {}).get("model_comparison", []),
                    "ensured_tables": ensured_tables,
                    "summary_text": summary_text,
                    "summary_html": summary_html,
                    "preview_rows": ml_result["showcase_rows"][:10],
                    "omega_dashboard": omega_info,
                },
            )
        except Exception as exc:
            yield _sse("error", {"error": str(exc)})

    return StreamingResponse(gen(), media_type="text/event-stream")


async def runs(_: Request) -> JSONResponse:
    return JSONResponse({"runs": db_store.list_recent_runs(settings.results_pg_dsn)})


async def clear_runs_endpoint(_: Request) -> JSONResponse:
    try:
        deleted = await asyncio.to_thread(db_store.clear_runs, settings.results_pg_dsn)
        return JSONResponse({"cleared": True, "deleted": deleted})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


app = Starlette(
    routes=[
        Route("/", index, methods=["GET"]),
        Route("/api/health", health, methods=["GET"]),
        Route("/api/omega-models", omega_models, methods=["GET"]),
        Route("/api/inspect-db", inspect_db, methods=["POST"]),
        Route("/api/analyze", analyze, methods=["POST"]),
        Route("/api/analyze-stream", analyze_stream, methods=["POST"]),
        Route("/api/runs", runs, methods=["GET"]),
        Route("/api/runs/clear", clear_runs_endpoint, methods=["POST"]),
    ]
)


def main() -> None:
    uvicorn.run(app, host="0.0.0.0", port=settings.app_port)


if __name__ == "__main__":
    main()
