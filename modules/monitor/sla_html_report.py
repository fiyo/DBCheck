# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
在线率（SLA）报表的专业报告渲染器（独立 HTML / 浏览器打印 PDF 共用）。

设计要点
--------
- 纯函数：只消费 ``modules.monitor.sla_metrics.build_sla_report`` 的产物，
  不重新计算任何统计量，保证 HTML / Excel / CSV / PDF 四种导出在相同查询
  条件下数据一致（与导出接口共用同一次 ``build_sla_report`` 调用）。
- 自包含单文件：CSS / JavaScript / 数据 / 品牌 Logo（内联 SVG）全部内嵌，
  不引用任何外部 CDN、远程接口或在线资源；双击即可在浏览器离线打开，
  无需登录平台或连接监控服务器。企业 Logo 以 data URI 内嵌（PNG/JPG/SVG），
  离线打开同样可见。
- 企业商务风格：统一五章节结构——一、数据库运行情况概览（KPI 卡）；
  二、各环境可用性统计（环境汇总表 + 各实例柱状图）；三、数据库异常事件
  分析（宕机记录表）；四、数据库实例运行明细（明细表，跨页重复表头、
  实例名单行完整显示）；五、统计口径及数据质量说明（含数据覆盖不足与
  计划内维护排除提示）。减少网页式卡片、Emoji、渐变与过度圆角，采用正式
  企业报告排版（默认深蓝/白/浅灰配色，主色调可配置）。
- 三种模板模式（``meta['mode']``）：standard（标准报告，默认：正式简洁、
  不含平台品牌）；enterprise（企业定制：企业 Logo + 企业名称 + 自定义
  标题/编号/密级/主色调）；original（原始品牌：保留 RaccoonX 平台品牌、
  版本号与社区版标识）。另有 9 项独立品牌显示开关（``meta['brand']``），
  可单独控制任一品牌元素；开关全关即标准无品牌模式。
- 打印优化：``@page{size:A4 landscape|portrait}``（按配置）；柱状图逐行
  ``break-inside:avoid`` 而容器整体允许分页（消除整页空白）；表格
  ``thead`` 跨页重复、单行不跨页；工具栏/悬浮提示仅屏幕显示。
  ``autoPrint=1`` 查询参数时加载完成后自动调用浏览器打印（供 /report/sla
  报告页导出 PDF 使用）；PDF 页眉页脚由浏览器默认隐藏，报告自身不暴露
  浏览器标题/内部地址。
- 安全：所有动态文本（实例名、分组、原因码、企业品牌字段等）经
  ``html.escape`` 转义后写入页面；内嵌 JSON 经 ``json.dumps`` 并转义 ``</``，
  防止提前闭合 ``<script>`` 标签造成 HTML 注入。报表只含统计数据，不携带
  连接密码、认证令牌、会话凭据等敏感信息。
- 口径忠实：数据不足（有效时长为 0）的实例不做 100% 估计，图表与明细中
  以灰色“数据不足”呈现；监控异常与采样空洞按原口径排除，不认定为正常
  在线。数据覆盖不足提示仅为展示层判断，不修改 SLA 公式。

调用方（``modules/web/app.py`` 的 SLA 导出接口与 /report/sla 报告页）
负责准备 ``meta``：时间范围、生成时间、分组范围显示名、分组显示名映射、
翻译文案、平台版本信息，以及 ``modules.monitor.report_template.
build_render_meta`` 产出的模板元数据（mode / brand / enterprise /
logo_data_uri）。
"""

import datetime
import html
import json
import re


def _esc(v):
    """HTML 转义：None → 空串，其余转字符串后转义（含引号）。"""
    return html.escape('' if v is None else str(v), quote=True)


def _ts_text(ts, fmt='%Y-%m-%d %H:%M'):
    """epoch 秒 → 本地时间文本；与平台页面一致的分钟级精度。"""
    if ts is None:
        return '-'
    try:
        return datetime.datetime.fromtimestamp(float(ts)).strftime(fmt)
    except (TypeError, ValueError, OSError, OverflowError):
        return str(ts)


def _fmt_sub(tpl, **kw):
    """KPI 卡片副标题模板插值；模板异常时退回模板原文，不阻断导出。"""
    try:
        return tpl.format(**kw)
    except (KeyError, IndexError, ValueError):
        return tpl


def _sort_key(r):
    """排序权重：与平台 renderSLAChart 一致，数据不足（null）按 -1 处理。"""
    v = r.get('sla_pct')
    return -1.0 if v is None else float(v)


def _bar_color(r):
    """柱条颜色：数据不足灰色；<99% 红色；其余绿色（与平台一致）。"""
    if r.get('insufficient'):
        return '#9ca3af'
    try:
        return '#ef4444' if float(r.get('sla_pct')) < 99 else '#00b093'
    except (TypeError, ValueError):
        return '#9ca3af'


# 品牌 Logo：内联 SVG 浣熊头像（自包含，离线可用；品牌归 fiyo (Jack Ge) 所有）
_LOGO_SVG = (
    '<svg class="rpt-logo" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
    '<path d="M12 21 L19 6 L29 16 Z" fill="#334155"/>'
    '<path d="M52 21 L45 6 L35 16 Z" fill="#334155"/>'
    '<circle cx="32" cy="34" r="24" fill="#475569"/>'
    '<path d="M9 30 C17 21 28 25 32 32 C36 25 47 21 55 30 C55 40 46 45 32 45 '
    'C18 45 9 40 9 30 Z" fill="#1e293b"/>'
    '<circle cx="21.5" cy="32" r="4.6" fill="#f8fafc"/>'
    '<circle cx="42.5" cy="32" r="4.6" fill="#f8fafc"/>'
    '<circle cx="21.5" cy="32" r="2" fill="#0f172a"/>'
    '<circle cx="42.5" cy="32" r="2" fill="#0f172a"/>'
    '<ellipse cx="32" cy="47" rx="10" ry="7.5" fill="#f1f5f9"/>'
    '<circle cx="32" cy="45" r="2.4" fill="#0f172a"/>'
    '</svg>'
)

_CSS = """
:root{
  --bg:#f4f6f9;--card:#ffffff;--text:#1f2937;--muted:#6b7280;--line:#e5e7eb;
  --ok:#00b093;--bad:#ef4444;--warn:#f97316;--gray:#9ca3af;--accent:#0A2A6E;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-size:13px;line-height:1.55;
  font-family:"Segoe UI","PingFang SC","Microsoft YaHei","Hiragino Sans GB",
  "Noto Sans CJK SC",-apple-system,Arial,sans-serif}
.report{max-width:1180px;margin:0 auto;padding:26px 22px 42px}
/* — 报告页眉（企业商务风格：细线分隔，无渐变）— */
.rpt-head{display:flex;align-items:flex-start;gap:16px;padding-bottom:14px;
  border-bottom:2px solid var(--accent);margin-bottom:4px}
.rpt-brand{flex:none;display:flex;flex-direction:column;align-items:flex-start;gap:4px}
.rpt-logo{width:46px;height:46px;display:block}
.rpt-brand .bname{font-size:16px;font-weight:700;color:var(--accent);line-height:1.1}
.rpt-brand .bname .bx{color:var(--ok)}
.rpt-brand .bedition{display:inline-block;margin-left:8px;padding:0 6px;
  border-radius:3px;font-size:10px;font-weight:600;color:#fff;
  background:#64748b;vertical-align:1px}
.rpt-brand .bslogan{font-size:10px;color:var(--muted)}
.rpt-ent-logo{max-width:150px;max-height:56px;object-fit:contain;display:block}
.rpt-ent-name{font-size:15px;font-weight:700;color:var(--accent);line-height:1.2}
.rpt-ent-dept{font-size:11px;color:var(--muted)}
.rpt-titleblock{flex:1;min-width:0}
.rpt-titleblock h1{font-size:20px;margin:0 0 2px;color:var(--text)}
.rpt-titleblock .en-sub{font-size:11px;color:var(--muted);letter-spacing:.4px;margin-bottom:8px}
.rpt-meta{display:flex;flex-wrap:wrap;gap:4px 22px;color:var(--muted);font-size:12px}
.rpt-meta b{color:var(--text);font-weight:600}
.rpt-conf{display:inline-block;margin-bottom:6px;padding:1px 8px;font-size:10px;
  font-weight:600;color:var(--accent);border:1px solid var(--accent);
  border-radius:2px;letter-spacing:1px}
.rpt-header-note{font-size:11px;color:var(--muted);margin-bottom:6px}
/* — 章节块（五章节统一结构；打印时整块尽量不跨页截断）— */
.sec-block{margin-top:18px}
h2.sec{font-size:14px;font-weight:600;margin:16px 0 8px;color:var(--text);
  border-left:3px solid var(--accent);padding-left:8px}
.sec-block h2.sec{margin-top:0}
/* — KPI 卡（纯色图标块，无渐变）— */
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));
  gap:12px;margin:12px 0 4px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:4px;
  padding:13px 16px}
.kpi.featured{border:1.5px solid var(--ok)}
.kpi .kt{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:12px}
.kpi .ico{width:26px;height:26px;border-radius:4px;flex:none;display:inline-flex;
  align-items:center;justify-content:center;font-size:13px}
.kpi .kv{font-size:24px;font-weight:700;margin-top:6px;color:var(--accent)}
.kpi.featured .kv{font-size:28px;color:var(--ok)}
.kpi .kv.red{color:var(--bad)}.kpi .kv.orange{color:var(--warn)}
.kpi .ks{color:var(--muted);font-size:11px;margin-top:3px}
.tip-banner{margin:12px 0 2px;padding:8px 12px;border-radius:3px;font-size:12px;
  background:rgba(249,115,22,.12);border:1px solid rgba(249,115,22,.35);color:var(--text)}
/* — 工具栏（仅屏幕）— */
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:16px 0 12px}
.toolbar input[type=search],.toolbar select{height:30px;padding:0 10px;font-size:12px;
  border:1px solid var(--line);border-radius:3px;background:var(--card);color:var(--text);
  outline:none}
.toolbar input[type=search]{width:220px}
.toolbar input[type=search]:focus,.toolbar select:focus{border-color:var(--accent)}
.btn{height:30px;padding:0 12px;font-size:12px;border:1px solid var(--line);
  border-radius:3px;background:var(--card);color:var(--text);cursor:pointer}
.btn:hover{border-color:var(--accent);color:var(--accent)}
.btn.active{background:var(--accent);border-color:var(--accent);color:#fff}
.btn-print{margin-left:auto}
/* — 柱状图（CSS 绘制，逐行可分页）— */
.chart-box{background:var(--card);border:1px solid var(--line);border-radius:4px;
  padding:10px 14px}
.crow{display:flex;align-items:center;gap:10px;min-height:22px;padding:0}
.cname{width:260px;flex:none;font-size:12px;text-align:right;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.ctrack{flex:1;height:14px;border-radius:2px;background:rgba(127,127,127,.14);
  overflow:hidden}
.cfill{height:100%;border-radius:2px}
.cval{width:76px;flex:none;font-size:12px;font-weight:600;text-align:right}
.empty{padding:22px;text-align:center;color:var(--muted);font-size:12px}
/* — 表格 — */
.twrap{border:1px solid var(--line);border-radius:4px;overflow:auto;background:var(--card)}
table.rpt{width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed}
table.rpt th,table.rpt td{padding:5px 12px;border-bottom:1px solid var(--line);
  text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
table.rpt th{background:#f1f5f9;color:var(--muted);font-weight:600;
  position:sticky;top:0}
table.rpt tbody tr:nth-child(even){background:#fafbfc}
table.rpt tbody tr:last-child td{border-bottom:none}
table.rpt td.num{text-align:right}
table.rpt td.c-inst{white-space:normal;overflow-wrap:break-word}
table.rpt.inst th:nth-child(1){width:22%}
table.rpt.inst th:nth-child(2){width:8%}
table.rpt.inst th:nth-child(3){width:8%}
table.rpt.inst th:nth-child(4){width:9%}
table.rpt.inst th:nth-child(5){width:9%}
table.rpt.inst th:nth-child(6){width:9%}
table.rpt.inst th:nth-child(7){width:7%}
table.rpt.inst th:nth-child(8){width:9%}
table.rpt.inst th:nth-child(9){width:7%}
table.rpt.inst th:nth-child(10){width:8%}
table.rpt.inst th:nth-child(11){width:9%}
table.rpt.env th:nth-child(1){width:24%}
table.rpt.env th:nth-child(2){width:14%}
table.rpt.env th:nth-child(3){width:20%}
table.rpt.env th:nth-child(4){width:20%}
table.rpt.env th:nth-child(5){width:22%}
table.rpt.down th:nth-child(1){width:22%}
table.rpt.down th:nth-child(2){width:11%}
table.rpt.down th:nth-child(3){width:15.5%}
table.rpt.down th:nth-child(4){width:15.5%}
table.rpt.down th:nth-child(5){width:11.5%}
table.rpt.down th:nth-child(6){width:14%}
table.rpt.down th:nth-child(7){width:10.5%}
table.rpt.no-rows thead{display:none}
table.rpt.no-rows .empty-cell{white-space:normal}
.empty-cell{text-align:center;color:var(--muted);padding:14px!important}
.tag{display:inline-block;padding:1px 8px;border-radius:3px;font-size:11px}
.tag-ok{background:rgba(0,176,147,.14);color:#008f7a}
.tag-gray{background:rgba(156,163,175,.18);color:#6b7280}
.tag-warn{background:rgba(249,115,22,.15);color:#ea580c}
code.reason{font-family:Consolas,Menlo,monospace;font-size:11px;background:#f1f5f9;
  padding:1px 6px;border-radius:3px}
.notes{background:var(--card);border:1px solid var(--line);border-radius:4px;
  padding:14px 18px;margin-top:12px}
.notes h2{margin:0 0 8px}
.notes p{margin:6px 0;color:var(--muted);font-size:12px}
.rpt-foot{margin-top:24px;padding-top:12px;border-top:1px solid var(--line);
  display:flex;flex-wrap:wrap;gap:6px 18px;justify-content:space-between;
  color:var(--muted);font-size:11px}
.rpt-foot .brand{font-weight:600;color:var(--text)}
.rpt-foot .staff{width:100%;display:flex;flex-wrap:wrap;gap:6px 22px;
  margin-top:4px;padding-top:8px;border-top:1px dashed var(--line)}
#sla-tip{position:fixed;z-index:99;display:none;max-width:300px;padding:8px 11px;
  border-radius:4px;background:#0f172a;color:#e5e7eb;font-size:11px;
  pointer-events:none}
#sla-tip .tip-name{font-weight:600;margin-bottom:4px;color:#fff}
#sla-tip .tip-row{display:flex;justify-content:space-between;gap:16px}
#sla-tip .tip-row b{font-weight:600;color:#fff}
@media (max-width:680px){
  .report{padding:16px 10px 30px}
  .cname{width:110px}
  .cval{width:60px}
  .toolbar input[type=search]{width:100%}
  .btn-print{margin-left:0}
  .rpt-head{flex-direction:column}
}
/* — 打印：A4；图表逐行分页；表格表头跨页重复；单行不跨页 — */
@media print{
  body{background:#fff}
  .report{max-width:none;padding:0}
  .toolbar,#sla-tip{display:none!important}
  .kpi,.chart-box,.twrap,.notes{border-color:#d1d5db}
  table.rpt th{position:static;background:#f1f5f9;
    -webkit-print-color-adjust:exact;print-color-adjust:exact}
  .kpi,.cfill,.tag-ok,.tag-gray,.tag-warn{
    -webkit-print-color-adjust:exact;print-color-adjust:exact}
  .kpi-grid{grid-template-columns:repeat(4,1fr)}
  .chart-box{break-inside:auto}
  .crow{break-inside:avoid}
  .cname{width:320px;white-space:normal;text-overflow:clip}
  h2.sec,.notes h2{break-after:avoid}
  thead{display:table-header-group}
  tr{break-inside:avoid}
  .twrap{overflow:visible;border-radius:0}
  .kpi{break-inside:avoid}
  .notes{break-inside:avoid}
  .sec-block{break-inside:avoid}
  .rpt-head{break-after:avoid}
}
@@PAGE@@
"""

_JS = """
(function () {
  'use strict';
  var D;
  try { D = JSON.parse(document.getElementById('sla-data').textContent); }
  catch (e) { return; }
  var L = D.labels || {}, GL = D.group_labels || {}, ROWS = D.instances || [];
  var state = { q: '', group: '', sort: 'asc' };
  var curArr = [];

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmtPct(v) { return (v === null || v === undefined) ? '-' : v + '%'; }
  function gLabel(code) { return GL[code] || code || '-'; }
  function sortVal(r) {
    var v = r.sla;
    return (v === null || v === undefined) ? -1 : Number(v);
  }
  function barColor(r) {
    if (r.insufficient) return '#9ca3af';
    return Number(r.sla) < 99 ? '#ef4444' : '#00b093';
  }

  function visible() {
    var q = (state.q || '').trim().toLowerCase();
    var arr = ROWS.filter(function (r) {
      if (state.group && r.group !== state.group) return false;
      if (q && String(r.name || '').toLowerCase().indexOf(q) < 0) return false;
      return true;
    });
    arr.sort(function (a, b) {
      return state.sort === 'desc' ? sortVal(b) - sortVal(a) : sortVal(a) - sortVal(b);
    });
    return arr;
  }

  function renderChart() {
    var box = document.getElementById('sla-chart');
    if (!box) return;
    curArr = visible();
    if (!curArr.length) {
      box.innerHTML = '<div class="empty">' + esc(L.no_data) + '</div>';
      return;
    }
    box.innerHTML = curArr.map(function (r, k) {
      var c = barColor(r);
      var w = r.insufficient ? 0 : Math.max(0, Math.min(100, Number(r.sla) || 0));
      var val = r.insufficient ? esc(L.status_insufficient) : fmtPct(r.sla);
      return '<div class="crow" data-k="' + k + '">' +
        '<div class="cname" title="' + esc(r.name) + '">' + esc(r.name) + '</div>' +
        '<div class="ctrack"><div class="cfill" style="width:' + w + '%;background:' + c + '"></div></div>' +
        '<div class="cval" style="color:' + c + '">' + val + '</div>' +
        '</div>';
    }).join('');
  }

  function renderTable() {
    var body = document.getElementById('sla-tbody');
    if (!body) return;
    var arr = visible();
    if (!arr.length) {
      body.innerHTML = '<tr><td colspan="10" class="empty-cell">' + esc(L.no_data) + '</td></tr>';
      return;
    }
    body.innerHTML = arr.map(function (r) {
      var c = barColor(r);
      var pct = r.insufficient ? '-' : fmtPct(r.sla);
      var status = r.insufficient
        ? '<span class="tag tag-gray">' + esc(L.status_insufficient) + '</span>'
        : '<span class="tag tag-ok">' + esc(L.status_ok) + '</span>';
      return '<tr>' +
        '<td class="c-inst" title="' + esc(r.name) + '">' + esc(r.name) + '</td>' +
        '<td>' + esc(gLabel(r.group)) + '</td>' +
        '<td style="color:' + c + ';font-weight:600">' + pct + '</td>' +
        '<td>' + r.eff + ' min</td>' +
        '<td>' + r.down + ' min</td>' +
        '<td>' + r.mon + ' min</td>' +
        '<td>' + r.cnt + '</td>' +
        '<td>' + (r.mm || 0) + ' min</td>' +
        '<td>' + (r.mcnt || 0) + '</td>' +
        '<td>' + (r.mtotal || 0) + '</td>' +
        '<td>' + status + '</td>' +
        '</tr>';
    }).join('');
  }

  var tip = document.getElementById('sla-tip');
  function tipRow(k, v) {
    return '<div class="tip-row"><span>' + esc(k) + '</span><b>' + esc(v) + '</b></div>';
  }
  function showTip(r, x, y) {
    if (!tip) return;
    tip.innerHTML = '<div class="tip-name">' + esc(r.name) + '</div>' +
      tipRow(L.col_group, gLabel(r.group)) +
      tipRow(L.col_sla, fmtPct(r.sla)) +
      tipRow(L.col_effective, r.eff + ' min') +
      tipRow(L.col_down, r.down + ' min') +
      tipRow(L.col_monitor, r.mon + ' min') +
      tipRow(L.col_unknown, r.unk + ' min') +
      tipRow(L.col_count, r.cnt) +
      tipRow(L.col_maintenance, (r.mm || 0) + ' min');
    tip.style.display = 'block';
    var pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
    var px = x + pad, py = y + pad;
    if (px + w > window.innerWidth - 8) px = x - w - pad;
    if (py + h > window.innerHeight - 8) py = y - h - pad;
    tip.style.left = Math.max(4, px) + 'px';
    tip.style.top = Math.max(4, py) + 'px';
  }
  function hideTip() { if (tip) tip.style.display = 'none'; }
  var chartBox = document.getElementById('sla-chart');
  if (chartBox) {
    chartBox.addEventListener('mousemove', function (ev) {
      var row = ev.target && ev.target.closest ? ev.target.closest('.crow') : null;
      if (!row) { hideTip(); return; }
      var k = parseInt(row.getAttribute('data-k'), 10);
      var r = curArr[k];
      if (r) showTip(r, ev.clientX, ev.clientY);
    });
    chartBox.addEventListener('mouseleave', hideTip);
  }

  var sel = document.getElementById('sla-f-group');
  if (sel) {
    var seen = [];
    ROWS.forEach(function (r) { if (seen.indexOf(r.group) < 0) seen.push(r.group); });
    seen.sort();
    seen.forEach(function (g) {
      var o = document.createElement('option');
      o.value = g; o.textContent = gLabel(g);
      sel.appendChild(o);
    });
    sel.addEventListener('change', function () {
      state.group = sel.value; renderChart(); renderTable();
    });
  }

  var qInput = document.getElementById('sla-f-q');
  if (qInput) {
    qInput.addEventListener('input', function () {
      state.q = qInput.value; renderChart(); renderTable();
    });
  }

  function setSort(order) {
    state.sort = order === 'desc' ? 'desc' : 'asc';
    var a = document.getElementById('sla-sort-asc');
    var d = document.getElementById('sla-sort-desc');
    if (a) a.classList.toggle('active', state.sort === 'asc');
    if (d) d.classList.toggle('active', state.sort === 'desc');
    renderChart(); renderTable();
  }
  var ascBtn = document.getElementById('sla-sort-asc');
  var descBtn = document.getElementById('sla-sort-desc');
  if (ascBtn) ascBtn.addEventListener('click', function () { setSort('asc'); });
  if (descBtn) descBtn.addEventListener('click', function () { setSort('desc'); });

  var printBtn = document.getElementById('sla-print');
  if (printBtn) printBtn.addEventListener('click', function () { window.print(); });

  // /report/sla 报告页携带 autoPrint=1 时，加载完成后自动唤起浏览器打印
  // （另存为 PDF）。离线打开的 HTML 文件无此参数，行为不变。
  try {
    if (new URLSearchParams(window.location.search).get('autoPrint') === '1') {
      setTimeout(function () { try { window.print(); } catch (e) {} }, 400);
    }
  } catch (e) {}

  renderChart();
  renderTable();
})();
"""


def _instance_chart_rows(sorted_rows, status_insufficient):
    """服务端首屏渲染图表行（与 JS 默认升序口径一致；JS 加载后接管交互）。"""
    if not sorted_rows:
        return '<div class="empty">__NO_DATA__</div>'
    out = []
    for k, r in enumerate(sorted_rows):
        c = _bar_color(r)
        try:
            w = 0 if r.get('insufficient') else max(0.0, min(100.0, float(r.get('sla_pct'))))
        except (TypeError, ValueError):
            w = 0
        out.append(
            '<div class="crow" data-k="%d">'
            '<div class="cname" title="%s">%s</div>'
            '<div class="ctrack"><div class="cfill" style="width:%s%%;background:%s"></div></div>'
            '<div class="cval" style="color:%s">%s</div>'
            '</div>' % (
                k, _esc(r.get('name')), _esc(r.get('name')),
                ('%g' % w), c, c,
                _esc(status_insufficient) if r.get('insufficient') else _esc(
                    ('%s%%' % r.get('sla_pct')) if r.get('sla_pct') is not None else '-'),
            ))
    return ''.join(out)


def _instance_table_rows(sorted_rows, status_ok, status_insufficient):
    """服务端首屏渲染实例明细行（字段与平台页面一致，共 11 列：
    实例/分组/在线率/有效监控/不可用/监控异常/宕机次数/计划内维护/
    维护次数/累计维护时长/数据状态）。"""
    if not sorted_rows:
        return '<tr><td colspan="11" class="empty-cell">__NO_DATA__</td></tr>'
    out = []
    for r in sorted_rows:
        c = _bar_color(r)
        pct = '-' if r.get('sla_pct') is None else '%s%%' % r.get('sla_pct')
        if r.get('insufficient'):
            status = '<span class="tag tag-gray">%s</span>' % _esc(status_insufficient)
        else:
            status = '<span class="tag tag-ok">%s</span>' % _esc(status_ok)
        out.append(
            '<tr>'
            '<td class="c-inst" title="%s">%s</td>'
            '<td>%s</td>'
            '<td style="color:%s;font-weight:600">%s</td>'
            '<td>%s min</td>'
            '<td>%s min</td>'
            '<td>%s min</td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '</tr>' % (
                _esc(r.get('name')), _esc(r.get('name')),
                _esc(r.get('group_label') or r.get('group')),
                c, pct,
                r.get('effective_minutes'), r.get('down_minutes'),
                r.get('monitor_minutes'), r.get('downtime_count'),
                r.get('maintenance_minutes', 0), r.get('maintenance_count', 0),
                r.get('maintenance_total_minutes', 0),
                status,
            ))
    return ''.join(out)


def _downtime_table_rows(downtimes, group_label_fn, ts_text_fn, labels):
    """宕机记录表：服务端静态渲染（不参与搜索/排序交互）。"""
    if not downtimes:
        return ('<tr><td colspan="7" class="empty-cell">%s</td></tr>'
                % _esc(labels.get('no_downtime', '')))
    out = []
    for d in downtimes:
        if d.get('ongoing'):
            badge = '<span class="tag tag-warn">%s</span>' % _esc(labels.get('ongoing', ''))
        else:
            badge = '<span class="tag tag-ok">%s</span>' % _esc(labels.get('recovered', ''))
        out.append(
            '<tr>'
            '<td class="c-inst" title="%s">%s</td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '<td>%s min</td>'
            '<td><code class="reason">%s</code></td>'
            '<td>%s</td>'
            '</tr>' % (
                _esc(d.get('name')), _esc(d.get('name')),
                _esc(group_label_fn(d.get('group'))),
                _esc(ts_text_fn(d.get('down_ts'))),
                _esc(ts_text_fn(d.get('recover_ts'))) if d.get('recover_ts') else '-',
                d.get('duration_minutes'),
                _esc(d.get('reason_code')),
                badge,
            ))
    return ''.join(out)


def _page_size(orientation):
    """A4 页面方向 → @page size 值（默认横向，适合宽表报告）。"""
    return 'A4 portrait' if orientation == 'portrait' else 'A4 landscape'


def version_suffix(version, edition):
    """版本后缀文本：' v26.12.10.0（community）'；无版本返回空串。"""
    if not version:
        return ''
    return ' v%s%s' % (version, ('（%s）' % edition) if edition else '')


def _env_summary_rows(instances, glabel_fn):
    """按分组聚合实例级统计，生成「各环境可用性统计」汇总表行。

    纯展示层聚合：实例数 / 有效时长 / 不可用时长 / 加权在线率
    （= 1 − Σ不可用 ÷ Σ有效，与整体在线率同口径），不重新计算任何
    统计公式，仅对 build_sla_report 产物做分组求和。
    """
    groups = {}
    for r in instances:
        g = r.get('group') or '-'
        agg = groups.setdefault(g, {'count': 0, 'eff': 0.0, 'down': 0.0})
        agg['count'] += 1
        try:
            agg['eff'] += float(r.get('effective_minutes') or 0)
        except (TypeError, ValueError):
            pass
        try:
            agg['down'] += float(r.get('down_minutes') or 0)
        except (TypeError, ValueError):
            pass
    rows = []
    for g in sorted(groups):
        agg = groups[g]
        if agg['eff'] > 0:
            pct = '%.2f%%' % ((1 - agg['down'] / agg['eff']) * 100)
        else:
            pct = '-'
        rows.append(
            '<tr>'
            '<td>%s</td>'
            '<td class="num">%d</td>'
            '<td class="num">%s min</td>'
            '<td class="num">%s min</td>'
            '<td class="num" style="font-weight:600;color:var(--accent)">%s</td>'
            '</tr>' % (
                _esc(glabel_fn(g)), agg['count'],
                _fmt_min(agg['eff']), _fmt_min(agg['down']), pct,
            ))
    return ''.join(rows)


def _fmt_min(v):
    """分钟数展示：整数值去小数点（43200.0 → 43200），其余保留一位。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return '0'
    return '%g' % f


def _coverage_tip_html(instances, from_ts, to_ts, labels):
    """数据覆盖不足提示（纯展示层，不修改 SLA 公式）。

    累计有效监控时长显著低于「查询周期 × 实例数」（低于 50%）时给出
    提示条，提醒阅读者统计结果可能受监控中断 / 实例长期离线影响。
    """
    try:
        period_min = (float(to_ts) - float(from_ts)) / 60.0
    except (TypeError, ValueError):
        return ''
    if period_min <= 0 or not instances:
        return ''
    expected = period_min * len(instances)
    if expected <= 0:
        return ''
    eff_total = 0.0
    for r in instances:
        try:
            eff_total += float(r.get('effective_minutes') or 0)
        except (TypeError, ValueError):
            pass
    ratio = eff_total / expected
    if ratio >= 0.5:
        return ''
    cov = int(round(ratio * 100))
    tpl = labels.get('coverage_tip') or (
        '数据覆盖不足：累计有效监控时长仅为查询周期的 {cov}%，统计结果可能受'
        '监控采集中断或实例长期离线影响，请结合业务确认后再做结论。')
    return '<div class="tip-banner">%s</div>' % _esc(_fmt_sub(tpl, cov=cov))


def render_sla_html(report, meta):
    """把 SLA 报表数据渲染为独立可离线打开的 HTML 文件内容。

    :param report: ``build_sla_report`` 的返回 dict（overall/instances/downtimes）
    :param meta:   dict，需包含：
        - from_ts / to_ts: 统计起止（epoch 秒）
        - generated: 生成时间文本（已按本地时区格式化）
        - scope_label: 当前分组范围的显示名（如“生产”或“全部分组”）
        - group_labels: {分组code: 显示名}
        - version / edition / lang: 平台版本与语言
        - labels: 翻译文案 dict（键见函数内引用，均带兜底默认值）
    :return: 完整 HTML 文档字符串（utf-8 安全，无外部资源引用）
    """
    report = report or {}
    meta = meta or {}
    labels = meta.get('labels') or {}
    ov = report.get('overall') or {}
    instances = list(report.get('instances') or [])
    downtimes = list(report.get('downtimes') or [])
    group_labels = meta.get('group_labels') or {}

    # — 模板模式与品牌开关（缺省 = 标准报告模式，全开关关闭）—
    mode = meta.get('mode') or 'standard'
    if mode not in ('standard', 'enterprise', 'original'):
        mode = 'standard'
    brand_in = meta.get('brand') or {}
    brand = {}
    for k, default in (('show_enterprise_logo', False),
                       ('show_enterprise_name', False),
                       ('show_platform_logo', False),
                       ('show_platform_name', False),
                       ('show_version', False),
                       ('show_edition', False),
                       ('show_slogan', False),
                       ('show_staff_info', False),
                       ('show_custom_footer', False)):
        brand[k] = bool(brand_in.get(k, default))
    # 原始品牌模式：未显式传开关时，默认开启平台品牌展示（保留原项目署名能力）
    if mode == 'original' and not brand_in:
        brand = {k: True for k in brand}
    ent = meta.get('enterprise') or {}
    logo_data_uri = meta.get('logo_data_uri') or ''
    # 企业定制模式下，Logo 开关默认打开（上传了 Logo 即展示）
    if mode == 'enterprise' and 'show_enterprise_logo' not in brand_in:
        brand['show_enterprise_logo'] = bool(logo_data_uri)

    def glabel(code):
        return group_labels.get(code) or code or '-'

    lang = _esc(meta.get('lang') or 'zh')
    title = _esc(labels.get('title') or '在线率报表（SLA）')
    # 企业定制模式：标题/副标题允许被企业配置覆盖（未填写则用默认文案）
    ent_title = (ent.get('report_title') or '').strip()
    report_title = _esc(ent_title or labels.get('title_report')
                        or '数据库运行可用性分析报告')
    ent_sub_en = (ent.get('report_title_en') or '').strip()
    report_sub_en = _esc(ent_sub_en or labels.get('title_sub_en')
                         or 'Database Availability Report')
    logo_subtitle = _esc(labels.get('logo_subtitle')
                         or '基于 AI 的智能数据库巡检平台')
    version = _esc(meta.get('version') or '')
    edition = _esc(meta.get('edition') or '')
    generated = _esc(meta.get('generated') or '')
    scope_label = _esc(meta.get('scope_label') or '')
    range_text = '%s ~ %s' % (
        _esc(_ts_text(meta.get('from_ts'))), _esc(_ts_text(meta.get('to_ts'))))
    version_span = ('<span>%s：<b>v%s%s</b></span>' % (
        _esc(labels.get('version_label', '平台版本')), version,
        ('（%s）' % edition) if edition else '')) if version else ''

    # — 品牌块（按开关组装：企业 Logo/名称 或 平台 Logo/名称/标语/版本徽章）—
    edition_badge = ('<span class="bedition">%s</span>' % edition) if edition else ''
    brand_html = ''
    if brand['show_enterprise_logo'] and logo_data_uri:
        brand_html += ('<img class="rpt-ent-logo" src="%s" alt="enterprise logo">'
                       % _esc(logo_data_uri))
    if brand['show_platform_logo']:
        brand_html += _LOGO_SVG
    if brand['show_enterprise_name']:
        ent_name = _esc((ent.get('enterprise_name') or '').strip())
        if ent_name:
            brand_html += '<span class="rpt-ent-name">%s</span>' % ent_name
            dept = _esc((ent.get('department') or '').strip())
            if dept:
                brand_html += '<span class="rpt-ent-dept">%s</span>' % dept
    if brand['show_platform_name']:
        brand_html += ('<span class="bname">Raccoon<span class="bx">X</span>'
                       '%s</span>' % edition_badge)
    if brand['show_slogan']:
        brand_html += '<span class="bslogan">%s</span>' % logo_subtitle
    if not brand_html:
        # 无任何品牌元素：保留标题块独占页眉（标准无品牌模式）
        brand_html = ''
    header_note = ''
    if brand['show_custom_footer'] and (ent.get('header_text') or '').strip():
        header_note = ('<div class="rpt-header-note">%s</div>'
                       % _esc(ent['header_text'].strip()))
    conf_html = ''
    if (ent.get('confidentiality') or '').strip():
        conf_html = ('<div class="rpt-conf">%s</div>'
                     % _esc(ent['confidentiality'].strip()))
    report_no_html = ''
    if (ent.get('report_no') or '').strip():
        report_no_html = ('<span>%s：<b>%s</b></span>' % (
            _esc(labels.get('report_no_label', '报告编号')),
            _esc(ent['report_no'].strip())))
    # 版本/社区版标识：受开关控制（原始品牌模式默认开启）
    meta_version_html = version_span if brand['show_version'] else ''
    if brand['show_edition'] and edition and not meta_version_html:
        meta_version_html = ('<span>%s：<b>%s</b></span>' % (
            _esc(labels.get('edition_label', '版本类型')), edition))

    # — KPI 汇总卡（与平台页面一致；整体在线率突出显示；几何图标，无 Emoji）—
    overall_pct = ov.get('sla_pct')
    overall_txt = '-' if overall_pct is None else '%s%%' % overall_pct
    kpi_cards = ''.join([
        '<div class="kpi featured"><div class="kt"><span class="ico" '
        'style="background:#00b093;color:#fff">&#9670;</span>%s</div>'
        '<div class="kv">%s</div><div class="ks">%s</div></div>' % (
            _esc(labels.get('card_overall', '整体在线率')), overall_txt,
            _esc(_fmt_sub(labels.get('kpi_overall_sub', ''),
                          eff=ov.get('effective_minutes', 0),
                          mon=ov.get('monitor_minutes', 0)))),
        '<div class="kpi"><div class="kt"><span class="ico" '
        'style="background:#0A2A6E;color:#fff">&#9635;</span>%s</div>'
        '<div class="kv">%s</div><div class="ks">%s</div></div>' % (
            _esc(labels.get('card_instances', '受监控实例')),
            ov.get('instance_count', 0),
            _esc(_fmt_sub(labels.get('kpi_instances_sub', ''),
                          n=ov.get('insufficient_count', 0)))),
        '<div class="kpi"><div class="kt"><span class="ico" '
        'style="background:#ef4444;color:#fff">&#9650;</span>%s</div>'
        '<div class="kv red">%s</div><div class="ks">%s</div></div>' % (
            _esc(labels.get('card_downtime', '累计宕机次数')),
            ov.get('downtime_count', 0),
            _esc(_fmt_sub(labels.get('kpi_downtime_sub', ''),
                          down=ov.get('down_minutes', 0)))),
        '<div class="kpi"><div class="kt"><span class="ico" '
        'style="background:#f97316;color:#fff">&#9719;</span>%s</div>'
        '<div class="kv orange">%s min</div><div class="ks">%s</div></div>' % (
            _esc(labels.get('card_unavailable', '累计不可用时长')),
            ov.get('down_minutes', 0),
            _esc(_fmt_sub(labels.get('kpi_down_sub', ''),
                          unk=ov.get('unknown_minutes', 0)))),
        '<div class="kpi"><div class="kt"><span class="ico" '
        'style="background:#7c3aed;color:#fff">&#10010;</span>%s</div>'
        '<div class="kv">%s</div><div class="ks">%s</div></div>' % (
            _esc(labels.get('card_maintenance', '计划内维护')),
            ov.get('maintenance_count', 0),
            _esc(_fmt_sub(labels.get('kpi_maint_sub', ''),
                          m=ov.get('maintenance_minutes', 0),
                          total=ov.get('maintenance_total_minutes', 0)))),
    ])

    # — 提示条：数据不足 + 数据覆盖不足 + 计划内维护排除（均为展示层，不改统计口径）—
    tip_html = ''
    if (ov.get('insufficient_count') or 0) > 0:
        tip_html += ('<div class="tip-banner">%s</div>'
                     % _esc(labels.get('insufficient_tip', '')))
    tip_html += _coverage_tip_html(
        instances, meta.get('from_ts'), meta.get('to_ts'), labels)
    # 计划内维护排除提示：仅当统计范围内确实存在维护排除分钟时展示
    if (ov.get('maintenance_minutes') or 0) > 0 or (ov.get('maintenance_count') or 0) > 0:
        tpl = labels.get('maint_tip') or (
            '计划内维护时段已从在线率统计中排除：排除 {m} 分钟 · 维护 {n} 次 · '
            '累计维护时长 {total} 分钟（维护中的宕机不计为故障）。')
        tip_html += ('<div class="tip-banner">%s</div>'
                     % _esc(_fmt_sub(tpl,
                                     m=ov.get('maintenance_minutes', 0),
                                     n=ov.get('maintenance_count', 0),
                                     total=ov.get('maintenance_total_minutes', 0))))

    # — 图表与明细：默认升序（与平台页面默认排序一致），服务端先渲染首屏 —
    sorted_rows = sorted(instances, key=_sort_key)
    for r in sorted_rows:
        r = dict(r)
        r['group_label'] = glabel(r.get('group'))
    chart_rows = _instance_chart_rows(
        sorted_rows, labels.get('status_insufficient', '数据不足')
    ).replace('__NO_DATA__', _esc(labels.get('no_data', '')))
    tbody_rows = _instance_table_rows(
        sorted_rows,
        labels.get('status_ok', '正常'),
        labels.get('status_insufficient', '数据不足'),
    ).replace('__NO_DATA__', _esc(labels.get('no_data', '')))
    env_rows = _env_summary_rows(
        instances, glabel).replace('__NO_DATA__', _esc(labels.get('no_data', '')))
    if not env_rows:
        env_rows = ('<tr><td colspan="5" class="empty-cell">%s</td></tr>'
                    % _esc(labels.get('no_data', '')))

    down_rows = _downtime_table_rows(
        downtimes, glabel, _ts_text,
        {'no_downtime': labels.get('no_downtime', ''),
         'ongoing': labels.get('ongoing', '进行中'),
         'recovered': labels.get('recovered', '已恢复')})
    down_table_cls = 'rpt down no-rows' if not downtimes else 'rpt down'

    # — 页脚（按开关组装：企业名/平台名/版本/标语/自定义页脚 + 编制审核信息）—
    foot_parts = []
    if brand['show_enterprise_name'] and (ent.get('enterprise_name') or '').strip():
        foot_parts.append('<span class="brand">%s</span>'
                          % _esc(ent['enterprise_name'].strip()))
    if brand['show_platform_name']:
        foot_parts.append('<span class="brand">Raccoon<span class="bx">X</span>'
                          '%s</span>' % (version_suffix(version, edition)
                                         if version else ''))
    elif version and brand['show_version']:
        foot_parts.append('<span>%s v%s%s</span>' % (
            _esc(labels.get('version_label', '平台版本')), version,
            ('（%s）' % edition) if edition else ''))
    if brand['show_custom_footer'] and (ent.get('footer_text') or '').strip():
        foot_parts.append('<span>%s</span>' % _esc(ent['footer_text'].strip()))
    foot_static = _esc(labels.get('footer_static', ''))
    if foot_static:
        foot_parts.append('<span>%s · %s %s</span>' % (
            foot_static, _esc(labels.get('generated', '生成时间')), generated))
    staff_html = ''
    if brand['show_staff_info']:
        staff_bits = []
        if (ent.get('prepared_by') or '').strip():
            staff_bits.append('%s：%s' % (
                _esc(labels.get('prepared_by_label', '编制人员')),
                _esc(ent['prepared_by'].strip())))
        if (ent.get('reviewed_by') or '').strip():
            staff_bits.append('%s：%s' % (
                _esc(labels.get('reviewed_by_label', '审核人员')),
                _esc(ent['reviewed_by'].strip())))
        if staff_bits:
            staff_html = ('<div class="staff">%s</div>'
                          % ''.join('<span>%s</span>' % b for b in staff_bits))
    footer_html = ('<footer class="rpt-foot">%s%s</footer>'
                   % (''.join(foot_parts), staff_html))

    # — 主色调注入（企业配置覆盖默认深蓝；非法值回退默认）—
    color = (ent.get('primary_color') or '').strip()
    accent_css = ''
    if color and re.match(r'^#[0-9A-Fa-f]{6}$|^#[0-9A-Fa-f]{3}$', color):
        accent_css = ':root{--accent:%s}' % color
    page_css = '@page{size:%s;margin:10mm}' % _page_size(
        ent.get('page_orientation') or 'landscape')

    # — 内嵌数据快照（供本地交互：搜索/分组筛选/排序/悬停提示）—
    payload = {
        'instances': [{
            'name': r.get('name'), 'group': r.get('group'),
            'sla': r.get('sla_pct'),
            'eff': r.get('effective_minutes'), 'down': r.get('down_minutes'),
            'mon': r.get('monitor_minutes'), 'unk': r.get('unknown_minutes'),
            'cnt': r.get('downtime_count'),
            'mm': r.get('maintenance_minutes'),
            'mcnt': r.get('maintenance_count'),
            'mtotal': r.get('maintenance_total_minutes'),
            'insufficient': bool(r.get('insufficient')),
        } for r in instances],
        'group_labels': group_labels,
        'labels': {
            'status_ok': labels.get('status_ok', '正常'),
            'status_insufficient': labels.get('status_insufficient', '数据不足'),
            'no_data': labels.get('no_data', ''),
            'col_group': labels.get('col_group', '分组'),
            'col_sla': labels.get('col_sla', '在线率'),
            'col_effective': labels.get('col_effective', '有效监控'),
            'col_down': labels.get('col_down', '不可用'),
            'col_monitor': labels.get('col_monitor', '监控异常'),
            'col_unknown': labels.get('col_unknown', '采样空洞'),
            'col_count': labels.get('col_count', '宕机次数'),
            'col_maintenance': labels.get('col_maintenance', '计划内维护'),
        },
    }
    data_json = json.dumps(payload, ensure_ascii=False,
                           separators=(',', ':')).replace('</', '<\\/')

    cols_inst = [labels.get(k, d) for k, d in (
        ('col_instance', '实例'), ('col_group', '分组'), ('col_sla', '在线率'),
        ('col_effective', '有效监控'), ('col_down', '不可用'),
        ('col_monitor', '监控异常'), ('col_count', '宕机次数'),
        ('col_maintenance', '计划内维护'), ('col_maint_count', '维护次数'),
        ('col_maint_total', '累计维护时长'),
        ('col_status', '数据状态'))]
    cols_down = [labels.get(k, d) for k, d in (
        ('col_instance', '实例'), ('col_group', '分组'), ('col_down_at', '宕机时间'),
        ('col_recover_at', '恢复时间'), ('col_duration', '不可用时长'),
        ('col_reason', '原因码'), ('col_ongoing', '状态'))]

    _body = """<!DOCTYPE html>
<html lang="%(lang)s">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>%(title)s</title>
<style>%(css)s%(accent_css)s</style>
</head>
<body>
<div class="report">
  <header class="rpt-head">
    <div class="rpt-brand">%(brand_html)s</div>
    <div class="rpt-titleblock">
      %(conf_html)s
      %(header_note)s
      <h1>%(report_title)s</h1>
      <div class="en-sub">%(report_sub_en)s</div>
      <div class="rpt-meta">
        <span>%(range_label)s：<b>%(range_text)s</b></span>
        <span>%(scope_label_txt)s：<b>%(scope_label)s</b></span>
        <span>%(generated_label)s：<b>%(generated)s</b></span>
        %(report_no_html)s
        %(meta_version_html)s
      </div>
    </div>
  </header>

  <section class="sec-block">
    <h2 class="sec">%(sec1_title)s</h2>
    <section class="kpi-grid">%(kpi_cards)s</section>
    %(tip_html)s
  </section>

  <section class="sec-block">
    <h2 class="sec">%(sec2_title)s</h2>
    <div class="twrap" style="margin-bottom:12px">
      <table class="rpt env">
        <thead><tr>%(cols_env)s</tr></thead>
        <tbody>%(env_rows)s</tbody>
      </table>
    </div>
    <div class="toolbar">
      <input type="search" id="sla-f-q" placeholder="%(search_ph)s" aria-label="%(search_ph)s">
      <select id="sla-f-group" aria-label="%(filter_group)s">
        <option value="">%(filter_group)s</option>
      </select>
      <button type="button" class="btn active" id="sla-sort-asc">%(sort_asc)s</button>
      <button type="button" class="btn" id="sla-sort-desc">%(sort_desc)s</button>
      <button type="button" class="btn btn-print" id="sla-print">&#128424; %(print_btn)s</button>
    </div>
    <div class="chart-box" id="sla-chart">%(chart_rows)s</div>
  </section>

  <section class="sec-block">
    <h2 class="sec">%(sec3_title)s</h2>
    <div class="twrap">
      <table class="%(down_table_cls)s" id="sla-downtime-table">
        <thead><tr>%(cols_down)s</tr></thead>
        <tbody>%(down_rows)s</tbody>
      </table>
    </div>
  </section>

  <section class="sec-block">
    <h2 class="sec">%(sec4_title)s</h2>
    <div class="twrap">
      <table class="rpt inst" id="sla-instance-table">
        <thead><tr>%(cols_inst)s</tr></thead>
        <tbody id="sla-tbody">%(tbody_rows)s</tbody>
      </table>
    </div>
  </section>

  <section class="sec-block">
    <h2 class="sec">%(sec5_title)s</h2>
    <section class="notes">
      <p>%(method_note)s</p>
      <p>%(gap_note)s</p>
    </section>
  </section>

  %(footer_html)s
</div>
<div id="sla-tip" role="tooltip"></div>
<script type="application/json" id="sla-data">%(data_json)s</script>
<script>%(js)s</script>
</body>
</html>
""" % {
        'lang': lang,
        'title': title,
        'css': _CSS,
        'accent_css': accent_css,
        'brand_html': brand_html,
        'conf_html': conf_html,
        'header_note': header_note,
        'report_title': report_title,
        'report_sub_en': report_sub_en,
        'range_label': _esc(labels.get('range_label', '统计起止时间')),
        'range_text': range_text,
        'generated_label': _esc(labels.get('generated', '生成时间')),
        'generated': generated,
        'scope_label_txt': _esc(labels.get('scope_label', '统计分组')),
        'scope_label': scope_label,
        'report_no_html': report_no_html,
        'meta_version_html': meta_version_html,
        'sec1_title': _esc(labels.get('sec1_title', '一、数据库运行情况概览')),
        'sec2_title': _esc(labels.get('sec2_title', '二、各环境可用性统计')),
        'sec3_title': _esc(labels.get('sec3_title', '三、数据库异常事件分析')),
        'sec4_title': _esc(labels.get('sec4_title', '四、数据库实例运行明细')),
        'sec5_title': _esc(labels.get('sec5_title', '五、统计口径及数据质量说明')),
        'kpi_cards': kpi_cards,
        'tip_html': tip_html,
        'cols_env': ''.join('<th>%s</th>' % _esc(c) for c in (
            labels.get('env_col_group', '环境/分组'),
            labels.get('env_col_instances', '实例数'),
            labels.get('env_col_effective', '有效监控时长'),
            labels.get('env_col_down', '不可用时长'),
            labels.get('env_col_sla', '加权在线率'))),
        'env_rows': env_rows,
        'search_ph': _esc(labels.get('search_ph', '搜索实例名称…')),
        'filter_group': _esc(labels.get('filter_group', '全部分组')),
        'sort_asc': _esc(labels.get('sort_asc', '↑ 低 → 高')),
        'sort_desc': _esc(labels.get('sort_desc', '↓ 高 → 低')),
        'print_btn': _esc(labels.get('print_btn', '打印 / 另存为 PDF')),
        'chart_rows': chart_rows,
        'cols_inst': ''.join('<th>%s</th>' % _esc(c) for c in cols_inst),
        'tbody_rows': tbody_rows,
        'cols_down': ''.join('<th>%s</th>' % _esc(c) for c in cols_down),
        'down_table_cls': down_table_cls,
        'down_rows': down_rows,
        'method_note': _esc(labels.get('method_note', '')),
        'gap_note': _esc(labels.get('gap_note', '')),
        'footer_html': footer_html,
        'data_json': data_json,
        'js': _JS,
    }
    return _body.replace('@@PAGE@@', page_css)
