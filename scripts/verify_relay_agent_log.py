# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""验证 relay-agent 后台线程日志不污染巡检日志 / 控制台。

回归场景：
  订阅开启后，relay-agent 在进程内后台线程重连失败（如裸 IP + 自签证书的
  CERTIFICATE_VERIFY_FAILED）。任何 ``print`` 都会与巡检任务输出交错，
  混进巡检日志面板。本脚本验证：

  1. ``_log()`` 不写 stdout / stderr；
  2. 日志仍进入 loghub 的 ``monitor`` 分类，保留排障能力；
  3. root 控制台 handler 已挂 MonitorConsoleFilter；
  4. TLS 仅裸 IP 端点放宽证书校验，域名保持严格，且严格模式可强制开启。

纯标准库实现，无 Flask 依赖，可直接 ``python scripts/verify_relay_agent_log.py``。
"""
import io
import logging
import os
import ssl
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modules.loghub import MonitorConsoleFilter, init_loghub, query_logs
from modules.user_management import relay_agent as ra

_PASS = 0
_FAIL = 0


def check(name, cond):
    global _PASS, _FAIL
    if cond:
        _PASS += 1
        print('PASS ' + name)
    else:
        _FAIL += 1
        print('FAIL ' + name)


def main():
    # 模拟 Web 启动时的共享控制台 handler，确保过滤是在真实环境下生效。
    console = logging.StreamHandler(sys.stdout)
    logging.getLogger().addHandler(console)
    init_loghub()

    # ── 1/2) 日志隔离 + 仍进 monitor 分类 ──
    marker = 'VERIFY_RELAY_LOG_' + os.urandom(4).hex()
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        ra._log(marker)
        ra._log(marker + '_WARN', logging.WARNING)
    check('_log 不写 stdout', marker not in out.getvalue())
    check('_log 不写 stderr', marker not in err.getvalue())

    items = query_logs(categories=['monitor'], search=marker, limit=20)
    check('日志进入 monitor 分类',
          len(items) >= 2 and all(x['category'] == 'monitor' for x in items))
    check('logger 名为 dbcheck.monitor.relay_agent',
          bool(items) and all(x['logger'] == 'dbcheck.monitor.relay_agent' for x in items))

    # ── 3) 控制台过滤器 ──
    stream_handlers = [h for h in logging.getLogger().handlers
                       if isinstance(h, logging.StreamHandler)]
    check('root 控制台 handler 均挂 MonitorConsoleFilter',
          bool(stream_handlers) and all(
              any(isinstance(f, MonitorConsoleFilter) for f in h.filters)
              for h in stream_handlers))

    # ── 4) SSL 仅裸 IP 放宽 ──
    check('裸 IP 中继放宽证书校验',
          ra._ssl_context('https://123.249.38.153/relay').verify_mode == ssl.CERT_NONE)
    check('域名中继保持严格校验',
          ra._ssl_context('https://relay.raccoonx.cn/relay').verify_mode == ssl.CERT_REQUIRED)
    check('WS 裸 IP 端点识别', ra._is_ip_endpoint('123.249.38.153'))
    check('IPv6 裸 IP 端点识别', ra._is_ip_endpoint('https://[::1]/relay'))
    check('域名不误判为裸 IP',
          not ra._is_ip_endpoint('https://123.249.38.153.example.com/relay'))

    # ── 5) 严格模式可强制恢复 ──
    os.environ['RACCOONX_RELAY_STRICT_TLS'] = '1'
    try:
        check('STRICT_TLS 强制严格校验',
              ra._ssl_context('https://123.249.38.153/relay').verify_mode == ssl.CERT_REQUIRED)
    finally:
        os.environ.pop('RACCOONX_RELAY_STRICT_TLS', None)

    print('--- verify relay agent log ---')
    print('%d PASS, %d FAIL' % (_PASS, _FAIL))
    return 1 if _FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
