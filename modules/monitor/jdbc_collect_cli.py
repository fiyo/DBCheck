# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
modules/monitor/jdbc_collect_cli.py — 监控大屏 JDBC 批量采集子进程

作用：
  在**未被 gevent monkey-patch** 的干净子进程里，对 gbase / db2 / clickhouse
  等「无 python 原生驱动、必须走 JDBC」的数据库类型，一次连接执行本轮全部
  采集 SQL（连接会话 / 慢查询 / 性能计数 / 容量 Top），结果以 JSON 打印到
  stdout 后退出。

  主进程（web_ui / monitor engine / screen_collector 所在、gevent 已 patch 的
  进程）的 MonitorEngine._jdbc_run_batch 通过 subprocess 调用本 CLI，从而：
    - 绝不在主进程内 startJVM（否则 JPype/JVM 与 gevent hub 死锁 → 整个界面卡死）；
    - 每轮每实例只冷启动一次 JVM，全部 SQL 共享一次连接，摊薄开销。

  与 modules/jdbc_test_cli.py / jdbc_metrics_cli.py 同源设计：
  输入经 stdin 传入单个 JSON 对象，结果取 stdout 的「最后一个以 { 开头的行」。

入参 JSON 结构::

    {
      "db_type": "gbase" | "db2" | "clickhouse" | "oracle_jdbc" | ...,
      "host": "...", "port": 1521, "user": "...", "password": "***",
      "database": "...", "jdbc_url": "", "ssl": false,
      "service_name": "...", "sid": "...", "use_sid": false, "sysdba": false,
      "driver_version": "", "gbase_server_name": "gbase01",
      "queries": ["SELECT ...", "SELECT ..."]   # 有序，结果按 q0/q1/... 回填
    }

    Oracle（oracle_jdbc）必须透传 service_name / sid / use_sid / sysdba：
    缺 service_name 时 build_jdbc_url 会回落到 database 字段（监控路径把真实
    服务名放在此处），再回落硬编码默认 ORCLCDB；use_sid=True 走旧格式
    @host:port:SID，SID 优先取 sid 字段、再回落 service_name。sys 用户需
    sysdba=true 触发 internal_logon=sysdba（经统一层 Properties 透传），
    否则 ORA-28009。

出参 JSON 结构（qN 与 queries 下标一一对应）::

    {"q0": {"rows": [{...}], "error": null},
     "q1": {"rows": [], "error": "SQL失败...", "stage": "query"}}
    {"fatal": "连接失败原因"}        # 子进程级异常

``stage``：'connect' = 建连/SSH 隧道失败（实例真不可达，大屏判 down）；
'query' = 已建连仅本条 SQL 失败（权限/对象/版本差异，大屏只标采集不完整）。
成功项不带 stage。
"""

import sys
import os
import json
import re


def _ensure_project_root_on_path():
    """开发态直接执行本文件时确保项目根目录在 sys.path 上。

    冻结态由 PyInstaller 处理导入，无需干预。
    """
    if getattr(sys, 'frozen', False):
        return
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)


# 必须在任何 modules.* 导入之前调用（sys.path 自举无法依赖尚未加载的模块）
_ensure_project_root_on_path()

from modules.jdbc_connector import open_jdbc_connection


def _rewrite_jdbc_url_for_tunnel(url, host, port):
    """SSH 隧道下把自定义 JDBC URL 的主机/端口改写为本地转发端点。

    ``build_jdbc_url`` 对非空 ``jdbc_url`` 原样透传（jdbc_connector.py:378），
    若不改写，URL 里写死的原地址会让 JDBC 驱动绕过隧道直连，表现为「测试
    连接正常、监控采集却连不上」。仅接受明确单主机 URL；多主机 / 故障转移
    格式无法用单条隧道表达，直接抛清晰错误，绝不静默降级。
    """
    u = str(url).strip()

    # Oracle TNS 描述符：(DESCRIPTION=(HOST=...)(PORT=...)(CONNECT_DATA=...))
    if '(description' in u.lower():
        hosts = re.findall(r'\(HOST\s*=\s*([^)\s]+)\)', u, re.I)
        if len({h.lower() for h in hosts}) > 1:
            raise RuntimeError(
                '自定义 JDBC URL 含多个 HOST（多主机/故障转移），无法经单条 '
                'SSH 隧道转发；请改用 host/port 字段或单主机 URL。')
        u = re.sub(r'\(HOST\s*=\s*[^)\s]+\)', '(HOST=%s)' % host, u, flags=re.I)
        u = re.sub(r'\(PORT\s*=\s*\d+\)', '(PORT=%s)' % port, u, flags=re.I)
        return u

    # 常规写法：//host:port/... 、@host:port:SID
    m = re.search(r'(?://|@)(?P<h>\[[^\]]+\]|[^:;/@,\s]+):(?P<pt>\d+)', u)
    if not m:
        raise RuntimeError(
            '自定义 JDBC URL 未能识别主机端口，无法经 SSH 隧道转发：%s'
            % u[:120])
    tail = u[m.end():]
    # 多主机/故障转移：地址段里出现逗号（如 mysql://h1:3306,h2:3306/db）
    if ',' in tail.split(';')[0].split('/')[0]:
        raise RuntimeError(
            '自定义 JDBC URL 含多主机地址，无法经单条 SSH 隧道转发；'
            '请改用 host/port 字段或单主机 URL。')
    return (u[:m.start('h')] + host + u[m.end('h'):m.start('pt')]
            + str(port) + u[m.end('pt'):])


def _cell(v):
    """驱动返回值 → JSON 可序列化的 python 原生值。

    jaydebeapi 已把绝大多数 JDBC 类型转成 python 原生值；残余的 JPype
    包装对象（java.lang.String 等）统一转 str，其余不可序列化值置 None。
    """
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    try:
        return str(v)
    except Exception:
        return None


def _collect(payload):
    """执行批量采集，返回 {qN: {'rows': [...], 'error': str|None}}。"""
    db_type = str(payload.get('db_type') or '').lower()
    queries = payload.get('queries') or []
    out = {}

    # ── SSH 隧道（数据库经隧道连接）──
    # 子进程非 gevent 环境，paramiko 安全。仅在显式开启 ssh_tunnel 且配了 ssh_host
    # 时建隧道，并把 host/port 改写为隧道本地端点（127.0.0.1:local_port），JDBC 驱动
    # 直连本地端点即可透明穿透；不把 ssh_info 透传给 open_jdbc_connection，避免与
    # 上层（如 BaseInspectionEngine）已建隧道形成嵌套双重隧道。
    _tunnel = None
    _host = payload.get('host')
    _port = int(payload.get('port') or 0)
    _ssh_info = {
        'ssh_tunnel': payload.get('ssh_tunnel'),
        'ssh_host':   payload.get('ssh_host') or '',
        'ssh_port':   int(payload.get('ssh_port') or 22),
        'ssh_user':   payload.get('ssh_user') or '',
        'ssh_password': payload.get('ssh_password') or '',
        'ssh_key_file':  payload.get('ssh_key_file') or '',
        'ssh_key_password': payload.get('ssh_key_password') or '',
    }
    try:
        from modules.ssh.tunnel_helper import (
            should_use_db_tunnel, build_db_ssh_tunnel)
        if should_use_db_tunnel(_ssh_info, db_host=_host):
            _tunnel, _host, _port = build_db_ssh_tunnel(_ssh_info, _host, _port)
    except Exception as _te:
        _err = 'SSH 隧道建立失败：%s' % str(_te)[:300]
        return {'q%d' % i: {'rows': [], 'error': _err, 'stage': 'connect'}
                for i in range(len(queries))}

    # 自定义 JDBC URL 若写死原 host，隧道下必须改成本地转发端点；改写失败
    # （多主机/无法识别）按 connect 阶段返回清晰错误，并立即关掉刚建的隧道。
    jdbc_url = payload.get('jdbc_url') or None
    if _tunnel is not None and jdbc_url:
        try:
            jdbc_url = _rewrite_jdbc_url_for_tunnel(jdbc_url, _host, _port)
        except Exception as _ue:
            try:
                _tunnel.close()
            except Exception:
                pass
            return {'q%d' % i: {'rows': [], 'error': str(_ue)[:300],
                                'stage': 'connect'} for i in range(len(queries))}

    try:
        conn, meta = open_jdbc_connection(
            db_type,
            _host,
            _port,
            payload.get('user') or '',
            payload.get('password') or '',
            driver_version=payload.get('driver_version') or '',
            jdbc_url=jdbc_url,
            database=payload.get('database') or None,
            service_name=payload.get('service_name') or None,
            sid=payload.get('sid') or None,
            use_sid=bool(payload.get('use_sid', False)),
            gbase_server_name=payload.get('gbase_server_name') or None,
            # sys 用户必须以 SYSDBA 身份登录（与插件 connect 行为一致）。
            # Oracle 深采与数据源测试连接统一走 jpype 模式：测试连接
            # （OracleJdbcInspector.connect）显式传 mode='jpype'，本路径此前
            # 落默认 jaydebeapi，同一套参数在 Windows Server 2019 + Oracle 12c
            # 上出现「测试连接正常、首页深采 java.sql.SQLRecoverableException」。
            # 统一模式消除链路差异；其余 JDBC 类型仍保持默认 jaydebeapi。
            mode='jpype' if db_type == 'oracle_jdbc' else 'jaydebeapi',
            properties={'internal_logon': 'sysdba'} if payload.get('sysdba') else None,
        )
    except Exception as _ce:
        # 建连异常也在此提前返回，必须自己关隧道（后面的 finally 到不了）
        if _tunnel is not None:
            try:
                _tunnel.close()
            except Exception:
                pass
        return {'q%d' % i: {'rows': [], 'error': 'JDBC 连接失败：%s' % str(_ce)[:260],
                            'stage': 'connect'} for i in range(len(queries))}
    if conn is None:
        if _tunnel is not None:
            try:
                _tunnel.close()
            except Exception:
                pass
        err = (meta or {}).get('error') or 'JDBC 连接失败'
        return {'q%d' % i: {'rows': [], 'error': err, 'stage': 'connect'}
                for i in range(len(queries))}

    try:
        # jpype 模式返回裸 java.sql.Connection（无 DB-API cursor()），与测试连接
        # 同口径包一层 JdbcConnectionWrapper；jaydebeapi 模式自带 cursor()，不动。
        if db_type == 'oracle_jdbc':
            from modules.pluginkit.loader import get_plugin_module
            _omod = get_plugin_module('oracle_jdbc')
            if _omod is None or not hasattr(_omod, 'JdbcConnectionWrapper'):
                raise RuntimeError('oracle_jdbc 插件未启用或缺少 JdbcConnectionWrapper')
            conn = _omod.JdbcConnectionWrapper(conn)
        for i, sql in enumerate(queries):
            try:
                cur = conn.cursor()
                try:
                    cur.execute(sql)
                    cols = None
                    try:
                        # 列名强制 str 并统一小写：jaydebeapi/JPype 的 description
                        # 列名可能是 java.lang.String 包装对象（直接当 JSON dict
                        # 键会 TypeError），且 Oracle/JDBC 驱动返回大写列名
                        # （USERNAME/STATE...），而原生驱动路径（engine.py:612）
                        # 已统一转小写、下游 screen_metrics/前端均按小写键取值/
                        # 动态渲染。此处不转小写会导致 JDBC 类型明细列名大写、
                        # 与下游约定不一致，故强制 .lower()。
                        cols = [str(d[0]).lower() for d in (cur.description or [])]
                    except Exception:
                        cols = None
                    raw = cur.fetchall()
                finally:
                    try:
                        cur.close()
                    except Exception:
                        pass

                rows = []
                for r in raw or []:
                    vals = list(r.values()) if isinstance(r, dict) else list(r)
                    rows.append({
                        (cols[j] if cols and j < len(cols) else 'c%d' % j): _cell(v)
                        for j, v in enumerate(vals)
                    })
                out['q%d' % i] = {'rows': rows, 'error': None}
            except Exception as e:  # noqa: BLE001 — 单条 SQL 失败只降级该项
                # stage='query'：连接已成功，仅本条 SQL 失败（视图权限不足 /
                # 对象或列不存在）。大屏据此不得把实例判成 down。
                out['q%d' % i] = {'rows': [], 'error': str(e)[:300],
                                  'stage': 'query'}
    finally:
        try:
            conn.close()
        except Exception:
            pass
        # 关闭 SSH 隧道（与主连接同生命周期，避免泄漏 paramiko 转发线程）
        if _tunnel is not None:
            try:
                _tunnel.close()
            except Exception:
                pass
    return out


def _emit_json(obj):
    """以 UTF-8 字节直写 stdout，绕过 Windows 冻结版 locale 编码（GBK）。

    ensure_ascii=True 把中文转成 \\uXXXX，输出为纯 ASCII，任何 locale 下
    字节一致；buffer.write 再绕开文本层的编码转换（冻结版不尊重 PYTHONIOENCODING）。
    """
    line = json.dumps(obj, ensure_ascii=True, default=str) + '\n'
    sys.stdout.buffer.write(line.encode('utf-8'))
    sys.stdout.buffer.flush()


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except Exception as e:  # noqa: BLE001
        _emit_json({'fatal': 'bad payload: %s' % e})
        return 2

    try:
        result = _collect(payload)
    except Exception as e:  # noqa: BLE001
        result = {'fatal': str(e)[:300]}

    # 仅这一行是结构化结果；驱动/插件的调试 print 也可能进 stdout，
    # 调用方只解析「最后一个以 { 开头的行」，即本行。
    _emit_json(result)
    return 0


if __name__ == '__main__':
    sys.exit(main())
