
// ─── 通用工具函数 ─────────────────────────────────────

function copyToClipboard(text, msg) {
  const successMsg = msg || '已复制到剪贴板';
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => {
      toastSuccess(successMsg);
    }).catch(() => {
      fallbackCopy(text, successMsg);
    });
  } else {
    fallbackCopy(text, successMsg);
  }
}

function fallbackCopy(text, msg) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.cssText = 'position:fixed;left:-9999px;top:-9999px';
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  try {
    document.execCommand('copy');
    toastSuccess(msg || '已复制到剪贴板');
  } catch(e) {
    // 复制失败，显示链接让用户手动复制
    showShareLinkDialog(text);
  }
  document.body.removeChild(ta);
}

function showShareLinkDialog(url) {
  const backdropId = 'share-link-backdrop-' + Date.now();
  const inputId = 'share-input-' + Date.now();
  const html =
    '<div id="' + backdropId + '" style="position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.6);z-index:999999;display:flex;align-items:center;justify-content:center">' +
      '<div style="background:var(--surface2);border:1px solid var(--border);border-radius:12px;padding:24px;max-width:500px;width:90%;max-height:calc(100vh - 32px);overflow-y:auto">' +
        '<h3 style="margin:0 0 12px;color:var(--text);font-size:16px">📤 分享链接</h3>' +
        '<p style="margin:0 0 12px;color:var(--text-muted);font-size:13px">链接已生成，请复制后分享：</p>' +
        '<input id="' + inputId + '" type="text" value="' + escHtml(url) + '" readonly style="width:100%;padding:10px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:13px;margin-bottom:16px" onclick="this.select()">' +
        '<div style="display:flex;gap:8px;justify-content:flex-end">' +
          '<button id="copy-btn-' + inputId + '" style="padding:8px 16px;background:#238636;color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:13px">复制链接</button>' +
          '<button onclick="document.getElementById(\'' + backdropId + '\').remove()" style="padding:8px 16px;background:var(--surface2);color:var(--text-muted);border:none;border-radius:6px;cursor:pointer;font-size:13px">关闭</button>' +
        '</div>' +
      '</div>' +
    '</div>';
  document.documentElement.insertAdjacentHTML('beforeend', html);
  const backdrop = document.getElementById(backdropId);
  backdrop.addEventListener('click', function(e) {
    if (e.target === backdrop) backdrop.remove();
  });
  backdrop.querySelector('#copy-btn-' + inputId).addEventListener('click', function() {
    const input = backdrop.querySelector('#' + inputId);
    input.select();
    function onCopied() {
      backdrop.querySelector('#copy-btn-' + inputId).textContent = '已复制';
      backdrop.querySelector('#copy-btn-' + inputId).style.background = '#00C8A0';
      setTimeout(function() { backdrop.remove(); }, 1500);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(onCopied).catch(function() {
        document.execCommand('copy');
        onCopied();
      });
    } else {
      document.execCommand('copy');
      onCopied();
    }
  });
}

function showConfirmDialog(title, message) {
  return new Promise((resolve) => {
    const backdropId = 'confirm-backdrop-' + Date.now();
    const html =
      '<div id="' + backdropId + '" style="position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.6);z-index:999999;display:flex;align-items:center;justify-content:center">' +
        '<div style="background:#1A2338;border:1px solid #2A3650;border-radius:12px;padding:24px;max-width:420px;width:90%;max-height:calc(100vh - 32px);overflow-y:auto;color:#CBD5E1;">' +
          '<h3 style="margin:0 0 12px;color:#F8F9FA;font-size:16px">' + escHtml(title) + '</h3>' +
          '<p style="margin:0 0 20px;color:#CBD5E1;font-size:14px;white-space:pre-wrap">' + escHtml(message) + '</p>' +
          '<div style="display:flex;gap:8px;justify-content:flex-end">' +
            '<button id="' + backdropId + '-cancel" style="padding:8px 16px;background:#2A3650;color:#CBD5E1;border:none;border-radius:6px;cursor:pointer;font-size:13px">取消</button>' +
            '<button id="' + backdropId + '-ok" style="padding:8px 16px;background:#EF4444;color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:13px">确定</button>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.documentElement.insertAdjacentHTML('beforeend', html);
    const backdrop = document.getElementById(backdropId);

    let resolved = false;
    function cleanUp(result) {
      if (resolved) return;
      resolved = true;
      document.removeEventListener('keydown', onKey);
      backdrop.remove();
      resolve(result);
    }

    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); cleanUp(false); }
    }
    document.addEventListener('keydown', onKey);

    backdrop.addEventListener('click', function(e) {
      if (e.target === backdrop) { e.stopPropagation(); cleanUp(false); }
    });

    backdrop.querySelector('#' + backdropId + '-cancel').addEventListener('click', function() { cleanUp(false); });
    backdrop.querySelector('#' + backdropId + '-ok').addEventListener('click', function() { cleanUp(true); });
  });
}

// ─── 带输入的 div 弹窗（替换原生 prompt） ─────────────────────────────
function showPromptDialog(title, message, defaultVal) {
  return new Promise((resolve) => {
    const backdropId = 'prompt-backdrop-' + Date.now();
    const html =
      '<div id="' + backdropId + '" style="position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.6);z-index:999999;display:flex;align-items:center;justify-content:center">' +
        '<div style="background:#1A2338;border:1px solid #2A3650;border-radius:12px;padding:24px;max-width:440px;width:90%;max-height:calc(100vh - 32px);overflow-y:auto;color:#CBD5E1;">' +
          '<h3 style="margin:0 0 12px;color:#F8F9FA;font-size:16px">' + escHtml(title) + '</h3>' +
          (message ? '<p style="margin:0 0 14px;color:#CBD5E1;font-size:14px;white-space:pre-wrap">' + escHtml(message) + '</p>' : '') +
          '<input id="' + backdropId + '-input" type="text" value="' + escHtml(defaultVal || '') + '" style="width:100%;padding:9px 11px;background:#0F172A;border:1px solid #2A3650;border-radius:8px;color:#F8F9FA;font-size:13px;box-sizing:border-box" />' +
          '<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:18px">' +
            '<button id="' + backdropId + '-cancel" style="padding:8px 16px;background:#2A3650;color:#CBD5E1;border:none;border-radius:6px;cursor:pointer;font-size:13px">取消</button>' +
            '<button id="' + backdropId + '-ok" style="padding:8px 16px;background:#3B82F6;color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:13px">确定</button>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.documentElement.insertAdjacentHTML('beforeend', html);
    const backdrop = document.getElementById(backdropId);
    const input = document.getElementById(backdropId + '-input');

    let resolved = false;
    function cleanUp(result) {
      if (resolved) return;
      resolved = true;
      document.removeEventListener('keydown', onKey);
      backdrop.remove();
      resolve(result);
    }
    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); cleanUp(null); }
      else if (e.key === 'Enter') { e.preventDefault(); cleanUp(input.value); }
    }
    document.addEventListener('keydown', onKey);
    backdrop.addEventListener('click', function(e) {
      if (e.target === backdrop) { e.stopPropagation(); cleanUp(null); }
    });
    backdrop.querySelector('#' + backdropId + '-cancel').addEventListener('click', function() { cleanUp(null); });
    backdrop.querySelector('#' + backdropId + '-ok').addEventListener('click', function() { cleanUp(input.value); });
    setTimeout(() => input.focus(), 30);
  });
}

// ─── RAG 知识库 ─────────────────────────────────────
async function showRagPage() {
  // 先绑定按钮，不受后续加载影响
  document.getElementById('rag-upload-btn').onclick = uploadRagDocument;
  // 并行加载，但各自捕获错误，互不影响
  loadRagDocuments().catch(e => console.error('loadRagDocuments failed', e));
  checkEmbeddingStatus().catch(e => console.error('checkEmbeddingStatus failed', e));
}

// ─── 协同诊断中枢（智能诊断中心） ───────────────────────────────
// 各专员角色匹配的 SVG（viewBox 0 0 24 24，线条随主题色）
const INTEL_SPEC_SVG = {
  monitor_sentinel: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7"/><path d="M18.5 6.5a2.5 2.5 0 0 1 0 4"/></svg>',
  inspection_expert: '<svg viewBox="0 0 24 24"><circle cx="10" cy="9" r="3.6"/><path d="M4.5 20c0-3.3 2.5-6 5.5-6s5.5 2.7 5.5 6"/><circle cx="16.5" cy="15.5" r="3"/><path d="M19 18l2.5 2.5"/></svg>',
  rootcause_expert: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7"/><circle cx="15.5" cy="15.5" r="2.2"/><path d="M15.5 12.5v6M12.5 15.5h6"/></svg>',
  sql_governance: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7"/><path d="M9.5 14l-2 2 2 2M14.5 14l2 2-2 2"/></svg>',
  lock_analyst: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7"/><path d="M15 13.5v-1.5a2.5 2.5 0 0 0-5 0v1.5"/><rect x="10" y="13.5" width="4" height="3.2" rx="1"/></svg>',
  coordinator: '<svg viewBox="0 0 24 24"><circle cx="12" cy="5" r="2.4"/><circle cx="5" cy="18" r="2.2"/><circle cx="19" cy="18" r="2.2"/><path d="M12 7.4V12M12 12 6.5 16M12 12l5.5 4M12 12v6"/></svg>',
  // 阶段 C 扩展专家
  index_advisor: '<svg viewBox="0 0 24 24"><path d="M4 7h16M4 12h10M4 17h6"/><circle cx="18" cy="16" r="2.5"/><path d="M20.5 18.5L22 20"/></svg>',
  baseline_compare: '<svg viewBox="0 0 24 24"><path d="M3 17h6v4H3zM9 12h6v9H9zM15 7h6v14h-6z"/><path d="M4 8l4-4 4 4M16 3l3 3 3-3"/></svg>',
  capacity_analyst: '<svg viewBox="0 0 24 24"><path d="M3 20h18"/><path d="M6 20V10M10 20V6M14 20V13M18 20V8"/><circle cx="6" cy="8" r="2"/><circle cx="10" cy="5" r="2"/><circle cx="14" cy="12" r="2"/><circle cx="18" cy="7" r="2"/></svg>',
  native_db: '<svg viewBox="0 0 24 24"><circle cx="12" cy="7" r="4"/><path d="M4 20c0-3.3 2.7-6 6-6h4c3.3 0 6 2.7 6 6"/><path d="M8 10V6M16 10V6M12 6V3"/><path d="M7 14l-2 2 2 2M17 14l2 2-2 2"/></svg>',
  nl_query_expert: '<svg viewBox="0 0 24 24"><path d="M8 9h8M8 13h5M8 17h3"/><circle cx="17" cy="17" r="2.5"/><path d="M19 19l2.5 2.5"/></svg>',
  // 阶段 2：BIC-QA 知识检索专家
  bicqa_expert: '<svg viewBox="0 0 24 24"><path d="M4 5a2 2 0 0 1 2-2h6v16H6a2 2 0 0 0-2 2V5Z"/><path d="M20 5a2 2 0 0 0-2-2h-6v16h6a2 2 0 0 1 2 2V5Z"/><path d="M12 3v16"/></svg>',
  // 定向分析专员：靶心 + 单点聚焦
  focus_analyst: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="0.8"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>'
};

// 专家 domain -> 视觉主题（头像渐变、标签、状态色）
const INTEL_SPEC_DOMAIN = {
  orchestration: { cls: 'domain-orchestration', label: '编排' },
  monitor:       { cls: 'domain-monitor',       label: '监控' },
  inspection:    { cls: 'domain-inspection',    label: '巡检' },
  rootcause:     { cls: 'domain-rootcause',      label: '根因' },
  sql:           { cls: 'domain-sql',            label: 'SQL' },
  lock:          { cls: 'domain-sql',            label: '并发' },
  nl:            { cls: 'domain-nl',            label: 'NL2SQL' },
  knowledge:     { cls: 'domain-knowledge',     label: '知识' },
  focus:         { cls: 'domain-focus',         label: '定向' },
  general:       { cls: 'domain-general',       label: '通用' }
};
function intelSpecSvg(id) {
  return INTEL_SPEC_SVG[id] || '<svg viewBox="0 0 24 24"><circle cx="7" cy="7" r="2.4"/><circle cx="17" cy="7" r="2.4"/><circle cx="12" cy="17" r="2.4"/><path d="M8.5 8.5 11 15M15.5 8.5 13 15M9 7h6"/></svg>';
}

async function loadIntelligencePage() {
  const runBtn = document.getElementById('intel-run');
  if (runBtn && !runBtn.dataset.bound) {
    runBtn.dataset.bound = '1';
    runBtn.addEventListener('click', runIntelligenceDiagnosis);
  }
  const ctBtn = document.getElementById('intel-create-ticket');
  if (ctBtn && !ctBtn.dataset.bound) {
    ctBtn.dataset.bound = '1';
    ctBtn.addEventListener('click', createIntelligenceTicket);
  }
  loadIntelligenceCapabilities().catch(e => console.error('intelligence capabilities failed', e));
  loadIntelligenceInstances().catch(e => console.error('intelligence instances failed', e));
}

async function loadIntelligenceCapabilities() {
  const g = document.getElementById('intel-cap-grid');
  const c = document.getElementById('intel-cap-count');
  if (!g) return;
  try {
    const res = await fetch('/api/intelligence/capabilities');
    const d = await res.json();
    const caps = (d.capabilities || []);
    if (c) c.textContent = caps.length;
    window.__intelCaps = caps;
    g.innerHTML = caps.map(cap => {
      const isCoord = cap.id === 'coordinator';
      const domain = (cap.domain || 'general').toLowerCase();
      const dinfo = INTEL_SPEC_DOMAIN[domain] || INTEL_SPEC_DOMAIN.general;
      const tags = (cap.tags || [])
        .filter(t => t !== 'coordinator' && t !== cap.id && t !== domain)
        .slice(0, 4)
        .map(t => `<span class="cap-tag">${escHtml(t)}</span>`).join('');
      return `<div class="intel-cap${isCoord ? ' is-coordinator' : ''} ${dinfo.cls}" id="cap-${escHtml(cap.id)}" data-cap-id="${escHtml(cap.id)}">
        <span class="cap-scan"></span>
        <span class="cap-order" data-role="order"></span>
        <div class="cap-head">
          <div class="cap-avatar-col">
            <div class="cap-avatar">${intelSpecSvg(cap.id)}</div>
            <span class="cap-state" data-role="state">待命</span>
          </div>
          <div class="cap-meta">
            <div class="cap-name-row">
              <span class="cap-name" title="${escHtml(cap.name || '')}">${escHtml(cap.name || '')}</span>
              <span class="cap-domain">${escHtml(dinfo.label)}</span>
            </div>
            <div class="cap-desc" title="${escHtml(cap.description || '')}">${escHtml(cap.description || '')}</div>
            <div class="cap-tags">${tags}</div>
          </div>
        </div>
      </div>`;
    }).join('');
  } catch(e) { console.error('loadIntelligenceCapabilities failed', e); }
}

// 重置所有能力卡片状态
function intelResetCapStates() {
  document.querySelectorAll('#intel-cap-grid .intel-cap').forEach(el => {
    el.classList.remove('is-working', 'is-done', 'is-waiting', 'has-order');
    const st = el.querySelector('[data-role="state"]');
    if (st) st.textContent = '待命';
    const od = el.querySelector('[data-role="order"]');
    if (od) od.textContent = '';
  });
  const b = document.getElementById('intel-coordinator-banner');
  if (b) b.style.display = 'none';
}
function intelSetCapState(id, state) {
  const el = document.getElementById('cap-' + id);
  if (!el) return;
  el.classList.remove('is-working', 'is-done', 'is-waiting');
  const st = el.querySelector('[data-role="state"]');
  if (state === 'working') { el.classList.add('is-working'); if (st) st.textContent = '工作中…'; el.scrollIntoView({block:'nearest', behavior:'smooth'}); }
  else if (state === 'done') { el.classList.add('is-done'); if (st) st.textContent = '已完成'; }
  else if (state === 'waiting') { el.classList.add('is-waiting'); if (st) st.textContent = '待命'; }
}

// 协调员下达调度决策后：标记协调员完成、为各角色打上执行顺序角标、展示决策横幅
const _INTEL_ORDER_CIRCLED = ['①','②','③','④','⑤','⑥','⑦','⑧','⑨','⑩'];
function intelApplyCoordinator(evt) {
  if (!evt) return;
  intelSetCapState('coordinator', 'done');
  const seq = evt.sequence || [];
  const names = evt.specialists || {};
  const order = evt.order || {};
  seq.forEach((sid, i) => {
    const el = document.getElementById('cap-' + sid);
    if (!el) return;
    el.classList.add('has-order');
    const od = el.querySelector('[data-role="order"]');
    const num = order[sid] || (i + 1);
    if (od) od.textContent = _INTEL_ORDER_CIRCLED[num - 1] || String(num);
  });
  const banner = document.getElementById('intel-coordinator-banner');
  if (banner) {
    const mode = evt.ai_driven ? 'AI 驱动' : '规则';
    const flow = seq.map(sid => (_INTEL_ORDER_CIRCLED[(order[sid] || 0) - 1] || order[sid] || '') + (names[sid] || sid)).join(' → ');
    const reason = evt.reason || '';
    banner.innerHTML = `<b>协调员（${mode}）</b>${reason ? '：' + escHtml(reason) : ''}` +
      (flow ? `<div style="margin-top:4px;color:var(--text-muted)">执行顺序：${escHtml(flow)}</div>` : '');
    banner.style.display = 'block';
  }
}

async function loadIntelligenceInstances() {
  const sel = document.getElementById('intel-instance');
  const noDs = document.getElementById('intel-no-ds');
  if (!sel) return;
  try {
    const res = await fetch('/api/pro/datasources');
    const data = await res.json();
    const list = (data.ok && data.datasources) ? data.datasources : [];
    sel.innerHTML = '<option value="" disabled selected>' + (i18n('intelligence.select_placeholder') || '请选择目标数据源') + '</option>';
    if (list.length === 0) {
      if (noDs) noDs.style.display = 'block';
      return;
    }
    if (noDs) noDs.style.display = 'none';
    const dbIcons = window.DB_ICONS;
    list.forEach(ds => {
      const icon = dbIcons[ds.db_type] || '🗄️';
      const label = icon + ' ' + (ds.name || (ds.host + ':' + ds.port)) + ' · ' + (ds.db_type || '');
      const opt = document.createElement('option');
      opt.value = ds.id;
      opt.textContent = label;
      sel.appendChild(opt);
    });
  } catch(e) { console.error('loadIntelligenceInstances failed', e); }
}

function intelSetProgress(index, total, label) {
  const wrap = document.getElementById('intel-progress-wrap');
  const bar = document.getElementById('intel-progress-bar');
  const cnt = document.getElementById('intel-progress-count');
  const lbl = document.getElementById('intel-progress-label');
  if (wrap) wrap.classList.add('on');
  if (bar && total > 0) bar.style.width = Math.round((index / total) * 100) + '%';
  if (cnt) cnt.textContent = index + ' / ' + total;
  if (lbl && label) lbl.textContent = label;
}

function runIntelligenceDiagnosis() {
  const sel = document.getElementById('intel-instance');
  const goal = document.getElementById('intel-goal');
  const id = sel ? sel.value : '';
  if (!id) { toastError(i18n('intelligence.select_instance') || '请选择目标数据源'); return; }
  const g = goal ? goal.value.trim() : '';
  const running = document.getElementById('intel-running');
  const runBtn = document.getElementById('intel-run');
  if (running) running.style.display = 'inline';
  if (runBtn) runBtn.disabled = true;

  // 重置能力卡片与进度
  intelResetCapStates();
  document.querySelectorAll('#intel-cap-grid .intel-cap').forEach(el => intelSetCapState(el.dataset.capId, 'waiting'));
  // 协调员先进入「工作中」，等待后端下达调度决策
  if (document.getElementById('cap-coordinator')) intelSetCapState('coordinator', 'working');
  intelSetProgress(0, (window.__intelCaps || []).length || 0, i18n('intelligence.running') || '协同诊断进行中…');

  const finish = () => { if (running) running.style.display = 'none'; if (runBtn) runBtn.disabled = false; };
  const fail = (msg) => {
    finish();
    const wrap = document.getElementById('intel-progress-wrap');
    if (wrap) wrap.classList.remove('on');
    toastError(msg);
  };

  let total = 0, gotResult = false;
  let es;
  try {
    es = new EventSource(`/api/intelligence/diagnose/stream?instance_id=${encodeURIComponent(id)}&goal=${encodeURIComponent(g)}`);
  } catch(e) {
    return runIntelligenceDiagnosisFallback(id, g, finish, fail);
  }

  es.onmessage = (ev) => {
    let evt;
    try { evt = JSON.parse(ev.data); } catch(_) { return; }
    if (evt.type === 'coordinator') {
      total = evt.total || 0;
      intelApplyCoordinator(evt);
      intelSetProgress(0, total, i18n('intelligence.running') || '协同诊断进行中…');
    } else if (evt.type === 'progress') {
      total = evt.total || total; // 若后端中途扩充专员，同步最新总数
      if (evt.phase === 'start') {
        intelSetCapState(evt.current, 'working');
        intelSetProgress(evt.index - 1, total, (evt.name || '') + ' 正在分析…');
      } else if (evt.phase === 'done') {
        intelSetCapState(evt.current, 'done');
        intelSetProgress(evt.index, total, (evt.name || '') + ' 已完成');
      }
    } else if (evt.type === 'result') {
      gotResult = true;
      const d = Object.assign({ ok: true }, evt.result || {});
      window.__intelLastResult = d;
      window.__intelCurrentInstance = id;
      intelSetProgress(total, total, i18n('intelligence.done') || '诊断完成');
      renderIntelligenceResult(d);
      loadIntelligenceTickets(id);
      setTimeout(() => { const w = document.getElementById('intel-progress-wrap'); if (w) w.classList.remove('on'); }, 1200);
      es.close();
      finish();
    } else if (evt.type === 'error') {
      es.close();
      fail(evt.msg || 'error');
    }
  };
  es.onerror = () => {
    es.close();
    if (gotResult) { finish(); return; }
    // 流式不可用时回退到一次性接口
    runIntelligenceDiagnosisFallback(id, g, finish, fail);
  };
}

async function runIntelligenceDiagnosisFallback(id, g, finish, fail) {
  try {
    const res = await fetch(`/api/intelligence/diagnose?instance_id=${encodeURIComponent(id)}&goal=${encodeURIComponent(g)}`);
    const d = await res.json();
    if (!d.ok) { fail(d.msg || 'error'); return; }
    document.querySelectorAll('#intel-cap-grid .intel-cap').forEach(el => intelSetCapState(el.dataset.capId, 'done'));
    if (d.coordinator) intelApplyCoordinator({ reason: d.coordinator.reason, ai_driven: d.coordinator.ai_driven, sequence: d.coordinator.sequence, order: d.coordinator.order, specialists: d.specialists });
    window.__intelLastResult = d;
    window.__intelCurrentInstance = id;
    renderIntelligenceResult(d);
    loadIntelligenceTickets(id);
    const w = document.getElementById('intel-progress-wrap'); if (w) w.classList.remove('on');
    finish();
  } catch(e) {
    fail('请求失败：' + e.message);
  }
}

function renderIntelligenceResult(d) {
  const card = document.getElementById('intel-result-card');
  if (card) card.style.display = 'block';
  renderDiagResultInto(d, 'intel-findings', 'intel-plan', 'intel-plan-validation', 'intel-review');
  const coord = d.coordinator;
  const cn = document.getElementById('intel-coordinator-note');
  if (cn) {
    if (coord) {
      cn.style.display = 'block';
      cn.textContent = '协调员调度' + (coord.ai_driven ? '（AI 驱动）' : '（规则）') + '：' + (coord.reason || '');
    } else {
      cn.style.display = 'none';
    }
  }
  const notes = document.getElementById('intel-notes');
  if (notes) {
    const arr = Array.isArray(d.notes) ? d.notes : [];
    const text = arr.map(n => typeof n === 'string' ? n : JSON.stringify(n)).join('；');
    notes.textContent = text ? ('备注：' + text) : '';
  }
}

// ── 阶段 2：诊断结果旁「问一下 BIC-QA」── 复用 BIC-QA 知识库页的四段式渲染
async function intelAskBicqa() {
  const box = document.getElementById('intel-bicqa-result');
  if (!box) return;
  const d = window.__intelLastResult;
  if (!d) { box.style.display = 'block'; box.innerHTML = '<div class="bicqa-error">尚无诊断结果，请先运行协同诊断。</div>'; return; }
  // 组装问题：诊断目标 + 关键发现（warning/critical，最多 6 条）
  const f = Array.isArray(d.findings) ? d.findings.filter(x => ['warning','critical','error'].includes((x.severity||'').toLowerCase()) && x.source !== 'bicqa_expert') : [];
  let q = '诊断目标：' + (d.goal || '对目标数据源做一次协同诊断');
  if (f.length) {
    q += '\n本地专家主要发现：';
    f.slice(0, 6).forEach(x => { q += '\n- [' + (x.severity||'').toLowerCase() + '] ' + (x.title||'') + '：' + String(x.detail||'').slice(0,160); });
  }
  q += '\n请结合数据库运维知识库，按 现象解读 / 根因排序 / 定位命令 / 处置建议 四段给出分析。';
  const dbtype = ((d.target_meta || {}).db_type) || '';
  box.style.display = 'block';
  box.innerHTML = '<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px"><span style="font-weight:600;font-size:13.5px">🤖 BIC-QA 知识补充</span><span style="font-size:11.5px;color:var(--text-muted)">外部知识库 · 内容已按配置脱敏</span></div><div class="bicqa-loading">正在检索 BIC-QA 知识库…</div>';
  try {
    const res = await fetch('/api/bicqa/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ question: q, dbtype: dbtype })
    });
    const r = await res.json();
    if (r.ok && r.result) {
      box.innerHTML = '<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px"><span style="font-weight:600;font-size:13.5px">🤖 BIC-QA 知识补充</span><span style="font-size:11.5px;color:var(--text-muted)">外部知识库 · 仅供参考，变更操作请走工单审批</span></div>' + bicqaFourSegHtml(String(r.result));
    } else if (r.error_code === 'BICQA_UNAVAILABLE') {
      box.innerHTML = '<div class="bicqa-error">BIC-QA 未启用或未配置 API Key。请前往 <a href="#" onclick="showPage(\'bicqa\');return false">BIC-QA 知识库</a> 页配置后再试；未配置时不向外部发送任何数据。</div>';
    } else {
      box.innerHTML = '<div class="bicqa-error">' + escHtml(r.msg || r.error || 'BIC-QA 调用失败') + '</div>';
    }
  } catch (e) {
    box.innerHTML = '<div class="bicqa-error">请求失败：' + escHtml(e.message || String(e)) + '</div>';
  }
}

function createIntelligenceTicket() {
  const d = window.__intelLastResult;
  const id = window.__intelCurrentInstance;
  if (!d || !id) { toastError(i18n('intelligence.run_first') || '请先完成一次协同诊断'); return; }
  const instName = (d.target_meta && d.target_meta.instance_name) || '';
  const btn = document.getElementById('intel-create-ticket');
  if (btn) btn.disabled = true;
  fetch('/api/intelligence/ticket', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      instance_id: id,
      instance_name: instName,
      goal: d.goal || '',
      findings: d.findings || [],
      plan: d.plan || [],
      plan_validation: d.plan_validation || {}
    })
  }).then(r => r.json()).then(r => {
    if (!r.ok) { toastError(r.msg || '创建工单失败'); return; }
    toastSuccess('工单 ' + (r.ticket && r.ticket.ticket_no || '') + ' 已创建');
    loadIntelligenceTickets(id);
  }).catch(e => toastError('创建失败：' + e.message)).finally(() => { if (btn) btn.disabled = false; });
}

function loadIntelligenceTickets(instanceId) {
  const box = document.getElementById('intel-tickets');
  if (!box || !instanceId) return;
  fetch('/api/intelligence/tickets?instance_id=' + encodeURIComponent(instanceId))
    .then(r => r.json())
    .then(r => {
      const list = (r.ok && r.tickets) ? r.tickets : [];
      const statusMap = { open: '待处理', in_progress: '处理中', resolved: '已解决', closed: '已关闭' };
      const sevMap = { critical: '严重', warning: '警告', info: '提示' };
      const sevColor = { critical: 'var(--danger)', warning: 'var(--warn)', info: 'var(--info)' };
      if (!list.length) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-muted)" data-i18n="intelligence.no_ticket">暂无工单，可点击「生成处置工单」将本次诊断转为待办。</div>';
        return;
      }
      box.innerHTML = list.map(tk => {
        const fb = (tk.feedback || []).map(f =>
          `<div style="font-size:11.5px;color:var(--text-muted);margin-top:3px">· ${escHtml(f.note || '')} <span style="opacity:.7">(${escHtml(f.time || '')}${f.status ? ' · ' + (statusMap[f.status] || f.status) : ''})</span></div>`
        ).join('');
        const opts = ['open', 'in_progress', 'resolved', 'closed'].map(s =>
          `<option value="${s}" ${s === tk.status ? 'selected' : ''}>${statusMap[s] || s}</option>`).join('');
        return `<div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;margin:10px 0;background:var(--surface2)">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span style="font-weight:600">${escHtml(tk.ticket_no || '')}</span>
            <span style="font-size:11px;padding:1px 8px;border-radius:6px;background:rgba(56,139,253,.15);color:var(--accent2)">${statusMap[tk.status] || tk.status}</span>
            <span style="font-size:11px;padding:1px 8px;border-radius:6px;color:${sevColor[tk.severity] || 'var(--text-muted)'}">${sevMap[tk.severity] || tk.severity}</span>
            <span style="font-size:11px;color:var(--text-muted)">${escHtml(tk.created_at || '')}</span>
          </div>
          <div style="font-size:12.5px;color:var(--text-muted);margin-top:4px">${escHtml(tk.instance_name || '')} · ${escHtml(tk.goal || '')}</div>
          ${fb}
          <div style="display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap">
            <select class="form-input" style="width:auto;font-size:12px;padding:4px 8px" id="tk-status-${tk.id}">${opts}</select>
            <input class="form-input" style="flex:1;min-width:150px;font-size:12px;padding:4px 8px" id="tk-note-${tk.id}" placeholder="${(i18n('intelligence.ticket_feedback') || '处理反馈（可选）')}" />
            <button class="btn btn-ghost" style="font-size:12px;padding:4px 10px" onclick="updateIntelligenceTicket(${tk.id})" data-i18n="intelligence.ticket_update">更新</button>
          </div>
        </div>`;
      }).join('');
    })
    .catch(e => { console.error('loadIntelligenceTickets failed', e); });
}

function updateIntelligenceTicket(id) {
  const statusSel = document.getElementById('tk-status-' + id);
  const noteEl = document.getElementById('tk-note-' + id);
  const status = statusSel ? statusSel.value : '';
  const note = noteEl ? noteEl.value.trim() : '';
  fetch('/api/intelligence/ticket/' + id + '/update', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status: status || undefined, note: note || undefined })
  }).then(r => r.json()).then(r => {
    if (!r.ok) { toastError(r.msg || '更新失败'); return; }
    toastSuccess(i18n('intelligence.ticket_updated') || '工单已更新');
    loadIntelligenceTickets(window.__intelCurrentInstance);
  }).catch(e => toastError('更新失败：' + e.message));
}

// ═══ 诊断历史 ═══
async function loadDiagHistoryPage() {
  // 填充数据源筛选下拉
  const sel = document.getElementById('dh-instance');
  if (sel && !sel.dataset.loaded) {
    try {
      const res = await fetch('/api/pro/datasources');
      const data = await res.json();
      const list = (data.ok && data.datasources) ? data.datasources : [];
      const dbIcons = window.DB_ICONS;
      list.forEach(ds => {
        const opt = document.createElement('option');
        opt.value = ds.id;
        opt.textContent = (dbIcons[ds.db_type] || '🗄️') + ' ' + (ds.name || (ds.host + ':' + ds.port));
        sel.appendChild(opt);
      });
      sel.dataset.loaded = '1';
    } catch(e) { console.error('dh datasources failed', e); }
  }
  loadDiagHistory();
}

function loadDiagHistory() {
  const sel = document.getElementById('dh-instance');
  const box = document.getElementById('dh-list');
  const cnt = document.getElementById('dh-count');
  if (!box) return;
  const iid = sel ? sel.value : '';
  fetch('/api/intelligence/history' + (iid ? ('?instance_id=' + encodeURIComponent(iid)) : ''))
    .then(r => r.json())
    .then(r => {
      const list = (r.ok && r.history) ? r.history : [];
      if (cnt) cnt.textContent = list.length;
      const sevMap = { critical: '严重', warning: '警告', info: '提示' };
      const sevColor = { critical: 'var(--danger)', warning: 'var(--warn)', info: 'var(--info)' };
      if (!list.length) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-muted)" data-i18n="diag_history.empty">暂无诊断历史，先到「智能诊断中心」跑一次协同诊断。</div>';
        return;
      }
      box.innerHTML = list.map(h => `
        <div class="dh-item" data-id="${h.id}" onclick="viewDiagHistory(${h.id})" style="border:1px solid var(--border);border-radius:10px;padding:10px 12px;margin:8px 0;background:var(--surface2);cursor:pointer;transition:border-color .2s">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
            <span style="font-weight:600;font-size:12.5px">${escHtml(h.diag_no || ('#' + h.id))}</span>
            <span style="display:flex;align-items:center;gap:6px">
              <span style="font-size:11px;padding:1px 8px;border-radius:6px;color:${sevColor[h.severity] || 'var(--text-muted)'}">${sevMap[h.severity] || h.severity || ''}</span>
              <button onclick="event.stopPropagation();deleteDiagHistory(${h.id})" style="background:none;border:none;color:var(--text-muted);cursor:pointer;font-size:14px" title="删除">🗑</button>
            </span>
          </div>
          <div style="font-size:12px;color:var(--text);margin-top:4px">${escHtml(h.instance_name || h.instance_id || '')} · ${escHtml(h.db_type || '')}</div>
          <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px">${escHtml(h.goal || '协同诊断')}</div>
          <div style="font-size:11px;color:var(--text-muted);margin-top:4px">${escHtml(h.created_at || '')} · 发现 ${h.finding_count || 0} · 方案 ${h.plan_count || 0}</div>
        </div>`).join('');
    })
    .catch(e => { console.error('loadDiagHistory failed', e); });
}

async function deleteDiagHistory(id) {
  const confirmed = await showConfirmDialog('确认删除', '确定要删除此诊断历史记录吗？');
  if (!confirmed) return;
  try {
    const r = await fetch('/api/intelligence/history/' + id, { method: 'DELETE' });
    const d = await r.json();
    if (d.ok) {
      toastSuccess('删除成功');
      loadDiagHistoryPage();
    } else {
      toastError(d.msg || '删除失败');
    }
  } catch(e) {
    toastError('删除失败：' + e.message);
  }
}

function viewDiagHistory(id) {
  document.querySelectorAll('#dh-list .dh-item').forEach(el => {
    el.style.borderColor = (String(el.dataset.id) === String(id)) ? 'var(--accent2)' : 'var(--border)';
  });
  fetch('/api/intelligence/history/' + id)
    .then(r => r.json())
    .then(r => {
      if (!r.ok || !r.record) { toastError(r.msg || '记录不存在'); return; }
      const rec = r.record;
      const d = rec.result || {};
      window.__dhCurrent = { id: rec.id, instance_id: rec.instance_id, instance_name: rec.instance_name, result: d };
      document.getElementById('dh-detail-empty').style.display = 'none';
      document.getElementById('dh-detail').style.display = 'block';
      document.getElementById('dh-detail-meta').textContent =
        (rec.diag_no || '') + ' · ' + (rec.instance_name || rec.instance_id || '') + ' · ' + (rec.db_type || '') + ' · ' + (rec.created_at || '');
      renderDiagResultInto(d, 'dh-findings', 'dh-plan', 'dh-plan-validation', 'dh-review');
      const dcn = document.getElementById('dh-coordinator-note');
      if (dcn) {
        const coord = d.coordinator;
        if (coord) {
          dcn.style.display = 'block';
          dcn.textContent = '协调员调度' + (coord.ai_driven ? '（AI 驱动）' : '（规则）') + '：' + (coord.reason || '');
        } else {
          dcn.style.display = 'none';
        }
      }
    })
    .catch(e => toastError('加载失败：' + e.message));
}

// 通用诊断结果渲染（供实时诊断与历史详情复用）
function renderDiagResultInto(d, findingsId, planId, pvId, reviewId) {
  const specMap = d.specialists || {};
  const sevColor = { critical: 'var(--danger)', warning: 'var(--warn)', info: 'var(--info)', fatal: 'var(--danger)' };
  const sevLabel = { critical: '严重', warning: '警告', info: '提示', fatal: '致命', high: '高', medium: '中', low: '低' };
  const f = document.getElementById(findingsId);
  if (f) {
    const findingCard = x => {
      const color = sevColor[x.severity] || 'var(--border)';
      const srcLabel = specMap[x.source] || x.source;
      const sev = sevLabel[x.severity] || x.severity || '';
      return `<div style="display:flex;gap:10px;border-left:4px solid ${color};padding:8px 12px;margin:10px 0;background:var(--surface2);border-radius:0 8px 8px 0">
      <span class="intel-finding-avatar" title="${escHtml(srcLabel)}">${intelSpecSvg(x.source)}</span>
      <div style="min-width:0;flex:1">
        <div style="font-weight:600">${escHtml(x.title || '')} <span style="font-size:12px;color:var(--text-muted)">[${escHtml(srcLabel)} · ${escHtml(sev)}]</span></div>
        ${x.detail ? `<div style="font-size:12px;color:var(--text-muted);margin-top:2px;line-height:1.6">${_markdownToHtml(x.detail)}</div>` : ''}
        ${x.suggestion ? `<div style="font-size:13px;margin-top:4px;line-height:1.6">建议：${_markdownToHtml(x.suggestion)}</div>` : ''}
      </div>
    </div>`;
    };
    // 定向分析：置顶说明「只答所问」+ 折叠与问题无关的发现
    let focusBanner = '';
    if (d.focus) {
      const sideN = (d.side_findings && d.side_findings.length) || d.focus.side_count || 0;
      focusBanner = `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;border:1px solid rgba(20,184,166,.4);background:rgba(20,184,166,.08);border-radius:10px;padding:8px 12px;margin:8px 0">
        <span style="font-weight:700;color:#0d9488">🎯 定向分析（${escHtml(d.focus.topic_label || '定向')}）</span>
        <span style="font-size:12px;color:var(--text-muted)">只呈现与「${escHtml(d.focus.goal || '')}」相关的内容</span>
        ${sideN ? `<span style="font-size:11.5px;color:var(--text-muted)">另 ${sideN} 条与该问题无关的发现已折叠到下方</span>` : ''}
      </div>`;
    }
    const mainHtml = (d.findings || []).map(findingCard).join('');
    const sideList = (d.side_findings && d.side_findings.length) ? d.side_findings : [];
    const sideHtml = sideList.length
      ? `<details style="margin:10px 0;border:1px dashed var(--border);border-radius:10px;padding:6px 12px;background:var(--surface)">
           <summary style="cursor:pointer;font-size:12px;color:var(--text-muted)">与本问题无关的发现（${sideList.length} 条，已折叠）</summary>
           ${sideList.map(findingCard).join('')}
         </details>`
      : '';
    f.innerHTML = (focusBanner + mainHtml + sideHtml) || '<div style="font-size:12px;color:var(--text-muted)">未发现明确风险。</div>';
    // ── 信创合规联动（2026-10-02）：诊断结果顶部注入国产化标签 ──
    const _xcdt = (d.target_meta && d.target_meta.db_type) || '';
    if (_xcdt && f) {
      fetch('/api/intelligence/compliance/tag?db_type=' + encodeURIComponent(_xcdt))
        .then(r => r.json())
        .then(j => {
          if (!j.ok || !j.data) return;
          const t = j.data;
          let banner;
          if (t.is_domestic) {
            banner = '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;border:1px solid rgba(22,163,74,.4);background:rgba(22,163,74,.08);border-radius:10px;padding:8px 12px;margin:0 0 10px">'
              + '<span style="font-weight:700;color:#16A34A">✓ 国产（信创）数据库</span>'
              + '<span style="font-size:12px;color:var(--text-muted)">' + escHtml(t.label_zh || t.normalized || t.db_type) + ' · 已符合国家信创导向</span>'
              + '</div>';
          } else if (t.is_foreign) {
            const repl = (t.replacement_detail && t.replacement_detail.length)
              ? t.replacement_detail.map(function (s) {
                  const rel = s.relation ? ' <span style="color:#185FA5">' + escHtml(s.relation) + '</span>' : '';
                  const eff = s.effort ? ' <span style="color:#854F0B">改动' + escHtml(s.effort) + '</span>' : '';
                  const b = s.certified ? ' <span style="color:#16A34A;font-weight:600">[国测]</span>' : '';
                  return escHtml(s.label) + rel + eff + b;
                }).join(' / ')
              : '暂无明确单库替代';
            banner = '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;border:1px solid rgba(220,38,38,.4);background:rgba(220,38,38,.08);border-radius:10px;padding:8px 12px;margin:0 0 10px">'
              + '<span style="font-weight:700;color:#DC2626">⚠ 国外数据库</span>'
              + '<span style="font-size:12px;color:var(--text-muted)">' + escHtml(t.label_zh || t.normalized || t.db_type) + ' · 建议国产化替代（' + repl + '）：</span>'
              + '<button class="btn btn-ghost" style="font-size:12px;padding:3px 10px;margin-left:auto" onclick="showPage(\'xinchuang\'); loadXinchuangPage()">查看信创合规态势 →</button>'
              + '</div>';
          } else {
            banner = '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;border:1px solid var(--border);background:var(--surface2);border-radius:10px;padding:8px 12px;margin:0 0 10px">'
              + '<span style="font-weight:700;color:var(--text-muted)">ⓘ 未知库类型</span>'
              + '<span style="font-size:12px;color:var(--text-muted)">' + escHtml(t.db_type || t.normalized) + ' · 可在「信创合规」页「库型维护」中标注</span>'
              + '<button class="btn btn-ghost" style="font-size:12px;padding:3px 10px;margin-left:auto" onclick="showPage(\'xinchuang\'); loadXinchuangPage()">去标注 →</button>'
              + '</div>';
          }
          f.insertAdjacentHTML('afterbegin', banner);
        })
        .catch(() => {});
    }
  }
  const p = document.getElementById(planId);
  if (p) p.innerHTML = (d.plan || []).map(s => `<div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;margin:10px 0;background:var(--surface2)">
    <div style="font-weight:700;color:var(--accent2)">步骤 ${escHtml(String(s.step || ''))} · ${escHtml(s.focus || '')}</div>
    <div style="font-size:12px;color:var(--text-muted);margin-top:2px;line-height:1.6">关联现象：${_markdownToHtml(s.evidence || '—')}</div>
    ${(s.actions && s.actions.length) ? '<ul style="margin:6px 0 0;padding-left:20px;font-size:13px;line-height:1.7">' + s.actions.map(a => `<li>${_markdownToHtml(a)}</li>`).join('') + '</ul>' : ''}
  </div>`).join('') || '<div style="font-size:12px;color:var(--text-muted)">本次无处置方案。</div>';
  const pv = document.getElementById(pvId);
  if (pv) {
    const v = d.plan_validation || {};
    const validations = v.validations || [];
    if (validations.length) {
      const costLabel = { low: '低', medium: '中', high: '高' };
      const feasLabel = { auto: '可自动', manual: '需人工', window: '需维护窗口', high: '高', medium: '中', low: '低' };
      const prioLabel = { high: '高', medium: '中', low: '低' };
      const colOf = (val) => (val === 'high' || val === 'low') ? 'var(--danger)' : (val === 'medium' ? 'var(--warn)' : 'var(--info)');
      pv.innerHTML = validations.map(vs => {
        const feas = vs.feasibility || '', cost = vs.cost || '';
        return `<div style="border:1px solid var(--border);border-radius:10px;padding:10px 12px;margin:8px 0;background:var(--surface2)">
          <div style="font-weight:600;font-size:13px">步骤 ${escHtml(String(vs.step || ''))} · ${escHtml(vs.focus || '')}</div>
          <div style="display:flex;gap:14px;flex-wrap:wrap;font-size:12px;margin-top:6px">
            <span style="color:${colOf(cost)}">代价：${costLabel[cost] || cost}</span>
            <span style="color:${colOf(feas)}">可行性：${feasLabel[feas] || feas}</span>
            <span style="color:var(--text-muted)">优先级：${prioLabel[vs.priority] || vs.priority || '—'}</span>
          </div>
          ${vs.benefit ? `<div style="font-size:12.5px;color:var(--text-muted);margin-top:4px;line-height:1.6">${_markdownToHtml(vs.benefit)}</div>` : ''}
        </div>`;
      }).join('') + (v.summary ? `<div style="font-size:12px;color:var(--text-muted);margin-top:6px;line-height:1.6">${_renderPlanSummary(v.summary)}</div>` : '');
    } else {
      pv.innerHTML = '<div style="font-size:12px;color:var(--text-muted)">本次无明确处置方案可供验证。</div>';
    }
  }
  // ── Reviewer 审计链（阶段 D：把关结论可视化） ──
  const reviewEl = reviewId ? document.getElementById(reviewId) : null;
  if (reviewEl) {
    const rv = d && d.review;
    if (!rv) {
      reviewEl.style.display = 'none';
    } else {
      reviewEl.style.display = 'block';
      const confColor = { high: 'var(--ok)', medium: 'var(--warn)', low: 'var(--danger)' }[rv.confidence] || 'var(--info)';
      const confLabel = { high: '高', medium: '中', low: '低' }[rv.confidence] || (rv.confidence || '');
      let html = '<div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:8px"><span style="font-weight:700">把关结论：</span><span class="badge" style="background:' + confColor + ';color:#fff;padding:2px 10px;border-radius:10px">置信度 ' + escHtml(confLabel) + '</span><span style="font-size:12.5px;color:' + (rv.approved ? 'var(--ok)' : 'var(--danger)') + '">' + (rv.approved ? '✅ 诊断可信' : '⚠ 诊断存疑') + '</span></div>';
      if (rv.summary) html += '<div style="font-size:12.5px;color:var(--text-muted);margin-bottom:8px">' + escHtml(rv.summary) + '</div>';
      if (rv.issues && rv.issues.length) html += '<div style="margin:6px 0"><b style="font-size:12px">⚠ 注意事项</b>' + rv.issues.map(function(i){ return '<div style="font-size:12.5px;color:var(--text);margin:2px 0 0 16px;line-height:1.6">• ' + escHtml(i) + '</div>'; }).join('') + '</div>';
      if (rv.risk_flags && rv.risk_flags.length) html += '<div style="margin:6px 0"><b style="font-size:12px">🚩 风险标签</b> ' + rv.risk_flags.map(function(t){ return '<span class="badge" style="margin:2px;background:var(--surface);border:1px solid var(--warn);color:var(--warn)">' + escHtml(t) + '</span>'; }).join('') + '</div>';
      if (rv.gate_decisions && rv.gate_decisions.length) {
        html += '<div style="margin:6px 0"><b style="font-size:12px;color:var(--danger)">🔒 需审批的写类/破坏性动作</b>';
        html += rv.gate_decisions.map(function(g){
          return '<div style="border:1px solid var(--danger);border-radius:8px;padding:8px 10px;margin:6px 0;background:rgba(239,68,68,.06);font-size:12.5px;line-height:1.6"><span style="font-weight:600">' + escHtml(g.skill || '') + '</span><span class="badge" style="margin-left:6px;background:var(--danger);color:#fff">' + escHtml(g.status || 'requires_approval') + '</span>' + (g.task_no ? '<span style="margin-left:6px;color:var(--text-muted)">工单 ' + escHtml(g.task_no) + '</span>' : '') + (g.text ? '<div style="color:var(--text-muted);margin-top:4px">' + escHtml(g.text) + '</div>' : '') + '</div>';
        }).join('');
        html += '</div>';
      }
      reviewEl.innerHTML = html;
    }
  }
}

// ─── BIC-QA 知识库面板（阶段 1：配置 / 对话 / 告警分析 三 Tab，四段式渲染） ──
let __bicqaCfg = {enabled:false, has_key:false, default_dbtype:'', enable_masking:true, api_base:'https://api.bic-qa.com'};

async function loadBicqaPage() {
  loadBicqaConfig().catch(e => console.error('bicqa config failed', e));
}

async function loadBicqaConfig() {
  try {
    const r = await fetch('/api/bicqa/config');
    const d = await r.json();
    __bicqaCfg = d;
    const en = document.getElementById('bicqa-enabled');
    const base = document.getElementById('bicqa-api-base');
    const key = document.getElementById('bicqa-api-key');
    const mask = document.getElementById('bicqa-mask');
    const dt = document.getElementById('bicqa-default-dbtype');
    if (en) en.checked = !!d.enabled;
    if (base) base.value = d.api_base || 'https://api.bic-qa.com';
    if (key) key.value = '';
    if (mask) mask.checked = d.enable_masking !== false;
    if (dt) bicqaDbtypeOptions(dt, d.default_dbtype || '');
    const cdt = document.getElementById('bicqa-chat-dbtype');
    if (cdt) bicqaDbtypeOptions(cdt, d.default_dbtype || '');
    const adt = document.getElementById('bicqa-alert-dbtype');
    if (adt) bicqaDbtypeOptions(adt, d.default_dbtype || '');
    const wdt = document.getElementById('bicqa-awr-dbtype');
    if (wdt) bicqaDbtypeOptions(wdt, d.default_dbtype || 'oracle');
    const ready = !!d.enabled && !!d.has_key;
    bicqaSetReady(ready);
    const st = document.getElementById('bicqa-status');
    if (st) {
      st.textContent = ready ? (i18n('webui.bicqa_status_enabled') || '已启用') : (i18n('webui.bicqa_status_disabled') || '未启用');
      st.style.background = ready ? 'var(--ok, #16a34a)' : 'var(--warn)';
    }
  } catch (e) {
    console.error('loadBicqaConfig', e);
  }
}

const __BICQA_SEGS = [
  {key:'现象解读'}, {key:'根因排序'}, {key:'定位命令'}, {key:'处置建议'}
];

function bicqaDbtypeOptions(sel, selected) {
  if (!sel) return;
  const types = ['mysql','postgresql','oracle','sqlserver','mariadb','dm8','hgdb','kingbase','mongodb','other'];
  const labels = {mysql:'MySQL',postgresql:'PostgreSQL',oracle:'Oracle',sqlserver:'SQL Server',mariadb:'MariaDB',dm8:'达梦 DM8',hgdb:'HGDB',kingbase:'Kingbase',mongodb:'MongoDB',other:'其他'};
  sel.innerHTML = '<option value="">自动</option>' + types.map(t=>'<option value="'+t+'">'+(labels[t]||t)+'</option>').join('');
  sel.value = selected || '';
}

function bicqaSetReady(ready) {
  ['bicqa-chat-input','bicqa-chat-send','bicqa-alert-input','bicqa-alert-send','bicqa-alert-import','bicqa-awr-select','bicqa-awr-dbtype','bicqa-awr-send'].forEach(function(id){
    const el = document.getElementById(id);
    if (el) el.disabled = !ready;
  });
  const hint = document.getElementById('bicqa-notready');
  if (hint) hint.style.display = ready ? 'none' : 'block';
}

function bicqaSwitchTab(tab) {
  document.querySelectorAll('.bicqa-tab').forEach(function(b){
    b.classList.toggle('active', b.getAttribute('data-tab') === tab);
  });
  ['config','chat','alert','awr'].forEach(function(t){
    const p = document.getElementById('bicqa-tab-'+t);
    if (p) p.style.display = (t===tab) ? 'block' : 'none';
  });
  if (tab === 'awr') loadBicqaAwrList().catch(function(e){ console.error('bicqa awr list failed', e); });
}

// ── 阶段 3：AWR 报告脱敏直传 BIC-QA 分析 ──
async function loadBicqaAwrList() {
  const sel = document.getElementById('bicqa-awr-select');
  if (!sel) return;
  try {
    const res = await fetch('/api/bicqa/awr', { credentials: 'include' });
    const d = await res.json();
    if (!d.ok) { sel.innerHTML = '<option value="">' + (i18n('webui.bicqa_awr_load_fail') || '加载失败') + '</option>'; return; }
    const items = d.reports || [];
    if (!items.length) {
      sel.innerHTML = '<option value="">' + (i18n('webui.bicqa_awr_no_reports') || '暂无已上传的 AWR 报告（请先到「AWR 报告」页上传）') + '</option>';
      return;
    }
    sel.innerHTML = items.map(function(r) {
      const dt = new Date(r.mtime * 1000);
      const label = 'awr_' + r.task_id + '  ·  ' + dt.toLocaleString() + '  ·  ' + Math.max(1, Math.round(r.size/1024)) + 'KB';
      return '<option value="' + escHtml(r.task_id) + '">' + escHtml(label) + '</option>';
    }).join('');
  } catch (e) {
    sel.innerHTML = '<option value="">' + (i18n('webui.bicqa_awr_load_fail') || '加载失败') + '：' + escHtml(e.message || String(e)) + '</option>';
  }
}

async function bicqaAwrAnalyze() {
  const sel = document.getElementById('bicqa-awr-select');
  const dbtypeEl = document.getElementById('bicqa-awr-dbtype');
  const box = document.getElementById('bicqa-awr-result');
  if (!sel || !box) return;
  const taskId = (sel.value || '').trim();
  if (!taskId) { toastError('请先选择 AWR 报告'); return; }
  box.style.display = 'block';
  box.innerHTML = '<div class="bicqa-loading">正在解析 AWR 指标摘要并直传 BIC-QA 分析…</div>';
  try {
    const res = await fetch('/api/bicqa/awr', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ task_id: taskId, dbtype: dbtypeEl ? (dbtypeEl.value || 'oracle') : 'oracle' })
    });
    const r = await res.json();
    if (r.ok && r.result) {
      const meta = r.meta || {};
      const head = [meta.db_name, meta.instance, meta.snap_range].filter(Boolean).join(' · ');
      box.innerHTML = '<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap"><span style="font-weight:600;font-size:13.5px">🤖 BIC-QA AWR 分析</span>' + (head ? '<span style="font-size:11.5px;color:var(--text-muted)">' + escHtml(head) + '</span>' : '') + '</div>' + bicqaFourSegHtml(String(r.result));
    } else if (r.error_code === 'BICQA_UNAVAILABLE' || r.error_code === 'BICQA_DISABLED') {
      box.innerHTML = '<div class="bicqa-error">' + escHtml(r.error || 'BIC-QA 不可用') + '</div>';
    } else {
      box.innerHTML = '<div class="bicqa-error">' + escHtml(r.error || r.msg || '分析失败') + '</div>';
    }
  } catch (e) {
    box.innerHTML = '<div class="bicqa-error">请求失败：' + escHtml(e.message || String(e)) + '</div>';
  }
}

async function saveBicqaConfig() {
  const en = document.getElementById('bicqa-enabled');
  const base = document.getElementById('bicqa-api-base');
  const key = document.getElementById('bicqa-api-key');
  const mask = document.getElementById('bicqa-mask');
  const dt = document.getElementById('bicqa-default-dbtype');
  const payload = {
    enabled: !!(en && en.checked),
    api_base: base ? (base.value||'').trim() : '',
    api_key: key ? (key.value||'').trim() : '',
    default_dbtype: dt ? (dt.value||'').trim() : '',
    enable_masking: !!(mask && mask.checked),
  };
  try {
    const r = await fetch('/api/bicqa/config', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    const d = await r.json();
    if (d.ok) { toastSuccess('BIC-QA 配置已保存'); loadBicqaConfig(); }
    else toastError(d.msg || '保存失败');
  } catch(e) { toastError('保存失败：'+e.message); }
}

function bicqaFourSegHtml(text) {
  if (!text) return '<div class="bicqa-raw">（无内容）</div>';
  const lines = text.split(/\r?\n/);
  const segs = [];
  let cur = null;
  const headRe = new RegExp('^\\s*(' + __BICQA_SEGS.map(function(s){return s.key;}).join('|') + ')\\s*[:：]?\\s*$');
  for (let i=0;i<lines.length;i++) {
    const m = lines[i].match(headRe);
    if (m) { cur = {label: m[1], body: ''}; segs.push(cur); }
    else if (cur) { cur.body += lines[i] + '\n'; }
  }
  if (segs.length < 2) return '<div class="bicqa-raw">' + _markdownToHtml(text) + '</div>';
  return segs.map(function(s,i){
    return '<div class="bicqa-seg"><div class="bicqa-seg-head"><span class="bicqa-seg-no">'+(i+1)+'</span>'+escHtml(s.label)+'</div><div class="bicqa-seg-body">'+_markdownToHtml((s.body||'').trim())+'</div></div>';
  }).join('');
}

function bicqaRenderFourSeg(containerId, text) {
  const c = document.getElementById(containerId);
  if (c) c.innerHTML = bicqaFourSegHtml(text);
}

async function bicqaAsk(kind) {
  const input = document.getElementById('bicqa-'+kind+'-input');
  const dt = document.getElementById('bicqa-'+kind+'-dbtype');
  const resultId = (kind==='chat') ? 'bicqa-chat-result' : 'bicqa-alert-result';
  const rc = document.getElementById(resultId);
  const q = input ? input.value.trim() : '';
  if (!q) { toastError('请输入内容'); return; }
  if (rc) rc.innerHTML = '<div class="bicqa-loading">BIC-QA 分析中…</div>';
  if (kind==='chat' && input) {
    const hist = document.getElementById('bicqa-chat-history');
    if (hist) { const b=document.createElement('div'); b.className='bicqa-q'; b.textContent=q; hist.appendChild(b); hist.scrollTop=hist.scrollHeight; }
  }
  try {
    const r = await fetch('/api/bicqa/ask', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({question:q, dbtype: dt?dt.value:'', mask: __bicqaCfg.enable_masking !== false})});
    const d = await r.json();
    if (!d.ok) {
      if (rc) rc.innerHTML = '<div class="bicqa-error">调用失败：'+escHtml(d.error||'未知错误')+(d.error_code?(' ('+escHtml(d.error_code)+')'):'')+'</div>';
      return;
    }
    const html = bicqaFourSegHtml(d.result || '');
    if (kind==='chat') {
      const hist = document.getElementById('bicqa-chat-history');
      if (hist) { const a=document.createElement('div'); a.className='bicqa-a'; a.innerHTML=html; hist.appendChild(a); hist.scrollTop=hist.scrollHeight; }
      if (rc) rc.innerHTML = '';
    } else {
      if (rc) rc.innerHTML = html;
    }
    if (input) input.value = '';
  } catch(e) {
    if (rc) rc.innerHTML = '<div class="bicqa-error">请求异常：'+escHtml(e.message)+'</div>';
  }
}

async function bicqaImportLatestDiag() {
  const input = document.getElementById('bicqa-alert-input');
  if (!input) return;
  try {
    const r = await fetch('/api/intelligence/history?limit=1');
    const d = await r.json();
    const rows = d.history || [];
    const last = rows[0];
    if (!last) { toastError('暂无诊断历史'); return; }
    // 摘要不含完整 findings → 拉取该条完整记录（含 result.findings / plan / 采集数据包）
    let record = last;
    try {
      const rd = await (await fetch('/api/intelligence/history/' + encodeURIComponent(last.id))).json();
      if (rd.ok && rd.record) record = rd.record;
    } catch (e) { /* 退化：使用摘要记录，至少含元数据 */ }
    input.value = buildBicqaDiagText(record);
    toastSuccess('已导入最近一次诊断发现');
  } catch(e) { toastError('导入失败：'+e.message); }
}

// 将一条完整诊断记录（result 含 findings/plan/inputs）整理为可读的告警分析文本。
// 注意：刻意只取 target_meta / inspection_report，不 dump target_instance（含连接口令）。
function buildBicqaDiagText(record) {
  record = record || {};
  const res = record.result || {};
  const lines = [];
  lines.push('# 智能诊断发现导入');
  lines.push('诊断编号：' + (record.diag_no || '-'));
  lines.push('数据库类型：' + (record.db_type || '-'));
  lines.push('目标实例：' + (record.instance_name || record.instance_id || '-'));
  lines.push('诊断目标：' + (record.goal || res.goal || '-'));
  lines.push('严重级别：' + (record.severity || '-'));
  const fc = (record.finding_count != null) ? record.finding_count : (res.findings || []).length;
  lines.push('发现项数量：' + fc);
  lines.push('');

  const findings = res.findings || [];
  if (findings.length) {
    lines.push('## 一、巡检发现项明细');
    findings.forEach(function (f, i) {
      const sev = f.severity || 'info';
      const cat = f.category || '';
      lines.push((i + 1) + '. 【' + sev + (cat ? '/' + cat : '') + '】' + (f.title || '未命名发现'));
      if (f.detail) lines.push('   现象/描述：' + f.detail);
      if (f.suggestion) lines.push('   处置建议：' + f.suggestion);
      if (f.tags && f.tags.length) lines.push('   标签：' + f.tags.join(', '));
      lines.push('');
    });
  }

  const plan = res.plan || [];
  if (plan.length) {
    lines.push('## 二、执行计划');
    plan.forEach(function (p, i) {
      let t;
      if (typeof p === 'string') t = p;
      else if (p && (p.title || p.step)) t = (p.title || p.step);
      else t = JSON.stringify(p);
      lines.push((i + 1) + '. ' + t);
    });
    lines.push('');
  }

  const inputs = res.inputs || {};
  const meta = inputs.target_meta || {};
  const report = inputs.inspection_report;
  lines.push('## 三、采集数据包概要');
  if (meta.instance_id || meta.instance_name || meta.db_type) {
    lines.push('实例：' + (meta.instance_name || '') + ' (' + (meta.instance_id || '') + ') · 类型：' + (meta.db_type || ''));
  }
  if (report !== undefined && report !== null) {
    let s;
    try { s = (typeof report === 'string') ? report : JSON.stringify(report, null, 2); }
    catch (e) { s = String(report); }
    const MAX = 8000;
    if (s.length > MAX) {
      lines.push('原始巡检报告较大（' + s.length + ' 字符），已截断展示前部供分析：');
      lines.push(s.slice(0, MAX));
    } else {
      lines.push(s);
    }
  }
  if (!findings.length && !plan.length && report === undefined) {
    lines.push('（该记录未包含详细发现数据，仅导入元数据。）');
  }
  return lines.join('\n');
}

// ═══ Workflow Builder（阶段 D）═══
let __wfSteps = [];    // {id, label, kind, ref, args, x, y}
let __wfEdges = [];    // [fromId, toId]
let __wfSelected = null;
let __wfRunId = null;
let __wfSeq = 0;
let __wfDrag = null;   // 拖拽态：{type:'move'|'link', ...}
let __wfCurrentId = null;  // 当前编辑中的工作流 id（新建为 null，编辑时为整数）
const __wfKindLabel = {specialist:'专家', hub:'诊断', skill:'技能', func:'函数', start:'开始', end:'结束', output:'输出'};
const __wfNodeW = 168, __wfNodeH = 64;

function wfShowList() {
  var vl = document.getElementById('wf-view-list');
  var ve = document.getElementById('wf-view-editor');
  if (vl) vl.style.display = '';
  if (ve) ve.style.display = 'none';
  loadWorkflows();
}

function wfShowEditor() {
  var vl = document.getElementById('wf-view-list');
  var ve = document.getElementById('wf-view-editor');
  if (vl) vl.style.display = 'none';
  if (ve) ve.style.display = '';
  wfInitCanvasEvents();
  wfRenderCanvas();
}

async function loadWorkflowPage() {
  await loadWorkflowNodes();
  loadWorkflows();
  wfInitCanvasEvents();
  var sel = document.getElementById('wf-run-instance');
  if (sel && !sel.dataset.filled) {
    sel.innerHTML = '<option value="" disabled selected>请选择目标数据源</option>';
    try {
      var res = await fetch('/api/pro/datasources');
      var data = await res.json();
      var list = (data.ok && data.datasources) ? data.datasources : [];
      list.forEach(function(ds){
        var opt = document.createElement('option');
        opt.value = ds.id; opt.textContent = (ds.name || (ds.host + ':' + ds.port)) + ' · ' + (ds.db_type || '');
        sel.appendChild(opt);
      });
      sel.dataset.filled = '1';
    } catch(e) {}
  }
}

async function loadWorkflowNodes() {
  try {
    var res = await fetch('/api/intelligence/workflow-nodes');
    var data = await res.json();
    window.__wfSpecialists = (data.ok && data.specialists) || [];
    window.__wfSkills = (data.ok && data.skills) || [];
    window.__wfComponents = (data.ok && data.components) || [];
    window.__wfNodesReady = true;
    wfRenderPalette();
  } catch(e) { toastError('加载节点清单失败：' + e.message); }
}

function wfRefOptions(kind) {
  var list = [];
  if (kind === 'specialist') list = (window.__wfSpecialists || []).filter(function(s){ return s.id !== 'coordinator'; }).map(function(s){ return {v: s.id, t: s.name}; });
  else if (kind === 'skill') list = (window.__wfSkills || []).map(function(s){ return {v: s.ref || s.name, t: (s.title || s.name) + (s.requires_approval ? ' (需审批)' : '')}; });
  else if (kind === 'hub') list = [{v: 'hub', t: '诊断(hub)'}];
  else if (kind === 'inspect') list = (window.__wfComponents || []).map(function(c){ return {v: c.id, t: '[' + (c.db_type||'') + '] ' + c.title}; });
  if (!list.length) list = [{v: '', t: '（无需 ref）'}];
  return list;
}

function wfCompDbType(ref) {
  // 巡检组件 ref → 库型（非组件 ref 返回 ''）
  var comps = window.__wfComponents || [];
  for (var i = 0; i < comps.length; i++) if (comps[i].id === ref) return comps[i].db_type || '';
  return '';
}

function wfCanvasDbTypes() {
  // 画布上巡检组件覆盖的库型集合（去重）
  var set = {};
  __wfSteps.forEach(function(s){
    if (s.kind === 'inspect' && s.ref) {
      var d = wfCompDbType(s.ref);
      if (d) set[d] = true;
    }
  });
  return Object.keys(set);
}

function wfMixedDbConflict(newRef) {
  // 拖入/切换到 newRef 后是否会与画布上已有组件库型冲突；冲突返回 {new, existing}，否则 null
  var ndb = newRef ? wfCompDbType(newRef) : '';
  if (!ndb) return null;
  var dbs = wfCanvasDbTypes();
  var hasSame = dbs.indexOf(ndb) >= 0;
  var others = dbs.filter(function(d){ return d !== ndb; });
  if (!hasSame && others.length) return { new: ndb, existing: others.join('、') };
  return null;
}

function wfIconSvg(kind, domain) {
  // 各组件类型的 SVG 图标（描边风格，统一 currentColor）
  var base = {
    start:  '<polygon points="7 5 19 12 7 19 7 5"/>',
    end:    '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    hub:    '<path d="M3 12h4l3 8 4-16 3 8h4"/>',
    skill:  '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10"/>',
    func:   '<path d="M9 3H7a2 2 0 0 0-2 2v4a2 2 0 0 0 2 2h2v4a2 2 0 0 1-2 2H5"/><path d="M15 21h2a2 2 0 0 0 2-2v-4a2 2 0 0 0-2-2h-2v-4a2 2 0 0 1 2-2h2"/>',
    output: '<path d="M4 4h16v16H4z"/><path d="m4 4 8 6 8-6"/>',
    inspect:'<path d="M9 11l3 3 8-8"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>'
  };
  var domainIcon = {
    sql:           '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/>',
    lock:          '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    monitor:       '<path d="M3 12h4l3 8 4-16 3 8h4"/>',
    inspection:    '<path d="M9 11l3 3 8-8"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
    rootcause:     '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
    orchestration: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M8 7l3.5 9M16 7l-3.5 9M8.5 6h7"/>',
    nl:            '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    general:       '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a6 6 0 0 1 16 0v2"/>'
  };
  var p;
  if (kind === 'specialist') p = domainIcon[domain] || domainIcon.general;
  else p = base[kind] || base.specialist;
  return '<svg viewBox="0 0 24 24" aria-hidden="true">' + p + '</svg>';
}

function wfRenderPalette() {
  var box = document.getElementById('wf-palette');
  if (!box) return;
  var specs = window.__wfSpecialists || [];
  var skills = window.__wfSkills || [];
  var comps = window.__wfComponents || [];
  var groups = [];
  // 基础控制
  groups.push({
    key: 'basic', title: (i18n('workflow.basic_control') || '基础控制'), items: [
      {kind: 'start', label: '开始', ref: ''},
      {kind: 'hub', label: '智能诊断', ref: 'hub'},
      {kind: 'output', label: '输出', ref: ''},
      {kind: 'end', label: '结束', ref: ''}
    ]
  });
  // 巡检组件（章节级，P1 组件化）：单组收纳，条目上挂库型徽章，避免按库型拆多组把面板拉长
  if (comps.length) {
    var citems = comps.map(function(c){
      return {kind: 'inspect', label: c.title, ref: c.id, domain: 'inspection', db: c.db_type || '通用'};
    }).sort(function(a, b){ return (a.db === b.db) ? a.label.localeCompare(b.label) : a.db.localeCompare(b.db); });
    groups.push({key: 'inspect', title: '巡检组件', items: citems});
  }
  // 专家能力按 domain 分组（排除协调员，用户自己编排不需要它）
  var domainMap = {};
  specs.forEach(function(s){
    if (s.id === 'coordinator') return;
    var d = s.domain || 'general';
    if (!domainMap[d]) domainMap[d] = [];
    domainMap[d].push({kind: 'specialist', label: s.name, ref: s.id, domain: d});
  });
  Object.keys(domainMap).sort().forEach(function(d){
    var dinfo = INTEL_SPEC_DOMAIN[d] || INTEL_SPEC_DOMAIN.general;
    groups.push({key: 'spec-' + d, title: '专家 · ' + dinfo.label, items: domainMap[d]});
  });
  // 技能
  if (skills.length) {
    groups.push({
      key: 'skills', title: (i18n('workflow.skills') || '写类技能'), items: skills.map(function(s){
        return {kind: 'skill', label: s.title || s.name, ref: s.ref || s.name};
      })
    });
  }
  // 渲染：可折叠分组标题（含计数徽章）+ 紧凑单行条目；默认仅「基础控制」展开，其余折叠
  var html = '';
  groups.forEach(function(g){
    if (window.__wfOpen === undefined) window.__wfOpen = {};
    var open = (window.__wfOpen[g.key] !== undefined) ? window.__wfOpen[g.key] : (g.key === 'basic');
    html += '<div class="wf-palette-group" data-group="' + escHtml(g.key) + '" data-open="' + (open ? '1' : '0') + '">' +
      '<div class="wf-palette-title" onclick="wfToggleGroup(this)">' +
        '<span class="chevron">▸</span>' +
        '<span class="gt">' + escHtml(g.title) + '</span>' +
        '<span class="gcount">' + g.items.length + '</span>' +
      '</div>' +
      '<div class="wf-palette-items">';
    g.items.forEach(function(it){
      html += '<div class="wf-palette-item" draggable="true" data-kind="' + escHtml(it.kind) + '" data-ref="' + escHtml(it.ref || '') + '" data-label="' + escHtml(it.label || '') + '" data-db="' + escHtml(it.db || '') + '" title="' + escHtml((it.db ? '[' + it.db + '] ' : '') + (it.label || '')) + '">' +
        '<span class="pi-ico">' + wfIconSvg(it.kind, it.domain) + '</span>' +
        '<span class="pi-name">' + escHtml(it.label) + '</span>' +
        (it.db ? '<span class="pi-db">' + escHtml(it.db) + '</span>' : '') +
      '</div>';
    });
    html += '</div></div>';
  });
  box.innerHTML = html || '<div class="wf-palette-empty">暂无可用组件</div>';
  // 重新绑定 dragstart（动态元素）
  var items = box.querySelectorAll('.wf-palette-item');
  for (var i = 0; i < items.length; i++) {
    items[i].addEventListener('dragstart', function(e){
      e.dataTransfer.setData('text/wf-kind', this.dataset.kind);
      e.dataTransfer.setData('text/wf-ref', this.dataset.ref || '');
      e.dataTransfer.setData('text/wf-label', this.dataset.label || '');
      e.dataTransfer.effectAllowed = 'copy';
    });
  }
}

function wfToggleGroup(titleEl) {
  var g = titleEl.parentElement;
  var open = g.dataset.open === '1';
  g.dataset.open = open ? '0' : '1';
  if (window.__wfOpen === undefined) window.__wfOpen = {};
  window.__wfOpen[g.dataset.group] = !open;
}

function wfFilterPalette(q) {
  q = (q || '').toLowerCase();
  var items = document.querySelectorAll('.wf-palette-item');
  var groups = document.querySelectorAll('.wf-palette-group');
  items.forEach(function(it){
    var txt = (it.dataset.label + ' ' + it.dataset.ref + ' ' + (it.dataset.db || '')).toLowerCase();
    it.style.display = txt.indexOf(q) >= 0 ? '' : 'none';
  });
  groups.forEach(function(g){
    var visible = Array.from(g.querySelectorAll('.wf-palette-item')).some(function(it){ return it.style.display !== 'none'; });
    g.style.display = (q && !visible) ? 'none' : '';
    // 搜索时自动展开有命中的分组，便于直接看到结果
    if (q && visible) g.dataset.open = '1';
  });
}

function wfGenId(kind) {
  __wfSeq += 1;
  return 'n' + __wfSeq;
}
function wfGenLabel(kind) {
  var base = __wfKindLabel[kind] || (kind === 'start' ? '开始' : kind === 'end' ? '结束' : '节点');
  var i = 1, label;
  do { label = base + '_' + i; i++; } while (__wfSteps.some(function(s){ return s.label === label; }));
  return label;
}

function wfAddNodeAt(kind, ref, x, y, presetLabel) {
  // 跨库型拖入提醒（非阻断）：同一画布混用不同库型的巡检组件，执行时非当前实例库型的组件会失败
  if (kind === 'inspect' && ref) {
    var mm = wfMixedDbConflict(ref);
    if (mm) toastError('库型不一致：新组件是「' + mm.new + '」，画布上已有「' + mm.existing + '」组件，混合保存后执行会失败');
  }
  var id = wfGenId(kind);
  var label = presetLabel || wfGenLabel(kind);
  // 如果 presetLabel 已被占用，递增
  if (presetLabel && __wfSteps.some(function(s){ return s.label === label; })) {
    var base = presetLabel.replace(/_\d+$/, ''), i = 1, cand;
    do { cand = base + '_' + i; i++; } while (__wfSteps.some(function(s){ return s.label === cand; }));
    label = cand;
  }
  var nodeRef = ref || (kind === 'hub' ? 'hub' : '');
  __wfSteps.push({ id: id, label: label, kind: kind, ref: nodeRef, args: {}, x: Math.max(0, x), y: Math.max(0, y) });
  wfRenderCanvas();
  wfSelect(id);
}

function __wfById(id) {
  for (var i = 0; i < __wfSteps.length; i++) if (__wfSteps[i].id === id) return __wfSteps[i];
  return null;
}

function wfNodeDirs(node) {
  // 连线点固定为上下两侧：流入(in)在顶部、流出(out)在底部
  var inDir = 'top', outDir = 'bottom';
  if (node.kind === 'start') { inDir = null; outDir = 'bottom'; }
  if (node.kind === 'end') { inDir = 'top'; outDir = null; }
  return { inDir: inDir, outDir: outDir };
}

function wfPortPos(node, dir) {
  if (!dir || !node) return null;
  if (dir === 'left') return {x: node.x, y: node.y + __wfNodeH/2};
  if (dir === 'right') return {x: node.x + __wfNodeW, y: node.y + __wfNodeH/2};
  if (dir === 'top') return {x: node.x + __wfNodeW/2, y: node.y};
  if (dir === 'bottom') return {x: node.x + __wfNodeW/2, y: node.y + __wfNodeH};
  return null;
}

function wfRenderCanvas() {
  var canvas = document.getElementById('wf-canvas');
  if (!canvas) return;
  var ph = document.getElementById('wf-placeholder');
  if (ph) ph.style.display = __wfSteps.length ? 'none' : '';
  var old = canvas.querySelectorAll('.wf-node');
  for (var i = 0; i < old.length; i++) old[i].remove();
  wfRenderEdges();
  __wfSteps.forEach(function(s){
    var el = document.createElement('div');
    var isNodeSelected = (typeof __wfSelected === 'string' && __wfSelected === s.id);
    el.className = 'wf-node' + (isNodeSelected ? ' selected' : '');
    el.style.left = s.x + 'px';
    el.style.top = s.y + 'px';
    el.dataset.id = s.id;
    var kindTxt = __wfKindLabel[s.kind] || s.kind;
    var dirs = wfNodeDirs(s);
    var ports = '';
    var half = 7;
    if (dirs.inDir) {
      var pIn = wfPortPos(s, dirs.inDir);
      ports += '<div class="wf-port wf-port-in" data-id="' + escHtml(s.id) + '" data-port="in" data-tip="流入" style="left:' + (pIn.x - s.x - half) + 'px;top:' + (pIn.y - s.y - half) + 'px;"></div>';
    }
    if (dirs.outDir) {
      var pOut = wfPortPos(s, dirs.outDir);
      ports += '<div class="wf-port wf-port-out" data-id="' + escHtml(s.id) + '" data-port="out" data-tip="流出" style="left:' + (pOut.x - s.x - half) + 'px;top:' + (pOut.y - s.y - half) + 'px;"></div>';
    }
    el.innerHTML = '<div class="wf-nt">' + escHtml(s.label) + '</div>' +
      '<div class="wf-nk">' + escHtml(kindTxt) + (s.ref ? ' · ' + escHtml(s.ref) : '') + '</div>' + ports;
    canvas.appendChild(el);
  });
}

function wfRenderEdges() {
  var svg = document.getElementById('wf-edges');
  if (!svg) return;
  var defs = '<defs><marker id="wfarrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0,0 L8,3 L0,6 Z" fill="var(--accent2)"/></marker></defs>';
  var out = defs;
  __wfEdges.forEach(function(e, idx){
    var a = __wfById(e[0]), b = __wfById(e[1]);
    if (!a || !b) return;
    var ad = wfNodeDirs(a), bd = wfNodeDirs(b);
    var p1 = wfPortPos(a, ad.outDir), p2 = wfPortPos(b, bd.inDir);
    if (!p1 || !p2) return;
    var offset = 55;
    function cp(p, dir, isEnd) {
      if (dir === 'right') return {x: p.x + (isEnd ? -offset : offset), y: p.y};
      if (dir === 'left') return {x: p.x + (isEnd ? offset : -offset), y: p.y};
      if (dir === 'bottom') return {x: p.x, y: p.y + (isEnd ? -offset : offset)};
      if (dir === 'top') return {x: p.x, y: p.y + (isEnd ? offset : -offset)};
      return p;
    }
    var cp1 = cp(p1, ad.outDir, false), cp2 = cp(p2, bd.inDir, true);
    var selected = (__wfSelected && typeof __wfSelected === 'object' && __wfSelected.edge === true && __wfSelected.index === idx);
    out += '<path data-idx="' + idx + '" d="M' + p1.x + ',' + p1.y + ' C' + cp1.x + ',' + cp1.y + ' ' + cp2.x + ',' + cp2.y + ' ' + p2.x + ',' + p2.y + '" stroke="var(--accent2)" stroke-width="' + (selected ? '3' : '1.8') + '" fill="none" marker-end="url(#wfarrow)" class="' + (selected ? 'selected' : '') + '"/>';
  });
  svg.innerHTML = out;
}

function wfSelect(id) {
  __wfSelected = id;
  wfRenderCanvas();
  wfRenderProps();
}

function wfSelectEdge(idx) {
  __wfSelected = { edge: true, index: idx };
  wfRenderCanvas();
  wfRenderProps();
}

function wfDeleteSelected() {
  if (!__wfSelected) return;
  if (typeof __wfSelected === 'object' && __wfSelected.edge === true) {
    var idx = __wfSelected.index;
    if (idx >= 0 && idx < __wfEdges.length) {
      __wfEdges.splice(idx, 1);
      toastSuccess('已删除连线');
    }
    __wfSelected = null;
    wfRenderCanvas(); wfRenderProps();
  } else {
    wfDeleteNode();
  }
}

function wfRenderProps() {
  var box = document.getElementById('wf-props');
  if (!box) return;
  var s = __wfById(__wfSelected);
  if (!s) {
    var hint = (typeof __wfSelected === 'object' && __wfSelected && __wfSelected.edge === true)
      ? '已选中连线，按 Delete / Backspace 键可删除。'
      : '选中画布上的节点以编辑其名称与参数；选中连线后按 Delete / Backspace 删除。';
    box.innerHTML = '<div style="font-size:12.5px;color:var(--text-muted)">' + hint + '</div>';
    return;
  }
  var opts = wfRefOptions(s.kind).map(function(o){ return '<option value="' + escHtml(o.v) + '"' + (o.v === s.ref ? ' selected' : '') + '>' + escHtml(o.t) + '</option>'; }).join('');
  var isNoRef = (s.kind === 'start' || s.kind === 'end' || s.kind === 'output');
  var act = ((s.args && s.args.action) || 'view').toString().toLowerCase();
  var to = ((s.args && s.args.to) || '').toString();
  var outBlock = (s.kind === 'output') ? (
    '<div style="margin-bottom:10px"><label style="display:block;font-size:12px;color:var(--text-muted);margin-bottom:4px">输出方式</label><select id="wf-p-action" class="form-input">' +
      [['view','查看结果'],['report','生成报告'],['email','邮件通知']].map(function(o){ return '<option value="' + o[0] + '"' + (o[0] === act ? ' selected' : '') + '>' + o[1] + '</option>'; }).join('') +
    '</select></div>' +
    '<div style="margin-bottom:10px"><label style="display:block;font-size:12px;color:var(--text-muted);margin-bottom:4px">收件人（邮件通知时填写，逗号分隔）</label><input id="wf-p-to" class="form-input" value="' + escHtml(to) + '" placeholder="a@x.com,b@y.com"></div>'
  ) : '';
  box.innerHTML =
    '<div style="margin-bottom:10px"><label style="display:block;font-size:12px;color:var(--text-muted);margin-bottom:4px">节点名称</label><input id="wf-p-label" class="form-input" value="' + escHtml(s.label) + '"></div>' +
    '<div style="margin-bottom:10px"><label style="display:block;font-size:12px;color:var(--text-muted);margin-bottom:4px">类型</label><select id="wf-p-kind" class="form-input">' +
      ['specialist','hub','skill','func','start','end','output'].map(function(k){ return '<option value="' + k + '"' + (k === s.kind ? ' selected' : '') + '>' + __wfKindLabel[k] + '</option>'; }).join('') +
    '</select></div>' +
    (isNoRef ? '' : '<div style="margin-bottom:10px"><label style="display:block;font-size:12px;color:var(--text-muted);margin-bottom:4px">引用 ref</label><select id="wf-p-ref" class="form-input">' + opts + '</select></div>') +
    outBlock +
    '<div style="margin-bottom:10px"><label style="display:block;font-size:12px;color:var(--text-muted);margin-bottom:4px">参数 JSON（可选）</label><textarea id="wf-p-args" class="form-input" rows="5" placeholder=\'{"key":"value"}\'>' + escHtml(JSON.stringify(s.args || {}, null, 2)) + '</textarea></div>' +
    '<button class="btn btn-ghost" style="color:#EF4444" onclick="wfDeleteNode()">删除节点</button>';
  document.getElementById('wf-p-label').addEventListener('input', function(){ s.label = this.value; wfRenderCanvas(); });
  function wfIsNoRefKind(k){ return k === 'start' || k === 'end' || k === 'output'; }
  document.getElementById('wf-p-kind').addEventListener('change', function(){
    var oldKind = s.kind;
    s.kind = this.value;
    if (s.kind === 'hub' && !s.ref) s.ref = 'hub';
    if (wfIsNoRefKind(s.kind)) s.ref = '';
    // 类型切换跨越「无 ref 组」边界时需要重绘属性面板（显示/隐藏 ref 与输出配置）
    if (wfIsNoRefKind(oldKind) !== wfIsNoRefKind(s.kind)) {
      wfRenderProps(); return;
    }
    var refSel = document.getElementById('wf-p-ref');
    if (refSel) refSel.innerHTML = wfRefOptions(s.kind).map(function(o){ return '<option value="' + escHtml(o.v) + '"' + (o.v === s.ref ? ' selected' : '') + '>' + escHtml(o.t) + '</option>'; }).join('');
    wfRenderCanvas();
  });
  var refSel = document.getElementById('wf-p-ref');
  if (refSel) refSel.addEventListener('change', function(){
    s.ref = this.value;
    // 切换引用后库型可能变化，与画布其他巡检组件冲突时提醒
    if (s.kind === 'inspect') {
      var mm = wfMixedDbConflict(s.ref);
      if (mm) toastError('库型不一致：该组件是「' + mm.new + '」，画布上已有「' + mm.existing + '」组件，混合保存后执行会失败');
    }
    wfRenderCanvas();
  });
  var actSel = document.getElementById('wf-p-action');
  if (actSel) actSel.addEventListener('change', function(){ s.args = s.args || {}; s.args.action = this.value; });
  var toSel = document.getElementById('wf-p-to');
  if (toSel) toSel.addEventListener('input', function(){ s.args = s.args || {}; s.args.to = this.value; });
  document.getElementById('wf-p-args').addEventListener('input', function(){
    try { s.args = this.value.trim() ? JSON.parse(this.value) : {}; this.style.borderColor = ''; }
    catch(err){ this.style.borderColor = '#EF4444'; }
  });
}

function wfDeleteNode() {
  if (typeof __wfSelected !== 'string') return;
  var id = __wfSelected;
  __wfSteps = __wfSteps.filter(function(s){ return s.id !== id; });
  __wfEdges = __wfEdges.filter(function(e){ return e[0] !== id && e[1] !== id; });
  __wfSelected = null;
  wfRenderCanvas(); wfRenderProps();
}

function wfInitCanvasEvents() {
  if (window.__wfCanvasBound) return;
  window.__wfCanvasBound = true;
  var canvas = document.getElementById('wf-canvas');
  if (canvas) {
    canvas.addEventListener('dragover', function(e){ e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; });
    canvas.addEventListener('drop', function(e){
      e.preventDefault();
      var kind = e.dataTransfer.getData('text/wf-kind');
      var ref = e.dataTransfer.getData('text/wf-ref');
      var presetLabel = e.dataTransfer.getData('text/wf-label');
      if (!kind) return;
      var rect = canvas.getBoundingClientRect();
      var x = e.clientX - rect.left + canvas.scrollLeft - __wfNodeW/2;
      var y = e.clientY - rect.top + canvas.scrollTop - __wfNodeH/2;
      wfAddNodeAt(kind, ref, x, y, presetLabel);
    });
    canvas.addEventListener('mousedown', function(e){
      var port = e.target.closest('.wf-port');
      if (port) { e.preventDefault(); wfStartLink(port.dataset.id, port.dataset.port); return; }
      var node = e.target.closest('.wf-node');
      if (node) { e.preventDefault(); wfStartMove(node.dataset.id, e); return; }
      // 点击空白处：清除节点/边选择
      if (e.target === canvas || e.target.closest('.wf-placeholder')) {
        __wfSelected = null;
        wfRenderCanvas(); wfRenderProps();
      }
    });
  }
  // 边选中（SVG 事件委托）
  var svg = document.getElementById('wf-edges');
  if (svg) {
    svg.addEventListener('click', function(e){
      var path = e.target.closest('path[data-idx]');
      if (path) { e.stopPropagation(); wfSelectEdge(parseInt(path.dataset.idx, 10)); }
    });
  }
  document.addEventListener('mousemove', wfOnMouseMove);
  document.addEventListener('mouseup', wfOnMouseUp);
  document.addEventListener('keydown', wfOnKeyDown);
}

function wfOnKeyDown(e) {
  // 仅在 Workflow 编辑器视图可见时响应 Del
  var editor = document.getElementById('wf-view-editor');
  if (!editor || editor.style.display === 'none') return;
  // 焦点在输入框/文本域/下拉框内时，不拦截（避免编辑文字时误删整节点/边）
  var t = e.target;
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
  if (e.key === 'Delete' || e.key === 'Backspace') {
    e.preventDefault();
    wfDeleteSelected();
  }
}

function wfStartMove(id, e) {
  var s = __wfById(id); if (!s) return;
  wfSelect(id);
  var canvas = document.getElementById('wf-canvas');
  var rect = canvas.getBoundingClientRect();
  __wfDrag = { type: 'move', id: id, dx: e.clientX - rect.left - s.x, dy: e.clientY - rect.top - s.y };
}

function wfStartLink(id, portType) {
  var s = __wfById(id); if (!s) return;
  wfSelect(id);
  __wfDrag = { type: 'link', from: id, port: portType || 'out' };
}

function wfOnMouseMove(e) {
  if (!__wfDrag) return;
  var canvas = document.getElementById('wf-canvas');
  if (!canvas) return;
  var rect = canvas.getBoundingClientRect();
  if (__wfDrag.type === 'move') {
    var s = __wfById(__wfDrag.id); if (!s) return;
    s.x = Math.max(0, e.clientX - rect.left + canvas.scrollLeft - __wfDrag.dx);
    s.y = Math.max(0, e.clientY - rect.top + canvas.scrollTop - __wfDrag.dy);
    var el = canvas.querySelector('.wf-node[data-id="' + __wfDrag.id + '"]');
    if (el) { el.style.left = s.x + 'px'; el.style.top = s.y + 'px'; }
    wfRenderEdges();
  } else if (__wfDrag.type === 'link') {
    var a = __wfById(__wfDrag.from); if (!a) return;
    var dirs = wfNodeDirs(a);
    var startDir = (__wfDrag.port === 'in' ? dirs.inDir : dirs.outDir) || 'right';
    var p1 = wfPortPos(a, startDir) || {x: a.x + __wfNodeW/2, y: a.y + __wfNodeH/2};
    var x2 = e.clientX - rect.left + canvas.scrollLeft, y2 = e.clientY - rect.top + canvas.scrollTop;
    var offset = 55;
    var cp1;
    if (startDir === 'right') cp1 = {x: p1.x + offset, y: p1.y};
    else if (startDir === 'left') cp1 = {x: p1.x - offset, y: p1.y};
    else if (startDir === 'bottom') cp1 = {x: p1.x, y: p1.y + offset};
    else cp1 = {x: p1.x, y: p1.y - offset};
    // 临时终点用鼠标位置，控制点用鼠标反方向使曲线自然
    var cp2 = {x: x2, y: y2};
    var svg = document.getElementById('wf-edges');
    if (svg) svg.innerHTML = '<defs><marker id="wfarrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0,0 L8,3 L0,6 Z" fill="var(--accent)"/></marker></defs><path d="M' + p1.x + ',' + p1.y + ' C' + cp1.x + ',' + cp1.y + ' ' + cp2.x + ',' + cp2.y + ' ' + x2 + ',' + y2 + '" stroke="var(--accent)" stroke-width="2" fill="none" stroke-dasharray="5 4" style="pointer-events:none"/>';
  }
}

function wfHitNodeAt(x, y) {
  // 坐标命中测试：返回鼠标点所在的最上层节点（DOM 顺序中靠后的在最上层）
  // 用节点实际渲染尺寸（offsetWidth/offsetHeight），避免硬编码 64px 与 CSS auto 高度
  // 不一致导致源节点命中框向下溢出、误把下方节点判为“自身”。
  var canvas = document.getElementById('wf-canvas');
  if (!canvas) return null;
  var nodes = canvas.querySelectorAll('.wf-node');
  for (var i = nodes.length - 1; i >= 0; i--) {
    var el = nodes[i];
    var ex = parseFloat(el.style.left) || 0;
    var ey = parseFloat(el.style.top) || 0;
    var ew = el.offsetWidth || 168;
    var eh = el.offsetHeight || 64;
    if (x >= ex && x <= ex + ew && y >= ey && y <= ey + eh) return __wfById(el.dataset.id);
  }
  return null;
}

function wfOnMouseUp(e) {
  if (!__wfDrag) return;
  if (__wfDrag.type === 'link') {
    var canvas = document.getElementById('wf-canvas');
    var rect = canvas.getBoundingClientRect();
    var x = e.clientX - rect.left + canvas.scrollLeft;
    var y = e.clientY - rect.top + canvas.scrollTop;
    // 优先用坐标做最上层节点命中（避免 e.target 命中存在层叠/端口/连线的误导）
    var tgt = wfHitNodeAt(x, y);
    if (!tgt) {
      // 兜底：鼠标精确落在节点 DOM 上但恰好在矩形边缘外的极端情况
      var el = e.target.closest ? e.target.closest('.wf-node') : null;
      tgt = el ? __wfById(el.dataset.id) : null;
    }
    if (tgt) {
      var targetId = tgt.id;
      if (targetId === __wfDrag.from) {
        toastError('不能连接到自身');
      } else {
        var from, to;
        if (__wfDrag.port === 'in') { from = targetId; to = __wfDrag.from; }
        else { from = __wfDrag.from; to = targetId; }
        var fromNode = __wfById(from), toNode = __wfById(to);
        // 开始节点只作为源头（不能作为终点），结束节点只作为终点（不能作为源头）
        if (toNode && toNode.kind === 'start') { toastError('开始节点不能作为连线终点'); }
        else if (fromNode && fromNode.kind === 'end') { toastError('结束节点不能作为连线起点'); }
        else if (from && to && from !== to && !__wfEdges.some(function(ed){ return ed[0] === from && ed[1] === to; })) {
          __wfEdges.push([from, to]);
          toastSuccess('已连线 ' + from + ' → ' + to);
        }
      }
    }
  }
  __wfDrag = null;
  wfRenderCanvas();   // 重绘节点端口方向 + 清除临时线
}

async function wfSave() {
  var name = document.getElementById('wf-name').value.trim();
  if (!name) { toastError('请填写工作流名称'); return; }
  if (!__wfSteps.length) { toastError('请至少拖入一个节点'); return; }
  var hasStart = __wfSteps.some(function(s){ return s.kind === 'start'; });
  var hasEnd = __wfSteps.some(function(s){ return s.kind === 'end'; });
  if (!hasStart || !hasEnd) { toastError('工作流需要包含「开始」和「结束」节点'); return; }
  // 孤立节点检查：任何节点都必须至少有一条入边或出边
  var incident = {};
  __wfEdges.forEach(function(e){ incident[e[0]] = true; incident[e[1]] = true; });
  var isolated = __wfSteps.filter(function(s){ return !incident[s.id]; }).map(function(s){ return s.label; });
  if (isolated.length) { toastError('存在未连线的孤立节点：' + isolated.join('、')); return; }
  // 混合库型巡检组件检查：不同库型的组件无法在同一实例上同时生效，保存前确认
  var dbs = wfCanvasDbTypes();
  if (dbs.length > 1) {
    var keep = await showConfirmDialog(
      '混合库型巡检组件',
      '该工作流包含 ' + dbs.length + ' 种数据库类型的巡检组件（' + dbs.join('、') + '）。\n\n' +
      '工作流执行时只针对一个实例，其余库型组件的查询会全部失败、产生无效结果。\n\n' +
      '跨库型通用编排建议：在该组件节点的参数 JSON 中改用 match_title（按标题匹配），运行时自动匹配当前实例的库型。\n\n' +
      '仍要保存吗？'
    );
    if (!keep) return;
  }
  var steps = __wfSteps.map(function(s){ return { id: s.id, label: s.label, kind: s.kind, ref: s.ref || '', args: s.args || {}, x: s.x, y: s.y }; });
  var edges = __wfEdges.map(function(e){ return [e[0], e[1]]; });
  try {
    var body = { name: name, steps: steps, edges: edges };
    if (__wfCurrentId !== null && __wfCurrentId !== undefined) body.id = __wfCurrentId;
    var res = await fetch('/api/intelligence/workflows', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    var d = await res.json();
    if (!d.ok) { toastError(d.msg || '保存失败'); return; }
    var isUpdate = (__wfCurrentId !== null && __wfCurrentId !== undefined);
    __wfCurrentId = d.workflow.id;   // 保存后锁定为该记录，连续保存不会再新增
    toastSuccess('工作流「' + name + '」已' + (isUpdate ? '更新' : '保存') + ' (#' + d.workflow.id + ')');
    loadWorkflows();
  } catch(e) { toastError('保存失败：' + e.message); }
}

function wfReset() {
  __wfSteps = []; __wfEdges = []; __wfSelected = null; __wfSeq = 0; __wfCurrentId = null;
  var nm = document.getElementById('wf-name'); if (nm) nm.value = '';
  wfRenderCanvas(); wfRenderProps();
}

function wfNew() {
  wfReset();
  wfShowEditor();
}

async function loadWorkflows() {
  try {
    var res = await fetch('/api/intelligence/workflows');
    var d = await res.json();
    var box = document.getElementById('wf-list');
    var cnt = document.getElementById('wf-count');
    if (!box) return;
    if (!d.ok || !d.workflows || !d.workflows.length) {
      box.innerHTML = '<div style="font-size:12.5px;color:var(--text-muted)">暂无已保存工作流。</div>';
      if (cnt) cnt.textContent = '0';
      return;
    }
    if (cnt) cnt.textContent = d.workflows.length;
    window.__wfList = d.workflows;
    box.innerHTML = d.workflows.map(function(w){
      var nc = (w.steps ? w.steps.length : 0);
      var ec = (w.edges ? w.edges.length : 0);
      var published = (w.visibility === 'published');
      var pubBtn = published
        ? '<button class="btn btn-ghost" style="font-size:12px;padding:3px 9px" disabled title="已发布到市场">已发布</button>'
        : '<button class="btn btn-ghost" style="font-size:12px;padding:3px 9px" onclick="wfShowPublish(' + w.id + ')">发布</button>';
      return '<div style="border:1px solid var(--border);border-radius:10px;padding:10px 12px;margin:8px 0;background:var(--surface2)"><div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><div><b>' + escHtml(w.name) + '</b> <span class="badge">' + nc + ' 节点</span>' + (ec ? ' <span class="badge">' + ec + ' 连线</span>' : '') + (published ? ' <span class="badge" style="border-color:var(--accent);color:var(--accent)">已上架</span>' : '') + '</div><div style="display:flex;gap:6px"><button class="btn btn-ghost" style="font-size:12px;padding:3px 9px" onclick="wfLoad(' + w.id + ')">编辑</button><button class="btn btn-primary" style="font-size:12px;padding:3px 9px" onclick="wfShowRun(' + w.id + ')">执行</button><button class="btn btn-ghost" style="font-size:12px;padding:3px 9px" onclick="wfExport(' + w.id + ')" title="导出为可分享 JSON">导出</button>' + pubBtn + '<button class="btn btn-ghost" style="color:#EF4444;font-size:12px;padding:3px 9px" onclick="wfDelete(' + w.id + ')">删除</button></div></div></div>';
    }).join('');
  } catch(e) { toastError('加载列表失败：' + e.message); }
}

async function wfLoad(id) {
  try {
    var res = await fetch('/api/intelligence/workflows');
    var d = await res.json();
    var w = (d.ok && d.workflows) ? d.workflows.find(function(x){ return x.id === id; }) : null;
    if (!w) { toastError('工作流不存在'); return; }
    __wfSteps = (w.steps || []).map(function(s, i){
      return {
        id: String(s.id || ('n' + (i+1))),
        label: s.label || String(s.id || ('n' + (i+1))),
        kind: s.kind || 'specialist',
        ref: s.ref || '',
        args: s.args || {},
        x: (typeof s.x === 'number' ? s.x : 40 + i*30),
        y: (typeof s.y === 'number' ? s.y : 40 + i*30)
      };
    });
    __wfSeq = __wfSteps.length;
    __wfEdges = (w.edges || []).map(function(e){ return [String(e[0]), String(e[1])]; });
    __wfSelected = null;
    __wfCurrentId = id;   // 记录当前编辑对象，保存时用于幂等更新
    var nm = document.getElementById('wf-name'); if (nm) nm.value = w.name;
    wfShowEditor();
    wfRenderCanvas(); wfRenderProps();
    toastSuccess('已载入「' + w.name + '」');
  } catch(e) { toastError('载入失败：' + e.message); }
}


function wfShowRun(id) {
  __wfRunId = id;
  const card = document.getElementById('wf-run-card');
  if (card) card.style.display = 'block';
  toastSuccess('已选中工作流 #' + id + '，选择实例后点击执行');
}

async function wfDelete(id) {
  if (!(await showConfirmDialog('确认删除', '确定删除该工作流吗？'))) return;
  try {
    const res = await fetch('/api/intelligence/workflows/' + id, { method: 'DELETE' });
    const d = await res.json();
    if (!d.ok) { toastError(d.msg || '删除失败'); return; }
    toastSuccess('已删除');
    loadWorkflows();
  } catch(e) { toastError('删除失败：' + e.message); }
}

// ── P1 工作流市场：导出 / 导入 / 内置模板 ───────────────────────────

async function wfExport(id) {
  try {
    const res = await fetch('/api/intelligence/workflows/' + id + '/export');
    const d = await res.json();
    if (!d.ok) { toastError(d.msg || '导出失败'); return; }
    const blob = new Blob([JSON.stringify(d.payload, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = (d.payload.name || 'workflow') + '.dbcheck-wf.json';
    a.click();
    URL.revokeObjectURL(a.href);
    toastSuccess('已导出（可分享给社区/伙伴）');
  } catch(e) { toastError('导出失败：' + e.message); }
}

// ── P1 工作流市场 UGC：市场弹窗 + 卡片 + 发布/评分/URL 安装/更新 ──────

async function wfOpenMarket() {
  let modal = document.getElementById('wf-market-mask');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'wf-market-mask';
    modal.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:10000;display:flex;align-items:center;justify-content:center';
    modal.innerHTML = '<div style="background:var(--surface);border:1px solid var(--border);border-radius:14px;width:min(760px,94vw);max-height:84vh;overflow:auto;padding:18px 20px">' +
      '<div style="display:flex;align-items:center;margin-bottom:10px"><b style="font-size:15px">📦 工作流模板市场</b>' +
      '<button class="btn btn-ghost" style="margin-left:auto;font-size:12px;padding:4px 10px" onclick="document.getElementById(\'wf-market-mask\').style.display=\'none\'">关闭</button></div>' +
      '<div style="font-size:12px;color:var(--text-muted);margin-bottom:10px">模板 = 运维 runbook as code：不携带实例信息，导入后按目标实例库型动态解析巡检组件。支持从内置模板、社区 URL 或本地文件安装；你的工作流可在列表点「发布」上架。</div>' +
      '<div style="display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap"><input id="wf-remote-url" placeholder="社区索引 URL（market/index.json）" value="https://raccoonx.cn/market/index.json" style="flex:1;min-width:200px;font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);color:var(--text)">' +
      '<button class="btn btn-ghost" style="font-size:12px;padding:4px 12px" onclick="wfMarketRemote()">🌐 从 URL 安装</button>' +
      '<input type="file" id="wf-import-file" accept=".json" style="font-size:12px">' +
      '<button class="btn btn-ghost" style="font-size:12px;padding:4px 12px" onclick="wfImportFile()">📥 从文件导入</button></div>' +
      '<div id="wf-market-list" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px;margin-top:6px"></div></div>';
    document.body.appendChild(modal);
    modal.addEventListener('click', function(e){ if (e.target === modal) modal.style.display = 'none'; });
  }
  modal.style.display = 'flex';
  try {
    const res = await fetch('/api/intelligence/market/list');
    const d = await res.json();
    wfRenderMarket((d.ok && d.items) ? d.items : []);
  } catch(e) {
    const box = document.getElementById('wf-market-list');
    if (box) box.innerHTML = '<div style="font-size:12.5px;color:#EF4444;grid-column:1/-1">加载失败：' + escHtml(e.message) + '</div>';
  }
}

function wfRenderMarket(items) {
  const box = document.getElementById('wf-market-list');
  if (!box) return;
  window.__wfMarketItems = items || [];
  if (!items.length) { box.innerHTML = '<div style="font-size:12.5px;color:var(--text-muted);grid-column:1/-1">暂无市场模板</div>'; return; }
  box.innerHTML = items.map(function(it, i){ return wfMarketCard(it, i); }).join('');
}

function wfStars(avg, count) {
  const a = Number(avg) || 0;
  const s = '★'.repeat(Math.round(a)) + '☆'.repeat(Math.max(0, 5 - Math.round(a)));
  return '<span title="评分 ' + a.toFixed(1) + '">' + s + '</span>' + (count ? ' <span style="color:var(--text-muted)">(' + count + ')</span>' : '');
}

function wfMarketCard(it, i) {
  const isInt = typeof it.id === 'number';
  const srcLabel = it.source === 'builtin' ? '官方内置' : (it.source === 'remote' ? '社区' : (it.source === 'market' ? '已安装' : '已发布'));
  const tags = (it.tags && it.tags.length ? it.tags : []).map(function(t){ return '<span class="badge">#' + escHtml(t) + '</span>'; }).join(' ');
  const catTag = it.category ? '<span class="badge" style="border-color:var(--accent2);color:var(--accent2)">' + escHtml(it.category) + '</span>' : '';
  const srcTag = '<span class="badge" style="border-color:var(--accent);color:var(--accent)">v' + escHtml(it.version || '1.0.0') + ' · ' + srcLabel + '</span>';
  const rateRow = (isInt && (it.source === 'user' || it.source === 'market'))
    ? '<div class="mpc-tags" style="margin-top:4px">' + [1,2,3,4,5].map(function(k){ return '<button class="badge" style="cursor:pointer;border-color:var(--warn);color:var(--warn);padding:1px 5px" onclick="wfRate(' + it.id + ',' + k + ')">' + k + '★</button>'; }).join('') + '</div>'
    : '';
  let action;
  if (!isInt) {
    action = '<button class="btn btn-primary" style="font-size:12px;padding:4px 12px" onclick="wfMarketInstall(' + i + ')">导入</button>';
  } else if (it.source === 'market') {
    action = '<span class="mkt-status">✓ 已安装</span>' + (it.has_update ? '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px" onclick="wfMarketUpdate(' + i + ')">更新</button>' : '');
  } else if (it.source === 'user') {
    action = it.installed ? '<span class="mkt-status">✓ 已上架</span>' : '<span class="badge" style="border-color:var(--accent);color:var(--accent)">已发布</span>';
  } else {
    action = '<button class="btn btn-primary" style="font-size:12px;padding:4px 12px" onclick="wfMarketInstall(' + i + ')">导入</button>';
  }
  return '<div class="market-plugin-card">' +
    '<div class="mpc-title">' + escHtml(it.name) + '</div>' +
    '<div class="mpc-tags">' + catTag + srcTag + tags + '</div>' +
    '<div class="mpc-desc">' + escHtml(it.description || '') + '</div>' +
    rateRow +
    '<div class="mpc-footer"><span class="mpc-meta">' + wfStars(it.rating_avg, it.rating_count) + '</span>' +
    '<span class="mpc-author">' + escHtml(it.author || '') + '</span>' +
    '<span class="mpc-actions">' + action + '</span></div></div>';
}

async function wfMarketInstall(idx) {
  const it = (window.__wfMarketItems || [])[idx];
  if (!it) return;
  try {
    const res = await fetch('/api/intelligence/market/install', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item: it })
    });
    const d = await res.json();
    if (!d.ok) { toastError(d.msg || '安装失败'); return; }
    toastSuccess('已安装「' + (it.name || '') + '」');
    loadWorkflows();
    wfOpenMarket();
  } catch(e) { toastError('安装失败：' + e.message); }
}

async function wfMarketUpdate(idx) {
  const it = (window.__wfMarketItems || [])[idx];
  if (!it || !it.installed_id) { toastError('找不到已安装副本'); return; }
  try {
    const res = await fetch('/api/intelligence/market/update', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ workflow_id: it.installed_id, item: it })
    });
    const d = await res.json();
    if (!d.ok) { toastError(d.msg || '更新失败'); return; }
    toastSuccess('已更新到 v' + (it.version || ''));
    wfOpenMarket();
  } catch(e) { toastError('更新失败：' + e.message); }
}

async function wfMarketRemote() {
  const inp = document.getElementById('wf-remote-url');
  const url = inp && inp.value && inp.value.trim();
  if (!url) { toastError('请先填写社区索引 URL'); return; }
  try {
    const res = await fetch('/api/intelligence/market/list?remote=' + encodeURIComponent(url));
    const d = await res.json();
    if (!d.ok) { toastError(d.msg || '拉取远程索引失败'); return; }
    wfRenderMarket(d.items || []);
    toastSuccess('已加载远程索引（' + ((d.items || []).length) + ' 项）');
  } catch(e) { toastError('拉取失败：' + e.message); }
}

async function wfRate(id, score) {
  try {
    const res = await fetch('/api/intelligence/market/rate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ workflow_id: id, score: score })
    });
    const d = await res.json();
    if (!d.ok) { toastError(d.msg || '评分失败'); return; }
    toastSuccess('已评分 ' + score + '★');
    wfOpenMarket();
  } catch(e) { toastError('评分失败：' + e.message); }
}

async function wfShowPublish(id) {
  let m = document.getElementById('wf-publish-mask');
  if (!m) {
    m = document.createElement('div');
    m.id = 'wf-publish-mask';
    m.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:10001;display:flex;align-items:center;justify-content:center';
    m.innerHTML = '<div style="background:var(--surface);border:1px solid var(--border);border-radius:14px;width:min(440px,92vw);padding:18px 20px">' +
      '<div style="display:flex;align-items:center;margin-bottom:12px"><b style="font-size:15px">🚀 发布到市场</b><button class="btn btn-ghost" style="margin-left:auto;font-size:12px;padding:4px 10px" onclick="document.getElementById(\'wf-publish-mask\').style.display=\'none\'">关闭</button></div>' +
      '<div style="font-size:12px;color:var(--text-muted);margin-bottom:10px">发布后他人可在「市场」中浏览、安装、评分你的 runbook。仅发布编排元数据，不含实例信息。</div>' +
      '<label style="font-size:12px">模板名称</label><input id="wf-pub-name" disabled style="width:100%;font-size:13px;padding:6px 8px;margin:4px 0 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);color:var(--text)">' +
      '<label style="font-size:12px">作者 *</label><input id="wf-pub-author" placeholder="你的名字/昵称" style="width:100%;font-size:13px;padding:6px 8px;margin:4px 0 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);color:var(--text)">' +
      '<div style="display:flex;gap:10px"><div style="flex:1"><label style="font-size:12px">版本</label><input id="wf-pub-version" value="1.0.0" style="width:100%;font-size:13px;padding:6px 8px;margin:4px 0 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);color:var(--text)"></div><div style="flex:1"><label style="font-size:12px">分类</label><input id="wf-pub-category" placeholder="如：性能/容灾" style="width:100%;font-size:13px;padding:6px 8px;margin:4px 0 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);color:var(--text)"></div></div>' +
      '<label style="font-size:12px">描述</label><textarea id="wf-pub-desc" rows="2" placeholder="一句话介绍这个 runbook 解决什么问题" style="width:100%;font-size:13px;padding:6px 8px;margin:4px 0 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);color:var(--text)"></textarea>' +
      '<label style="font-size:12px">标签（逗号分隔）</label><input id="wf-pub-tags" placeholder="慢查询,巡检,MySQL" style="width:100%;font-size:13px;padding:6px 8px;margin:4px 0 14px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);color:var(--text)">' +
      '<button class="btn btn-primary" style="width:100%;font-size:13px;padding:8px" onclick="wfDoPublish()">发布</button>' +
      '<div id="wf-pub-err" style="color:var(--danger);font-size:12px;margin-top:8px"></div></div>';
    document.body.appendChild(m);
    m.addEventListener('click', function(e){ if (e.target === m) m.style.display = 'none'; });
  }
  const w = (window.__wfList || []).find(function(x){ return x.id === id; });
  document.getElementById('wf-pub-name').value = w ? w.name : '';
  m.dataset.wfid = id;
  m.style.display = 'flex';
}

async function wfDoPublish() {
  const m = document.getElementById('wf-publish-mask');
  const id = m && m.dataset.wfid;
  if (!id) return;
  const author = (document.getElementById('wf-pub-author').value || '').trim();
  if (!author) { document.getElementById('wf-pub-err').textContent = '作者不能为空'; return; }
  const version = (document.getElementById('wf-pub-version').value || '1.0.0').trim() || '1.0.0';
  const category = (document.getElementById('wf-pub-category').value || '').trim();
  const description = (document.getElementById('wf-pub-desc').value || '').trim();
  const tags = (document.getElementById('wf-pub-tags').value || '').split(',').map(function(s){return s.trim();}).filter(Boolean);
  try {
    const res = await fetch('/api/intelligence/market/publish', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ workflow_id: id, author: author, version: version, category: category, description: description, tags: tags })
    });
    const d = await res.json();
    if (!d.ok) { document.getElementById('wf-pub-err').textContent = (d.msg || '发布失败'); return; }
    toastSuccess('已发布到市场');
    m.style.display = 'none';
    loadWorkflows();
    wfOpenMarket();
  } catch(e) { document.getElementById('wf-pub-err').textContent = '发布失败：' + e.message; }
}

async function wfImportFile() {
  const inp = document.getElementById('wf-import-file');
  const f = inp && inp.files && inp.files[0];
  if (!f) { toastError('请先选择 JSON 文件'); return; }
  try {
    const text = await f.text();
    const obj = JSON.parse(text);
    const payloads = Array.isArray(obj) ? obj : (Array.isArray(obj.templates) ? obj.templates : [obj]);
    await wfImportPayloads(payloads);
  } catch(e) { toastError('文件解析失败：' + e.message); }
}

async function wfImportPayloads(payloads) {
  try {
    const res = await fetch('/api/intelligence/workflows/import', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ templates: payloads })
    });
    const d = await res.json();
    if (!d.ok) { toastError(d.msg || (d.results && d.results[0] && d.results[0].error) || '导入失败'); return; }
    toastSuccess('已导入 ' + d.imported + ' 个模板');
    loadWorkflows();
  } catch(e) { toastError('导入失败：' + e.message); }
}

async function wfRun() {
  const id = __wfRunId;
  const inst = document.getElementById('wf-run-instance').value;
  if (!id) { toastError('请先选择一个工作流执行'); return; }
  if (!inst) { toastError('请选择目标数据源'); return; }
  const box = document.getElementById('wf-run-result');
  if (box) box.innerHTML = '<div style="font-size:12.5px;color:var(--text-muted)">执行中…</div>';
  try {
    const res = await fetch('/api/intelligence/workflows/' + id + '/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ instance_id: inst, goal: '' })
    });
    const d = await res.json();
    if (!d.ok) { if (box) box.innerHTML = '<div style="color:var(--danger)">执行失败：' + escHtml(d.msg || '') + '</div>'; return; }
    let html = '<div style="font-size:13px;margin-bottom:6px"><b>执行顺序：</b>' + (d.order || []).map(function(s){ return escHtml(s); }).join(' → ') + '</div>';
    html += '<div style="font-size:13px;color:var(--ok)">✅ 已执行：' + (d.steps_executed || []).length + ' 节点</div>';
    if (d.steps_skipped && d.steps_skipped.length) html += '<div style="font-size:13px;color:var(--warn)">⏭ 跳过：' + d.steps_skipped.join(', ') + '</div>';
    if (d.log && d.log.length) {
      html += '<div style="margin-top:8px"><b style="font-size:12px">执行日志</b>' + d.log.map(function(l){
        const color = l.status === 'error' ? 'var(--danger)' : (l.status === 'skipped' ? 'var(--warn)' : 'var(--ok)');
        return '<div style="font-size:12px;color:' + color + '">• ' + escHtml(l.step) + '：' + escHtml(l.status) + (l.error ? ' (' + escHtml(l.error) + ')' : '') + '</div>';
      }).join('') + '</div>';
    }
    if (d.outputs && d.outputs.length) {
      html += '<div style="margin-top:10px"><b style="font-size:12px">输出节点</b>' + d.outputs.map(function(o){
        var info = '方式:' + escHtml(o.action) + '，发现:' + (o.findings_count || 0) + '，方案:' + (o.plan_count || 0);
        if (o.summary) info += '，摘要:' + escHtml(o.summary);
        if (o.report_path) {
          var _rb = encodeURIComponent(String(o.report_path).split(/[\\/]/).pop());
          info += '，报告:<a href="/api/download_file?name=' + _rb + '" target="_blank" style="color:var(--accent);text-decoration:underline">下载 / 查看</a> <span style="color:var(--text-muted);font-size:11px">(' + escHtml(o.report_path) + ')</span>';
        }
        if (o.email_status) info += '，邮件:' + escHtml(o.email_status);
        return '<div style="font-size:12px;color:var(--text)">• ' + escHtml(o.label || o.id) + '：' + info + '</div>';
      }).join('') + '</div>';
    }
    if (box) box.innerHTML = html;
  } catch(e) { if (box) box.innerHTML = '<div style="color:var(--danger)">执行异常：' + escHtml(e.message) + '</div>'; }
}

function createTicketFromHistory() {
  const cur = window.__dhCurrent;
  if (!cur || !cur.result) { toastError('请先选择一条诊断记录'); return; }
  const d = cur.result;
  const btn = document.getElementById('dh-create-ticket');
  if (btn) btn.disabled = true;
  fetch('/api/intelligence/ticket', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      instance_id: cur.instance_id,
      instance_name: cur.instance_name || '',
      goal: d.goal || '',
      findings: d.findings || [],
      plan: d.plan || [],
      plan_validation: d.plan_validation || {}
    })
  }).then(r => r.json()).then(r => {
    if (!r.ok) { toastError(r.msg || '创建工单失败'); return; }
    toastSuccess('工单 ' + (r.ticket && r.ticket.ticket_no || '') + ' 已由历史记录生成');
  }).catch(e => toastError('创建失败：' + e.message)).finally(() => { if (btn) btn.disabled = false; });
}


async function loadRagDocuments() {
  try {
    const res = await fetch('/api/rag/documents');
    const data = await res.json();
    const tbody = document.getElementById('rag-doc-tbody');
    const countBadge = document.getElementById('rag-doc-count');
    if (data.ok && data.documents && data.documents.length > 0) {
      var docCount = data.documents.length || 0;
      countBadge.textContent = docCount + ' ' + i18n('webui.rag_doc_unit') + '，' + (data.total_chunks || 0) + ' ' + i18n('webui.rag_chunk_unit');
      tbody.innerHTML = data.documents.map(doc => '<tr><td style="padding:8px 10px;border-bottom:1px solid var(--border)">' + escHtml(doc.title || doc.doc_id) + '</td><td style="padding:8px 10px;border-bottom:1px solid var(--border)">' + escHtml(doc.db_type || 'all') + '</td><td style="padding:8px 10px;border-bottom:1px solid var(--border)">' + formatBytes(doc.file_size || 0) + '</td><td style="padding:8px 10px;border-bottom:1px solid var(--border)">' + (doc.chunk_count || 0) + '</td><td style="padding:8px 10px;border-bottom:1px solid var(--border)"><span style="color:#00C8A0">&#9679; ' + i18n('webui.rag_doc_ready') + '</span></td><td style="padding:8px 10px;border-bottom:1px solid var(--border)"><button class="btn btn-ghost rag-del-btn" style="color:#EF4444;font-size:12px;padding:4px 8px" data-doc-id="' + doc.doc_id + '" data-doc-title="' + escHtml(doc.title || doc.doc_id) + '">&#128465; ' + i18n('webui.delete') + '</button></tr>').join('');
    } else {
      countBadge.textContent = i18n('webui.rag_doc_count_zero');
      tbody.innerHTML = '<tr><td colspan="6" style="padding:16px;text-align:center;color:var(--text-muted)">' + (i18n('webui.rag_no_docs') || '暂无已加载文档，请上传。') + '</td></tr>';
    }
  } catch(e) { console.error('loadRagDocuments failed', e); }
}

// ─── 一键修复建议功能 ───────────────────────────────────────

function copyFixSql(sql) {
  navigator.clipboard.writeText(sql).then(() => {
    toastSuccess('SQL 已复制到剪贴板');
  }).catch(err => {
    toastError('复制失败: ' + err.message);
  });
}

async function executeFixSql(taskId, sql) {
  // 检测危险操作
  const dangerous = ['DROP', 'DELETE', 'TRUNCATE', 'GRANT', 'REVOKE'];
  const isDangerous = dangerous.some(kw => sql.toUpperCase().includes(kw));
  
  if (isDangerous) {
    const confirmed = await showConfirmDialog(
      '⚠️ 危险操作警告',
      `该 SQL 包含危险操作，可能造成数据丢失！\n\n${sql}\n\n确定要执行吗？`
    );
    if (!confirmed) return;
  }
  
  // 获取当前任务的数据源信息
  try {
    const res = await fetch(`/api/inspection/${taskId}/datasource`);
    const data = await res.json();
    if (!data.ok || !data.datasource_id) {
      toastError('无法获取数据源信息');
      return;
    }
    
    // 执行 SQL
    const execRes = await fetch('/api/inspection/execute-sql', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        datasource_id: data.datasource_id,
        sql: sql,
        confirm: isDangerous
      })
    });
    
    const execData = await execRes.json();
    if (execData.ok) {
      toastSuccess(execData.message || `执行成功，影响 ${execData.affected} 行`);
    } else if (execData.need_confirm) {
      const confirmed = await showConfirmDialog('⚠️ 确认执行', execData.warning);
      if (confirmed) {
        executeFixSql(taskId, sql); // 递归，带 confirm=true
      }
    } else {
      toastError(execData.error || '执行失败');
    }
  } catch(e) {
    toastError('执行失败: ' + e.message);
  }
}

// ══════════════════════════════════════════════════════════════
//  i18n 初始化
// ══════════════════════════════════════════════════════════════



async function uploadRagDocument() {
  const fileInput = document.getElementById('rag-file-input');
  const dbType = document.getElementById('rag-db-type').value;
  const title = document.getElementById('rag-doc-title').value.trim();
  if (!fileInput.files || !fileInput.files[0]) { toastError(i18n('webui.rag_need_file')); return; }

  const statusWrap = document.getElementById('rag-upload-status');
  const statusText = document.getElementById('rag-upload-status-text');
  const progressBar = document.getElementById('rag-upload-progress-bar');
  const progressPct = document.getElementById('rag-upload-progress-pct');

  // 显示状态区域，重置进度条
  statusWrap.style.display = 'block';
  progressBar.style.width = '0%';
  progressBar.style.background = 'var(--accent)';
  progressPct.textContent = '';
  statusText.style.background = 'var(--surface2)';
  statusText.style.color = 'var(--text-muted)';
  statusText.textContent = i18n('webui.rag_uploading') || '正在上传文件...';

  const formData = new FormData();
  formData.append('file', fileInput.files[0]);
  formData.append('db_type', dbType);
  formData.append('title', title);

  try {
    // 第一步：上传文件，获取 task_id
    const res = await fetch('/api/rag/documents', { method: 'POST', body: formData });
    const data = await res.json();
    if (!data.ok) {
      statusText.style.background = '#FEF3C7'; statusText.style.color = '#DC2626';
      statusText.textContent = (i18n('webui.rag_upload_fail') || '上传失败') + ': ' + (data.error || '');
      return;
    }

    const taskId = data.task_id;
    statusText.textContent = i18n('webui.rag_progress_parsing') || '正在解析文档...';

    // 第二步：轮询进度
    let pollInterval = null;
    pollInterval = setInterval(async () => {
      try {
        const progRes = await fetch('/api/rag/upload-progress/' + taskId);
        const progData = await progRes.json();
        if (!progData.ok) {
          clearInterval(pollInterval);
          statusText.style.background = '#FEF3C7'; statusText.style.color = '#DC2626';
          statusText.textContent = '进度查询失败: ' + (progData.error || '');
          return;
        }

        // 更新进度条
        progressBar.style.width = (progData.progress || 0) + '%';
        progressPct.textContent = (progData.progress || 0) + '%';

        if (progData.status === 'done') {
          clearInterval(pollInterval);
          statusText.style.background = '#e8f5e9'; statusText.style.color = '#00A884';
          statusText.textContent = progData.message || '上传完成';
          progressBar.style.background = '#00C8A0';
          progressPct.textContent = '100%';
          fileInput.value = '';
          document.getElementById('rag-doc-title').value = '';
          setTimeout(function() { loadRagDocuments(); }, 500);
        } else if (progData.status === 'error') {
          clearInterval(pollInterval);
          statusText.style.background = '#FEF3C7'; statusText.style.color = '#DC2626';
          statusText.textContent = (progData.error || '处理失败');
          progressBar.style.background = '#EF4444';
          progressPct.textContent = '';
        } else {
          // running — 更新状态文字
          statusText.textContent = progData.stage || '处理中...';
        }
      } catch(e) {
        clearInterval(pollInterval);
        statusText.style.background = '#FEF3C7'; statusText.style.color = '#DC2626';
        statusText.textContent = '轮询异常: ' + e.message;
      }
    }, 1000);
  } catch(e) {
    statusText.style.background = '#FEF3C7'; statusText.style.color = '#DC2626';
    statusText.textContent = (i18n('webui.rag_upload_fail') || '上传失败：{}').replace('{}', e.message);
  }
}

// ─── AWR 报告分析 ───────────────────────────────────────────

let _awrTaskId = null;
let _awrFilename = null;

function awrReset() {
  _awrTaskId = null;
  _awrFilename = null;
  document.getElementById('awr-parse-result').style.display = 'none';
  document.getElementById('awr-report-progress').style.display = 'none';
  document.getElementById('awr-report-download').style.display = 'none';
  document.getElementById('awr-upload-progress').style.display = 'none';
  const br = document.getElementById('awr-bicqa-result');
  if (br) { br.style.display = 'none'; br.innerHTML = ''; }
  document.getElementById('awr-file-input').value = '';
}

// ── 阶段 3：AWR 页一键问 BIC-QA（复用 /api/bicqa/awr 主链路）──
async function awrAskBicqa() {
  const box = document.getElementById('awr-bicqa-result');
  if (!box) return;
  if (!_awrTaskId) { toastError('未解析到 AWR 数据'); return; }
  box.style.display = 'block';
  box.innerHTML = '<div class="bicqa-loading">正在解析 AWR 指标摘要并直传 BIC-QA 分析…</div>';
  try {
    const res = await fetch('/api/bicqa/awr', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ task_id: _awrTaskId, dbtype: 'oracle' })
    });
    const r = await res.json();
    if (r.ok && r.result) {
      const meta = r.meta || {};
      const head = [meta.db_name, meta.instance, meta.snap_range].filter(Boolean).join(' · ');
      box.innerHTML = '<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap"><span style="font-weight:600;font-size:13.5px">🤖 BIC-QA AWR 分析</span>' + (head ? '<span style="font-size:11.5px;color:var(--text-muted)">' + escHtml(head) + '</span>' : '') + '</div>' + bicqaFourSegHtml(String(r.result));
    } else if (r.error_code === 'BICQA_UNAVAILABLE') {
      box.innerHTML = '<div class="bicqa-error">BIC-QA 未启用或未配置 API Key。请前往 <a href="#" onclick="showPage(\'bicqa\');return false">BIC-QA 知识库</a> 页配置后再试；未配置时不向外部发送任何数据。</div>';
    } else {
      box.innerHTML = '<div class="bicqa-error">' + escHtml(r.error || r.msg || '分析失败') + '</div>';
    }
  } catch (e) {
    box.innerHTML = '<div class="bicqa-error">请求失败：' + escHtml(e.message || String(e)) + '</div>';
  }
}

function awrHandleDrop(event) {
  event.preventDefault();
  event.stopPropagation();
  const dz = document.getElementById('awr-drop-zone');
  dz.style.borderColor = 'var(--border-color)';
  dz.style.background = 'var(--surface)';
  const files = event.dataTransfer.files;
  if (files.length > 0) awrUploadFile(files[0]);
}

function awrHandleFileSelect(event) {
  const file = event.target.files[0];
  if (file) awrUploadFile(file);
}

async function awrUploadFile(file) {
  if (!file.name.toLowerCase().endsWith('.html') && !file.name.toLowerCase().endsWith('.htm')) {
    toastError('仅支持 .html/.htm 格式的 AWR 报告');
    return;
  }
  if (file.size > 50 * 1024 * 1024) {
    toastError('文件大小超过 50MB 限制');
    return;
  }

  document.getElementById('awr-upload-progress').style.display = 'block';
  document.getElementById('awr-parse-result').style.display = 'none';
  document.getElementById('awr-report-download').style.display = 'none';

  const formData = new FormData();
  formData.append('file', file);

  try {
    const res = await fetch('/api/awr/upload', { method: 'POST', body: formData });
    const data = await res.json();

    document.getElementById('awr-upload-progress').style.display = 'none';

    if (!data.ok) {
      toastError('解析失败: ' + (data.error || '未知错误'));
      return;
    }

    _awrTaskId = data.task_id;
    _awrFilename = data.filename;

    // 渲染元数据
    const metaDiv = document.getElementById('awr-meta-info');
    const meta = data.metadata || {};
    const metaItems = [
      { label: '数据库', value: meta.db_name || 'N/A' },
      { label: '实例', value: meta.instance || 'N/A' },
      { label: '快照范围', value: meta.snap_range || 'N/A' },
      { label: '分析时段', value: meta.elapsed || 'N/A' },
      { label: '数据库版本', value: meta.db_version || 'N/A' },
      { label: 'RAC', value: meta.rac || 'N/A' },
    ];
    metaDiv.innerHTML = metaItems.map(m =>
      `<div style="background:var(--surface);padding:10px 14px;border-radius:8px">
        <div style="font-size:11px;color:var(--text-muted);margin-bottom:4px">${m.label}</div>
        <div style="font-size:13px;font-weight:500;color:var(--text)">${m.value}</div>
       </div>`
    ).join('');

    // 章节摘要
    const chapterSummary = document.getElementById('awr-chapter-summary');
    chapterSummary.textContent = `已解析 ${data.chapter_count} 个数据章节`;

    document.getElementById('awr-parse-result').style.display = 'block';
    toastSuccess('AWR 报告解析完成');
  } catch(e) {
    document.getElementById('awr-upload-progress').style.display = 'none';
    toastError('上传失败: ' + e.message);
  }
}

async function awrGenerateReport() {
  if (!_awrTaskId) {
    toastError('未解析到 AWR 数据');
    return;
  }

  document.getElementById('awr-report-progress').style.display = 'block';
  document.getElementById('awr-report-download').style.display = 'none';

  try {
    // 启动异步报告生成任务
    const res = await fetch('/api/awr/report/' + _awrTaskId, { method: 'POST' });
    const data = await res.json();

    if (!data.ok) {
      document.getElementById('awr-report-progress').style.display = 'none';
      toastError('报告生成失败: ' + (data.error || '未知错误'));
      return;
    }

    const reportTaskId = data.task_id;
    const steps = data.steps || [];

    // 渲染分步进度条
    _awrRenderProgress(steps, 0);

    // 轮询进度
    const pollInterval = setInterval(async () => {
      try {
        const statusRes = await fetch('/api/awr/report_status/' + reportTaskId);
        const statusData = await statusRes.json();

        if (!statusData.ok) return;

        _awrRenderProgress(steps, statusData.current_step);

        if (statusData.status === 'done') {
          clearInterval(pollInterval);
          document.getElementById('awr-report-progress').style.display = 'none';

          const infoDiv = document.getElementById('awr-report-info');
          infoDiv.innerHTML = `<div style="font-size:13px;color:var(--text)">报告文件: <strong>${statusData.report_name}</strong></div>`;

          const dlBtn = document.getElementById('awr-download-btn');
          dlBtn.onclick = function() {
            const fname = statusData.report_name || '';
            if (fname) window.open('/api/download_file?name=' + encodeURIComponent(fname), '_blank');
          };

          document.getElementById('awr-report-download').style.display = 'block';
          toastSuccess('分析报告生成完成');
        } else if (statusData.status === 'error') {
          clearInterval(pollInterval);
          document.getElementById('awr-report-progress').style.display = 'none';
          toastError('报告生成失败: ' + (statusData.error || '未知错误'));
        }
      } catch(e) {
        clearInterval(pollInterval);
        document.getElementById('awr-report-progress').style.display = 'none';
        toastError('查询进度失败: ' + e.message);
      }
    }, 1500);
  } catch(e) {
    document.getElementById('awr-report-progress').style.display = 'none';
    toastError('报告生成失败: ' + e.message);
  }
}

// AWR 报告分步进度渲染
function _awrRenderProgress(steps, currentStep) {
  const container = document.getElementById('awr-progress-steps');
  if (!container || !steps.length) return;

  let html = '';
  steps.forEach((step, i) => {
    let icon = '○';
    let cls = 'color:var(--text-muted)';
    if (i < currentStep) {
      icon = '✅';
      cls = 'color:var(--success)';
    } else if (i === currentStep) {
      icon = '🔄';
      cls = 'color:var(--primary)';
    }
    html += `<div style="display:flex;align-items:center;gap:8px;padding:6px 0;${cls};font-size:13px">`;
    html += `<span style="min-width:50px">${icon} ${i + 1}/${steps.length}</span>`;
    html += `<span>${step}</span>`;
    html += '</div>';
    if (i < steps.length - 1) {
      html += '<div style="height:1px;background:var(--border);margin:0 0 0 56px"></div>';
    }
  });
  container.innerHTML = html;
}

// ─── 一键修复建议功能 ───────────────────────────────────────

function copyFixSql(sql) {
  navigator.clipboard.writeText(sql).then(() => {
    toastSuccess('SQL 已复制到剪贴板');
  }).catch(err => {
    toastError('复制失败: ' + err.message);
  });
}

async function executeFixSql(taskId, sql) {
  // 检测危险操作
  const dangerous = ['DROP', 'DELETE', 'TRUNCATE', 'GRANT', 'REVOKE'];
  const isDangerous = dangerous.some(kw => sql.toUpperCase().includes(kw));
  
  if (isDangerous) {
    const confirmed = await showConfirmDialog(
      '⚠️ 危险操作警告',
      `该 SQL 包含危险操作，可能造成数据丢失！\n\n${sql}\n\n确定要执行吗？`
    );
    if (!confirmed) return;
  }
  
  // 获取当前任务的数据源信息
  try {
    const res = await fetch(`/api/inspection/${taskId}/datasource`);
    const data = await res.json();
    if (!data.ok || !data.datasource_id) {
      toastError('无法获取数据源信息');
      return;
    }
    
    // 执行 SQL
    const execRes = await fetch('/api/inspection/execute-sql', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        datasource_id: data.datasource_id,
        sql: sql,
        confirm: isDangerous
      })
    });
    
    const execData = await execRes.json();
    if (execData.ok) {
      toastSuccess(execData.message || `执行成功，影响 ${execData.affected} 行`);
    } else if (execData.need_confirm) {
      const confirmed = await showConfirmDialog('⚠️ 确认执行', execData.warning);
      if (confirmed) {
        executeFixSql(taskId, sql); // 递归，带 confirm=true
      }
    } else {
      toastError(execData.error || '执行失败');
    }
  } catch(e) {
    toastError('执行失败: ' + e.message);
  }
}

// ══════════════════════════════════════════════════════════════
//  i18n 初始化
// ══════════════════════════════════════════════════════════════

async function deleteRagDocument(docId, title) {
  if (!await toastConfirm((i18n('webui.rag_delete_confirm') || '确定删除「{}」？').replace('{}', title))) return;
  try {
    const res = await fetch('/api/rag/documents/' + encodeURIComponent(docId), { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) { toastSuccess(i18n('webui.rag_delete_ok')); loadRagDocuments(); } else { toastError((i18n('webui.rag_delete_fail') || 'Delete failed') + ': ' + (data.error || '')); }
  } catch(e) { toastError(i18n('webui.rag_delete_fail').replace('{}', e.message)); }
}

// ─── 一键修复建议功能 ───────────────────────────────────────

function copyFixSql(sql) {
  navigator.clipboard.writeText(sql).then(() => {
    toastSuccess('SQL 已复制到剪贴板');
  }).catch(err => {
    toastError('复制失败: ' + err.message);
  });
}

async function executeFixSql(taskId, sql) {
  // 检测危险操作
  const dangerous = ['DROP', 'DELETE', 'TRUNCATE', 'GRANT', 'REVOKE'];
  const isDangerous = dangerous.some(kw => sql.toUpperCase().includes(kw));
  
  if (isDangerous) {
    const confirmed = await showConfirmDialog(
      '⚠️ 危险操作警告',
      `该 SQL 包含危险操作，可能造成数据丢失！\n\n${sql}\n\n确定要执行吗？`
    );
    if (!confirmed) return;
  }
  
  // 获取当前任务的数据源信息
  try {
    const res = await fetch(`/api/inspection/${taskId}/datasource`);
    const data = await res.json();
    if (!data.ok || !data.datasource_id) {
      toastError('无法获取数据源信息');
      return;
    }
    
    // 执行 SQL
    const execRes = await fetch('/api/inspection/execute-sql', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        datasource_id: data.datasource_id,
        sql: sql,
        confirm: isDangerous
      })
    });
    
    const execData = await execRes.json();
    if (execData.ok) {
      toastSuccess(execData.message || `执行成功，影响 ${execData.affected} 行`);
    } else if (execData.need_confirm) {
      const confirmed = await showConfirmDialog('⚠️ 确认执行', execData.warning);
      if (confirmed) {
        executeFixSql(taskId, sql); // 递归，带 confirm=true
      }
    } else {
      toastError(execData.error || '执行失败');
    }
  } catch(e) {
    toastError('执行失败: ' + e.message);
  }
}

// ══════════════════════════════════════════════════════════════
//  i18n 初始化
// ══════════════════════════════════════════════════════════════

async function checkEmbeddingStatus() {
  const status = document.getElementById('rag-ollama-status');
  status.style.display = 'block';
  status.textContent = i18n('webui.rag_embedding_checking') || '正在检查 Embedding 服务...';
  status.style.background = 'var(--surface2)';
  status.style.color = 'var(--text-muted)';
  try {
    const res = await fetch('/api/rag/ollama-status');
    const data = await res.json();
    if (data.ok) {
      status.style.background = '#e8f5e9'; status.style.color = '#00A884';
      status.textContent = (i18n('webui.rag_embedding_ok') || '✅ Embedding 服务已连接（{}）').replace('{}', data.model || '');
      updateRagEmbeddingHint(data.backend, data.model || '');
    } else {
      status.style.background = '#fff3e0'; status.style.color = '#e65100';
      status.textContent = (i18n('webui.rag_embedding_fail') || '⚠ Embedding 服务未连接').replace('{}', data.model || '');
      if (data.backend) updateRagEmbeddingHint(data.backend, '');
    }
  } catch(e) { status.style.background = '#FEF3C7'; status.style.color = '#DC2626'; status.textContent = '检查失败: ' + e.message; }
}
// ─── 根据 backend 类型更新 RAG Embedding 提示文本 ──────────────────
function updateRagEmbeddingHint(backend, model) {
  const hint = document.getElementById('rag-embedding-hint');
  if (!hint) return;
  if (backend === 'openai') {
    hint.textContent = '使用在线 Embedding API（' + (model || 'text-embedding-ada-002') + '），请确保 API Key 已配置';
  } else {
    const m = model || 'nomic-embed-text';
    hint.textContent = '需先用 Ollama 拉取：ollama pull ' + m;
  }
}


// ─── 一键修复建议功能 ───────────────────────────────────────

function copyFixSql(sql) {
  navigator.clipboard.writeText(sql).then(() => {
    toastSuccess('SQL 已复制到剪贴板');
  }).catch(err => {
    toastError('复制失败: ' + err.message);
  });
}

async function executeFixSql(taskId, sql) {
  // 检测危险操作
  const dangerous = ['DROP', 'DELETE', 'TRUNCATE', 'GRANT', 'REVOKE'];
  const isDangerous = dangerous.some(kw => sql.toUpperCase().includes(kw));
  
  if (isDangerous) {
    const confirmed = await showConfirmDialog(
      '⚠️ 危险操作警告',
      `该 SQL 包含危险操作，可能造成数据丢失！\n\n${sql}\n\n确定要执行吗？`
    );
    if (!confirmed) return;
  }
  
  // 获取当前任务的数据源信息
  try {
    const res = await fetch(`/api/inspection/${taskId}/datasource`);
    const data = await res.json();
    if (!data.ok || !data.datasource_id) {
      toastError('无法获取数据源信息');
      return;
    }
    
    // 执行 SQL
    const execRes = await fetch('/api/inspection/execute-sql', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        datasource_id: data.datasource_id,
        sql: sql,
        confirm: isDangerous
      })
    });
    
    const execData = await execRes.json();
    if (execData.ok) {
      toastSuccess(execData.message || `执行成功，影响 ${execData.affected} 行`);
    } else if (execData.need_confirm) {
      const confirmed = await showConfirmDialog('⚠️ 确认执行', execData.warning);
      if (confirmed) {
        executeFixSql(taskId, sql); // 递归，带 confirm=true
      }
    } else {
      toastError(execData.error || '执行失败');
    }
  } catch(e) {
    toastError('执行失败: ' + e.message);
  }
}

// ══════════════════════════════════════════════════════════════
//  i18n 初始化
// ══════════════════════════════════════════════════════════════

function formatBytes(bytes) {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
}


      // ─── Data Sources Page ────────────────────────
      let currentGroupFilter = '';
      // 数据源数量统计（基于完整可见集合，不受分组筛选影响）
      let _dsTotalCount = 0;
      let _dsGroupCounts = {};
      let dsSearchKeyword = '';   // 搜索关键词：切换分组 / 刷新列表时保留，客户端全量匹配
      let _dsCache = [];          // 数据源全量缓存（/api/pro/datasources 一次性返回，无分页）
      let _dsCacheOk = false;
      // 监控状态筛选：''=全部 | normal=正常监控 | maintaining=维护中 | paused=监控已停用。
      // 口径与 /api/pro/datasources 叠加字段一致：maintenance_status（维护窗口维度）
      // + collect_paused（数据源级监控启停开关）。
      let currentMonitorFilter = '';
      // 生命周期状态筛选：''=全部 | enabled=启用 | disabled=停用。
      // 口径与 /api/pro/datasources 的 enabled 字段一致（0/1，后端归一化为 bool）。
      let currentStatusFilter = '';
      // 停用数据源数量统计（供状态芯片徽标；未停用数据源不计入）
      let _dsDisabledCount = 0;

      function updateDatasourceCountBadge() {
        const countEl = document.getElementById('datasources-count');
        if (!countEl) return;
        const tpl = i18n('webui.ds_total_count') || '共 {} 个数据源';
        countEl.textContent = tpl.replace('{}', _dsTotalCount);
      }

      // 统计完整数据源集合的总数与各分组数量；未分组数据源归入 development（与筛选逻辑及后端 DEFAULT_GROUP 一致）
      function computeDatasourceStats(all) {
        _dsTotalCount = all.length;
        _dsGroupCounts = {};
        _dsDisabledCount = 0;
        all.forEach(ds => {
          const g = ds.group || 'development';
          _dsGroupCounts[g] = (_dsGroupCounts[g] || 0) + 1;
          // enabled 显式判断：后端归一化为 bool，但旧 JSON 数据可能缺字段，缺省按启用
          if (ds.enabled === false) _dsDisabledCount++;
        });
      }

      async function loadDataSources(groupFilter) {
        if (groupFilter !== undefined) currentGroupFilter = groupFilter || '';
        try {
          const res = await fetch('/api/pro/datasources');
          const data = await res.json();
          _dsCacheOk = !!(data && data.ok && Array.isArray(data.datasources));
          _dsCache = _dsCacheOk ? data.datasources : [];
          computeDatasourceStats(_dsCache);
          updateDatasourceCountBadge();
          await loadGroupChips();
          renderStatusChips();
          renderDataSources();
        } catch(e) { console.error('loadDataSources failed', e); }
      }

      // 数据源搜索匹配：覆盖实例标签 / IP 地址 / IP:端口组合 / 数据库名 / 服务名 / 标签 / 描述，
      // 关键词不区分大小写、子串模糊匹配；同一 IP 的多个实例全部命中（filter 保留所有匹配项）。
      function dsMatchesSearch(ds, kw) {
        if (!kw) return true;
        const host = String(ds.host || '');
        const port = String(ds.port == null ? '' : ds.port);
        const tags = Array.isArray(ds.tags) ? ds.tags.join(' ') : String(ds.tags || '');
        const haystack = [
          String(ds.name || ''),
          host,
          host + ':' + port,
          String(ds.database || ''),
          String(ds.service_name || ''),
          tags,
          String(ds.description || '')
        ].join('\n').toLowerCase();
        return haystack.includes(kw);
      }

      // 搜索摘要条：有关键词时显示匹配的数据源数量；清空后隐藏。
      function updateDsSearchSummary(matchCount) {
        const el = document.getElementById('ds-search-summary');
        if (!el) return;
        const kw = (dsSearchKeyword || '').trim();
        if (!kw) { el.style.display = 'none'; el.textContent = ''; return; }
        const tpl = i18n('webui.ds_search_summary') || '找到 {} 个匹配“{}”的数据源';
        el.textContent = tpl.replace('{}', String(matchCount)).replace('{}', kw);
        el.style.display = 'block';
      }

      // 纯本地重渲染（不再发请求）：搜索输入 / 清空时调用；分组筛选与数量统计口径保持不变。
      function renderDataSources() {
        const listEl = document.getElementById('datasources-list');
        if (!listEl) return;
        // 徽标数量 = 完整可见集合总数（#86 口径），不受分组筛选与搜索影响
        updateDatasourceCountBadge();
        if (_dsCacheOk && _dsCache.length > 0) {
          let list = _dsCache;
          if (currentGroupFilter) {
            list = list.filter(ds => (ds.group || 'development') === currentGroupFilter);
          }
          // 监控状态筛选：与后端叠加字段口径一致——维护中 = maintenance_status
          // （maintaining / paused 都算有生效维护窗口）；监控已停用 = collect_paused。
          if (currentMonitorFilter) {
            list = list.filter(ds => {
              if (currentMonitorFilter === 'normal') return !ds.maintenance_status && !ds.collect_paused;
              if (currentMonitorFilter === 'maintaining')
                return ds.maintenance_status === 'maintaining' || ds.maintenance_status === 'paused';
              return !!ds.collect_paused;   // 'paused' = 监控已停用
            });
          }
          // 生命周期状态筛选：enabled=false 为停用（缺字段视为启用，与后端缺省一致）
          if (currentStatusFilter) {
            list = list.filter(ds => {
              if (currentStatusFilter === 'enabled') return ds.enabled !== false;
              return ds.enabled === false;   // 'disabled' = 已停用
            });
          }
          // 搜索过滤：覆盖全量数据源集合，不局限于当前展示；切换分组时关键词保留
          const kw = (dsSearchKeyword || '').trim().toLowerCase();
          if (kw) list = list.filter(ds => dsMatchesSearch(ds, kw));
          updateDsSearchSummary(list.length);
          if (list.length === 0) {
            let emptyKey = 'webui.pro_datasource_group_empty';
            if (kw) emptyKey = 'webui.ds_search_no_result';
            else if (currentMonitorFilter) emptyKey = 'webui.maint_filter_no_result';
            else if (currentStatusFilter) emptyKey = 'webui.ds_status_filter_no_result';
            listEl.innerHTML = '<div style="text-align:center;padding:40px;color:var(--text-muted);" data-i18n="' + emptyKey + '">' +
              (i18n(emptyKey) || emptyKey) + '</div>';
            return;
          }
          listEl.innerHTML = list.map(ds => {
            const dbIcons = window.DB_ICONS;
            const icon = dbIcons[ds.db_type] || '🗄️';
            const dbLogos = {oceanbase:'/oceanbase.png', halodb:'/halodb.png', vastbase:'/vastbase.png'};
            const logo = dbLogos[ds.db_type];
            const iconHtml = logo
              ? '<img src="' + logo + '" alt="' + (ds.db_type||'') + '" style="width:14px;height:14px;object-fit:contain;vertical-align:middle" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'inline\'"><span style="display:none">' + icon + '</span>'
              : icon;
            const tagClass = 'tag-' + (ds.db_type === 'oracle' || ds.db_type === 'oracle_jdbc' ? 'oracle' : ds.db_type === 'sqlserver' ? 'sqlserver' : ds.db_type);
            const groupLabel = groupLabelText(ds.group);
            // 维护状态徽标：维护窗口（maintaining/paused）与监控停用（collect_paused）独立展示
            const inMaint = ds.maintenance_status === 'maintaining' || ds.maintenance_status === 'paused';
            const maintBadge = inMaint
              ? '<span style="display:inline-flex;align-items:center;gap:3px;margin-left:8px;padding:1px 8px;border-radius:10px;font-size:11px;font-weight:normal;background:rgba(55,136,221,0.14);color:var(--accent);border:1px solid rgba(55,136,221,0.35)" title="' + escHtml(i18n('webui.maint_badge_tip') || '') + '">🔧 ' + escHtml(i18n('webui.maint_badge_maintaining')) + '</span>'
              : '';
            const pausedBadge = ds.collect_paused
              ? '<span style="display:inline-flex;align-items:center;gap:3px;margin-left:8px;padding:1px 8px;border-radius:10px;font-size:11px;font-weight:normal;background:rgba(210,153,34,0.14);color:#d29922;border:1px solid rgba(210,153,34,0.35)" title="' + escHtml(i18n('webui.maint_badge_paused_tip') || '') + '">⏸ ' + escHtml(i18n('webui.maint_badge_paused')) + '</span>'
              : '';
            // 生命周期状态徽标：enabled=false 即「已停用」（保留配置，停止采集/自动巡检/告警）
            const isDisabled = ds.enabled === false;
            const statusBadge = isDisabled
              ? '<span style="display:inline-flex;align-items:center;gap:3px;margin-left:8px;padding:1px 8px;border-radius:10px;font-size:11px;font-weight:normal;background:rgba(139,148,158,0.16);color:var(--text-muted);border:1px solid rgba(139,148,158,0.4)" title="' + escHtml(i18n('webui.ds_status_disabled_badge_tip') || '') + '">🚫 ' + escHtml(i18n('webui.ds_status_disabled_badge')) + '</span>'
              : '';
            // 启用中 → 停用按钮；已停用 → 启用按钮（停用需填原因，弹窗处理）
            const stateBtn = isDisabled
              ? '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px;color:var(--accent)" onclick="setDatasourceState(\'' + ds.id + '\', true)">▶ ' + escHtml(i18n('webui.ds_state_enable_btn')) + '</button>'
              : '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px" onclick="setDatasourceState(\'' + ds.id + '\', false)">⏸ ' + escHtml(i18n('webui.ds_state_disable_btn')) + '</button>';
            return '<div style="padding:12px 16px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;margin-bottom:8px;display:flex;align-items:center;gap:12px">' +
              '<span class="tag ' + tagClass + '" style="font-size:12px">' + iconHtml + ' ' + (ds.db_type||'') + '</span>' +
              '<div style="flex:1">' +
                '<div style="font-weight:600;font-size:13px">' + escHtml(ds.name || (ds.host + ':' + ds.port)) + statusBadge + maintBadge + pausedBadge + '</div>' +
                '<div style="font-size:11px;color:var(--text-muted)">' + escHtml(ds.host) + ':' + (ds.port||'') + (ds.database ? ' / ' + escHtml(ds.database) : '') + '</div>' +
                '<div style="font-size:11px;color:var(--accent2);margin-top:2px">📁 ' + escHtml(groupLabel) + '</div>' +
                (isDisabled && ds.disabled_reason ? '<div style="font-size:11px;color:var(--text-muted);margin-top:2px" title="' + escHtml(i18n('webui.ds_state_disabled_reason_title') || '') + '">📝 ' + escHtml(i18n('webui.ds_state_disabled_reason_label')) + '：' + escHtml(ds.disabled_reason) + '</div>' : '') +
              '</div>' +
              stateBtn +
              '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px" onclick="showMaintenanceModal(\'' + ds.id + '\')">🔧 ' + i18n('webui.maint_btn') + '</button>' +
              '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px" onclick="editDatasource(\'' + ds.id + '\')">✏️ ' + i18n('webui.pro_datasource_edit') + '</button>' +
              '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px" onclick="testDatasourceConnection(\'' + ds.id + '\')">🔗 ' + i18n('webui.pro_datasource_test') + '</button>' +
              '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px;color:var(--danger)" onclick="deleteDatasource(\'' + ds.id + '\')">🗑️ ' + i18n('webui.pro_datasource_delete_btn') + '</button>' +
            '</div>';
          }).join('');
        } else {
          updateDsSearchSummary(0);
          listEl.innerHTML = '<div style="text-align:center;padding:40px;color:var(--text-muted)" data-i18n="webui.datasources_empty">暂无数据源，点击上方按钮添加</div>';
        }
      }

      // 搜索输入实时过滤（无需搜索按钮）；同步显示/隐藏一键清空按钮。
      function onDatasourceSearchInput(val) {
        dsSearchKeyword = val || '';
        const clearEl = document.getElementById('ds-search-clear');
        if (clearEl) clearEl.style.display = String(dsSearchKeyword).trim() ? 'inline' : 'none';
        renderDataSources();
      }

      // 一键清空搜索关键词：恢复当前分组的数据源列表。
      function clearDatasourceSearch() {
        const input = document.getElementById('ds-search-input');
        if (input) input.value = '';
        dsSearchKeyword = '';
        const clearEl = document.getElementById('ds-search-clear');
        if (clearEl) clearEl.style.display = 'none';
        renderDataSources();
        if (input) input.focus();
      }

      async function loadGroupChips() {
        try {
          const res = await fetch('/api/pro/groups');
          const data = await res.json();
          const wrap = document.getElementById('group-chips-wrap');
          const allChip = document.getElementById('group-all-chip');
          const allCountEl = document.getElementById('group-all-count');
          if (allCountEl) allCountEl.textContent = '(' + _dsTotalCount + ')';
          if (!data.ok || !data.groups || data.groups.length === 0) { wrap.innerHTML = ''; return; }
          const groups = data.groups.slice();
          // 兜底：数据中出现但未在分组定义中的分组也渲染芯片，保证各芯片数量之和 = 总数
          const knownNames = new Set(groups.map(g => g.name));
          Object.keys(_dsGroupCounts).forEach(name => {
            if (!knownNames.has(name)) groups.push({ name: name, color: '#8B949E' });
          });
          allChip.className = 'group-chip' + (!currentGroupFilter ? ' active' : '');
          wrap.innerHTML = groups.map(g => {
            const isActive = currentGroupFilter === g.name;
            const cnt = _dsGroupCounts[g.name] || 0;
            return '<span class="group-chip' + (isActive ? ' active' : '') + '" onclick="filterByGroup(\'' + g.name.replace(/'/g, "\\'") + '\')" style="display:inline-flex;align-items:center;padding:4px 12px;border-radius:16px;font-size:12px;cursor:pointer;border:1px solid ' + (isActive ? 'var(--accent)' : 'transparent') + '">' +
              '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:' + (g.color||'#3788DD') + ';margin-right:6px;"></span>' +
              escHtml(groupLabelText(g.name)) +
              '<span style="margin-left:4px;opacity:.72">(' + cnt + ')</span></span>';
          }).join('');
        } catch(e) {}
      }

      // 通用确认模态框
      function showConfirmModal(title, message, onConfirm) {
        document.getElementById('confirm-modal-backdrop')?.remove();
        window._confirmCallback = onConfirm;
        const html = '<div id="confirm-modal-backdrop" style="position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.5);z-index:999999;display:flex;align-items:center;justify-content:center">' +
          '<div style="background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:24px;min-width:320px;max-width:400px;z-index:999999">' +
            '<div style="font-size:15px;font-weight:600;color:var(--text);margin-bottom:12px">' + title + '</div>' +
            '<div style="font-size:13px;color:var(--text-muted);margin-bottom:20px">' + message + '</div>' +
            '<div style="display:flex;justify-content:flex-end;gap:10px">' +
              '<button class="btn btn-ghost" onclick="document.getElementById(\'confirm-modal-backdrop\').remove()">' + i18n('webui.cancel') + '</button>' +
              '<button class="btn btn-danger" onclick="document.getElementById(\'confirm-modal-backdrop\').remove();if(window._confirmCallback){window._confirmCallback();delete window._confirmCallback;}">' + i18n('webui.confirm') + '</button>' +
            '</div>' +
          '</div>' +
        '</div>';
        document.documentElement.insertAdjacentHTML('beforeend', html);
      }

      async function deleteGroup(groupName) {
        if (['production', 'test', 'development'].indexOf(groupName) >= 0) { toastError(i18n('webui.pro_group_delete_default')); return; }
        showConfirmModal(
          i18n('webui.group_delete_title'),
          i18n('webui.group_delete_confirm').replace('{}', groupName),
          async () => {
            try {
              const res = await fetch('/api/pro/groups/' + encodeURIComponent(groupName), {method: 'DELETE'});
              const data = await res.json();
              if (data.ok) {
                toastSuccess(i18n('webui.group_deleted'));
                if (currentGroupFilter === groupName) currentGroupFilter = '';
                await loadDataSources();
              } else {
                toastError(i18n('webui.pro_ds_delete_fail').replace('{}', data.error || 'Unknown error'));
              }
            } catch(e) { toastError(i18n('webui.pro_ds_delete_fail').replace('{}', e.message)); }
          }
        );
      }

      function filterByGroup(groupName) {
        currentGroupFilter = groupName || '';
        const allChip = document.getElementById('group-all-chip');
        allChip.className = 'group-chip' + (!currentGroupFilter ? ' active' : '');
        loadDataSources(currentGroupFilter);
      }

      // ─── 数据源维护模式（计划内维护：监控启停 / 告警静默 / SLA 排除）───
      // 弹窗对接后端 /api/pro/datasources/<iid>/maintenance 系列 API；
      // 窗口持久化在 data/maintenance.db，到期由采集循环自动结束。

      // 监控状态筛选切换：纯客户端重渲染（列表数据已含 maintenance_status/collect_paused）
      function filterByMonitorStatus(value) {
        currentMonitorFilter = value || '';
        syncMonitorFilterChips();
        renderDataSources();
      }

      function syncMonitorFilterChips() {
        const map = {
          '': 'mfilter-all-chip', 'normal': 'mfilter-normal-chip',
          'maintaining': 'mfilter-maintaining-chip', 'paused': 'mfilter-paused-chip'
        };
        Object.keys(map).forEach(k => {
          const el = document.getElementById(map[k]);
          if (!el) return;
          const on = k === currentMonitorFilter;
          el.classList.toggle('active', on);
          el.style.border = '1px solid ' + (on ? 'var(--accent)' : 'transparent');
        });
      }

      // ─── 数据源生命周期状态（启用 / 停用）───
      // 对接后端 /api/pro/datasources/<iid>/state（POST {action: enable|disable, reason}）
      // 与 /api/pro/datasources/<iid>/lifecycle（GET，审计历史）。

      // 渲染生命周期状态芯片：全部(总数) / 启用(总数-停用) / 停用(停用数)。
      // 启用与停用数量由完整集合计算（computeDatasourceStats 已统计），不随筛选变化。
      function renderStatusChips() {
        const wrap = document.getElementById('ds-status-chips-wrap');
        const allCountEl = document.getElementById('ds-status-all-count');
        if (allCountEl) allCountEl.textContent = '(' + _dsTotalCount + ')';
        if (!wrap) return;
        const enabledCount = Math.max(0, _dsTotalCount - _dsDisabledCount);
        const chips = [
          { key: 'enabled', label: 'webui.ds_status_enabled', count: enabledCount },
          { key: 'disabled', label: 'webui.ds_status_disabled', count: _dsDisabledCount }
        ];
        wrap.innerHTML = chips.map(c => {
          const on = currentStatusFilter === c.key;
          return '<span class="group-chip' + (on ? ' active' : '') + '" onclick="filterByStatus(\'' + c.key + '\')" style="display:inline-flex;align-items:center;padding:4px 12px;border-radius:16px;font-size:12px;cursor:pointer;border:1px solid ' + (on ? 'var(--accent)' : 'transparent') + '">' +
            escHtml(i18n(c.label) || c.label) +
            '<span style="margin-left:4px;opacity:.72">(' + c.count + ')</span></span>';
        }).join('');
        // 同步「全部」芯片高亮
        const allChip = document.getElementById('ds-status-all-chip');
        if (allChip) {
          allChip.classList.toggle('active', !currentStatusFilter);
          allChip.style.border = '1px solid ' + (!currentStatusFilter ? 'var(--accent)' : 'transparent');
        }
      }

      // 生命周期状态筛选切换：纯客户端重渲染（列表数据已含 enabled 字段）
      function filterByStatus(value) {
        currentStatusFilter = value || '';
        renderStatusChips();
        renderDataSources();
      }

      // 停用数据源：二次确认 + 停用原因输入（必填，审计可追溯）。
      // 确认后调 /state 接口（action=disable），成功后重拉列表刷新徽标与按钮。
      async function setDatasourceState(iid, enable) {
        const isEnable = !!enable;
        const title = i18n(isEnable ? 'webui.ds_state_enable_title' : 'webui.ds_state_disable_title');
        const confirmMsg = i18n(isEnable ? 'webui.ds_state_enable_confirm' : 'webui.ds_state_disable_confirm');
        const confirmLabel = i18n(isEnable ? 'webui.ds_state_enable_btn' : 'webui.ds_state_disable_btn');
        // 二次确认（启用：纯确认弹窗；停用：确认弹窗 + 原因输入框）
        document.getElementById('ds-state-modal-backdrop')?.remove();
        window._dsStateCallback = null;
        const backdrop = document.createElement('div');
        backdrop.id = 'ds-state-modal-backdrop';
        backdrop.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.5);z-index:999999;display:flex;align-items:center;justify-content:center';
        const reasonHtml = isEnable ? '' :
          '<div style="margin-bottom:14px">' +
            '<label style="display:block;font-size:12px;color:var(--text-muted);margin-bottom:4px">' +
              escHtml(i18n('webui.ds_state_reason_label') || '停用原因（必填）') +
              '<span style="color:var(--danger)">*</span></label>' +
            '<textarea id="ds-state-reason" rows="3" placeholder="' + escHtml(i18n('webui.ds_state_reason_ph') || '') + '" ' +
              'style="width:100%;box-sizing:border-box;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:12px;resize:vertical"></textarea>' +
            '<div id="ds-state-reason-err" style="display:none;margin-top:4px;font-size:11px;color:var(--danger)">' +
              escHtml(i18n('webui.ds_state_reason_required') || '请填写停用原因') + '</div>' +
          '</div>';
        backdrop.innerHTML =
          '<div style="background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:24px;min-width:340px;max-width:440px;z-index:999999">' +
            '<div style="font-size:15px;font-weight:600;color:var(--text);margin-bottom:10px">' + title + '</div>' +
            '<div style="font-size:13px;color:var(--text-muted);margin-bottom:16px">' + confirmMsg + '</div>' +
            reasonHtml +
            '<div style="display:flex;justify-content:flex-end;gap:10px">' +
              '<button class="btn btn-ghost" onclick="closeDatasourceStateModal()">' + escHtml(i18n('webui.cancel')) + '</button>' +
              '<button class="btn ' + (isEnable ? 'btn-primary' : 'btn-danger') + '" onclick="submitDatasourceState(\'' + iid + '\',' + isEnable + ')">' + confirmLabel + '</button>' +
            '</div>' +
          '</div>';
        backdrop.addEventListener('click', e => { if (e.target === backdrop) closeDatasourceStateModal(); });
        document.body.appendChild(backdrop);
      }

      function closeDatasourceStateModal() {
        document.getElementById('ds-state-modal-backdrop')?.remove();
        window._dsStateCallback = null;
      }

      // 提交启停操作：校验原因 → 调 /state → 成功后重拉列表
      async function submitDatasourceState(iid, enable) {
        const backdrop = document.getElementById('ds-state-modal-backdrop');
        if (!backdrop) return;
        let reason = '';
        if (!enable) {
          const ta = document.getElementById('ds-state-reason');
          const errEl = document.getElementById('ds-state-reason-err');
          reason = ta ? String(ta.value || '').trim() : '';
          if (!reason) {
            if (errEl) errEl.style.display = 'block';
            return;
          }
          if (errEl) errEl.style.display = 'none';
        }
        try {
          const res = await fetch('/api/pro/datasources/' + encodeURIComponent(iid) + '/state', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: enable ? 'enable' : 'disable', reason: reason })
          });
          const data = await res.json();
          if (data && data.ok) {
            closeDatasourceStateModal();
            toastSuccess(i18n(enable ? 'webui.ds_state_enable_ok' : 'webui.ds_state_disable_ok'));
            await loadDataSources();
          } else {
            toastError(i18n(enable ? 'webui.ds_state_enable_fail' : 'webui.ds_state_disable_fail')
              .replace('{}', (data && data.error) || 'Unknown error'));
          }
        } catch(e) {
          toastError(i18n(enable ? 'webui.ds_state_enable_fail' : 'webui.ds_state_disable_fail')
            .replace('{}', e.message));
        }
      }

      // epoch 秒 → 'MM-DD HH:MM'（维护窗口时间展示用，本地时区）
      function maintFmtTs(ts) {
        if (!ts) return '–';
        const d = new Date(Number(ts) * 1000);
        const p = n => ('0' + n).slice(-2);
        return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
      }

      function closeMaintenanceModal() {
        document.getElementById('maint-modal-backdrop')?.remove();
      }

      async function showMaintenanceModal(iid) {
        document.getElementById('maint-modal-backdrop')?.remove();
        const backdrop = document.createElement('div');
        backdrop.id = 'maint-modal-backdrop';
        backdrop.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.5);z-index:999999;display:flex;align-items:center;justify-content:center';
        backdrop.innerHTML =
          '<div style="background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:24px;max-width:660px;width:92%;max-height:86vh;overflow-y:auto;z-index:999999">' +
            '<div style="display:flex;align-items:center;margin-bottom:14px">' +
              '<div style="font-size:15px;font-weight:600;color:var(--text)">🔧 <span id="maint-modal-title">' + escHtml(i18n('webui.maint_modal_title') || '维护模式') + '</span></div>' +
              '<button class="btn btn-ghost" style="margin-left:auto;padding:4px 10px;font-size:12px" onclick="closeMaintenanceModal()">✕ ' + escHtml(i18n('webui.maint_close') || '关闭') + '</button>' +
            '</div>' +
            '<div id="maint-modal-body" style="font-size:12px;color:var(--text-muted)">Loading...</div>' +
          '</div>';
        backdrop.addEventListener('click', e => { if (e.target === backdrop) closeMaintenanceModal(); });
        document.body.appendChild(backdrop);
        await refreshMaintenanceModalBody(iid);
      }

      // 拉取该数据源的维护状态并重绘弹窗内容（创建/结束/启停操作后复用）
      async function refreshMaintenanceModalBody(iid) {
        const bodyEl = document.getElementById('maint-modal-body');
        if (!bodyEl) return;
        let d;
        try {
          const res = await fetch('/api/pro/datasources/' + encodeURIComponent(iid) + '/maintenance');
          d = await res.json();
        } catch(e) {
          bodyEl.innerHTML = '<div style="color:var(--danger)">加载失败：' + escHtml(e.message) + '</div>';
          return;
        }
        if (!d || !d.ok) {
          bodyEl.innerHTML = '<div style="color:var(--danger)">' + escHtml((d && d.error) || '加载失败') + '</div>';
          return;
        }
        const titleEl = document.getElementById('maint-modal-title');
        if (titleEl) titleEl.textContent = i18n('webui.maint_modal_title') + ' — ' + (d.name || iid);
        const statusLabels = {
          normal: 'webui.maint_status_normal',
          maintaining: 'webui.maint_status_maintaining',
          maintenance_paused: 'webui.maint_status_maintenance_paused',
          monitor_paused: 'webui.maint_status_monitor_paused'
        };
        const statusColors = {
          normal: 'var(--accent)', maintaining: 'var(--accent)',
          maintenance_paused: '#d29922', monitor_paused: '#d29922'
        };
        const statusKey = statusLabels[d.status] || 'webui.maint_status_normal';
        // 状态行：当前状态徽标 + 监控启停按钮（collect_paused 开关，与维护窗口解耦）
        const monitorBtn = d.collect_paused
          ? '<button class="btn btn-primary" style="padding:5px 12px;font-size:12px" onclick="maintToggleMonitor(\'' + escHtml(iid) + '\', false)">▶ ' + escHtml(i18n('webui.maint_monitor_resume_btn')) + '</button>'
          : '<button class="btn btn-ghost" style="padding:5px 12px;font-size:12px" onclick="maintToggleMonitor(\'' + escHtml(iid) + '\', true)">⏸ ' + escHtml(i18n('webui.maint_monitor_pause_btn')) + '</button>';
        let html =
          '<div style="display:flex;align-items:center;gap:10px;padding:10px 12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;margin-bottom:12px">' +
            '<span style="font-weight:600;color:var(--text)">' + escHtml(i18n('webui.maint_status_label')) + '</span>' +
            '<span style="padding:2px 10px;border-radius:10px;font-size:12px;background:rgba(55,136,221,0.14);color:' + (statusColors[d.status] || 'var(--accent)') + ';border:1px solid rgba(55,136,221,0.35)">' +
              escHtml(i18n(statusKey) || statusKey) + '</span>' +
            '<span style="margin-left:auto">' + monitorBtn + '</span>' +
          '</div>' +
          '<div style="font-size:11px;color:var(--text-muted);margin:-6px 0 12px 2px">' + escHtml(i18n('webui.maint_monitor_tip') || '') + '</div>';

        // 生效中/预约中的维护窗口 + 结束按钮
        html += '<div style="font-weight:600;color:var(--text);margin:10px 0 6px">' + escHtml(i18n('webui.maint_windows_title')) + '</div>';
        const windows = (d.windows || []).filter(w => w.status === 'pending' || w.status === 'active');
        if (!windows.length) {
          html += '<div style="padding:10px 12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;margin-bottom:12px;color:var(--text-muted)">' +
            escHtml(i18n('webui.maint_no_windows')) + '</div>';
        } else {
          html += windows.map(w => {
            const pending = w.status === 'pending';
            const winStatus = pending ? (i18n('webui.maint_win_pending') || '待生效') : (i18n('webui.maint_win_active') || '生效中');
            const modeLabel = w.mode === 'scheduled' ? (i18n('webui.maint_mode_scheduled') || '预约维护') : (i18n('webui.maint_mode_immediate') || '立即维护');
            const endBtn = pending
              ? '<button class="btn btn-ghost" style="padding:3px 10px;font-size:12px" onclick="maintEndWindow(\'' + escHtml(iid) + '\', \'' + escHtml(w.id) + '\', true)">✕ ' + escHtml(i18n('webui.maint_cancel_btn')) + '</button>'
              : '<button class="btn btn-ghost" style="padding:3px 10px;font-size:12px" onclick="maintEndWindow(\'' + escHtml(iid) + '\', \'' + escHtml(w.id) + '\', false)">⏹ ' + escHtml(i18n('webui.maint_end_btn')) + '</button>';
            return '<div style="padding:10px 12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;margin-bottom:8px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">' +
              '<span style="padding:1px 8px;border-radius:10px;font-size:11px;background:rgba(55,136,221,0.14);color:var(--accent);border:1px solid rgba(55,136,221,0.35)">' + escHtml(winStatus) + '</span>' +
              '<span style="color:var(--text)">' + escHtml(modeLabel) + '</span>' +
              '<span>' + escHtml(maintFmtTs(w.start_ts)) + (w.end_ts ? ' ~ ' + escHtml(maintFmtTs(w.end_ts)) : ' ~ …') + '</span>' +
              (w.reason ? '<span style="color:var(--text-muted)">📝 ' + escHtml(w.reason) + '</span>' : '') +
              (w.operator ? '<span style="color:var(--text-muted)">👤 ' + escHtml(w.operator) + '</span>' : '') +
              '<span style="margin-left:auto">' + endBtn + '</span>' +
            '</div>';
          }).join('');
        }

        // 新建维护窗口表单
        html +=
          '<div style="font-weight:600;color:var(--text);margin:14px 0 6px">' + escHtml(i18n('webui.maint_create_title')) + '</div>' +
          '<div style="padding:12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;display:grid;gap:10px">' +
            '<div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">' +
              '<label style="color:var(--text-muted)">' + escHtml(i18n('webui.maint_mode_label')) + '</label>' +
              '<select id="maint-mode" onchange="onMaintModeChange()" style="padding:5px 10px;background:var(--surface);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:12px">' +
                '<option value="immediate">' + escHtml(i18n('webui.maint_mode_immediate')) + '</option>' +
                '<option value="scheduled">' + escHtml(i18n('webui.maint_mode_scheduled')) + '</option>' +
              '</select>' +
              '<label style="display:none;color:var(--text-muted)" id="maint-start-label">' + escHtml(i18n('webui.maint_start_label')) + '</label>' +
              '<input id="maint-start" type="datetime-local" style="display:none;padding:5px 10px;background:var(--surface);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:12px">' +
              '<label style="color:var(--text-muted)">' + escHtml(i18n('webui.maint_duration_label')) + '</label>' +
              '<input id="maint-duration" type="number" min="1" step="1" value="60" style="width:90px;padding:5px 10px;background:var(--surface);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:12px">' +
            '</div>' +
            '<div style="display:flex;gap:8px;align-items:center">' +
              '<label style="color:var(--text-muted);flex:none">' + escHtml(i18n('webui.maint_reason_label')) + '</label>' +
              '<input id="maint-reason" type="text" maxlength="500" placeholder="' + escHtml(i18n('webui.maint_reason_ph') || '') + '" style="flex:1;padding:5px 10px;background:var(--surface);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:12px">' +
            '</div>' +
            '<div style="display:flex;gap:16px;flex-wrap:wrap">' +
              '<label style="display:inline-flex;align-items:center;gap:5px;color:var(--text-muted);cursor:pointer"><input type="checkbox" id="maint-opt-collect" checked> ' + escHtml(i18n('webui.maint_opt_collect')) + '</label>' +
              '<label style="display:inline-flex;align-items:center;gap:5px;color:var(--text-muted);cursor:pointer"><input type="checkbox" id="maint-opt-alert" checked> ' + escHtml(i18n('webui.maint_opt_alert')) + '</label>' +
              '<label style="display:inline-flex;align-items:center;gap:5px;color:var(--text-muted);cursor:pointer"><input type="checkbox" id="maint-opt-sla" checked> ' + escHtml(i18n('webui.maint_opt_sla')) + '</label>' +
            '</div>' +
            '<div style="display:flex;justify-content:flex-end">' +
              '<button class="btn btn-primary" style="padding:6px 14px;font-size:12px" onclick="maintSubmitCreate(\'' + escHtml(iid) + '\')">➕ ' + escHtml(i18n('webui.maint_create_btn')) + '</button>' +
            '</div>' +
          '</div>';

        // 最近维护记录（归档表，最多 5 条）
        const records = d.records || [];
        html += '<div style="font-weight:600;color:var(--text);margin:14px 0 6px">' + escHtml(i18n('webui.maint_records_title')) + '</div>';
        if (!records.length) {
          html += '<div style="padding:10px 12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text-muted)">' +
            escHtml(i18n('webui.maint_no_records')) + '</div>';
        } else {
          const reasonLabels = { auto: 'webui.maint_reason_auto', manual: 'webui.maint_reason_manual', cancel: 'webui.maint_reason_cancel' };
          html += records.slice(0, 5).map(r => {
            const rk = reasonLabels[r.end_reason] || r.end_reason;
            const rl = i18n(rk) || rk;
            const span = (r.actual_start_ts || r.planned_start_ts) + ' → ' + (r.actual_end_ts || r.planned_end_ts || '…');
            const times = maintFmtTs(r.actual_start_ts || r.planned_start_ts) + ' ~ ' +
                          (r.actual_end_ts ? maintFmtTs(r.actual_end_ts) : '…');
            return '<div style="padding:8px 12px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;margin-bottom:6px;display:flex;gap:10px;flex-wrap:wrap;align-items:center" title="' + escHtml(span) + '">' +
              '<span style="color:var(--text)">' + escHtml(times) + '</span>' +
              '<span style="color:var(--text-muted)">' + escHtml(rl) + '</span>' +
              (r.sla_exempt_minutes ? '<span style="color:var(--accent)">SLA −' + escHtml(String(Math.round(r.sla_exempt_minutes))) + ' min</span>' : '') +
              (r.reason ? '<span style="color:var(--text-muted)">📝 ' + escHtml(r.reason) + '</span>' : '') +
              (r.operator ? '<span style="color:var(--text-muted);margin-left:auto">👤 ' + escHtml(r.operator) + '</span>' : '') +
            '</div>';
          }).join('');
        }
        bodyEl.innerHTML = html;
      }

      // 维护方式切换：预约维护才显示开始时间输入
      function onMaintModeChange() {
        const sel = document.getElementById('maint-mode');
        const start = document.getElementById('maint-start');
        const label = document.getElementById('maint-start-label');
        const scheduled = sel && sel.value === 'scheduled';
        if (start) start.style.display = scheduled ? '' : 'none';
        if (label) label.style.display = scheduled ? '' : 'none';
      }

      // 提交新建维护窗口：POST /maintenance，成功后重绘弹窗并刷新数据源列表徽标
      async function maintSubmitCreate(iid) {
        const mode = document.getElementById('maint-mode')?.value || 'immediate';
        const durRaw = document.getElementById('maint-duration')?.value;
        const dur = durRaw === '' || durRaw == null ? null : Number(durRaw);
        if (dur != null && (!isFinite(dur) || dur <= 0)) { toastError(i18n('webui.maint_err_duration')); return; }
        const payload = {
          mode: mode,
          duration_minutes: dur,
          reason: document.getElementById('maint-reason')?.value || '',
          continue_collect: !!document.getElementById('maint-opt-collect')?.checked,
          pause_alert: !!document.getElementById('maint-opt-alert')?.checked,
          sla_exclude: !!document.getElementById('maint-opt-sla')?.checked
        };
        if (mode === 'scheduled') {
          const startVal = document.getElementById('maint-start')?.value;
          if (!startVal) { toastError(i18n('webui.maint_err_start')); return; }
          payload.start_ts = startVal;   // datetime-local 值可被后端 fromisoformat 解析
        }
        try {
          const res = await fetch('/api/pro/datasources/' + encodeURIComponent(iid) + '/maintenance', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
          });
          const d = await res.json();
          if (d && d.ok) {
            toastSuccess(i18n('webui.maint_created_ok'));
            await refreshMaintenanceModalBody(iid);
            loadDataSources();   // 刷新列表徽标（maintenance_status 变化）
          } else {
            toastError((d && d.error) || '创建失败');
          }
        } catch(e) { toastError(e.message); }
      }

      // 结束维护 / 取消预约：POST /maintenance/end（pending 窗口按取消归档）
      async function maintEndWindow(iid, wid, isPending) {
        const msg = isPending ? (i18n('webui.maint_cancel_confirm') || '确定取消该预约维护？')
                              : (i18n('webui.maint_end_confirm') || '确定结束该维护窗口？');
        if (!await toastConfirm(msg)) return;
        try {
          const res = await fetch('/api/pro/datasources/' + encodeURIComponent(iid) + '/maintenance/end', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ window_id: wid })
          });
          const d = await res.json();
          if (d && d.ok) {
            toastSuccess(i18n(isPending ? 'webui.maint_cancelled_ok' : 'webui.maint_ended_ok'));
            await refreshMaintenanceModalBody(iid);
            loadDataSources();
          } else {
            toastError((d && d.error) || '操作失败');
          }
        } catch(e) { toastError(e.message); }
      }

      // 监控启停开关：POST /maintenance/monitor（collect_paused，与维护窗口解耦）
      async function maintToggleMonitor(iid, paused) {
        if (paused && !await toastConfirm(i18n('webui.maint_pause_confirm') || '确定停用该数据源的监控？')) return;
        try {
          const res = await fetch('/api/pro/datasources/' + encodeURIComponent(iid) + '/maintenance/monitor', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ paused: !!paused })
          });
          const d = await res.json();
          if (d && d.ok) {
            toastSuccess(i18n(paused ? 'webui.maint_paused_ok' : 'webui.maint_resumed_ok'));
            await refreshMaintenanceModalBody(iid);
            loadDataSources();
          } else {
            toastError((d && d.error) || '操作失败');
          }
        } catch(e) { toastError(e.message); }
      }

      async function showAddGroupModalFromDatasource() {
        document.getElementById('group-modal-backdrop')?.remove();
        const html = '<div id="group-modal-backdrop" style="position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.5);z-index:999999;display:flex;align-items:center;justify-content:center">' +
          '<div style="background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:24px;min-width:320px;max-width:400px;z-index:999999">' +
            '<div style="font-size:15px;font-weight:600;color:var(--text);margin-bottom:16px">' + i18n('webui.group_create_title') + '</div>' +
            '<div style="display:grid;gap:12px">' +
              '<div><label style="font-size:12px;color:var(--text-muted)">' + i18n('webui.group_name_label') + '</label>' +
                '<input id="group-name-input" style="width:100%;margin-top:4px;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="production"></div>' +
              '<div><label style="font-size:12px;color:var(--text-muted)">' + i18n('webui.group_color_label') + '</label>' +
                '<input id="group-color-input" type="color" value="#3788DD" style="width:40px;height:28px;margin-top:4px;padding:0;border:1px solid var(--border);border-radius:6px;background:transparent;cursor:pointer"></div>' +
            '</div>' +
            '<div id="group-modal-msg" style="margin-top:10px;font-size:12px"></div>' +
            '<div style="display:flex;justify-content:flex-end;gap:10px;margin-top:16px">' +
              '<button class="btn btn-ghost" onclick="document.getElementById(\'group-modal-backdrop\').remove()">' + i18n('webui.cancel') + '</button>' +
              '<button class="btn btn-primary" onclick="submitNewGroup()">' + i18n('webui.save') + '</button>' +
            '</div>' +
          '</div>' +
        '</div>';
        document.documentElement.insertAdjacentHTML('beforeend', html);
        document.getElementById('group-name-input').focus();
      }

      async function submitNewGroup() {
        const nameEl = document.getElementById('group-name-input');
        const colorEl = document.getElementById('group-color-input');
        const msgEl = document.getElementById('group-modal-msg');
        const name = nameEl.value.trim();
        if (!name) { msgEl.textContent = i18n('webui.pro_group_name_required'); msgEl.style.color = 'var(--danger)'; return; }
        try {
          const res = await fetch('/api/pro/groups', {
            method: 'POST', headers: {'Content-Type':'application/json'},
            body: JSON.stringify({name: name, color: colorEl.value})
          });
          const data = await res.json();
          if (data.ok) {
            toastSuccess(i18n('webui.group_created'));
            document.getElementById('group-modal-backdrop')?.remove();
            await loadGroupChips();
          } else {
            msgEl.textContent = data.error || i18n('webui.ds_create_fail');
            msgEl.style.color = 'var(--danger)';
          }
        } catch(e) {
          msgEl.textContent = '创建失败: ' + e.message;
          msgEl.style.color = 'var(--danger)';
        }
      }

      function showAddDatasourceModal(existingDs) {
        if (!existingDs) { _editDsPassword = ''; _editDsPort = 0; _editSshPassword = ''; _editingDatasourceId = ''; }
        document.getElementById('datasource-modal-backdrop')?.remove();
        const isEdit = !!existingDs;
        const modalTitle = isEdit ? i18n('webui.pro_datasource_edit_title') : i18n('webui.pro_datasource_add_title');
        const saveBtnText = isEdit ? i18n('webui.pro_datasource_save_update') : i18n('webui.pro_datasource_save_create');
        const html = '<div id="datasource-modal-backdrop" style="position:fixed;inset:0;background:rgba(0,0,0,0.5);z-index:999999;overflow-y:auto;padding:40px 16px;box-sizing:border-box">' +
          '<div style="background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:24px;max-width:820px;width:min(820px,calc(100vw - 32px));margin:0 auto;box-sizing:border-box">' +
            '<div style="font-size:15px;font-weight:600;color:var(--text);margin-bottom:16px">' + modalTitle + '</div>' +
            '<div style="font-size:12px;font-weight:600;color:var(--accent);margin:14px 0 8px;padding-left:8px;border-left:3px solid var(--accent);letter-spacing:.03em">基础信息</div>' +
'<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px 14px;align-items:start">' +
  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_db_type_req') + '</label><select id="ds-db-type" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" onchange="onDsDbTypeChange()"><option value="">请选择数据库类型</option></select></div>' +
  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_label_req') + ' <span style="color:var(--danger)">*</span></label><input id="ds-label" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="' + i18n('webui.pro_ds_placeholder_name') + '"></div>' +
'</div>' +
'<div style="display:flex;justify-content:flex-end;margin:-2px 0 10px">' +
  '<a href="javascript:void(0)" id="ds-mg-entry" onclick="showMonitorGuideModal()" style="display:none;font-size:12px;color:var(--accent);text-decoration:none;cursor:pointer;white-space:nowrap">' + (i18n('webui.mg_btn') || '监控用户授权指南') + '</a>' +
'</div>' +
'<div style="font-size:12px;font-weight:600;color:var(--accent);margin:14px 0 8px;padding-left:8px;border-left:3px solid var(--accent);letter-spacing:.03em">连接信息</div>' +
'<div style="display:grid;grid-template-columns:1.6fr 0.8fr 1fr 1fr;gap:10px 14px;align-items:start">' +
  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_host_req') + '</label><input id="ds-host" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="' + i18n('webui.pro_ds_placeholder_host') + '"></div>' +
  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_port_req') + '</label><input id="ds-port" type="number" value="3306" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px"></div>' +
  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_user_req') + '</label><input id="ds-user" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="' + i18n('webui.pro_ds_placeholder_user') + '"></div>' +
  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_password') + '</label><input id="ds-password" type="password" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="' + i18n('webui.pro_ds_password') + '"></div>' +
  '<div id="ds-database-wrap" style="grid-column:1/-1;display:none"><label id="ds-database-label" style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_database') + '</label><input id="ds-database" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px"></div>' +
  '<div id="ds-service-wrap" style="grid-column:1/-1;display:none"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.label_service_sid') + '</label><input id="ds-service-name" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="' + i18n('webui.pro_ds_placeholder_service') + '"></div>' +
  '<div id="ds-tenant-wrap" style="grid-column:1/-1;display:none"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_tenant') + '</label><input id="ds-tenant" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="例如 sys / test"></div>' +
  '<div id="ds-gbase-server-wrap" style="grid-column:1/-1;display:none"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_gbase_server') + '</label><input id="ds-gbase-server" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="' + i18n('webui.pro_ds_placeholder_gbase_server') + '"></div>' +
  '<div id="ds-sysdba-wrap" style="grid-column:1/-1;display:none"><label style="display:flex;align-items:center;gap:8px;cursor:pointer;padding:6px 0"><input type="checkbox" id="ds-sysdba" style="width:16px;height:16px;accent-color:var(--accent)" /><span style="font-size:13px;color:var(--text-muted)">' + i18n('webui.checkbox_sysdba') + '</span></label></div>' +
  '<div id="ds-use-sid-wrap" style="grid-column:1/-1;display:none"><label style="display:flex;align-items:center;gap:8px;cursor:pointer;padding:6px 0"><input type="checkbox" id="ds-use-sid" style="width:16px;height:16px;accent-color:var(--accent)" /><span style="font-size:13px;color:var(--text-muted)">使用 SID 连接（jdbc:oracle:thin:@host:port:SID，区别于默认的服务名格式）</span></label></div>' +
  '<div id="ds-jdbc-url-wrap" style="grid-column:1/-1;display:none"><label id="ds-jdbc-url-label" style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">JDBC URL <span style="color:var(--text-muted);font-weight:normal">（可选，留空则使用上方主机/端口/服务名）</span></label><input id="ds-jdbc-url" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="jdbc:oracle:thin:@//host:1521/ORCLCDB 或 @host:1521:ORCL"></div>' +
  '<div id="ds-connection-mode-wrap" style="grid-column:1/-1;display:none"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">连接模式 (connection_mode) <span style="color:var(--text-muted);font-weight:normal">（SQL Server 双轨驱动路由）</span></label><select id="ds-connection-mode" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px"><option value="jdbc">jdbc（JPype1 + mssql-jdbc.jar，默认）</option><option value="odbc">odbc（pyodbc）</option><option value="auto">auto（优先 JDBC，失败回退 ODBC）</option></select></div>' +
  '<div id="ds-driver-version-wrap" style="grid-column:1/-1;display:none"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">JDBC 驱动版本 <span style="color:var(--text-muted);font-weight:normal">（驱动管理登记；留空=用激活版本）</span></label><select id="ds-driver-version" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px"><option value="">默认（激活版本）</option></select></div>' +
  '<div id="ds-encrypt-wrap" style="grid-column:1/-1;display:none;margin-top:6px"><label style="display:flex;align-items:center;gap:8px;cursor:pointer;padding:4px 0"><input type="checkbox" id="ds-encrypt" style="width:16px;height:16px;accent-color:var(--accent)" /><span style="font-size:13px;color:var(--text-muted)">启用 TLS 加密 (encrypt)</span></label><div style="font-size:11px;color:var(--text-muted);padding-left:24px">关闭时兼容无证书内网环境；开启需服务器提供受信任证书</div></div>' +
  '<div id="ds-trust-server-cert-wrap" style="grid-column:1/-1;display:none"><label style="display:flex;align-items:center;gap:8px;cursor:pointer;padding:4px 0"><input type="checkbox" id="ds-trust-server-cert" style="width:16px;height:16px;accent-color:var(--accent)" checked><span style="font-size:13px;color:var(--text-muted)">信任服务器证书 (trustServerCertificate)</span></label></div>' +
  '<div id="ds-mongo-wrap" style="grid-column:1/-1;display:none"><div style="font-size:12px;color:var(--text-muted);margin:8px 0 4px">MongoDB 连接参数 <span style="color:#43a047">NoSQL</span></div><div style="display:grid;grid-template-columns:1fr 1fr;gap:10px"><div><label style="font-size:12px;color:var(--text-muted)">连接模式</label><select id="ds-connect-mode" style="width:100%;margin-top:4px;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px"><option value="standard">standard</option><option value="srv">srv</option></select></div><div><label style="font-size:12px;color:var(--text-muted)">认证源</label><input id="ds-auth-source" value="admin" style="width:100%;margin-top:4px;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="admin"></div><div><label style="font-size:12px;color:var(--text-muted)">认证机制</label><input id="ds-auth-mechanism" style="width:100%;margin-top:4px;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="SCRAM-SHA-256（留空默认）"></div><div><label style="font-size:12px;color:var(--text-muted)">副本集</label><input id="ds-replica-set" style="width:100%;margin-top:4px;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="留空表示单机"></div><div><label style="font-size:12px;color:var(--text-muted)">TLS CA 证书路径</label><input id="ds-tls-ca-file" style="width:100%;margin-top:4px;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="留空不使用"></div><div><label style="font-size:12px;color:var(--text-muted)">TLS 客户端证书路径</label><input id="ds-tls-cert-key-file" style="width:100%;margin-top:4px;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="留空不使用"></div></div><div style="display:flex;gap:18px;margin-top:8px;flex-wrap:wrap"><label style="display:flex;align-items:center;gap:8px;cursor:pointer"><input type="checkbox" id="ds-tls" style="width:16px;height:16px;accent-color:var(--accent)" /><span style="font-size:13px;color:var(--text-muted)">启用 TLS</span></label><label style="display:flex;align-items:center;gap:8px;cursor:pointer"><input type="checkbox" id="ds-tls-allow-invalid" style="width:16px;height:16px;accent-color:var(--accent)" /><span style="font-size:13px;color:var(--text-muted)">允许无效证书</span></label></div></div>' +
  '<div id="ds-redis-seed-wrap" style="grid-column:1/-1;display:none"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">集群种子节点 <span style="color:var(--text-muted);font-weight:normal">（多个用逗号分隔 host:port）</span></label><input id="ds-redis-seed-nodes" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="127.0.0.1:6379,127.0.0.1:6380"></div>' +
  '<div style="grid-column:1/-1"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px">' + i18n('webui.pro_ds_group') + '</label><select id="ds-group" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px"><option value="production">' + groupLabelText('production') + '</option><option value="test">' + groupLabelText('test') + '</option><option value="development" selected>' + groupLabelText('development') + '</option></select></div>' +
'</div>' +
            // SSH 配置（开关 + 下拉切换认证方式）
            '<div style="margin-top:12px;border-top:1px solid var(--border);padding-top:10px;">' +
              '<div class="toggle-row" onclick="toggleDsSsh()" style="margin-bottom:8px;">' +
                '<span style="font-size:13px;font-weight:500;color:var(--text)">🔐 启用 SSH 系统信息采集</span>' +
                '<div class="toggle" id="ds-ssh-toggle"></div>' +
              '</div>' +
              '<div id="ds-ssh-section" style="display:none">' +
                '<div class="toggle-row" onclick="toggleDsSshTunnel()" style="margin-bottom:10px;">' +
                  '<span style="font-size:13px;font-weight:500;color:var(--text)">🌉 通过 SSH 隧道连接数据库<span style="font-size:11px;font-weight:normal;color:var(--text-muted);margin-left:6px;">（数据库流量经跳板机本地端口转发）</span></span>' +
                  '<div class="toggle" id="ds-ssh-tunnel-toggle"></div>' +
                '</div>' +
                '<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:8px;">' +
                  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">SSH 主机地址</label>' +
                    '<input id="ds-ssh-host" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="与数据库主机相同"></div>' +
                  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">SSH 端口</label>' +
                    '<input id="ds-ssh-port" type="number" value="22" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px"></div>' +
                  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">SSH 用户名</label>' +
                    '<input id="ds-ssh-user" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" value="root"></div>' +
                  '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">认证方式</label>' +
                    '<select id="ds-ssh-auth" onchange="onDsSshAuthChange()" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px">' +
                      '<option value="password">密码认证</option>' +
                      '<option value="key">私钥文件</option>' +
                    '</select></div>' +
                  '<div id="ds-ssh-password-wrap"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">SSH 密码</label>' +
                    '<input id="ds-ssh-password" type="password" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="SSH 登录密码"></div>' +
                  '<div id="ds-ssh-key-wrap" style="display:none;grid-column:1/-1">' +
                    '<div style="display:flex;gap:10px">' +
                      '<div style="flex:1"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">私钥文件路径</label>' +
                        '<input id="ds-ssh-key" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="C:\\Users\\xxx\\.ssh\\id_rsa"></div>' +
                      '<div style="flex:1"><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">私钥文件密码</label>' +
                        '<input id="ds-ssh-key-password" type="password" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="私钥文件的密码（如果私钥加密）"></div>' +
                    '</div>' +
                  '</div>' +
                '</div>' +
                '<div style="margin-top:10px;padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--surface2);">' +
                  '<div style="font-size:12px;font-weight:600;color:var(--text);margin-bottom:6px;">💻 宿主采集通道（Windows 服务 CPU / 内存）</div>' +
                  '<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">' +
                    '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">目标机系统</label>' +
                      '<select id="ds-host-os" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px">' +
                        '<option value="auto">自动识别（Linux 优先，失败转 Windows）</option>' +
                        '<option value="linux">Linux / Unix（Shell /proc）</option>' +
                        '<option value="windows">Windows（PowerShell）</option>' +
                      '</select></div>' +
                    '<div><label style="font-size:12px;color:var(--text-muted);display:block;margin-bottom:4px;">关心的服务名</label>' +
                      '<input id="ds-monitor-services" style="width:100%;padding:8px 10px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);font-size:13px" placeholder="留空自动识别数据库服务；支持 * 通配、逗号分隔"></div>' +
                  '</div>' +
                  '<div style="font-size:11px;color:var(--text-muted);margin-top:6px;line-height:1.5;">仅影响服务器信息采集，与数据库连接方式无关。Windows 没有按服务统计 CPU 的原生计数器，此处取服务对应进程的两帧 CPU 时间差分；svchost.exe 等共享宿主进程无法精确拆分，表格会标注「共享」。</div>' +
                  '<div class="ssh-win-hint" style="margin-top:8px;padding:9px 11px;background:rgba(245,158,11,.10);border:1px solid rgba(245,158,11,.30);border-radius:8px;font-size:11px;color:var(--text-muted);line-height:1.6;">' + (i18n('webui.ssh_windows_hint') || '⚠️ Windows 目标机需先安装并启用 OpenSSH Server（Win10 1809+ / Server 2019+ 自带该可选功能）；SSH 用户名默认是 root，Windows 上请改为实际账户（如 Administrator）。') + '</div>' +
                '</div>' +
              '</div>' +
            '</div>' +
            '<div id="ds-save-msg" style="margin-top:10px;font-size:12px"></div>' +
            '<div style="display:flex;justify-content:flex-end;gap:10px;margin-top:16px">' +
              '<button class="btn btn-ghost" onclick="document.getElementById(\'datasource-modal-backdrop\').remove()">' + i18n('webui.cancel') + '</button>' +
              '<button class="btn btn-ghost" onclick="testDsConnInModal()">🔗 测试连接</button>' +
              '<button class="btn btn-primary" onclick="saveDatasource()">' + saveBtnText + '</button>' +
            '</div>' +
          '</div></div>';
        document.documentElement.insertAdjacentHTML('beforeend', html);
        // 动态填充数据库类型下拉框（支持插件，按生态系分组；保留 data-port/data-user 供端口/用户联动）
        const dsDbTypeSel = document.getElementById('ds-db-type');
        if (dsDbTypeSel && window.dbTypes) {
          fillGroupedSelect(dsDbTypeSel, window.dbTypes, {
            placeholder: '请选择数据库类型',
            withCompat: true,
            optAttrs: function(t) { return ` data-port="${t.port||3306}" data-user="${t.user||''}"`; }
          });
        }
        onDsDbTypeChange();
      }

      let _currentDbType = '';
      let _editingDatasourceId = '';  // 当前编辑的数据源 id（saveDatasource 据此区分 PUT 更新 / POST 新增）
      let _editDsPassword = '';
      let _editDsPort = 0;
      let _editSshPassword = '';
      function onDsDbTypeChange() {
        const sel = document.getElementById('ds-db-type');
        const dbType = sel.value;
        const opt = sel.options[sel.selectedIndex];
        // 优先从 data 属性读取（插件类型），其次用硬编码映射
        const defaultPort = opt?.getAttribute('data-port') || '';
        const defaultUser = opt?.getAttribute('data-user') || '';
        const portMap = window.PORT_MAP;
        const userMap = window.USER_MAP;
        document.getElementById('ds-port').value = (defaultPort && parseInt(defaultPort)) || portMap[dbType] || 3306;
        const userEl = document.getElementById('ds-user');
        if (dbType !== _currentDbType || !userEl.value) {
          // redis/redis-cluster 用户名默认空（仅 ACL 场景需要），不能用 || 回退到 root
          if (dbType === 'redis' || dbType === 'redis-cluster') {
            userEl.value = defaultUser || '';
          } else {
            userEl.value = defaultUser || userMap[dbType] || 'root';
          }
        }
        // Redis 用户名仅 ACL 场景需要，placeholder 提示"可选"
        if (dbType === 'redis' || dbType === 'redis-cluster') {
          userEl.placeholder = i18n('webui.placeholder_redis_user_opt') || '可选，仅 Redis 6.0+ ACL 用户名';
          // 隐藏数据源表单用户名 label 的必填星号
          var _dsUserLabel = document.querySelector('#dsForm label[data-i18n="webui.label_username"] .req');
          if (_dsUserLabel) _dsUserLabel.style.display = 'none';
        } else {
          userEl.placeholder = i18n('webui.pro_ds_placeholder_user') || 'root / postgres';
          var _dsUserLabel2 = document.querySelector('#dsForm label[data-i18n="webui.label_username"] .req');
          if (_dsUserLabel2) _dsUserLabel2.style.display = '';
        }
        _currentDbType = dbType;
        const showDsDbField = window.SHOW_DB_FIELD[dbType];
        document.getElementById('ds-database-wrap').style.display = showDsDbField ? '' : 'none';
        document.getElementById('ds-tenant-wrap').style.display = (dbType === 'oceanbase') ? '' : 'none';
        document.getElementById('ds-service-wrap').style.display = (dbType === 'oracle' || dbType === 'oracle_jdbc') ? '' : 'none';
        document.getElementById('ds-sysdba-wrap').style.display = (dbType === 'oracle' || dbType === 'oracle_jdbc') ? '' : 'none';
        document.getElementById('ds-use-sid-wrap').style.display = (dbType === 'oracle' || dbType === 'oracle_jdbc') ? '' : 'none';
        if (dbType !== 'oracle' && dbType !== 'oracle_jdbc') document.getElementById('ds-use-sid').checked = false;
        // 原生 Oracle 与 Oracle(JDBC) 以及 DB2(JDBC) 均显示 JDBC URL 字段；标签随类型切换
        var _jdbcWrap = document.getElementById('ds-jdbc-url-wrap');
        if (_jdbcWrap) _jdbcWrap.style.display = (dbType === 'oracle' || dbType === 'oracle_jdbc' || dbType === 'db2' || dbType === 'clickhouse') ? '' : 'none';
        var _jdbcLabel = document.getElementById('ds-jdbc-url-label');
        var _jdbcInput = document.getElementById('ds-jdbc-url');
        if (_jdbcLabel) {
          if (dbType === 'oracle_jdbc') {
            _jdbcLabel.innerHTML = 'JDBC URL <span style="color:var(--text-muted);font-weight:normal">（可选，留空则使用上方主机/端口/服务名）</span>';
          } else if (dbType === 'db2') {
            _jdbcLabel.innerHTML = 'JDBC URL <span style="color:var(--text-muted);font-weight:normal">（可选，留空则使用上方主机/端口/数据库名）</span>';
          } else if (dbType === 'clickhouse') {
            _jdbcLabel.innerHTML = 'JDBC URL <span style="color:var(--text-muted);font-weight:normal">（可选，留空则使用上方主机/端口/数据库名）</span>';
          } else {
            _jdbcLabel.innerHTML = '连接串 (DSN) <span style="color:var(--text-muted);font-weight:normal">（可选，TNS 描述符 (DESCRIPTION=...) 或留空用上方主机/端口/服务名）</span>';
          }
        }
        if (_jdbcInput) {
          if (dbType === 'oracle_jdbc') {
            _jdbcInput.placeholder = 'jdbc:oracle:thin:@//host:1521/ORCLCDB 或 @host:1521:ORCL';
          } else if (dbType === 'db2') {
            _jdbcInput.placeholder = 'jdbc:db2://host:50000/testdb';
          } else if (dbType === 'clickhouse') {
            _jdbcInput.placeholder = 'jdbc:clickhouse://host:8123/default';
          } else {
            _jdbcInput.placeholder = '(DESCRIPTION=(HOST=host)(PORT=1521)(CONNECT_DATA=(SERVICE_NAME=ORCLCDB))) 或 //host:1521/ORCLCDB';
          }
        }
        // SQL Server (JDBC) 双轨驱动：仅 sqlserver_jdbc 显示连接模式选择（纯 sqlserver 为 pyodbc 单轨）
        var _connModeWrap = document.getElementById('ds-connection-mode-wrap');
        if (_connModeWrap) _connModeWrap.style.display = (dbType === 'sqlserver_jdbc') ? 'block' : 'none';
        var _encryptWrap = document.getElementById('ds-encrypt-wrap');
        if (_encryptWrap) _encryptWrap.style.display = (dbType === 'sqlserver_jdbc') ? 'block' : 'none';
        var _trustWrap = document.getElementById('ds-trust-server-cert-wrap');
        if (_trustWrap) _trustWrap.style.display = (dbType === 'sqlserver_jdbc') ? 'block' : 'none';
        // 选择 SQL Server (JDBC) 类型时连接模式默认 jdbc（编辑已有实例时由后续回填逻辑覆盖为原值）
        if (dbType === 'sqlserver_jdbc') {
          var _cm = document.getElementById('ds-connection-mode');
          if (_cm) _cm.value = 'jdbc';
        }
        // JDBC 驱动版本：仅 JDBC 类插件类型显示，并从驱动管理拉取版本列表
        var _dvWrap = document.getElementById('ds-driver-version-wrap');
        if (_dvWrap) {
          var _isJdbc = isJdbcType(dbType);
          _dvWrap.style.display = _isJdbc ? 'block' : 'none';
          if (_isJdbc) _loadDriverVersions(dbType, undefined, 'ds-driver-version');
        }
        var gbaseWrap = document.getElementById('ds-gbase-server-wrap');
        if (gbaseWrap) gbaseWrap.style.display = dbType === 'gbase' ? '' : 'none';
        var mongoWrap = document.getElementById('ds-mongo-wrap');
        if (mongoWrap) mongoWrap.style.display = dbType === 'mongodb' ? '' : 'none';
        var seedWrap = document.getElementById('ds-redis-seed-wrap');
        if (seedWrap) seedWrap.style.display = dbType === 'redis-cluster' ? '' : 'none';
        // 根据数据库类型更新 database 输入框的 placeholder
        var dbInput = document.getElementById('ds-database');
        if (dbInput) {
          var _ph = window.DB_PH_MAP;
          dbInput.placeholder = _ph[dbType] || 'mysql';
          // OceanBase 不预填数据库名（仅为占位提示），由用户在 DBeaver 风格界面自行填写
          if (dbType === 'oceanbase' && !dbInput.value) dbInput.value = '';
        }
        // 根据数据库类型更新 database 标签
        var dbLabel = document.getElementById('ds-database-label');
        if (dbLabel) {
          dbLabel.textContent = (dbType === 'gbase') ? i18n('webui.pro_ds_database_gbase') : i18n('webui.pro_ds_database');
        }
        // 监控账号授权指南入口：仅五类受支持数据库显示（JDBC 变体归一到基础类型指南）
        var mgEntry = document.getElementById('ds-mg-entry');
        if (mgEntry) {
          var MG_DB_TYPES = ['mysql', 'mariadb', 'oracle', 'oracle_jdbc', 'pg', 'sqlserver', 'sqlserver_jdbc'];
          mgEntry.style.display = MG_DB_TYPES.indexOf(dbType) !== -1 ? '' : 'none';
        }
      }

      // ─── 监控账号授权指南（只读参考：不连接数据库、不执行任何变更） ───────
      // 弹窗内每段 SQL 依次存入 _mgSqlList，复制按钮通过索引调用全局函数
      // copyGuideSqlById，避免把含引号的 SQL 字符串嵌入 onclick 属性造成转义问题。
      var _mgSqlList = [];

      function showMonitorGuideModal() {
        var sel = document.getElementById('ds-db-type');
        var dbType = sel ? (sel.value || '').trim() : '';
        if (!dbType) {
          // 防御性分支：入口按钮仅在受支持类型选中时显示，正常流程不会走到这里
          toastError('请先选择数据库类型');
          return;
        }
        var backdropId = 'mg-guide-backdrop';
        // 避免重复打开
        var old = document.getElementById(backdropId);
        if (old) old.remove();
        _mgSqlList = [];
        var title = i18n('webui.mg_title') || '监控用户创建与授权指南';
        var html =
          '<div id="' + backdropId + '" style="position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,0.6);z-index:1000001;display:flex;align-items:center;justify-content:center">' +
            '<div style="background:var(--surface2);border:1px solid var(--border);border-radius:12px;padding:24px;max-width:780px;width:92%;max-height:calc(100vh - 48px);overflow-y:auto">' +
              '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:6px">' +
                '<h3 style="margin:0;color:var(--text);font-size:16px">' + escHtml(title) + '</h3>' +
                '<button onclick="document.getElementById(\'' + backdropId + '\').remove()" style="background:none;border:none;color:var(--text-muted);font-size:18px;cursor:pointer;line-height:1;padding:2px 6px">&times;</button>' +
              '</div>' +
              '<p style="margin:0 0 14px;color:var(--text-muted);font-size:12px;line-height:1.6">' + escHtml(i18n('webui.mg_intro') || '') + '</p>' +
              '<div id="mg-guide-body" style="color:var(--text);font-size:13px">' +
                '<div style="color:var(--text-muted)">' + escHtml(i18n('webui.common_loading') || '加载中...') + '</div>' +
              '</div>' +
            '</div>' +
          '</div>';
        document.documentElement.insertAdjacentHTML('beforeend', html);
        var backdrop = document.getElementById(backdropId);
        backdrop.addEventListener('click', function(e) {
          if (e.target === backdrop) backdrop.remove();
        });
        // 拉取指南数据（后端只读接口，不触发任何数据库连接）
        fetch('/api/monitor/privilege-guide?db_type=' + encodeURIComponent(dbType))
          .then(function(r) { return r.json(); })
          .then(function(data) {
            if (data && data.ok && data.guide) {
              renderMonitorGuide(data.guide);
            } else {
              mgGuideFail(data && data.error);
            }
          })
          .catch(function() { mgGuideFail(); });
      }

      function renderMonitorGuide(guide) {
        var body = document.getElementById('mg-guide-body');
        if (!body) return;
        var html = '';
        if (guide.label) {
          html += '<div style="margin:0 0 12px;color:var(--accent);font-size:13px;font-weight:600">' + escHtml(guide.label) + '</div>';
        }
        // ⓪ 指南信息块：适用版本 / 推荐用户名 / 默认连接库（meta 值经 i18n 解析）
        if (guide.meta) {
          var metaRows = [
            { key: 'webui.mg_meta_versions', val: i18n(guide.meta.versions_key) },
            { key: 'webui.mg_meta_user', val: guide.meta.user },
            { key: 'webui.mg_meta_default_db', val: i18n(guide.meta.default_db_key) }
          ];
          html += '<div style="margin:0 0 14px;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:6px;font-size:12px;line-height:1.8;color:var(--text-muted)">';
          for (var m = 0; m < metaRows.length; m++) {
            var row = metaRows[m];
            if (!row.val) continue;
            html += '<div><span style="color:var(--accent);font-weight:600">' + escHtml(i18n(row.key)) + '</span>：' + escHtml(row.val) + '</div>';
          }
          html += '</div>';
        }
        var sections = guide.sections || [];
        for (var i = 0; i < sections.length; i++) {
          var sec = sections[i];
          html += '<div style="margin-bottom:16px">';
          html += '<div style="font-weight:600;margin-bottom:6px">' + escHtml(i18n(sec.title_key) || sec.title_key) + '</div>';
          if (sec.sql) {
            html += mgSqlBlock(sec.sql);
          }
          if (sec.variants && sec.variants.length) {
            for (var v = 0; v < sec.variants.length; v++) {
              var vr = sec.variants[v];
              html += '<div style="margin-bottom:8px">';
              html += '<div style="margin-bottom:4px;color:var(--text-muted);font-size:12px">' + escHtml(i18n(vr.label_key) || vr.label_key) + '</div>';
              html += mgSqlBlock(vr.sql);
              html += mgNoteList(vr.note_keys);
              html += '</div>';
            }
          }
          html += mgNoteList(sec.note_keys);
          html += '</div>';
        }
        body.innerHTML = html;
      }

      // 章节下方的说明列表（安全/版本说明），键缺失时回退显示键名
      function mgNoteList(noteKeys) {
        if (!noteKeys || !noteKeys.length) return '';
        var html = '<ul style="margin:6px 0 0;padding-left:18px;color:var(--text-muted);font-size:12px;line-height:1.7">';
        for (var i = 0; i < noteKeys.length; i++) {
          html += '<li>' + escHtml(i18n(noteKeys[i]) || noteKeys[i]) + '</li>';
        }
        html += '</ul>';
        return html;
      }

      // SQL 代码块 + 复制按钮（复制内容经 _mgSqlList 索引传递，不做字符串内嵌）
      function mgSqlBlock(sql) {
        var idx = _mgSqlList.length;
        _mgSqlList.push(sql);
        var copyLabel = i18n('webui.mg_copy') || '复制';
        return '<div style="display:flex;align-items:flex-start;gap:8px">' +
          '<pre style="flex:1;margin:0;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:12px;line-height:1.6;overflow-x:auto;white-space:pre-wrap;word-break:break-all">' + escHtml(sql) + '</pre>' +
          '<button onclick="copyGuideSqlById(' + idx + ')" style="flex:none;padding:6px 12px;background:transparent;border:1px solid var(--accent);border-radius:6px;color:var(--accent);font-size:12px;cursor:pointer;white-space:nowrap">' + escHtml(copyLabel) + '</button>' +
        '</div>';
      }

      function copyGuideSqlById(idx) {
        var sql = _mgSqlList[idx];
        if (sql !== undefined) copyToClipboard(sql);
      }

      function mgGuideFail(errMsg) {
        var body = document.getElementById('mg-guide-body');
        if (!body) return;
        var msg = i18n('webui.mg_load_fail') || '加载授权指南失败';
        if (errMsg) msg += '：' + errMsg;
        body.innerHTML = '<div style="color:var(--text-muted)">' + escHtml(msg) + '</div>';
      }

      // 插件 db_type → 驱动管理 catalog key 映射（与 driver_registry.JDBC_PLUGIN_TO_CATALOG 一致）
      // ★ 单一注册源：新增 JDBC 类型只改这里。key 必须是「分派令牌」：
      //   oracle_jdbc / sqlserver_jdbc 令牌即带 _jdbc；db2/hgdb/clickhouse/uxdb
      //   插件的注册 id 是 db2_jdbc 等，但下拉/巡检令牌是原生名（与 plugin.json db_type 一致）。
      var _JDBC_CATALOG = {
        'oracle_jdbc':     'oracle',
        'sqlserver_jdbc':  'sqlserver',
        'db2':             'db2',
        'hgdb':            'highgo',
        'clickhouse':      'clickhouse',
        'uxdb':            'uxdb',
        'dm':              'dm',         // 核心内置 JDBC（达梦）
        'gbase':           'gbase8s',    // 核心内置 JDBC（GBase 8s/8t 驱动类）
        'ivorysql':        'postgresql',  // 核心内置 JDBC（IvorySQL 兼容 PG 协议）
        'pg':              'postgresql',  // PostgreSQL 标准 JDBC
        'kingbase':        'kingbase',    // KingbaseES 官方 JDBC
        'yashandb':        'yashandb',    // YashanDB 官方 JDBC
        'mysql':           'mysql',       // MySQL Connector/J
        'mariadb':         'mariadb',     // MariaDB Connector/J
        'tidb':            'mysql',       // TiDB 兼容 MySQL 协议，复用 MySQL 驱动
        'oceanbase':       'oceanbase',   // OceanBase 官方 JDBC
        'vastbase':        'vastbase'     // Vastbase G100 基于 openGauss 内核，复用 openGauss JDBC
      };
      var _JDBC_TYPES = Object.keys(_JDBC_CATALOG);     // 所有走 JDBC 的 plugin/核心 db_type
      function isJdbcType(dbType) {                     // 统一判定入口（取代 4 处硬编码 indexOf/||）
        return _JDBC_TYPES.indexOf(dbType) >= 0;
      }
      function jdbcCatalogOf(dbType) {                  // 分派令牌 → 驱动管理 catalog key
        return _JDBC_CATALOG[dbType] || null;
      }
      async function _loadDriverVersions(dbType, selectedVersion, selectId) {
        var sel = document.getElementById(selectId || 'ds-driver-version');
        if (!sel) return;
        // 保留当前选择（编辑回填时由 selectedVersion 覆盖）
        var _cur = selectedVersion !== undefined ? selectedVersion : sel.value;
        sel.innerHTML = '<option value="">默认（激活版本）</option>';
        // 请求序号：新建巡检「切换类型」与「选择数据源」会并发触发两次加载，
        // 若不做竞态防护，先发的响应晚到会把选项追加到后清空的下拉框 → 重复项。
        var _reqId = (sel._reqSeq = (sel._reqSeq || 0) + 1);
        var catalogKey = _JDBC_CATALOG[dbType] || dbType;
        try {
          const r = await fetch('/api/drivers/list?db_type=' + encodeURIComponent(catalogKey));
          const d = await r.json();
          if (sel._reqSeq !== _reqId) return;  // 已有更新的请求，丢弃过期响应
          if (d.ok && d.drivers) {
            // 同版本可能登记多条（如 HighGo 专用 jar 与 PG 通用 jar 版本号相同），
            // 下拉框语义是「选版本」→ 按 version 去重；list 已按 is_active 排序，
            // 先到先得即保留激活版本。
            var _seenVersions = {};
            d.drivers.forEach(function(drv) {
              var _v = drv.version || '';
              if (!_v || _seenVersions[_v]) return;
              _seenVersions[_v] = true;
              var opt = document.createElement('option');
              opt.value = drv.version;
              var _mark = drv.is_active ? ' ✓激活' : '';
              opt.textContent = (drv.version || drv.jar_filename) + (_mark) + (drv.driver_class ? (' · ' + drv.driver_class) : '');
              sel.appendChild(opt);
            });
          }
        } catch (e) { /* 忽略：驱动管理无数据时不阻塞表单 */ }
        if (_cur && sel._reqSeq === _reqId) sel.value = _cur;
      }

      function toggleDsSsh() {
        var s = document.getElementById('ds-ssh-section');
        var t = document.getElementById('ds-ssh-toggle');
        var isVisible = s && s.style.display !== 'none';
        s.style.display = isVisible ? 'none' : '';
        t.className = 'toggle' + (isVisible ? '' : ' on');
      }
      function toggleDsSshTunnel() {
        var t = document.getElementById('ds-ssh-tunnel-toggle');
        if (!t) return;
        var on = t.classList.contains('on');
        t.className = 'toggle' + (on ? '' : ' on');
      }
      function onDsSshAuthChange() {
        const auth = document.getElementById('ds-ssh-auth').value;
        document.getElementById('ds-ssh-password-wrap').style.display = auth === 'password' ? '' : 'none';
        document.getElementById('ds-ssh-key-wrap').style.display = auth === 'key' ? '' : 'none';
      }

      async function testDsConnInModal() {
        const msgEl = document.getElementById('ds-save-msg');
        const dbType = document.getElementById('ds-db-type').value;
        const host = document.getElementById('ds-host').value.trim();
        let port = parseInt(document.getElementById('ds-port').value) || _editDsPort || 3306;
        let password = document.getElementById('ds-password').value;
        // 编辑时密码留空则使用缓存的解密密码
        if (!password) password = _editDsPassword;
        const user = document.getElementById('ds-user').value.trim();
        const svcName = document.getElementById('ds-service-name')?.value || '';
        let dbName = (document.getElementById('ds-database')?.value || '').trim();
        if (!dbName && (dbType === 'pg' || dbType === 'ivorysql' || dbType === 'uxdb' || dbType === 'vastbase')) dbName = (dbType === 'uxdb' ? 'uxdb' : (dbType === 'ivorysql' ? 'ivorysql' : (dbType === 'vastbase' ? 'vastbase' : 'postgres')));
        if (!dbName && dbType === 'kingbase') dbName = 'kingbase';
        if (!dbName && dbType === 'gbase') dbName = 'sysmaster';
        if (!dbName && dbType === 'oceanbase') dbName = 'oceanbase';
        if (!dbName && dbType === 'mongodb') dbName = 'admin';
        if (!dbName && dbType === 'clickhouse') dbName = 'default';
        const tenant = (document.getElementById('ds-tenant')?.value || '').trim();
        const sysdba = document.getElementById('ds-sysdba')?.checked || false;
        const useSid = document.getElementById('ds-use-sid')?.checked || false;
        const encrypt = document.getElementById('ds-encrypt')?.checked || false;
        const trustServerCertificate = document.getElementById('ds-trust-server-cert')?.checked || false;
        const gbaseServer = document.getElementById('ds-gbase-server')?.value.trim() || '';
        const jdbcUrl = (document.getElementById('ds-jdbc-url')?.value || '').trim();
        // sqlserver_jdbc 类型连接模式缺省必须为 'jdbc'，否则静默变 'odbc' 走 pyodbc 报 ODBC 错误
        const connectionMode = document.getElementById('ds-connection-mode')?.value || (dbType === 'sqlserver_jdbc' ? 'jdbc' : 'odbc');
        const mongoConnectMode = document.getElementById('ds-connect-mode')?.value || 'standard';
        const mongoAuthSource = document.getElementById('ds-auth-source')?.value.trim() || 'admin';
        const mongoAuthMechanism = document.getElementById('ds-auth-mechanism')?.value.trim() || '';
        const mongoReplicaSet = document.getElementById('ds-replica-set')?.value.trim() || '';
        const mongoTls = document.getElementById('ds-tls')?.checked || false;
        const mongoTlsCaFile = document.getElementById('ds-tls-ca-file')?.value.trim() || '';
        const mongoTlsCertKeyFile = document.getElementById('ds-tls-cert-key-file')?.value.trim() || '';
        const mongoTlsAllowInvalid = document.getElementById('ds-tls-allow-invalid')?.checked || false;
        const redisSeedNodes = document.getElementById('ds-redis-seed-nodes')?.value.trim() || '';
        const driverVersion = document.getElementById('ds-driver-version')?.value || '';
        const sshHost = document.getElementById('ds-ssh-host')?.value || '';
        const sshPort = document.getElementById('ds-ssh-port')?.value || 22;
        const sshUser = document.getElementById('ds-ssh-user')?.value || '';
        let sshPass = document.getElementById('ds-ssh-password')?.value || '';
        if (!sshPass) sshPass = _editSshPassword;
        const sshKeyFile = document.getElementById('ds-ssh-key')?.value.trim() || '';
        const sshKeyPassword = document.getElementById('ds-ssh-key-password')?.value.trim() || '';
        const sshTunnel = document.getElementById('ds-ssh-tunnel-toggle')?.classList.contains('on') ? 1 : 0;
        if (!host) { msgEl.style.color = 'var(--danger)'; msgEl.textContent = '❌ 请输入主机地址'; return; }
        // Redis 传统模式无用户名，仅 ACL 场景需要，允许留空
        if (!user && dbType !== 'redis' && dbType !== 'redis-cluster') { msgEl.style.color = 'var(--danger)'; msgEl.textContent = '❌ 请输入用户名'; return; }
        msgEl.style.color = 'var(--text-muted)';
        msgEl.textContent = '⏳ 测试连接中...';
        try {
          const res = await fetch('/api/pro/datasources/test-connection', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ db_type: dbType, host, port: parseInt(port), user, password, service_name: svcName, database: dbName, tenant: tenant, sysdba, use_sid: useSid, jdbc_url: jdbcUrl, connection_mode: connectionMode, encrypt, trust_server_certificate: trustServerCertificate, gbase_server_name: gbaseServer, ssh_host: sshHost, ssh_port: parseInt(sshPort), ssh_user: sshUser, ssh_password: sshPass, ssh_key_file: sshKeyFile, ssh_key_password: sshKeyPassword, ssh_tunnel: sshTunnel, connect_mode: mongoConnectMode, auth_source: mongoAuthSource, auth_mechanism: mongoAuthMechanism, replica_set: mongoReplicaSet, tls: mongoTls, tls_ca_file: mongoTlsCaFile, tls_cert_key_file: mongoTlsCertKeyFile, tls_allow_invalid_certs: mongoTlsAllowInvalid, seed_nodes: redisSeedNodes, driver_version: driverVersion })
          });
          const data = await res.json();
          msgEl.style.color = data.ok ? 'var(--success)' : 'var(--danger)';
          msgEl.textContent = (data.ok ? '✅ ' : '❌ ') + (data.msg || data.message || data.error || (data.ok ? '连接成功' : '连接失败'));
        } catch(e) {
          msgEl.style.color = 'var(--danger)';
          msgEl.textContent = '❌ ' + e.message;
        }
      }

      async function saveDatasource() {
        const msgEl = document.getElementById('ds-save-msg');
        const editId = _editingDatasourceId || document.getElementById('ds-edit-id')?.value || '';
        const payload = {
          db_type: document.getElementById('ds-db-type').value,
          name: document.getElementById('ds-label').value.trim(),
          host: document.getElementById('ds-host').value.trim(),
          port: parseInt(document.getElementById('ds-port').value) || 3306,
          user: document.getElementById('ds-user').value.trim(),
          password: document.getElementById('ds-password').value || undefined,
          group: document.getElementById('ds-group').value.trim() || 'development',
        };
        const sshOn = document.getElementById('ds-ssh-section')?.style.display !== 'none';
        payload.ssh_enabled = sshOn ? 1 : 0;
        // 输入框只有占位文案「与数据库主机相同」；留空即按该语义落库，
        // 否则 ssh_enabled=1 + ssh_host='' 会被宿主采集判成“未配置 SSH”。
        payload.ssh_host = sshOn ? (document.getElementById('ds-ssh-host').value.trim() || payload.host) : '';
        payload.ssh_port = sshOn ? (parseInt(document.getElementById('ds-ssh-port').value) || 22) : 22;
        payload.ssh_user = sshOn ? document.getElementById('ds-ssh-user').value.trim() : '';
        payload.ssh_password = sshOn ? (document.getElementById('ds-ssh-password').value || undefined) : '';
        payload.ssh_key_file = sshOn ? document.getElementById('ds-ssh-key').value.trim() : '';
        payload.ssh_key_password = sshOn ? document.getElementById('ds-ssh-key-password').value.trim() : '';
        // 数据库是否经 SSH 隧道连接（与「仅采集服务器信息」解耦，需显式开启）
        payload.ssh_tunnel = document.getElementById('ds-ssh-tunnel-toggle')?.classList.contains('on') ? 1 : 0;
        // 宿主采集 OS 分流 + Windows 服务名单（留空即自动识别数据库服务）
        payload.host_os = document.getElementById('ds-host-os')?.value || 'auto';
        payload.monitor_services = document.getElementById('ds-monitor-services')?.value.trim() || '';
        if (payload.db_type === 'pg' || payload.db_type === 'ivorysql' || payload.db_type === 'kingbase' || payload.db_type === 'mysql' || payload.db_type === 'mariadb' || payload.db_type === 'tidb' || payload.db_type === 'tdsqlc_mysql') payload.database = document.getElementById('ds-database').value.trim();
        if (payload.db_type === 'oracle' || payload.db_type === 'oracle_jdbc') {
          payload.service_name = document.getElementById('ds-service-name').value.trim();
          payload.sysdba = document.getElementById('ds-sysdba').checked;
          payload.use_sid = document.getElementById('ds-use-sid').checked;
          const jdbcUrl = document.getElementById('ds-jdbc-url')?.value.trim();
          if (jdbcUrl) payload.jdbc_url = jdbcUrl;
        }
        if (payload.db_type === 'sqlserver_jdbc') {
          // sqlserver_jdbc 类型连接模式缺省必须为 'jdbc'，否则静默变 'odbc' 走 pyodbc 报 ODBC 错误
          const cm = document.getElementById('ds-connection-mode')?.value || (payload.db_type === 'sqlserver_jdbc' ? 'jdbc' : 'odbc');
          payload.connection_mode = cm;
          payload.encrypt = document.getElementById('ds-encrypt')?.checked ? 1 : 0;
          payload.trust_server_certificate = document.getElementById('ds-trust-server-cert')?.checked ? 1 : 0;
        }
        // JDBC 驱动版本（驱动管理登记；空=用激活版本）。isJdbcType() 含
        // 6 个 JDBC 插件 + 核心内置 dm/gbase，避免硬编码 chain 漏类型
        if (isJdbcType(payload.db_type)) {
          const dv = document.getElementById('ds-driver-version')?.value || '';
          if (dv) payload.driver_version = dv;
        }
        if (payload.db_type === 'gbase') {
          payload.gbase_server_name = document.getElementById('ds-gbase-server').value.trim();
          payload.database = document.getElementById('ds-database').value.trim();
        }
        if (payload.db_type === 'db2') {
          const db2Db = document.getElementById('ds-database')?.value.trim();
          if (db2Db) payload.database = db2Db;
          const jdbcUrl = document.getElementById('ds-jdbc-url')?.value.trim();
          if (jdbcUrl) payload.jdbc_url = jdbcUrl;
        }
        if (payload.db_type === 'oceanbase') {
          payload.database = document.getElementById('ds-database').value.trim();
          payload.tenant = document.getElementById('ds-tenant').value.trim();
        }
        if (payload.db_type === 'mongodb') {
          payload.database = document.getElementById('ds-database').value.trim() || 'admin';
          payload.connect_mode = document.getElementById('ds-connect-mode')?.value || 'standard';
          payload.auth_source = document.getElementById('ds-auth-source')?.value.trim() || 'admin';
          payload.auth_mechanism = document.getElementById('ds-auth-mechanism')?.value.trim() || '';
          payload.replica_set = document.getElementById('ds-replica-set')?.value.trim() || '';
          payload.tls = document.getElementById('ds-tls')?.checked ? 1 : 0;
          payload.tls_ca_file = document.getElementById('ds-tls-ca-file')?.value.trim() || '';
          payload.tls_cert_key_file = document.getElementById('ds-tls-cert-key-file')?.value.trim() || '';
          payload.tls_allow_invalid_certs = document.getElementById('ds-tls-allow-invalid')?.checked ? 1 : 0;
        }
        if (payload.db_type === 'redis-cluster') {
          payload.seed_nodes = document.getElementById('ds-redis-seed-nodes')?.value.trim() || '';
        }
        if (payload.db_type === 'clickhouse') {
          payload.database = document.getElementById('ds-database').value.trim() || 'default';
        }
        var _skipUser = (payload.db_type === 'redis' || payload.db_type === 'redis-cluster');
        if (!payload.name || !payload.host || (!_skipUser && !payload.user)) {
          msgEl.style.color = 'var(--danger)';
          msgEl.textContent = i18n('webui.pro_ds_required_hint');
          return;
        }
        msgEl.style.color = 'var(--text-muted)';
        msgEl.textContent = '保存中...';
        try {
          const url = editId ? '/api/pro/datasources/' + editId : '/api/pro/datasources';
          const method = editId ? 'PUT' : 'POST';
          const res = await fetch(url, {
            method: method, headers: {'Content-Type':'application/json'},
            body: JSON.stringify(payload)
          });
          const data = await res.json();
          if (data.ok) {
            msgEl.style.color = 'var(--accent)';
            msgEl.textContent = '✅ ' + (editId ? i18n('webui.ds_update_success') + '！' : i18n('webui.ds_save_success') + '！');
            setTimeout(() => {
              document.getElementById('datasource-modal-backdrop')?.remove();
              loadDataSources();
            }, 800);
          } else {
            msgEl.style.color = 'var(--danger)';
            msgEl.textContent = '❌ ' + (data.error || i18n('webui.ds_save_fail'));
          }
        } catch(e) {
          msgEl.style.color = 'var(--danger)';
          msgEl.textContent = '❌ ' + e.message;
        }
      }

      async function editDatasource(id) {
        try {
          const res = await fetch('/api/pro/datasources/' + id + '/decrypt');
          const data = await res.json();
          if (data.ok && data.datasource) {
            const ds = data.datasource;
            // 缓存解密后的密码供测试连接使用
            _editDsPassword = ds.password || '';
            _editDsPort = ds.port;
            _editSshPassword = ds.ssh_password || '';
            _editingDatasourceId = id;  // 编辑态：saveDatasource 据此走 PUT 更新
            // 先获取原始密码用于编辑
            showAddDatasourceModal(ds);
            // 填充表单
            setTimeout(() => {
              document.getElementById('ds-db-type').value = ds.db_type || 'mysql';
              // 先触发类型切换，显示正确的输入框（如数据库名）
              _currentDbType = ds.db_type || 'mysql';
              onDsDbTypeChange();
              document.getElementById('ds-label').value = ds.name || '';
              document.getElementById('ds-host').value = ds.host || '';
              document.getElementById('ds-user').value = ds.user || '';
              // 密码留空，不回显
              document.getElementById('ds-password').placeholder = '（不修改请留空）';
              document.getElementById('ds-password').value = '';
              document.getElementById('ds-group').value = ds.group || 'development';
              // 数据库名回填：按 SHOW_DB_FIELD 通用覆盖（db2/tdsqlc_mysql/插件类型此前漏填）
              if (window.SHOW_DB_FIELD && window.SHOW_DB_FIELD[ds.db_type]) {
                document.getElementById('ds-database').value = ds.database || '';
              }
              if ((ds.db_type === 'pg' || ds.db_type === 'ivorysql') && !ds.database) {
                document.getElementById('ds-database').value = 'postgres';
              }
              if (ds.db_type === 'kingbase' && !ds.database) {
                document.getElementById('ds-database').value = 'kingbase';
              }
              if (ds.db_type === 'gbase') {
                if (!ds.database) document.getElementById('ds-database').value = 'sysmaster';
                document.getElementById('ds-gbase-server').value = ds.gbase_server_name || 'gbase01';
              }
              if (ds.db_type === 'oceanbase') {
                document.getElementById('ds-tenant').value = ds.tenant || '';
              }
              if (ds.db_type === 'oracle' || ds.db_type === 'oracle_jdbc') {
                document.getElementById('ds-service-name').value = ds.service_name || '';
                document.getElementById('ds-sysdba').checked = ds.sysdba === true;
                document.getElementById('ds-use-sid').checked = ds.use_sid === true;
                if (ds.jdbc_url) document.getElementById('ds-jdbc-url').value = ds.jdbc_url;
              }
              if (ds.db_type === 'sqlserver_jdbc') {
                if (ds.connection_mode) document.getElementById('ds-connection-mode').value = ds.connection_mode;
                document.getElementById('ds-encrypt').checked = ds.encrypt === true || ds.encrypt === 1 || ds.encrypt === '1';
                document.getElementById('ds-trust-server-cert').checked = ds.trust_server_certificate !== false && ds.trust_server_certificate !== 0 && ds.trust_server_certificate !== '0';
              }
              if (ds.db_type === 'mongodb') {
                document.getElementById('ds-database').value = ds.database || 'admin';
                document.getElementById('ds-connect-mode').value = ds.connect_mode || 'standard';
                document.getElementById('ds-auth-source').value = ds.auth_source || 'admin';
                document.getElementById('ds-auth-mechanism').value = ds.auth_mechanism || '';
                document.getElementById('ds-replica-set').value = ds.replica_set || '';
                document.getElementById('ds-tls-ca-file').value = ds.tls_ca_file || '';
                document.getElementById('ds-tls-cert-key-file').value = ds.tls_cert_key_file || '';
                document.getElementById('ds-tls').checked = !!ds.tls;
                document.getElementById('ds-tls-allow-invalid').checked = !!ds.tls_allow_invalid_certs;
              }
              if (ds.db_type === 'clickhouse') {
                document.getElementById('ds-database').value = ds.database || 'default';
              }
              // SSH 回填
              if (ds.ssh_enabled || ds.ssh_host) {
                document.getElementById('ds-ssh-section').style.display = '';
                document.getElementById('ds-ssh-toggle').className = 'toggle on';
                document.getElementById('ds-ssh-host').value = ds.ssh_host || '';
                document.getElementById('ds-ssh-port').value = ds.ssh_port || 22;
                document.getElementById('ds-ssh-user').value = ds.ssh_user || '';
                document.getElementById('ds-ssh-password').placeholder = '（不修改请留空）';
                document.getElementById('ds-ssh-password').value = '';
                document.getElementById('ds-ssh-key').value = ds.ssh_key_file || '';
                document.getElementById('ds-ssh-key-password').value = ds.ssh_key_password || '';
                if (ds.ssh_key_file && !ds.ssh_password) {
                  document.getElementById('ds-ssh-auth').value = 'key';
                }
                document.getElementById('ds-ssh-tunnel-toggle').className = ds.ssh_tunnel ? 'toggle on' : 'toggle';
                onDsSshAuthChange();
              }
              // 宿主采集 OS 分流 / Windows 服务名（与 SSH 开关无关，始终回填）
              if (document.getElementById('ds-host-os')) document.getElementById('ds-host-os').value = ds.host_os || 'auto';
              if (document.getElementById('ds-monitor-services')) document.getElementById('ds-monitor-services').value = ds.monitor_services || '';
              // 端口放在 onDsDbTypeChange 之后，避免被默认值覆盖
              document.getElementById('ds-port').value = ds.port ?? 3306;
              // 回填 JDBC 驱动版本（延迟到类型切换拉取列表之后，确保选中项生效）
              if (isJdbcType(ds.db_type)) {
                setTimeout(function(){ _loadDriverVersions(ds.db_type, ds.driver_version || ''); }, 250);
              }
              // 编辑态 id 已存入 _editingDatasourceId（showAddDatasourceModal 新增时清空），
              // 不再用隐藏 input 挂 DOM——旧实现按 style 特征找挂载点，弹窗面板改版后
              // 选择器落空导致 appendChild 抛错、editId 丢失、更新被当成新增（多出一条数据）。
            }, 100);
          } else {
            toastError(i18n('webui.ds_get_info_fail'));
          }
        } catch(e) {
          toastError('加载失败: ' + e.message);
        }
      }

      async function deleteDatasource(id) {
        if (!await toastConfirm(i18n('webui.pro_ds_delete_confirm'))) return;
        try {
          const res = await fetch('/api/pro/datasources/' + id, {method:'DELETE'});
          const data = await res.json();
          if (data.ok) { toastSuccess(i18n('webui.pro_ds_deleted')); loadDataSources(); }
          else { toastError(i18n('webui.pro_ds_delete_fail').replace('{}', data.error || '')); }
        } catch(e) { toastError(e.message); }
      }

      async function testDatasourceConnection(id) {
        try {
          const r = await fetch('/api/pro/datasources/' + id + '/decrypt');
          const d = await r.json();
          if (!d.ok || !d.datasource) { toastError('加载失败'); return; }
          const ds = d.datasource;
          const res = await fetch('/api/pro/datasources/test-connection', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              db_type: ds.db_type, host: ds.host, port: ds.port,
              user: ds.user, password: ds.password,
              service_name: ds.service_name || '',
              database: ds.database || '',
              sysdba: ds.sysdba || false,
              jdbc_url: ds.jdbc_url || '',
              connection_mode: ds.connection_mode || 'jdbc',
              encrypt: ds.encrypt === true || ds.encrypt === 1 || ds.encrypt === '1',
              trust_server_certificate: ds.trust_server_certificate !== false && ds.trust_server_certificate !== 0 && ds.trust_server_certificate !== '0',
              ssh_host: ds.ssh_host || '',
              ssh_port: ds.ssh_port || 22,
              ssh_user: ds.ssh_user || '',
              ssh_password: ds.ssh_password || '',
              ssh_key_file: ds.ssh_key_file || '',
              ssh_key_password: ds.ssh_key_password || '',
              ssh_tunnel: ds.ssh_tunnel || 0,
              driver_version: ds.driver_version || '',
            })
          });
          const data = await res.json();
          if (data.ok) { toastSuccess(data.msg || '连接成功'); }
          else { toastError((data.error || data.message || '连接失败')); }
        } catch(e) { toastError(e.message); }
      }

      // ─── 数据源 JSON 导出/导入（升级迁移） ───────────────
      async function exportDatasourcesJson() {
        const ok = await showConfirmDialog(
          '导出数据源',
          '将导出当前可见的数据源为 JSON 文件（含 SSH/MongoDB/TLS 等全部连接参数与分组）。\n\n' +
          '• 管理员导出将包含明文密码，便于升级后免重录——导出文件务必妥善保管，不要外传；\n' +
          '• 非管理员导出不含密码，导入后需重新录入。');
        if (!ok) return;
        try {
          let resp = await fetch('/api/pro/instances/export-json?with_password=1');
          if (resp.status === 403) {
            resp = await fetch('/api/pro/instances/export-json?with_password=0');
          }
          if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            toastError('导出失败: ' + (err.error || resp.status)); return;
          }
          const blob = await resp.blob();
          const cd = resp.headers.get('Content-Disposition') || '';
          const m = cd.match(/filename="?([^";]+)"?/);
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = (m && m[1]) || ('dbcheck-datasources-' + Date.now() + '.json');
          document.body.appendChild(a); a.click(); a.remove();
          URL.revokeObjectURL(a.href);
          toastSuccess('数据源已导出');
        } catch(e) { toastError('导出失败: ' + e.message); }
      }

      function importDatasourcesJson(btn) {
        const input = document.createElement('input');
        input.type = 'file';
        input.accept = '.json,application/json';
        input.onchange = async () => {
          const file = input.files && input.files[0];
          if (!file) return;
          let payload;
          try { payload = JSON.parse(await file.text()); }
          catch(e) { toastError('JSON 解析失败：' + e.message); return; }
          if (!payload || !Array.isArray(payload.instances) || !payload.instances.length) {
            toastError('文件中没有 instances 数据，请确认是「数据源导出」生成的 JSON 文件'); return;
          }
          const n = payload.instances.length;
          const pwdInfo = payload.with_password
            ? '文件包含明文密码，导入后将按本机密钥重新加密存储。'
            : '文件不含密码，导入后需到各数据源重新录入密码。';
          const ok = await showConfirmDialog(
            '导入数据源',
            '文件中共 ' + n + ' 个数据源' + (Array.isArray(payload.groups) && payload.groups.length ? '、' + payload.groups.length + ' 个分组' : '') + '。\n\n' +
            '导入规则：与现有数据源 ID 相同的将覆盖更新（以文件为准），其余作为新增。\n' + pwdInfo);
          if (!ok) return;
          if (btn) { btn.disabled = true; btn.dataset.oldText = btn.textContent; btn.textContent = '⤒ 导入中…'; }
          try {
            const res = await fetch('/api/pro/instances/import-json', {
              method: 'POST', headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({ payload: payload })
            });
            const d = await res.json();
            if (!res.ok || d.ok === false && !d.added && !d.updated) {
              toastError('导入失败: ' + (d.error || d.message || res.status)); return;
            }
            let msg = '导入完成：' + (d.message || '');
            if (d.errors && d.errors.length) msg += '\n' + d.errors.slice(0, 5).join('\n');
            if (d.failed) { toastError(msg); } else { toastSuccess(msg); }
            loadDataSources(currentGroupFilter);
          } catch(e) { toastError('导入失败: ' + e.message); }
          finally {
            if (btn) { btn.disabled = false; btn.textContent = btn.dataset.oldText || '⤒ 导入'; }
          }
        };
        input.click();
      }

      // ─── Rules Page ─────────────────────────────
      
      async function loadRules() {
        try {
          const dbType = document.getElementById('rules-db-type')?.value || '';
          const url = '/api/pro/rules' + (dbType ? '?db_type=' + encodeURIComponent(dbType) : '');
          const res = await fetch(url);
          const data = await res.json();
          const listEl = document.getElementById('rules-list');
          const countEl = document.getElementById('rules-count');
          if (data.ok && data.rules) {
            countEl.textContent = data.rules.length;
            listEl.innerHTML = '<div style="display:flex;flex-direction:column;gap:8px">' +
              data.rules.map(r => {
                const isDisabled = !r.enabled;
                const statusColor = isDisabled ? 'var(--danger)' : 'var(--accent)';
                const statusText = isDisabled ? (i18n('webui.rules_disabled') || '已禁用') : (i18n('webui.rules_enabled') || '启用');
                return '<div style="padding:12px 16px;background:var(--surface2);border:1px solid var(--border);border-radius:8px;display:flex;align-items:center;gap:12px;flex-wrap:wrap">' +
                  '<div style="font-size:12px;color:' + statusColor + ';min-width:50px">' + statusText + '</div>' +
                  '<div style="flex:1">' +
                    '<div style="font-weight:600;font-size:13px">' + escHtml(r.id) + '</div>' +
                    '<div style="font-size:11px;color:var(--text-muted);margin-top:2px;max-width:500px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + escHtml(r.condition || '') + '</div>' +
                  '</div>' +
                  '<button class="btn btn-ghost" style="font-size:12px;padding:4px 10px" onclick="toggleRule(\'' + r.id + '\')">' + (isDisabled ? i18n('webui.rules_enable_btn') : i18n('webui.rules_disable_btn')) + '</button>' +
                '</div>';
              }).join('') + '</div>';
          } else {
            countEl.textContent = '0';
            listEl.innerHTML = '<div style="text-align:center;padding:40px;color:var(--text-muted)">' + (i18n('webui.rules_empty') || '暂无自定义规则') + '</div>';
          }
        } catch(e) { console.error('loadRules failed', e); }
      }

      async function toggleRule(ruleId) {
        try {
          const res = await fetch('/api/pro/rules/' + encodeURIComponent(ruleId) + '/toggle', {
            method:'POST',
            headers: {'Content-Type':'application/json'},
            body: '{}'
          });
          const data = await res.json();
          if (data.ok) { toastSuccess(i18n('webui.rules_status_updated')); loadRules(); }
          else { toastError(i18n('webui.ds_operation_fail').replace('{}', data.error || '')); }
        } catch(e) { toastError(e.message); }
      }
      

