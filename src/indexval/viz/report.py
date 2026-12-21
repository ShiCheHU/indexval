"""静态 HTML 报告生成。

功能：
    生成两个层级的页面：
    1. 汇总页 index.html：所有指数的关键指标表格，点击表头排序，点击行进入详情。
    2. 详情页 detail_<id>.html：PE/ERP/股息率/格雷厄姆/回撤/波动等 Plotly 交互图，
       支持缩放、平移、悬停与区间选择；默认离线可打开（内联 plotly.js）。

输出：
    <reports_dir>/index.html
    <reports_dir>/detail_<index_id>.html

用法：
    from indexval.viz.report import build_report
    paths = build_report(analyses, settings, method="graham")
    print(paths["summary"])

注意：
    - include_plotly_inline=true 时每个详情页约 5 MB；可改为 false 使用 CDN。
    - 汇总页不依赖 Plotly；详情页图表由 Plotly 渲染。
"""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from indexval.compute.pipeline import IndexAnalysis, conclusion_for
from indexval.config import ALLOWED_METHODS, Settings

PLOT_CONFIG = {
    "displaylogo": False,
    "scrollZoom": True,
    "responsive": True,
    "modeBarButtonsToRemove": ["lasso2d", "select2d"],
    # 允许在图上画趋势线/矩形等并擦除，配合缩放、平移与区间滑块使用。
    "modeBarButtonsToAdd": [
        "drawline",
        "drawopenpath",
        "drawcircle",
        "drawrect",
        "eraseshape",
    ],
}

METHOD_LABELS = {
    "graham": "格雷厄姆安全边际（默认）",
    "pe_percentile": "PE-TTM 历史分位",
    "erp": "股债性价比（ERP）分位",
    "composite": "综合估值温度",
}

# 详情页图表顺序；与 build_report 中的 div_id 一一对应，联动缩放依赖这些 id。
CHART_IDS = ["chart-perf", "chart-pe", "chart-erp", "chart-dy", "chart-graham", "chart-risk"]

# 汇总表按类型排序；同类型内保持配置文件/输入顺序（Python sorted 是稳定排序）。
CATEGORY_ORDER = {"大盘": 0, "红利": 1, "行业": 2, "科技": 3, "债": 4}

_CSS = """
:root {
  --bg: #f6f7f9;
  --panel: #ffffff;
  --text: #1f2933;
  --muted: #667085;
  --line: #e4e7ec;
  --good: #0f9d58;
  --mild-good: #7cb342;
  --neutral: #607d8b;
  --warn: #f59e0b;
  --bad: #d93025;
  --na: #98a2b3;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 32px 20px 60px;
  background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
    "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  font-size: 14px; line-height: 1.55;
}
.wrap { max-width: 1400px; margin: 0 auto; }
header.page { margin-bottom: 22px; }
h1 { font-size: 26px; margin: 0 0 6px; letter-spacing: .2px; }
h2 { font-size: 18px; margin: 28px 0 12px; }
.meta { color: var(--muted); font-size: 13px; }
.meta span { margin-right: 14px; white-space: nowrap; }
.legend { margin: 12px 0 18px; color: var(--muted); font-size: 12.5px; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; }
.alert { background: #fff8e6; border: 1px solid #f4d27a; border-radius: 10px; padding: 10px 14px; margin: 14px 0; font-size: 13px; }
.alert summary { cursor: pointer; font-weight: 600; }
.alert ul { margin: 8px 0 0 18px; padding: 0; }
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; box-shadow: 0 1px 2px rgba(16,24,40,.04); }
.table-wrap { overflow-x: auto; border-radius: 14px; }
table.summary { width: 100%; border-collapse: collapse; min-width: 900px; }
table.summary th, table.summary td { padding: 11px 12px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
table.summary th { position: sticky; top: 0; background: #fbfcfd; cursor: pointer; user-select: none; font-weight: 600; color: #344054; z-index: 2; }
table.summary th:hover { background: #f1f4f8; }
table.summary th:first-child, table.summary td:first-child { text-align: left; padding-left: 16px; }
table.summary th:nth-child(2), table.summary td:nth-child(2) { text-align: left; }
table.summary th:first-child { left: 0; z-index: 4; box-shadow: 1px 0 0 var(--line); }
table.summary td:first-child { position: sticky; left: 0; z-index: 1; background: var(--panel); box-shadow: 1px 0 0 var(--line); }
table.summary tbody tr { background: var(--panel); cursor: pointer; transition: background .12s ease; }
table.summary tbody tr:hover { background: #f8fafc; }
table.summary tbody tr:hover td:first-child { background: #f8fafc; }
table.summary td.name { font-weight: 600; max-width: 10em; overflow: hidden; text-overflow: ellipsis; }
table.summary th:first-child { max-width: 10em; overflow: hidden; text-overflow: ellipsis; }
td.conclusion .sub { display: block; font-size: 10px; color: var(--muted); font-weight: 400; margin-top: 2px; }
tr.tone-good td.conclusion { color: var(--good); font-weight: 700; }
tr.tone-mild td.conclusion { color: var(--mild-good); font-weight: 700; }
tr.tone-neutral td.conclusion { color: var(--neutral); font-weight: 700; }
tr.tone-warn td.conclusion { color: var(--warn); font-weight: 700; }
tr.tone-bad td.conclusion { color: var(--bad); font-weight: 700; }
tr.tone-na td.conclusion { color: var(--na); }
td.tone-good { color: var(--good); font-weight: 700; }
td.tone-mild { color: var(--mild-good); font-weight: 700; }
td.tone-neutral { color: var(--neutral); font-weight: 700; }
td.tone-warn { color: var(--warn); font-weight: 700; }
td.tone-bad { color: var(--bad); font-weight: 700; }
td.tone-na { color: var(--na); }
.empty { padding: 40px; text-align: center; color: var(--muted); }
.back { display: inline-block; color: #175cd3; text-decoration: none; margin-bottom: 10px; font-size: 13px; }
.back:hover { text-decoration: underline; }
.range-toolbar { flex-wrap: wrap; gap: 8px; }
.range-toolbar label { font-weight: 600; color: #344054; }
.range-toolbar input[type="date"] { border: 1px solid var(--line); border-radius: 8px; padding: 6px 8px; font: inherit; color: var(--text); background: var(--panel); }
.range-toolbar button { border: 1px solid var(--line); border-radius: 8px; background: var(--panel); padding: 6px 10px; font: inherit; color: var(--text); cursor: pointer; }
.range-toolbar button:hover { background: #f1f4f8; }
.range-toolbar .preset { color: var(--muted); }
.holdings-wrap { max-height: 420px; overflow: auto; border: 1px solid var(--line); border-radius: 10px; }
table.holdings { width: 100%; border-collapse: collapse; font-size: 13px; }
table.holdings th, table.holdings td { padding: 8px 10px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
table.holdings th { position: sticky; top: 0; background: #fbfcfd; z-index: 1; font-weight: 600; color: #344054; }
table.holdings th:nth-child(1), table.holdings td:nth-child(1) { text-align: right; width: 48px; color: var(--muted); }
table.holdings th:nth-child(2), table.holdings td:nth-child(2) { text-align: left; }
table.holdings th:nth-child(3), table.holdings td:nth-child(3) { text-align: left; }
table.holdings tbody tr:hover { background: #f8fafc; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 16px 0 8px; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px; }
.card .label { color: var(--muted); font-size: 12px; margin-bottom: 4px; }
.card .value { font-size: 20px; font-weight: 650; letter-spacing: .2px; }
.card .sub { color: var(--muted); font-size: 12px; margin-top: 2px; }
.panel-body { padding: 16px 18px; }
.kv { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 8px 20px; font-size: 13px; }
.kv div { color: var(--muted); }
.kv b { color: var(--text); font-weight: 600; }
.chart { margin: 16px 0; background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 6px 8px 2px; }
.toolbar { display: flex; align-items: center; gap: 12px; margin: 14px 0 2px; flex-wrap: wrap; }
.switch { display: inline-flex; align-items: center; gap: 8px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 8px 12px; cursor: pointer; font-size: 13px; user-select: none; }
.switch input { width: 16px; height: 16px; accent-color: #175cd3; }
.note { color: var(--muted); font-size: 12.5px; margin: 8px 0 0; }
footer { margin-top: 34px; color: var(--muted); font-size: 12px; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 999px; background: #eef2f6; color: #475467; font-size: 12px; margin-left: 8px; }
a { color: #175cd3; }
/* 手机 / 窄屏（Android App 的 WebView 也是 360–420px 宽） */
@media (max-width: 720px) {
  body { padding: 14px 10px 40px; font-size: 13.5px; }
  h1 { font-size: 21px; }
  h2 { font-size: 16px; margin: 20px 0 10px; }
  header.page { margin-bottom: 14px; }
  .meta span { display: inline-block; white-space: normal; margin-right: 10px; }
  .panel-body { padding: 12px; }
  .cards { grid-template-columns: repeat(auto-fit, minmax(116px, 1fr)); gap: 8px; }
  .card { padding: 10px; }
  .card .value { font-size: 18px; }
  .chart { margin: 12px 0; padding: 2px 2px 0; border-radius: 10px; }
  /* 窄屏隐藏 Plotly 工具条（会压住标题）；图表仍支持触摸缩放/拖动 */
  .chart .modebar-container, .chart .modebar { display: none !important; }
  .chart .gtitle { font-size: 12.5px !important; }
  .kv { grid-template-columns: 1fr; }
  table.summary { min-width: 840px; }
  table.summary th, table.summary td { padding: 9px 10px; }
}
"""

_SYNC_JS = """
(function () {
  const toggle = document.getElementById('sync-x');
  let syncing = false;

  function charts() {
    return Array.from(document.querySelectorAll('.js-plotly-plot'));
  }

  function extractRange(event) {
    if (!event) return null;
    if (event['xaxis.autorange']) return 'autorange';
    if (Array.isArray(event['xaxis.range'])) return event['xaxis.range'];
    if (event['xaxis.range[0]'] !== undefined && event['xaxis.range[1]'] !== undefined) {
      return [event['xaxis.range[0]'], event['xaxis.range[1]']];
    }
    return null;
  }

  function applyRange(sourceEl, range) {
    if (!toggle || !toggle.checked || syncing) return;
    syncing = true;
    try {
      charts().forEach(function (el) {
        if (el === sourceEl || !el.data) return;
        if (range === 'autorange') {
          Plotly.relayout(el, {'xaxis.autorange': true});
        } else {
          Plotly.relayout(el, {'xaxis.range': range});
        }
      });
    } finally {
      // 给 Plotly 的异步 relayout 事件留出一个 tick，避免联动事件级联。
      window.setTimeout(function () { syncing = false; }, 30);
    }
  }

  window.addEventListener('load', function () {
    charts().forEach(function (el) {
      if (!el || typeof el.on !== 'function') return;
      el.on('plotly_relayout', function (event) {
        const range = extractRange(event);
        if (range) applyRange(el, range);
      });
    });
  });
})();
"""

_PERF_JS = """
(function () {
  const el = document.getElementById('chart-perf');
  if (!el || !el.data || !el.data.length) return;
  const trace = el.data[0];
  const closes = (trace.customdata || []).map(Number);
  const xs = (trace.x || []).map(function (v) { return String(v).slice(0, 10); });
  if (!closes.length || closes.length !== xs.length) return;

  function rebase(rangeStart, rangeEnd) {
    if (!rangeStart) return;
    const start = String(rangeStart).slice(0, 10);
    let idx = xs.findIndex(function (d) { return d >= start; });
    if (idx < 0) idx = xs.length - 1;
    let endIdx = xs.length - 1;
    if (rangeEnd) {
      const end = String(rangeEnd).slice(0, 10);
      for (let i = xs.length - 1; i >= 0; i--) {
        if (xs[i] <= end) { endIdx = i; break; }
      }
    }
    if (endIdx < idx) endIdx = xs.length - 1;
    const base = closes[idx];
    if (!base || !isFinite(base)) return;
    const ys = closes.map(function (c) { return (c / base - 1) * 100; });
    Plotly.restyle(el, {'y': [ys]});
    const visible = ys.slice(idx, endIdx + 1);
    const ymin = Math.min.apply(null, visible);
    const ymax = Math.max.apply(null, visible);
    const pad = Math.max((ymax - ymin) * 0.08, 0.5);
    const latest = ys[ys.length - 1];
    const sign = latest >= 0 ? '+' : '';
    Plotly.relayout(el, {
      'title.text': '业绩走势（起点 ' + xs[idx] + ' = 0%，最新 ' + sign + latest.toFixed(2) + '%）',
      'yaxis.range': [ymin - pad, ymax + pad]
    });
  }

  function rangeFromEvent(event) {
    if (!event) return null;
    if (event['xaxis.autorange']) return [xs[0], xs[xs.length - 1]];
    if (Array.isArray(event['xaxis.range'])) return event['xaxis.range'];
    if (event['xaxis.range[0]'] !== undefined) {
      return [event['xaxis.range[0]'], event['xaxis.range[1]']];
    }
    return null;
  }

  el.on('plotly_relayout', function (event) {
    const range = rangeFromEvent(event);
    if (range) rebase(range[0], range[1]);
  });
})();
"""

_RANGE_JS = """
(function () {
  const startEl = document.getElementById('range-start');
  const endEl = document.getElementById('range-end');
  const bar = document.getElementById('range-bar');
  if (!startEl || !endEl || !bar) return;
  const min = bar.dataset.min;
  const max = bar.dataset.max;
  const defaultStart = bar.dataset.defaultStart;
  const defaultEnd = bar.dataset.defaultEnd;

  function charts() {
    return Array.from(document.querySelectorAll('.js-plotly-plot'));
  }

  function applyRange(start, end) {
    if (!start || !end) return;
    if (start > end) { const tmp = start; start = end; end = tmp; }
    startEl.value = start;
    endEl.value = end;
    charts().forEach(function (el) {
      if (el && typeof Plotly !== 'undefined') {
        Plotly.relayout(el, {'xaxis.range': [start, end]});
      }
    });
  }

  function formatDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return y + '-' + m + '-' + day;
  }

  function shiftYears(years) {
    const d = new Date(max + 'T00:00:00');
    d.setFullYear(d.getFullYear() - years);
    let value = formatDate(d);
    if (value < min) value = min;
    applyRange(value, max);
  }

  document.getElementById('range-apply').addEventListener('click', function () {
    applyRange(startEl.value, endEl.value);
  });
  document.getElementById('range-reset').addEventListener('click', function () {
    applyRange(defaultStart, defaultEnd);
  });
  bar.querySelectorAll('[data-range]').forEach(function (button) {
    button.addEventListener('click', function () {
      const value = button.dataset.range;
      if (value === 'all') applyRange(min, max);
      else shiftYears(parseInt(value, 10));
    });
  });
  [startEl, endEl].forEach(function (el) {
    el.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') applyRange(startEl.value, endEl.value);
    });
  });
})();
"""

_SORT_JS = """
(function () {
  const table = document.getElementById('summary-table');
  if (!table) return;
  const headers = table.querySelectorAll('thead th');
  const tbody = table.querySelector('tbody');
  headers.forEach(function (th, index) {
    let dir = 1;
    th.addEventListener('click', function () {
      const type = th.dataset.type || 'text';
      const rows = Array.from(tbody.querySelectorAll('tr'));
      dir = th.dataset.dir === 'asc' ? -1 : 1;
      headers.forEach(function (h) { h.dataset.dir = ''; h.classList.remove('sorted'); });
      th.dataset.dir = dir === 1 ? 'asc' : 'desc';
      th.classList.add('sorted');
      rows.sort(function (a, b) {
        const ca = a.children[index];
        const cb = b.children[index];
        const va = (ca.dataset.sort && ca.dataset.sort !== '') ? ca.dataset.sort : ca.innerText.trim();
        const vb = (cb.dataset.sort && cb.dataset.sort !== '') ? cb.dataset.sort : cb.innerText.trim();
        const emptyA = va === '' || va === '—' || va === '-';
        const emptyB = vb === '' || vb === '—' || vb === '-';
        if (emptyA && emptyB) return 0;
        if (emptyA) return 1;
        if (emptyB) return -1;
        if (type === 'num') {
          const na = parseFloat(va), nb = parseFloat(vb);
          if (isNaN(na) && isNaN(nb)) return 0;
          if (isNaN(na)) return 1;
          if (isNaN(nb)) return -1;
          return (na - nb) * dir;
        }
        return String(va).localeCompare(String(vb), 'zh-CN') * dir;
      });
      rows.forEach(function (row) { tbody.appendChild(row); });
    });
  });
})();
"""


def _is_num(value: Any) -> bool:
    """判断值是否为有限数值。

    Args:
        value: 任意值。

    Returns:
        有限数值返回 True。
    """
    try:
        return bool(np.isfinite(float(value)))
    except (TypeError, ValueError):
        return False


def _fmt(value: Any, digits: int = 2, suffix: str = "") -> str:
    """格式化数值。

    Args:
        value: 数值。
        digits: 小数位。
        suffix: 后缀（如 %、pp）。

    Returns:
        格式化字符串；缺失时返回“—”。
    """
    if not _is_num(value):
        return "—"
    return f"{float(value):,.{digits}f}{suffix}"


def _fmt_recovery(value: Any) -> str:
    """格式化回撤修复状态。

    Args:
        value: drawdown_recovery 字典。

    Returns:
        如“已修复（20日）”“修复中（35日）”；缺失时“—”。
    """
    if not isinstance(value, Mapping):
        return "—"
    status = str(value.get("status", "—"))
    days = value.get("recovery_days")
    if status in {"已修复", "修复中"} and days is not None:
        return f"{status}（{int(days)}日）"
    return status


def _sort_attr(value: Any) -> str:
    """生成排序用的 data-sort 属性。

    Args:
        value: 数值。

    Returns:
        HTML 属性字符串（空值返回 data-sort=""）。
    """
    if not _is_num(value):
        return 'data-sort=""'
    return f'data-sort="{float(value)}"'


def _tone(label: str) -> str:
    """把结论标签映射为 CSS 色调节奏。

    Args:
        label: 结论文字。

    Returns:
        good/mild/neutral/warn/bad/na 之一。
    """
    if label in {"低估", "显著低估"}:
        return "good"
    if label == "偏低":
        return "mild"
    if label == "合理":
        return "neutral"
    if label == "偏高":
        return "warn"
    if label == "高估":
        return "bad"
    return "na"


def _date_text(value: Any) -> str:
    """把日期格式化为 YYYY-MM-DD。

    Args:
        value: 日期/时间戳。

    Returns:
        日期字符串；缺失时返回“—”。
    """
    if value is None:
        return "—"
    try:
        return pd.Timestamp(value).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return "—"


def _warnings_block(analyses: Sequence[IndexAnalysis]) -> str:
    """生成数据提示折叠块。

    Args:
        analyses: 分析结果列表。

    Returns:
        HTML 字符串；没有提示时返回空字符串。
    """
    groups: dict[str, list[str]] = {}
    for analysis in analyses:
        for warning in analysis.warnings:
            groups.setdefault(warning, []).append(analysis.index.name)
    if not groups:
        return ""
    items: list[str] = []
    for warning, names in groups.items():
        if len(names) >= 2:
            items.append(f"<li><b>{len(names)} 个指数</b>：{html.escape(warning)}</li>")
        else:
            items.append(f"<li><b>{html.escape(names[0])}</b>：{html.escape(warning)}</li>")
    return (
        '<details class="alert"><summary>数据提示（'
        + str(len(items))
        + "）</summary><ul>"
        + "".join(items)
        + "</ul></details>"
    )


def _summary_row(
    analysis: IndexAnalysis,
    settings: Settings,
    method: str,
) -> str:
    """生成汇总表一行。

    Args:
        analysis: 单指数分析。
        settings: 全局配置。
        method: 结论方法。

    Returns:
        HTML tr。
    """
    latest = analysis.latest
    if analysis.index.asset_class == "bond":
        conclusion = latest.get("conclusion") or "数据不足"
        yield_value = latest.get("bond_yield_pct")
        yield_pctl = latest.get("yield_pctl_preferred")
        return f"""
<tr class="tone-{_tone(conclusion)}" onclick="location.href='detail_{html.escape(analysis.index.id)}.html'">
  <td class="name" data-sort="{html.escape(analysis.index.name)}" title="{html.escape(analysis.index.name)}">{html.escape(analysis.index.name)}</td>
  <td class="conclusion">{html.escape(conclusion)}</td>
  <td {_sort_attr(yield_value)}>{_fmt(yield_value, 2, '%')}</td>
  <td {_sort_attr(yield_pctl)}>{_fmt(yield_pctl, 0, '%')}</td>
  <td {_sort_attr(None)}>—</td>
  <td class="temperature">{_fmt(None, 0)}</td>
  <td>{_fmt(None, 0)}</td>
</tr>"""
    if analysis.index.asset_class == "etf":
        conclusion = latest.get("conclusion") or "数据不足"
        return f"""
<tr class="tone-{_tone(conclusion)}" onclick="location.href='detail_{html.escape(analysis.index.id)}.html'">
  <td class="name" data-sort="{html.escape(analysis.index.name)}" title="{html.escape(analysis.index.name)}">{html.escape(analysis.index.name)}</td>
  <td class="conclusion">{html.escape(conclusion)}</td>
  <td {_sort_attr(latest.get('dy_pct'))}>{_fmt(latest.get('dy_pct'), 2, '%')}</td>
  <td {_sort_attr(latest.get('pe_ttm'))}>{_fmt(latest.get('pe_ttm'), 2)}</td>
  <td {_sort_attr(latest.get('pb'))}>{_fmt(latest.get('pb'), 2)}</td>
  <td class="temperature" {_sort_attr(latest.get('market_heat'))}>{_fmt(latest.get('market_heat'), 0)}</td>
  <td {_sort_attr(latest.get('panic_score'))}>{_fmt(latest.get('panic_score'), 0)}</td>
</tr>"""
    conclusion = conclusion_for(method, latest, settings)
    tone = _tone(conclusion)
    return f"""
<tr class="tone-{tone}" onclick="location.href='detail_{html.escape(analysis.index.id)}.html'">
  <td class="name" data-sort="{html.escape(analysis.index.name)}" title="{html.escape(analysis.index.name)}">{html.escape(analysis.index.name)}</td>
  <td class="conclusion" {_sort_attr(conclusion if not _is_num(conclusion) else None)}>{html.escape(conclusion)}</td>
  <td {_sort_attr(latest.get('dy_pct'))}>{_fmt(latest.get('dy_pct'), 2, '%')}</td>
  <td {_sort_attr(latest.get('pe_pctl_10y'))}>{_fmt(latest.get('pe_pctl_10y'), 0, '%')}</td>
  <td {_sort_attr(latest.get('pb_pctl_10y'))}>{_fmt(latest.get('pb_pctl_10y'), 0, '%')}</td>
  <td class="temperature" {_sort_attr(latest.get('market_heat'))}>{_fmt(latest.get('market_heat'), 0)}</td>
  <td {_sort_attr(latest.get('panic_score'))}>{_fmt(latest.get('panic_score'), 0)}</td>
</tr>"""


def _summary_html(
    analyses: Sequence[IndexAnalysis],
    settings: Settings,
    method: str,
) -> str:
    """生成汇总页 HTML。

    Args:
        analyses: 分析结果列表。
        settings: 全局配置。
        method: 结论方法。

    Returns:
        完整 HTML 字符串。
    """
    date_values = [a.latest.get("date") for a in analyses if a.latest.get("date") is not None]
    latest_date = _date_text(max(pd.Timestamp(v) for v in date_values)) if date_values else "—"
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    rows = "".join(_summary_row(a, settings, method) for a in analyses)
    if not rows:
        rows = '<tr><td colspan="7" class="empty">暂无数据，请先运行 indexval fetch</td></tr>'
    legend = (
        '<div class="legend">颜色：'
        '<i style="background:var(--good)"></i>低估 '
        '<i style="background:var(--mild-good)"></i>偏低 '
        '<i style="background:var(--neutral)"></i>合理 '
        '<i style="background:var(--warn)"></i>偏高 '
        '<i style="background:var(--bad)"></i>高估。'
        "结论文字颜色按所选用方法；估值温度数字颜色按温度分档。点击表头排序，点击行进入详情。"
        " ETF 行（SPYD/SDY/NOBL/SCHD/DVY）：股息/收益率为当前股息率，PE/收益率分位与 PB分位列显示发行商当前 PE/PB 快照（无历史序列，故无分位）；结论基于自算 TTM 股息率的历史分位（分位越高越便宜）。</div>"
    )
    bond_values = [
        float(a.latest["bond_yield_pct"])
        for a in analyses
        if _is_num(a.latest.get("bond_yield_pct")) and float(a.latest["bond_yield_pct"]) < 3.0
    ]
    rate_alert = ""
    if bond_values:
        rate_alert = (
            '<div class="alert"><b>低利率提示</b>：当前基准利率约 '
            f"{sum(bond_values) / len(bond_values):.2f}%。格雷厄姆合理 PE = "
            "(8.5 + 2g) × 4.4 / Y 对利率高度敏感，低利率会系统性抬高合理 PE，"
            "使绝对安全边际偏乐观。可在 settings.yaml 将 graham.conclusion_mode "
            "改为 percentile，或参考“综合结论”列（综合温度，含股息率/ERP 分项）。</div>"
        )
    headers = [
        ("名称", "text"),
        ("结论", "text"),
        ("股息/收益率", "num"),
        ("PE/收益率分位", "num"),
        ("PB分位", "num"),
        ("市场温度", "num"),
        ("恐慌度", "num"),
    ]
    header_html = "".join(
        f'<th data-type="{kind}">{html.escape(label)}</th>' for label, kind in headers
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(settings.report.title)}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
  <header class="page">
    <h1>{html.escape(settings.report.title)}</h1>
    <div class="meta">
      <span>数据日期：{latest_date}</span>
      <span>生成时间：{generated}</span>
      <span>结论方法：{html.escape(METHOD_LABELS.get(method, method))}</span>
      <span>指数数量：{len(analyses)}</span>
    </div>
  </header>
  {legend}
  {rate_alert}
  {_warnings_block(analyses)}
  <div class="panel table-wrap">
    <table class="summary" id="summary-table">
      <thead><tr>{header_html}</tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </div>
  <p class="note">表格只保留结论、股息率、PE分位、PB分位、市场温度与恐慌度；盈利收益率、PE 分位、ERP、格雷厄姆边际、ROE、波动、回撤、基金代码等请点进详情页查看。市场温度 1–100 越高表示近期成交越活跃；恐慌度 1–100 越高表示下跌日成交占比越大；估值温度在详情页单独展示。</p>
  <footer>indexval · 数据来源：中证指数、蛋卷、国证、Nasdaq、恒生指数公司、东方财富 · 本页仅为个人研究工具输出，不构成投资建议。 · <a href="indexval.apk">安卓 App 下载</a></footer>
</div>
<script>{_SORT_JS}</script>
</body>
</html>"""


def _metric_cards(analysis: IndexAnalysis, settings: Settings, method: str) -> str:
    """生成详情页顶部指标卡。

    Args:
        analysis: 单指数分析。
        settings: 全局配置。
        method: 结论方法。

    Returns:
        HTML 字符串。
    """
    latest = analysis.latest
    conclusion = conclusion_for(method, latest, settings)
    composite_conclusion = conclusion_for("composite", latest, settings)
    erp_suffix = " pp" if settings.valuation.erp_mode == "difference" else "×"
    pb_sub = "蛋卷周频（向后取值）" if latest.get("pb") is not None else "暂无数据"
    if latest.get("roe_pct") is None:
        roe_sub = "暂无数据"
    elif analysis.index.market in {"US", "HK"}:
        roe_sub = "蛋卷 PB/PE 推导，口径可能与官方不同"
    else:
        roe_sub = "蛋卷周频（向后取值）"
    dy_sub = "官方/蛋卷当前值" if latest.get("dy_pct") is not None else "暂无数据"
    panic_sub = (
        "1–100，下跌日成交额占比"
        if latest.get("panic_score") is not None
        else "历史不足"
    )
    heat_sub = (
        f"1–100，{latest.get('sentiment_basis') or '成交'}活跃度分位"
        if latest.get("market_heat") is not None
        else "历史不足"
    )
    cards = [
        ("PE-TTM", _fmt(latest.get("pe_ttm"), 2), "滚动市盈率"),
        ("盈利收益率", _fmt(latest.get("earnings_yield_pct"), 2, "%"), "1 / PE"),
        ("PB", _fmt(latest.get("pb"), 2), pb_sub),
        ("股息率", _fmt(latest.get("dy_pct"), 2, "%"), dy_sub),
        ("股息率分位", _fmt(latest.get("dy_pctl_10y"), 0, "%"), "全收益/价格指数推导"),
        ("ROE", _fmt(latest.get("roe_pct"), 2, "%"), roe_sub),
        ("PE 10Y 分位", _fmt(latest.get("pe_pctl_10y"), 0, "%"), "越高越贵"),
        ("ERP", _fmt(latest.get("erp"), 2, erp_suffix), "盈利收益率 − 10Y国债"),
        ("格雷厄姆边际", _fmt(latest.get("graham_margin_pct"), 1, "%"), "合理PE / 当前PE − 1"),
        ("估值温度", _fmt(latest.get("temperature"), 0), "0–100，越高越贵"),
        ("市场温度", _fmt(latest.get("market_heat"), 0), heat_sub),
        ("恐慌度", _fmt(latest.get("panic_score"), 0), panic_sub),
        ("结论", html.escape(conclusion), METHOD_LABELS.get(method, method)),
        ("综合结论", html.escape(composite_conclusion), "综合温度分档"),
        (
            f"近{settings.risk.window_years}年波动",
            _fmt(latest.get("vol_window_pct"), 1, "%"),
            "年化，仅风险参考",
        ),
        (
            f"近{settings.risk.window_years}年最大回撤",
            _fmt(latest.get("max_drawdown_window_pct"), 1, "%"),
            f"相对近{settings.risk.window_years}年滚动高点",
        ),
        (
            f"近{3 if settings.risk.window_years == 1 else 1}年最大回撤",
            _fmt(
                latest.get(
                    f"max_drawdown_{3 if settings.risk.window_years == 1 else 1}y_pct"
                ),
                1,
                "%",
            ),
            "另一窗口对照",
        ),
        (
            "回撤修复",
            _fmt_recovery(latest.get("drawdown_recovery")),
            f"近{settings.risk.window_years}年最大回撤",
        ),
    ]
    if latest.get("sector_fair_pe") is not None:
        coverage = latest.get("sector_fair_pe_effective_coverage")
        sub = (
            f"按行业权重合成，覆盖率 {coverage * 100:.0f}%"
            if coverage is not None
            else "按行业权重合成（Gordon 模型）"
        )
        cards.insert(
            9,
            ("行业合理PE", _fmt(latest.get("sector_fair_pe"), 1), sub),
        )
    return "".join(
        f'<div class="card"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{value}</div><div class="sub">{html.escape(sub)}</div></div>'
        for label, value, sub in cards
    )


def _industry_block(analysis: IndexAnalysis) -> str:
    """生成详情页行业占比表（含行业合理 PE，如果可用）。

    Args:
        analysis: 单指数分析（holdings 可空）。

    Returns:
        HTML 字符串。
    """
    holdings = analysis.holdings
    if holdings is None or holdings.empty or "industry" not in holdings.columns:
        return ""
    frame = holdings.copy()
    industry_col = frame["industry"].where(frame["industry"].notna())
    frame["industry"] = industry_col.astype(str).str.strip().replace(
        {"": None, "nan": None, "None": None}
    )
    frame["weight"] = pd.to_numeric(frame["weight"], errors="coerce")
    frame = frame.dropna(subset=["industry", "weight"])
    if frame.empty:
        return ""
    grouped = frame.groupby("industry")["weight"].sum().sort_values(ascending=False)
    total = grouped.sum()
    sector_rows = {
        str(row.get("label")): row
        for row in (analysis.latest.get("sector_fair_pe_rows") or [])
    }
    has_fair_pe = bool(sector_rows)
    note_parts = [
        "按成分股权重聚合；行业分类来自各数据源（A 股为东方财富行业、创业板为国证行业、恒生科技为 HSI 行业分类、美股为 Nasdaq ICB 行业）",
        f"合计：{_fmt(total, 2, '%')}",
    ]
    if has_fair_pe:
        updated = analysis.latest.get("sector_metrics_updated_at")
        note_parts.append(
            f"行业合理 PE = (1+g)/(r−g)：r 为 Damodaran 行业股权成本、g 为行业基本面增速"
            f"（数据更新于 {updated or '—'}，多行业映射取均值；未映射/缺数据行业不计入）"
        )
    head = "<tr><th>#</th><th>行业</th><th>权重</th>"
    if has_fair_pe:
        head += "<th>合理PE</th><th>股权成本r</th><th>增速g</th>"
    head += "</tr>"
    rows = ""
    for rank, (industry, weight) in enumerate(grouped.items(), start=1):
        row = sector_rows.get(str(industry))
        cells = (
            f"<td>{rank}</td><td>{html.escape(str(industry))}</td>"
            f"<td {_sort_attr(weight)}>{_fmt(weight, 2, '%')}</td>"
        )
        if has_fair_pe:
            if row and row.get("fair_pe") is not None:
                cells += (
                    f"<td {_sort_attr(row['fair_pe'])}>{_fmt(row['fair_pe'], 1)}</td>"
                    f"<td>{_fmt(row.get('cost_of_equity_pct'), 1, '%')}</td>"
                    f"<td>{_fmt(row.get('growth_pct'), 1, '%')}</td>"
                )
            else:
                status = {
                    "未映射": "未映射",
                    "缺行业数据": "缺行业数据",
                    "计算无效": "计算无效",
                }.get((row or {}).get("status"), "—")
                cells += f'<td class="note">—</td><td class="note" colspan="2">{status}</td>'
        rows += f"<tr>{cells}</tr>"
    return f"""
<h2>行业占比</h2>
<div class="panel panel-body">
  <p class="note">{'；'.join(note_parts)}。</p>
  <div class="holdings-wrap">
    <table class="holdings">
      <thead>{head}</thead>
      <tbody>{rows}</tbody>
    </table>
  </div>
</div>
"""


def _holdings_block(analysis: IndexAnalysis) -> str:
    """生成详情页持仓权重表。

    Args:
        analysis: 单指数分析（holdings 可空）。

    Returns:
        HTML 字符串。
    """
    holdings = analysis.holdings
    if holdings is None or holdings.empty:
        return (
            '<h2>持仓权重</h2>'
            '<div class="panel panel-body note">暂无持仓数据；运行 '
            '<code>python -m indexval.cli fetch</code> 抓取。</div>'
        )

    frame = holdings.copy()
    frame["weight"] = pd.to_numeric(frame["weight"], errors="coerce")
    frame = frame.sort_values("weight", ascending=False, na_position="last")
    if frame.empty:
        return (
            '<h2>持仓权重</h2>'
            '<div class="panel panel-body note">暂无有效持仓权重。</div>'
        )

    source_labels = {
        "csindex": "中证指数",
        "cni": "国证指数（权重仅前十大公开）",
        "qqq": "Invesco QQQ",
        "ssga": "SPDR SPY",
        "hsi": "恒生指数公司",
    }
    source = str(frame["source"].iloc[0]) if "source" in frame.columns else ""
    source_label = source_labels.get(source, source or "—")
    as_of = _date_text(frame["as_of"].iloc[0]) if "as_of" in frame.columns else "—"
    total = frame["weight"].sum(min_count=1)
    weighted = int(frame["weight"].notna().sum())
    rows = "".join(
        f"<tr><td>{rank}</td><td>{html.escape(str(row.get('stock_code', '')))}</td>"
        f"<td>{html.escape(str(row.get('stock_name', '')))}</td>"
        f"<td>{_fmt(row.get('weight'), 2, '%')}</td></tr>"
        for rank, (_, row) in enumerate(frame.iterrows(), start=1)
    )
    total_note = (
        f"共 {len(frame)} 只（{weighted} 只有公开权重）；"
        f"有权重合计：{_fmt(total, 2, '%')}；来源：{html.escape(source_label)}。"
    )
    return f"""
<h2>持仓权重</h2>
<div class="panel panel-body">
  <p class="note">数据日期：{as_of}；{total_note}</p>
  <div class="holdings-wrap">
    <table class="holdings">
      <thead><tr><th>#</th><th>代码</th><th>名称</th><th>权重</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </div>
</div>
"""


def _add_line(
    fig: go.Figure,
    x: pd.Series,
    y: pd.Series | None,
    name: str,
    color: str,
    width: float = 2.0,
    dash: str = "solid",
    secondary_y: bool = False,
) -> None:
    """向 Plotly 图添加一条线（自动跳过全缺失序列）。

    Args:
        fig: Plotly Figure。
        x: x 轴序列。
        y: y 轴序列；None 或全缺失时跳过。
        name: 图例名称。
        color: 线色。
        width: 线宽。
        dash: 线型。
        secondary_y: 是否使用右侧 y 轴。

    Returns:
        None
    """
    if y is None:
        return
    values = pd.to_numeric(y, errors="coerce")
    if values.notna().sum() == 0:
        return
    trace = go.Scatter(
        x=x,
        y=values,
        name=name,
        mode="lines",
        line=dict(color=color, width=width, dash=dash),
        connectgaps=False,
    )
    if secondary_y:
        fig.add_trace(trace, secondary_y=True)
    else:
        fig.add_trace(trace)


def _add_band_fill(
    fig: go.Figure,
    x: pd.Series,
    lower: pd.Series | None,
    upper: pd.Series | None,
    label: str,
    color: str = "rgba(152,162,179,0.14)",
) -> None:
    """在图上添加 20–80 分位区间阴影。

    Args:
        fig: Plotly Figure。
        x: x 轴序列。
        lower: 下界（20 分位）。
        upper: 上界（80 分位）。
        label: 图例名称。
        color: 填充色。

    Returns:
        None
    """
    if lower is None or upper is None:
        return
    low = pd.to_numeric(lower, errors="coerce")
    high = pd.to_numeric(upper, errors="coerce")
    if low.notna().sum() == 0 or high.notna().sum() == 0:
        return
    fig.add_trace(
        go.Scatter(
            x=x,
            y=high,
            mode="lines",
            line=dict(width=0),
            hoverinfo="skip",
            showlegend=False,
            name=f"{label}上界",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=x,
            y=low,
            mode="lines",
            line=dict(width=0),
            fill="tonexty",
            fillcolor=color,
            hoverinfo="skip",
            name=label,
        )
    )


def _chart_layout(title: str, settings: Settings, history: pd.DataFrame) -> dict[str, Any]:
    """生成图表通用布局。

    Args:
        title: 图标题。
        settings: 全局配置。
        history: 历史数据（用于确定默认 x 范围）。

    Returns:
        Plotly layout 字典。
    """
    layout: dict[str, Any] = {
        "title": {"text": title, "x": 0.02, "font": {"size": 15}},
        "template": "plotly_white",
        "hovermode": "x unified",
        "height": 380,
        # 顶部留足空间给标题；图例放在绘图区顶部内侧，窄屏换行时向
        # 图内延展，不会与标题重叠。
        "margin": {"l": 55, "r": 55, "t": 110, "b": 40},
        "legend": {
            "orientation": "h",
            "y": 1.0,
            "x": 0.0,
            "xanchor": "left",
            "yanchor": "top",
            "bgcolor": "rgba(255,255,255,0.75)",
            "font": {"size": 11},
        },
        "xaxis": {"rangeslider": {"visible": True}, "type": "date"},
    }
    if not history.empty:
        end = pd.Timestamp(history["date"].max())
        start = end - pd.DateOffset(years=settings.report.default_window_years)
        layout["xaxis"]["range"] = [start, end]
    return layout


def _empty_figure(title: str) -> go.Figure:
    """生成“暂无数据”占位图。

    Args:
        title: 图标题。

    Returns:
        Plotly Figure。
    """
    fig = go.Figure()
    fig.update_layout(
        title={"text": title, "x": 0.02},
        template="plotly_white",
        height=260,
        annotations=[
            {
                "text": "暂无足够数据",
                "xref": "paper",
                "yref": "paper",
                "x": 0.5,
                "y": 0.5,
                "showarrow": False,
                "font": {"color": "#98a2b3"},
            }
        ],
    )
    return fig


def _build_perf_figure(history: pd.DataFrame, settings: Settings) -> go.Figure:
    """生成业绩走势图：以当前区间起点为 0% 的累计收益率。

    初始基准取默认时间窗口起点（与其它图表的默认 X 轴范围一致）；
    页面脚本会在用户改变 X 轴范围（时间范围按钮、日期输入、拖动缩放）时
    用 trace.customdata 中的收盘价重新计算基准。

    Args:
        history: 历史表，需含 date、close。
        settings: 全局配置。

    Returns:
        Plotly Figure。
    """
    fig = go.Figure()
    if history is None or history.empty or "close" not in history.columns:
        return fig
    perf = history[["date", "close"]].copy()
    perf["date"] = pd.to_datetime(perf["date"], errors="coerce")
    perf["close"] = pd.to_numeric(perf["close"], errors="coerce")
    perf = perf.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
    if perf.empty:
        return fig
    end = perf["date"].max()
    start = end - pd.DateOffset(years=settings.report.default_window_years)
    after = perf[perf["date"] >= start]
    base_idx = int(after.index[0]) if not after.empty else 0
    base_close = float(perf.loc[base_idx, "close"])
    if base_close <= 0:
        return fig
    y = (perf["close"] / base_close - 1.0) * 100.0
    fig.add_trace(
        go.Scatter(
            x=perf["date"],
            y=y,
            name="区间累计收益率",
            mode="lines",
            line=dict(color="#175cd3", width=2.2),
            customdata=perf["close"].round(4).tolist(),
        )
    )
    fig.add_hline(y=0, line_dash="dot", line_color="#c0c5cc")
    base_date = perf.loc[base_idx, "date"].strftime("%Y-%m-%d")
    latest_y = float(y.iloc[-1])
    layout = _chart_layout(
        f"业绩走势（起点 {base_date} = 0%，最新 {latest_y:+.2f}%）",
        settings,
        history,
    )
    visible = y[perf["date"] >= start]
    if visible.empty:
        visible = y
    y_min, y_max = float(visible.min()), float(visible.max())
    pad = max((y_max - y_min) * 0.08, 0.5)
    layout["yaxis"] = {
        "ticksuffix": "%",
        "title": {"text": "累计收益率"},
        "range": [y_min - pad, y_max + pad],
    }
    fig.update_layout(**layout)
    return fig


def _build_charts(analysis: IndexAnalysis, settings: Settings) -> list[str]:
    """生成详情页的 Plotly 图表 HTML。

    Args:
        analysis: 单指数分析。
        settings: 全局配置。

    Returns:
        HTML div 字符串列表。
    """
    history = analysis.history
    if history.empty or history["pe_ttm"].notna().sum() == 0:
        figs = [
            _empty_figure("业绩走势（区间起点为 0% 的累计收益率）"),
            _empty_figure("PE-TTM 与历史分位带"),
            _empty_figure("股债性价比（ERP）"),
            _empty_figure("股息率（TTM，20日指数平滑）与历史分位带"),
            _empty_figure("格雷厄姆合理 PE 与安全边际"),
            _empty_figure("回撤（距历史高点）与年化波动率"),
        ]
        return [
            pio.to_html(
                fig,
                include_plotlyjs=False,
                full_html=False,
                config=PLOT_CONFIG,
                div_id=chart_id,
            )
            for fig, chart_id in zip(figs, CHART_IDS)
        ]

    x = history["date"]

    # 0) 业绩走势（区间起点为 0% 的累计收益率）
    fig_perf = _build_perf_figure(history, settings)

    # 1) PE 与 20/50/80 分位带
    fig_pe = make_subplots(specs=[[{"secondary_y": True}]])
    _add_band_fill(
        fig_pe,
        x,
        history.get("pe_band_p20"),
        history.get("pe_band_p80"),
        "PE 20–80 分位区间",
    )
    for column, name, dash, width in [
        ("pe_band_p20", "20 分位", "dot", 1.2),
        ("pe_band_p50", "50 分位", "dash", 1.2),
        ("pe_band_p80", "80 分位", "dot", 1.2),
    ]:
        if column in history:
            _add_line(fig_pe, x, history[column], name, "#98a2b3", width=width, dash=dash)
    _add_line(fig_pe, x, history["pe_ttm"], "PE-TTM", "#175cd3", width=2.2)
    _add_line(
        fig_pe,
        x,
        history.get("close"),
        "指数点位",
        "#f59e0b",
        width=1.4,
        secondary_y=True,
    )
    fig_pe.update_layout(**_chart_layout("PE-TTM、指数点位与历史分位带", settings, history))
    fig_pe.update_yaxes(title_text="PE", secondary_y=False)
    fig_pe.update_yaxes(title_text="指数点位", secondary_y=True)

    # 2) ERP 与分位带
    fig_erp = go.Figure()
    _add_band_fill(
        fig_erp,
        x,
        history.get("erp_band_p20"),
        history.get("erp_band_p80"),
        "ERP 20–80 分位区间",
    )
    for column, name, dash in [
        ("erp_band_p20", "20 分位", "dot"),
        ("erp_band_p50", "50 分位", "dash"),
        ("erp_band_p80", "80 分位", "dot"),
    ]:
        if column in history:
            _add_line(fig_erp, x, history[column], name, "#98a2b3", width=1.2, dash=dash)
    _add_line(fig_erp, x, history["erp"], "ERP", "#0f9d58", width=2.2)
    if settings.valuation.erp_mode == "difference":
        fig_erp.add_hline(y=0, line_dash="dot", line_color="#c0c5cc")
    fig_erp.update_layout(**_chart_layout("股债性价比（ERP）", settings, history))
    fig_erp.update_yaxes(title_text="百分点" if settings.valuation.erp_mode == "difference" else "倍数")

    # 3) 股息率（TTM）与分位带
    if "dividend_yield_display_pct" in history and history[
        "dividend_yield_display_pct"
    ].notna().sum() > 0:
        fig_dy = go.Figure()
        _add_band_fill(
            fig_dy,
            x,
            history.get("dy_band_p20"),
            history.get("dy_band_p80"),
            "股息率 20–80 分位区间",
        )
        for column, name, dash in [
            ("dy_band_p20", "20 分位", "dot"),
            ("dy_band_p50", "50 分位", "dash"),
            ("dy_band_p80", "80 分位", "dot"),
        ]:
            if column in history:
                _add_line(fig_dy, x, history[column], name, "#98a2b3", width=1.2, dash=dash)
        _add_line(
            fig_dy,
            x,
            history["dividend_yield_display_pct"],
            "股息率（TTM，20日指数平滑）",
            "#c62828",
            width=2.2,
        )
        fig_dy.update_layout(**_chart_layout("股息率（TTM，20日指数平滑）与历史分位带", settings, history))
        fig_dy.update_yaxes(title_text="股息率", ticksuffix="%")
    else:
        fig_dy = _empty_figure("股息率（TTM，20日指数平滑）与历史分位带")

    # 4) 格雷厄姆合理 PE 与安全边际
    fig_graham = make_subplots(specs=[[{"secondary_y": True}]])
    _add_line(fig_graham, x, history["pe_ttm"], "当前 PE", "#175cd3", width=2.2)
    _add_line(fig_graham, x, history["graham_fair_pe"], "格雷厄姆合理 PE", "#d93025", width=1.8, dash="dash")
    _add_line(
        fig_graham,
        x,
        history["graham_safety_margin"],
        "安全边际",
        "#7b1fa2",
        width=1.6,
        secondary_y=True,
    )
    fig_graham.update_layout(**_chart_layout("格雷厄姆合理 PE 与安全边际", settings, history))
    fig_graham.update_yaxes(title_text="PE", secondary_y=False)
    fig_graham.update_yaxes(title_text="安全边际", tickformat=".0%", secondary_y=True)

    # 5) 回撤与滚动波动率
    fig_risk = make_subplots(specs=[[{"secondary_y": True}]])
    if "drawdown" in history:
        fig_risk.add_trace(
            go.Scatter(
                x=x,
                y=history["drawdown"],
                name="回撤（当前距历史高点，≤0）",
                mode="lines",
                fill="tozeroy",
                line=dict(color="#d93025", width=1.2),
            ),
            secondary_y=False,
        )
    _add_line(
        fig_risk,
        x,
        history.get("rolling_volatility"),
        f"滚动年化波动率（{settings.risk.window_years}年窗口）",
        "#f59e0b",
        width=1.6,
        secondary_y=True,
    )
    fig_risk.update_layout(**_chart_layout(f"回撤（相对近{settings.risk.window_years}年滚动高点）与年化波动率", settings, history))
    fig_risk.update_yaxes(title_text=f"回撤（相对近{settings.risk.window_years}年高点，≤0）", tickformat=".0%", secondary_y=False)
    fig_risk.update_yaxes(title_text="年化波动率", ticksuffix="%", secondary_y=True)

    figs = [fig_perf, fig_pe, fig_erp, fig_dy, fig_graham, fig_risk]
    return [
        pio.to_html(
            fig,
            include_plotlyjs=False,
            full_html=False,
            config=PLOT_CONFIG,
            div_id=chart_id,
        )
        for fig, chart_id in zip(figs, CHART_IDS)
    ]


def _params_block(analysis: IndexAnalysis, settings: Settings, method: str) -> str:
    """生成参数与口径说明块。

    Args:
        analysis: 单指数分析。
        settings: 全局配置。
        method: 结论方法。

    Returns:
        HTML 字符串。
    """
    latest = analysis.latest
    graham = settings.graham
    if analysis.index.provider == "csindex":
        pe_ref_label = "官方静态 PE1/PE2"
        pe_ref_value = (
            f"{_fmt(latest.get('official_pe1'), 2)} / "
            f"{_fmt(latest.get('official_pe2'), 2)}（总股本 / 计算用股本）"
        )
    else:
        pe_ref_label = "蛋卷当前 PE"
        pe_ref_value = _fmt(latest.get("official_pe1"), 2)
    items = [
        ("结论方法", METHOD_LABELS.get(method, method)),
        ("PE 类型", settings.valuation.pe_type.upper()),
        ("ERP 口径", "盈利收益率 − 10Y 国债" if settings.valuation.erp_mode == "difference" else "盈利收益率 / 10Y 国债"),
        (
            "分位带算法",
            f"滚动 {settings.report.default_window_years:g} 年；20/50/80 分位；"
            f"当前 PE 分位={_fmt(latest.get('pe_pctl_10y'), 0, '%')}，"
            f"ERP 分位={_fmt(latest.get('erp_pctl_10y'), 0, '%')}",
        ),
        ("基准利率", analysis.index.benchmark_rate),
        ("格雷厄姆参数", f"({graham.base_pe} + {graham.growth_multiplier}×g) × {graham.bond_adjustment} / Y"),
        ("g 窗口/截断", f"{graham.growth_window_years:g} 年（至少 {graham.growth_min_years:g} 年），{graham.growth_min_pct:g}%–{graham.growth_max_pct:g}%"),
        ("Y 下限 / 合理PE上限", f"{graham.min_bond_yield_pct:g}% / {graham.max_fair_pe if graham.max_fair_pe is not None else '不设'}"),
        ("当前 g", _fmt(latest.get("growth_pct"), 2, "%")),
        ("格雷厄姆结论口径", "绝对安全边际" if graham.conclusion_mode == "absolute" else "安全边际历史分位"),
        ("当前基准利率", _fmt(latest.get("bond_yield_pct"), 3, "%")),
        ("PE-TTM（本项目）", _fmt(latest.get("pe_ttm"), 2)),
        (pe_ref_label, pe_ref_value),
        (
            "股息率（当前/自算）",
            f"{_fmt(latest.get('dy_pct'), 2, '%')} / "
            f"{_fmt(latest.get('dy_computed_display_pct'), 2, '%')}",
        ),
        ("股息率分位(10Y)", _fmt(latest.get("dy_pctl_10y"), 0, "%")),
        ("风险窗口", f"近 {settings.risk.window_years} 年（{settings.risk.window_years * 252} 个交易日）"),
        ("历史区间", f"{_date_text(analysis.history['date'].min() if not analysis.history.empty else None)} ~ {_date_text(analysis.history['date'].max() if not analysis.history.empty else None)}"),
        ("数据日期", _date_text(latest.get("date"))),
        ("官方估值日期", _date_text(latest.get("official_date"))),
    ]
    heat_parts = latest.get("market_heat_components") or {}
    if heat_parts:
        items.append(
            (
                "市场温度分项",
                f"近 {int(heat_parts.get('window_days', settings.sentiment.window_days))} 日"
                f"{latest.get('sentiment_basis') or '成交'}均值 "
                f"{_fmt(heat_parts.get('activity_mean'), 0)}；"
                f"历史分位 {_fmt(heat_parts.get('percentile'), 0, '%')}",
            )
        )
    panic_parts = latest.get("panic_components") or {}
    if panic_parts:
        items.append(
            (
                "恐慌度分项",
                f"上涨日成交 {_fmt(panic_parts.get('up_activity'), 0)}；"
                f"下跌日成交 {_fmt(panic_parts.get('down_activity'), 0)}；"
                f"下跌占比 {_fmt(panic_parts.get('sell_share'), 1, '%')}",
            )
        )
    recovery = latest.get("drawdown_recovery") or {}
    if isinstance(recovery, Mapping) and recovery.get("status"):
        recovery_text = (
            f"峰值 {_date_text(recovery.get('peak_date'))} → "
            f"低点 {_date_text(recovery.get('trough_date'))}，"
            f"最大回撤 {_fmt(recovery.get('max_drawdown_pct'), 1, '%')}，"
            f"{_fmt_recovery(recovery)}"
        )
        items.append(("最近一年回撤", recovery_text))
    if _is_num(latest.get("bond_yield_pct")) and float(latest["bond_yield_pct"]) < 3.0:
        items.append(
            (
                "低利率提示",
                "Y 低于 3%，合理 PE 对利率高度敏感，绝对安全边际请结合分位解读",
            )
        )
    if latest.get("sector_fair_pe") is not None:
        items.append(
            (
                "行业合理 PE",
                f"{_fmt(latest.get('sector_fair_pe'), 1)}（等效，Gordon 模型按行业权重合成；"
                f"覆盖率 {_fmt(latest.get('sector_fair_pe_effective_coverage'), 0, '%')}；"
                f"安全边际 {_fmt(latest.get('sector_margin_pct'), 1, '%')}）",
            )
        )
        if latest.get("sector_metrics_updated_at") is not None:
            items.append(
                ("行业数据更新", str(latest.get("sector_metrics_updated_at")) + "（Damodaran，NYU Stern）")
            )
    if latest.get("conclusion_basis") == "sector_fair_pe":
        items.append(("结论依据", "行业等效合理 PE 安全边际（覆盖率达标时替代格雷厄姆公式）"))
    return "".join(
        f"<div>{html.escape(label)}：<b>{html.escape(str(value))}</b></div>" for label, value in items
    )


def _components_block(analysis: IndexAnalysis) -> str:
    """生成综合温度分项表。

    Args:
        analysis: 单指数分析。

    Returns:
        HTML 字符串。
    """
    labels = {
        "pe_percentile": "PE 分位（原始方向）",
        "pb_percentile": "PB 分位（反向）",
        "dividend_yield_percentile": "股息率分位（反向）",
        "earnings_yield_percentile": "盈利收益率分位",
        "erp_percentile": "ERP 分位",
        "graham_margin_percentile": "格雷厄姆安全边际分位",
        "sector_neutral_percentile": "行业中性分位",
    }
    rows = []
    for key, value in analysis.components.items():
        rows.append(
            f"<tr><td>{html.escape(labels.get(key, key))}</td>"
            f"<td style='text-align:right'>{_fmt(value, 1)}</td></tr>"
        )
    if not rows:
        rows.append("<tr><td colspan='2'>暂无可用的分项数据</td></tr>")
    return (
        "<table style='width:100%;border-collapse:collapse'>"
        "<thead><tr><th style='text-align:left'>分项（越高越贵）</th>"
        "<th style='text-align:right'>值</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
        + f"<p class='note'>温度 = Σ(权重 × 分项) / Σ权重，缺失分项自动剔除并重新归一化；"
        f"当前权重覆盖率 {analysis.temperature_coverage * 100:.0f}%。"
        "PE 分位直接用原始分位；股息率/ERP/格雷厄姆边际分位取 100 − 分位，"
        "统一为“越高越贵”。行业修正分项需行业数据接入后才会出现。</p>"
    )


def _concept_notes(risk_years: int = 1) -> str:
    """生成详情页指标说明。

    Returns:
        HTML 字符串。
    """
    return """
<h2>指标说明</h2>
<div class="panel panel-body">
  <p><b>PE 与合理 PE</b>：当前 PE 是市场价格 / 过去 12 个月盈利；合理 PE 是格雷厄姆公式
  (8.5 + 2g) × 4.4 / Y 算出的“公平估值倍数”。当前 PE 低于合理 PE 时安全边际为正（偏低估），
  高于合理 PE 时安全边际为负（偏高估）。它是绝对估值口径，不代表短期涨跌。</p>
  <p><b>回撤</b>：当前点位 / 近 {risk_years} 年滚动最高点 − 1，永远 ≤ 0。0 表示处于近 {risk_years} 年新高，
  −20% 表示比近 {risk_years} 年最高点低 20%。图中的回撤面积不是“一直在下跌”，而是“当前离近 {risk_years} 年高点有多远”；
  最大回撤是窗口内的最大峰谷跌幅。回撤修复表示低点之后是否重新回到起点高点，未回到则为“修复中”。</p>
  <p><b>年化波动率</b>：近 {risk_years} 年日收益率标准差 × √252，衡量价格波动的剧烈程度，不是收益率。
  例如 20% 表示按近 {risk_years} 年日波动折算，价格典型波动幅度约 20%；数值越高，不确定性越大。
  它只作为风险参考，不进入估值温度。</p>
</div>
"""


def _external_refs_block(
    analysis: IndexAnalysis,
    external_refs: Mapping[str, Mapping[str, Any]] | None,
) -> str:
    """生成详情页外部估值参考块（目前仅标普500 的 FactSet 周报）。

    Args:
        analysis: 单指数分析。
        external_refs: 外部估值字典（name -> {label, value, as_of}），可为空。

    Returns:
        HTML 字符串；非标普500 或无数据时返回空串。
    """
    if analysis.index.id != "sp500" or not external_refs:
        return ""
    pe_ttm = analysis.latest.get("pe_ttm")
    growth_pct = analysis.latest.get("growth_pct")

    def value(name: str) -> str:
        item = external_refs.get(name)
        if not item or item.get("value") is None:
            return "—"
        return _fmt(item["value"], 2)

    as_of = ""
    for item in external_refs.values():
        if item.get("as_of") is not None:
            as_of = f"报告日期：{item['as_of']}（每周五更新）"
            break
    growth_rows = []
    for name, item in sorted(external_refs.items()):
        if name.startswith("sp500_earnings_growth_") and item.get("value") is not None:
            cy = name.rsplit("_", 1)[-1]
            rev = external_refs.get(f"sp500_revenue_growth_{cy}", {})
            growth_rows.append(
                f"<tr><td>{cy}</td>"
                f"<td {_sort_attr(item['value'])}>{_fmt(item['value'], 1, '%')}</td>"
                f"<td>{_fmt(rev.get('value'), 1, '%')}</td></tr>"
            )
    growth_table = ""
    if growth_rows:
        growth_table = (
            "<table class='holdings'><thead><tr><th>日历年</th><th>盈利增速</th>"
            f"<th>营收增速</th></tr></thead><tbody>{''.join(growth_rows)}</tbody></table>"
        )
    return f"""
<h2>外部参考 · 美股（FactSet 周报 + VIX）</h2>
<div class="panel panel-body">
  <p class="note">{as_of}；来源：
    <a href="https://advantage.factset.com/earnings-insight">FactSet Earnings Insight（免费周报）</a>、
    VIX 行情（新浪财经，CBOE 数据）。
    用于对照本项目口径（本项目 PE-TTM 来自蛋卷，与 FactSet 的 forward/trailing 口径不同，只作参考不作替代）。</p>
  <table class="holdings">
    <thead><tr><th>指标</th><th>外部</th><th>本项目对照</th></tr></thead>
    <tbody>
      <tr><td>标普500 未来12个月PE（forward）</td><td {_sort_attr(external_refs.get('sp500_forward_pe', {}).get('value'))}>{value('sp500_forward_pe')}</td><td rowspan="3">PE-TTM：{_fmt(pe_ttm, 2)}<br>PE 10Y分位：{_fmt(analysis.latest.get('pe_pctl_10y'), 0, '%')}</td></tr>
      <tr><td>· 5年均值</td><td>{value('sp500_forward_pe_5y_avg')}</td></tr>
      <tr><td>· 10年均值</td><td>{value('sp500_forward_pe_10y_avg')}</td></tr>
      <tr><td>标普500 过去12个月PE（trailing）</td><td {_sort_attr(external_refs.get('sp500_trailing_pe', {}).get('value'))}>{value('sp500_trailing_pe')}</td><td rowspan="3">Graham g：{_fmt(growth_pct, 1, '%')}<br>（近5年盈利CAGR，口径不同）</td></tr>
      <tr><td>· 5年均值</td><td>{value('sp500_trailing_pe_5y_avg')}</td></tr>
      <tr><td>· 10年均值</td><td>{value('sp500_trailing_pe_10y_avg')}</td></tr>
      <tr><td>下一日历年自下而上EPS预期</td><td>${value('sp500_bottom_up_eps_next_cy')}</td><td>隐含盈利 = 点位/PE</td></tr>
      <tr><td>VIX 恐慌指数（30天期权隐含波动率）</td><td {_sort_attr(external_refs.get('vix_close', {}).get('value'))}>{value('vix_close')}（日涨跌 {value('vix_change_pct')}%）</td><td rowspan="2">自算恐慌度：{_fmt(analysis.latest.get('panic_score'), 0)}<br>（近30日下跌日成交额占比，1–100，口径不同）</td></tr>
      <tr><td>· 参考区间</td><td>&lt;15 平静 / 20 中性 / &gt;30 恐慌</td></tr>
    </tbody>
  </table>
  {growth_table}
  <p class="note">说明：FactSet forward P/E 使用分析师未来12个月 EPS 一致预期；trailing 使用过去12个月实际 EPS。本项目 PE-TTM 为蛋卷滚动市盈率、g 为隐含盈利 CAGR，两者口径不同，差值不代表错误。VIX 是期权市场对标普500 未来 30 天年化波动的定价，衡量避险情绪；本项目恐慌度衡量卖出成交额占比，两者互补。</p>
</div>
"""


def _bond_detail_html(analysis: IndexAnalysis, settings: Settings) -> str:
    """生成债券指数详情页（估值口径为 10Y 收益率历史分位）。

    Args:
        analysis: 债券指数分析。
        settings: 全局配置。

    Returns:
        完整 HTML 字符串。
    """
    index = analysis.index
    latest = analysis.latest
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    risk_years = settings.risk.window_years
    cards = [
        ("最新点位", _fmt(latest.get("close"), 2), "中证官网收盘"),
        ("10Y 国债收益率", _fmt(latest.get("bond_yield_pct"), 2, "%"), "7-10 年国债的收益率代理"),
        ("收益率10Y分位", _fmt(latest.get("yield_pctl_10y"), 0, "%"), "越高=收益率越高=越便宜"),
        ("近1年收益", _fmt(latest.get("return_1y_pct"), 2, "%"), "价格指数收益（不含票息）"),
        (
            f"近{risk_years}年波动",
            _fmt(latest.get("vol_window_pct"), 1, "%"),
            "年化，风险参考",
        ),
        (
            f"近{risk_years}年最大回撤",
            _fmt(latest.get("max_drawdown_window_pct"), 1, "%"),
            f"相对近{risk_years}年滚动高点",
        ),
        (
            "回撤修复",
            _fmt_recovery(latest.get("drawdown_recovery")),
            f"近{risk_years}年最大回撤",
        ),
        ("结论", html.escape(latest.get("conclusion") or "数据不足"), "收益率分位口径"),
    ]
    cards_html = "".join(
        f'<div class="card"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{value}</div><div class="sub">{html.escape(sub)}</div></div>'
        for label, value, sub in cards
    )
    warnings_html = ""
    if analysis.warnings:
        warnings_html = (
            '<div class="alert"><b>数据提示</b><ul>'
            + "".join(f"<li>{html.escape(w)}</li>" for w in analysis.warnings)
            + "</ul></div>"
        )
    history = analysis.history
    x = pd.to_datetime(history["date"]) if not history.empty else pd.Series(dtype="datetime64[ns]")

    price_fig = go.Figure()
    _add_line(price_fig, x, history.get("close"), "指数点位", index.color or "#5E35B1")
    price_fig.update_layout(**_chart_layout(f"{index.name} 点位", settings, history))
    perf_fig = _build_perf_figure(history, settings)

    yield_fig = go.Figure()
    _add_line(yield_fig, x, history.get("bond_yield_pct"), "10Y 国债收益率(%)", "#5E35B1")
    _add_band_fill(
        yield_fig,
        x,
        history.get("yield_band_p20") if "yield_band_p20" in history.columns else None,
        history.get("yield_band_p80") if "yield_band_p80" in history.columns else None,
        "10年分位带",
    )
    yield_fig.update_layout(**_chart_layout("10Y 国债收益率与分位带", settings, history))

    dd_fig = go.Figure()
    _add_line(dd_fig, x, history.get("drawdown"), "回撤", "#C62828")
    dd_fig.update_layout(**_chart_layout(f"回撤（近{risk_years}年滚动高点口径）", settings, history))

    plotly_js = (
        f"<script>{get_plotlyjs()}</script>"
        if settings.report.include_plotly_inline
        else '<script src="https://cdn.plot.ly/plotly-3.0.1.min.js"></script>'
    )
    date_min = date_max = default_start = default_end = ""
    if not history.empty:
        history_dates = pd.to_datetime(history["date"], errors="coerce").dropna()
        date_min = history_dates.min().strftime("%Y-%m-%d")
        date_max = history_dates.max().strftime("%Y-%m-%d")
        default_end = date_max
        default_start = (
            history_dates.max()
            - pd.DateOffset(years=settings.report.default_window_years)
        ).strftime("%Y-%m-%d")
        if default_start < date_min:
            default_start = date_min
    chart_html = "".join(
        f'<div class="chart">{fig.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False}, div_id=div_id)}</div>'
        for fig, div_id in (
            (perf_fig, "chart-perf"),
            (price_fig, "chart-bond-price"),
            (yield_fig, "chart-bond-yield"),
            (dd_fig, "chart-bond-dd"),
        )
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(index.name)} · {html.escape(settings.report.title)}</title>
<style>{_CSS}</style>
{plotly_js}
</head>
<body>
<div class="wrap">
  <a class="back" href="index.html">← 返回汇总</a>
  <header class="page">
    <h1>{html.escape(index.name)}
      <span class="tag">{html.escape(index.index_code)}</span>
      <span class="tag">债券</span></h1>
    <div class="meta">
      <span>数据日期：{_date_text(latest.get('date'))}</span>
      <span>生成时间：{generated}</span>
      <span>结论：{html.escape(latest.get('conclusion') or '数据不足')}</span>
    </div>
  </header>
  {warnings_html}
  <div class="cards">{cards_html}</div>
  <div class="toolbar range-toolbar" id="range-bar"
       data-min="{date_min}" data-max="{date_max}"
       data-default-start="{default_start}" data-default-end="{default_end}">
    <label for="range-start">时间范围</label>
    <input type="date" id="range-start" value="{default_start}" min="{date_min}" max="{date_max}">
    <span>至</span>
    <input type="date" id="range-end" value="{default_end}" min="{date_min}" max="{date_max}">
    <button type="button" id="range-apply">应用</button>
    <button type="button" id="range-reset">重置</button>
    <span class="preset">快捷：</span>
    <button type="button" data-range="1">1年</button>
    <button type="button" data-range="3">3年</button>
    <button type="button" data-range="5">5年</button>
    <button type="button" data-range="10">10年</button>
    <button type="button" data-range="all">全部</button>
  </div>
  {chart_html}
  <h2>估值口径</h2>
  <div class="panel panel-body">
    <p>债券指数没有 PE/PB/盈利。<b>“估值”用 10Y 国债收益率的历史分位</b>：收益率分位越高，代表当前收益率相对自身历史越高，债券越便宜；结论阈值与股票 cheap_percentile 分档一致（≤20 高估、20–40 偏高、40–60 合理、60–80 偏低、>80 低估）。</p>
    <p>近 1 年收益为价格指数收益（不含票息再投资，实际持有收益高于该值）。风险指标（波动/回撤）与股票指数口径相同，只作参考。</p>
  </div>
  <p class="note">{html.escape(index.notes)}</p>
  <footer>本页仅为个人研究工具输出，不构成投资建议。数据来源：中证指数、东方财富。生成：indexval。</footer>
</div>
<script>{_SYNC_JS}</script>
<script>{_PERF_JS}</script>
<script>{_RANGE_JS}</script>
</body>
</html>"""


def _etf_detail_html(analysis: IndexAnalysis, settings: Settings) -> str:
    """生成美股 ETF 详情页（估值来自发行商快照，价格/风险来自 Nasdaq 日线）。

    Args:
        analysis: ETF 分析结果。
        settings: 全局配置。

    Returns:
        完整 HTML 字符串。
    """
    index = analysis.index
    latest = analysis.latest
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    risk_years = settings.risk.window_years
    as_of = latest.get("snapshot_as_of")
    source_labels = {
        "ssga": "SSGA（SPDR）官网",
        "schwab": "Schwab 官网",
        "ishares": "iShares 官网",
        "robinhood": "Robinhood 基金页（ProShares 官网被拦截）",
    }
    source = source_labels.get(
        str(latest.get("snapshot_source") or ""),
        str(latest.get("snapshot_source") or "—"),
    )
    cards = [
        ("最新价", _fmt(latest.get("close"), 2), "Nasdaq 日线收盘"),
        ("PE（快照）", _fmt(latest.get("pe_ttm"), 2), source),
        ("PB（快照）", _fmt(latest.get("pb"), 2), f"快照日期 {as_of or '—'}"),
        ("股息率", _fmt(latest.get("dy_pct"), 2, "%"), "发行商 TTM/分布收益率"),
        ("30日SEC收益率", _fmt(latest.get("sec_yield_pct"), 2, "%"), "发行商口径"),
        (
            f"近{risk_years}年波动",
            _fmt(latest.get("vol_window_pct"), 1, "%"),
            "年化，风险参考",
        ),
        (
            f"近{risk_years}年最大回撤",
            _fmt(latest.get("max_drawdown_window_pct"), 1, "%"),
            f"相对近{risk_years}年滚动高点",
        ),
        (
            "回撤修复",
            _fmt_recovery(latest.get("drawdown_recovery")),
            f"近{risk_years}年最大回撤",
        ),
    ]
    if latest.get("dy_pctl_10y") is not None:
        cards.insert(
            4,
            (
                "股息率分位(10Y)",
                _fmt(latest.get("dy_pctl_10y"), 0, "%"),
                "自算 TTM 股息率历史分位，越高越便宜",
            ),
        )
    cards_html = "".join(
        f'<div class="card"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{value}</div><div class="sub">{html.escape(sub)}</div></div>'
        for label, value, sub in cards
    )
    warnings_html = ""
    if analysis.warnings:
        warnings_html = (
            '<div class="alert"><b>数据提示</b><ul>'
            + "".join(f"<li>{html.escape(w)}</li>" for w in analysis.warnings)
            + "</ul></div>"
        )
    history = analysis.history
    x = (
        pd.to_datetime(history["date"])
        if not history.empty
        else pd.Series(dtype="datetime64[ns]")
    )

    perf_fig = _build_perf_figure(history, settings)
    if "dividend_yield_pct" in history.columns and history["dividend_yield_pct"].notna().any():
        dy_fig = go.Figure()
        _add_band_fill(
            dy_fig,
            x,
            history.get("dy_band_p20"),
            history.get("dy_band_p80"),
            "股息率 20–80 分位区间",
        )
        for column, name, dash in [
            ("dy_band_p20", "20 分位", "dot"),
            ("dy_band_p50", "50 分位", "dash"),
            ("dy_band_p80", "80 分位", "dot"),
        ]:
            if column in history:
                _add_line(dy_fig, x, history[column], name, "#98a2b3", width=1.2, dash=dash)
        _add_line(
            dy_fig,
            x,
            history["dividend_yield_pct"],
            "股息率（TTM，自算）",
            "#c62828",
            width=2.2,
        )
        dy_fig.update_layout(
            **_chart_layout("股息率（TTM，自算）与历史分位带", settings, history)
        )
        dy_fig.update_yaxes(title_text="股息率", ticksuffix="%")
    else:
        dy_fig = _empty_figure("股息率（TTM，自算）与历史分位带")
    price_fig = go.Figure()
    _add_line(price_fig, x, history.get("close"), "收盘价", index.color or "#2E7D32")
    price_fig.update_layout(**_chart_layout(f"{index.name} 价格走势", settings, history))
    dd_fig = go.Figure()
    _add_line(dd_fig, x, history.get("drawdown"), "回撤", "#C62828")
    dd_fig.update_layout(
        **_chart_layout(f"回撤（近{risk_years}年滚动高点口径）", settings, history)
    )

    plotly_js = (
        f"<script>{get_plotlyjs()}</script>"
        if settings.report.include_plotly_inline
        else '<script src="https://cdn.plot.ly/plotly-3.0.1.min.js"></script>'
    )
    date_min = date_max = default_start = default_end = ""
    if not history.empty:
        history_dates = pd.to_datetime(history["date"], errors="coerce").dropna()
        date_min = history_dates.min().strftime("%Y-%m-%d")
        date_max = history_dates.max().strftime("%Y-%m-%d")
        default_end = date_max
        default_start = (
            history_dates.max()
            - pd.DateOffset(years=settings.report.default_window_years)
        ).strftime("%Y-%m-%d")
        if default_start < date_min:
            default_start = date_min
    chart_html = "".join(
        f'<div class="chart">{fig.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False}, div_id=div_id)}</div>'
        for fig, div_id in (
            (perf_fig, "chart-perf"),
            (dy_fig, "chart-etf-dy"),
            (price_fig, "chart-etf-price"),
            (dd_fig, "chart-etf-dd"),
        )
    )
    snapshot_rows = [
        ("PE", _fmt(latest.get("pe_ttm"), 2)),
        ("PB", _fmt(latest.get("pb"), 2)),
        ("股息率（发行商）", _fmt(latest.get("dy_pct"), 2, "%")),
        ("股息率（自算 TTM）", _fmt(latest.get("dy_computed_pct"), 2, "%")),
        ("股息率分位（10Y）", _fmt(latest.get("dy_pctl_10y"), 0, "%")),
        ("股息率分位（5Y）", _fmt(latest.get("dy_pctl_5y"), 0, "%")),
        ("30日 SEC 收益率", _fmt(latest.get("sec_yield_pct"), 2, "%")),
        ("EPS 增速（3-5 年预期）", _fmt(latest.get("eps_growth_pct"), 2, "%")),
        ("ROE", _fmt(latest.get("roe_pct"), 2, "%")),
        ("费用率", _fmt(latest.get("expense_pct"), 2, "%")),
        ("快照日期", str(as_of) if as_of else "—"),
        ("数据来源", source),
    ]
    snapshot_html = "".join(
        f"<tr><td>{html.escape(label)}</td><td>{html.escape(str(value))}</td></tr>"
        for label, value in snapshot_rows
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(index.name)} · {html.escape(settings.report.title)}</title>
<style>{_CSS}</style>
{plotly_js}
</head>
<body>
<div class="wrap">
  <a class="back" href="index.html">← 返回汇总</a>
  <header class="page">
    <h1>{html.escape(index.name)}
      <span class="tag">ETF</span>
      <span class="tag">{html.escape(index.market)}</span></h1>
    <div class="meta">
      <span>数据日期：{_date_text(latest.get('date'))}</span>
      <span>生成时间：{generated}</span>
      <span>估值快照：{html.escape(str(as_of) if as_of else '—')}</span>
      <span>结论：{html.escape(latest.get('conclusion') or '数据不足')}</span>
    </div>
  </header>
  {warnings_html}
  <div class="cards">{cards_html}</div>
  <div class="toolbar range-toolbar" id="range-bar"
       data-min="{date_min}" data-max="{date_max}"
       data-default-start="{default_start}" data-default-end="{default_end}">
    <label for="range-start">时间范围</label>
    <input type="date" id="range-start" value="{default_start}" min="{date_min}" max="{date_max}">
    <span>至</span>
    <input type="date" id="range-end" value="{default_end}" min="{date_min}" max="{date_max}">
    <button type="button" id="range-apply">应用</button>
    <button type="button" id="range-reset">重置</button>
    <span class="preset">快捷：</span>
    <button type="button" data-range="1">1年</button>
    <button type="button" data-range="3">3年</button>
    <button type="button" data-range="5">5年</button>
    <button type="button" data-range="10">10年</button>
    <button type="button" data-range="all">全部</button>
  </div>
  {chart_html}
  <h2>估值快照</h2>
  <div class="panel panel-body">
    <p class="note">PE/PB 只有发行商<b>当前快照</b>（发行商不提供历史 PE/PB 序列），因此不计算 PE/PB 历史分位、格雷厄姆合理 PE 与综合温度。<b>结论按自算 TTM 股息率的历史分位分档</b>：近 12 个月拆分调整后分红 ÷ 收盘价（分红历史来自 Wisesheets，拆分已调整），分位越高 = 股息率越高 = 越便宜；分档阈值与股票分位口径一致。不同发行商口径可能略有差异（PE 为加权调和平均、股息率优先 TTM/分布收益率）。</p>
    <div class="holdings-wrap">
      <table class="holdings">
        <thead><tr><th>指标</th><th>值</th></tr></thead>
        <tbody>{snapshot_html}</tbody>
      </table>
    </div>
  </div>
  <p class="note">{html.escape(index.notes)}</p>
  <footer>本页仅为个人研究工具输出，不构成投资建议。数据来源：Nasdaq 日线、ETF 发行商官网。生成：indexval。</footer>
</div>
<script>{_SYNC_JS}</script>
<script>{_PERF_JS}</script>
<script>{_RANGE_JS}</script>
</body>
</html>"""


def _detail_html(
    analysis: IndexAnalysis,
    settings: Settings,
    method: str,
    external_refs: Mapping[str, Mapping[str, Any]] | None = None,
) -> str:
    """生成单指数详情页 HTML。

    Args:
        analysis: 单指数分析。
        settings: 全局配置。
        method: 结论方法。
        external_refs: 外部估值参考（name -> {label, value, as_of}），可为空。

    Returns:
        完整 HTML 字符串。
    """
    if analysis.index.asset_class == "bond":
        return _bond_detail_html(analysis, settings)
    if analysis.index.asset_class == "etf":
        return _etf_detail_html(analysis, settings)
    index = analysis.index
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    charts = _build_charts(analysis, settings)
    plotly_js = (
        f"<script>{get_plotlyjs()}</script>"
        if settings.report.include_plotly_inline
        else '<script src="https://cdn.plot.ly/plotly-3.0.1.min.js"></script>'
    )
    warnings_html = ""
    if analysis.warnings:
        warnings_html = (
            '<div class="alert"><b>数据提示</b><ul>'
            + "".join(f"<li>{html.escape(w)}</li>" for w in analysis.warnings)
            + "</ul></div>"
        )
    chart_divs = "".join(f'<div class="chart">{chart}</div>' for chart in charts)
    if analysis.history.empty:
        date_min = date_max = default_start = default_end = ""
    else:
        history_dates = pd.to_datetime(analysis.history["date"], errors="coerce").dropna()
        date_min = history_dates.min().strftime("%Y-%m-%d")
        date_max = history_dates.max().strftime("%Y-%m-%d")
        default_end = date_max
        default_start = (
            history_dates.max()
            - pd.DateOffset(years=settings.report.default_window_years)
        ).strftime("%Y-%m-%d")
        if default_start < date_min:
            default_start = date_min
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(index.name)} · {html.escape(settings.report.title)}</title>
<style>{_CSS}</style>
{plotly_js}
</head>
<body>
<div class="wrap">
  <a class="back" href="index.html">← 返回汇总</a>
  <header class="page">
    <h1>{html.escape(index.name)}
      <span class="tag">{html.escape(index.index_code)}</span>
      <span class="tag">{html.escape(index.market)}</span></h1>
    <div class="meta">
      <span>数据日期：{_date_text(analysis.latest.get('date'))}</span>
      <span>生成时间：{generated}</span>
      <span>结论：{html.escape(conclusion_for(method, analysis.latest, settings))}</span>
      <span>综合结论：{html.escape(conclusion_for("composite", analysis.latest, settings))}</span>
      <span>场内：{html.escape(index.funds.etf or '—')}</span>
      <span>场外：{html.escape(index.funds.otf or '—')}</span>
    </div>
  </header>
  {warnings_html}
  <div class="cards">{_metric_cards(analysis, settings, method)}</div>
  <h2>参数与口径</h2>
  <div class="panel panel-body kv">{_params_block(analysis, settings, method)}</div>
  {_holdings_block(analysis)}
  {_industry_block(analysis)}
  {_external_refs_block(analysis, external_refs)}
  {_concept_notes(settings.risk.window_years)}
  <div class="toolbar range-toolbar" id="range-bar"
       data-min="{date_min}" data-max="{date_max}"
       data-default-start="{default_start}" data-default-end="{default_end}">
    <label for="range-start">时间范围</label>
    <input type="date" id="range-start" value="{default_start}" min="{date_min}" max="{date_max}">
    <span>至</span>
    <input type="date" id="range-end" value="{default_end}" min="{date_min}" max="{date_max}">
    <button type="button" id="range-apply">应用</button>
    <button type="button" id="range-reset">重置</button>
    <span class="preset">快捷：</span>
    <button type="button" data-range="1">1年</button>
    <button type="button" data-range="3">3年</button>
    <button type="button" data-range="5">5年</button>
    <button type="button" data-range="10">10年</button>
    <button type="button" data-range="all">全部</button>
  </div>
  <div class="toolbar">
    <label class="switch"><input type="checkbox" id="sync-x"> 联动缩放/平移（X 轴）</label>
    <span class="note">开启后调整任意一张图的 X 轴范围，其余图会同步；默认各图独立。Y 轴因单位不同不联动。</span>
  </div>
  {chart_divs}
  <p class="note">图表说明：虚线/阴影为过去 10 年滚动 20/50/80 分位带（每个日期取该日期前 10 年样本的分位数）；当前分位见“参数与口径”。股息率历史由全收益/价格指数的 12 个月收益差推导，并做 20 日指数平滑（半衰期 20 个交易日）；它不是每日分红数据，分红季前后仍可能有台阶。</p>
  <h2>估值温度分项</h2>
  <div class="panel panel-body">{_components_block(analysis)}</div>
  <p class="note">{html.escape(index.notes)}</p>
  <footer>本页仅为个人研究工具输出，不构成投资建议。数据来源：中证指数、东方财富。生成：indexval。</footer>
</div>
<script>{_SYNC_JS}</script>
<script>{_PERF_JS}</script>
<script>{_RANGE_JS}</script>
</body>
</html>"""


def _sort_analyses(analyses: Sequence[IndexAnalysis]) -> list[IndexAnalysis]:
    """按指数类型排序：大盘、红利、科技；同类型保持输入顺序。

    Args:
        analyses: 分析结果列表。

    Returns:
        排序后的列表。
    """
    return sorted(
        analyses,
        key=lambda item: (
            CATEGORY_ORDER.get(item.index.category, 99),
            item.index.sort_order,
        ),
    )


def build_report(
    analyses: Sequence[IndexAnalysis],
    settings: Settings,
    output_dir: str | Path | None = None,
    method: str | None = None,
    external_refs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """生成汇总页与各指数详情页。

    Args:
        analyses: 分析结果列表。
        settings: 全局配置。
        output_dir: 输出目录；默认 settings.project.reports_dir。
        method: 结论方法；默认 settings.valuation.method。
        external_refs: 外部估值参考（name -> {label, value, as_of}），
            目前用于标普500 详情页的 FactSet 周报对照。

    Returns:
        {"summary": Path, "details": {index_id: Path}, "method": str}

    Raises:
        ValueError: method 非法。
    """
    chosen_method = method or settings.valuation.method
    if chosen_method not in ALLOWED_METHODS:
        raise ValueError(f"不支持的结论方法: {chosen_method!r}")
    target = Path(output_dir) if output_dir else settings.project.reports_dir
    target.mkdir(parents=True, exist_ok=True)
    analyses = _sort_analyses(analyses)

    summary_path = target / "index.html"
    summary_path.write_text(_summary_html(analyses, settings, chosen_method), encoding="utf-8")

    details: dict[str, Path] = {}
    for analysis in analyses:
        path = target / f"detail_{analysis.index.id}.html"
        path.write_text(
            _detail_html(analysis, settings, chosen_method, external_refs),
            encoding="utf-8",
        )
        details[analysis.index.id] = path

    return {"summary": summary_path, "details": details, "method": chosen_method}
