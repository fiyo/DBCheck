/* SPDX-License-Identifier: Apache-2.0
 * Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
 *
 * 反向代理子路径（context path）前端引导脚本。
 * 由各模板在 <head> 最前面引入；window.__CTX__ 由后端 context_processor 注入。
 *
 * 设计要点：
 *   1) ctx 为空（直连部署）时立即返回，不 patch 任何原生函数，零回归。
 *   2) ctx 非空时统一给「根相对路径」加前缀，不逐个改业务代码里数百处硬编码。
 *   3) 拦截层：fetch / EventSource / XMLHttpRequest.open / window.open / io()。
 *   4) DOM 层：静态属性在 DOMContentLoaded 扫描；动态插入节点用 MutationObserver。
 *   5) 只处理以 '/' 开头且尚未带 ctx 前缀的 URL，以及 '/socket.io'，避免重复叠加。
 */
(function () {
  'use strict';

  var CTX = window.__CTX__ || '';

  // 恒等函数：ctx 为空时也要定义，供模板里 window.__ctxUrl(...) 显式调用不报错。
  window.__ctxUrl = function (u) { return u; };

  // 直连部署：除恒等函数外完全不介入，保证与历史行为一致。
  if (!CTX || CTX === '/') return;
  if (CTX.charAt(0) !== '/') CTX = '/' + CTX;
  CTX = CTX.replace(/\/+$/, '');

  // 统一前缀函数： exposures 供业务代码显式调用（如 location.href 赋值）。
  function withCtx(u) {
    if (typeof u !== 'string' || !u) return u;
    // 只处理根相对路径；完整 URL / 协议相对 / data: / blob: 一律不动。
    if (u.charAt(0) !== '/') return u;
    if (u.indexOf(CTX + '/') === 0 || u === CTX) return u;
    return CTX + u;
  }
  window.__ctxUrl = withCtx;
  window.__CTX_READY__ = true;
  window.__CTX_VALUE__ = CTX;

  // ── 拦截层 ──────────────────────────────────────────────────────────
  // fetch(url, opts)
  if (typeof window.fetch === 'function') {
    var _fetch = window.fetch;
    window.fetch = function (input, init) {
      if (typeof input === 'string') input = withCtx(input);
      else if (input && typeof input.url === 'string') {
        // Request 对象：clone 成同语义的新 Request（保留 method/headers/body 需重建，
        // 业务代码几乎不传 Request，这里仅覆盖只读场景）。
        try { input = new Request(withCtx(input.url), input); } catch (e) {}
      }
      return _fetch.call(this, input, init);
    };
  }

  // EventSource(url)
  if (typeof window.EventSource === 'function') {
    var _ES = window.EventSource;
    window.EventSource = function (url, cfg) {
      return new _ES(withCtx(url), cfg);
    };
    window.EventSource.prototype = _ES.prototype;
  }

  // XMLHttpRequest.open(method, url, ...)
  if (typeof window.XMLHttpRequest === 'function') {
    var _open = window.XMLHttpRequest.prototype.open;
    window.XMLHttpRequest.prototype.open = function (method, url) {
      arguments[1] = withCtx(url);
      return _open.apply(this, arguments);
    };
  }

  // window.open(url, name, specs)
  if (typeof window.open === 'function') {
    var _wo = window.open;
    window.open = function (url) {
      arguments[0] = withCtx(url);
      return _wo.apply(this, arguments);
    };
  }

  // io() / io(url, opts) —— socket.io 客户端在 boot 之后加载，用 Object.defineProperty
  // 延迟包裹：第一次赋值 socket.io 全局 io 时替换成带 path 的版本。
  (function patchIo() {
    var realIo = window.io;
    if (typeof realIo === 'function') {
      wrapIo();
    } else {
      var val;
      try {
        Object.defineProperty(window, 'io', {
          configurable: true,
          get: function () { return val; },
          set: function (fn) {
            if (typeof fn === 'function') {
              val = wrap(fn);
            } else {
              val = fn;
            }
          }
        });
      } catch (e) {
        // 某些环境不允许重定义 window.io，退化为轮询一次。
        var n = 0;
        var t = setInterval(function () {
          if (typeof window.io === 'function' && !window.io.__ctxPatched) {
            window.io = wrap(window.io);
          }
          if (++n > 200) clearInterval(t);
        }, 50);
      }
    }

    function wrap(fn) {
      var w = function (url, opts) {
        opts = opts || {};
        opts.path = withCtx('/socket.io');
        if (url === undefined) return fn(opts);
        return fn(withCtx(url), opts);
      };
      w.__ctxPatched = true;
      w.prototype = fn.prototype;
      // 保留 io.connect / io.Manager 等静态成员。
      for (var k in fn) { try { w[k] = fn[k]; } catch (e2) {} }
      return w;
    }
    function wrapIo() {
      if (realIo && !realIo.__ctxPatched) window.io = wrap(realIo);
    }
  })();

  // ── DOM 层 ──────────────────────────────────────────────────────────
  var ATTRS = ['src', 'href', 'action', 'data-src', 'poster'];
  function fixAttrs(root) {
    if (!root || !root.querySelectorAll) return;
    var nodes = [root];
    var found = root.querySelectorAll('[src],[href],[action],[data-src],[poster]');
    for (var i = 0; i < found.length; i++) nodes.push(found[i]);
    for (var j = 0; j < nodes.length; j++) {
      var el = nodes[j];
      if (!el || !el.getAttribute) continue;
      for (var a = 0; a < ATTRS.length; a++) {
        var v = el.getAttribute(ATTRS[a]);
        if (v && v.charAt(0) === '/') {
          var nv = withCtx(v);
          if (nv !== v) el.setAttribute(ATTRS[a], nv);
        }
      }
    }
  }

  function startDomWatch() {
    fixAttrs(document.documentElement);
    if (typeof MutationObserver === 'undefined') return;
    var mo = new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var added = records[i].addedNodes;
        for (var j = 0; j < added.length; j++) {
          if (added[j].nodeType === 1) fixAttrs(added[j]);
        }
      }
    });
    mo.observe(document.documentElement, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startDomWatch);
  } else {
    startDomWatch();
  }
})();
