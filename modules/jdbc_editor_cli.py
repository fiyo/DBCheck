#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""SQL 编辑器 · JDBC 隔离子进程入口。

背景（为什么必须隔离到子进程）
--------------------------------
Web 主进程跑在 gevent 协作式服务器（build/runtime-hook-gevent.py 里
``gevent.monkey.patch_all()``）。依赖 JPype 的 JDBC 数据源（oracle_jdbc /
db2_jdbc / clickhouse_jdbc / gbase 等）必须 ``jpype.startJVM``，JVM 使用真实
OS 原生线程并接管信号；在 patch 过的进程里启动 JVM 会把 gevent hub 钉死，
HTTP 响应再也写不回去 —— 表现为「点一下数据源节点后整个界面冻结」。

本项目已有 ``--jdbc-test-cli`` / ``--jdbc-inspection-cli`` / ``--jdbc-metrics-cli``
等多个隔离子进程入口，均遵循同一模式：主进程只 spawn 子进程 + 解析结果，
JVM 只活在未被 monkey-patch 的干净子进程里。本 CLI 是 SQL 编辑器
（列数据库 / 列对象 / 只读查询 / 写执行）对应的隔离入口。

协议
----
- 子进程由 ``<python|dbcheck.exe> --jdbc-editor-cli`` 启动；
- 入参以**单个 JSON 对象**经 stdin 传入（密码不走命令行，避免出现在进程列表）；
- 结果以唯一一行 ``__DBCHECK_JDBC_EDITOR_RESULT__{json}`` 写 stdout，
  插件自身的调试 print 走 stdout 时主进程按前缀行提取，其余忽略。

入参 JSON::

    {
      "db_type": "oracle_jdbc" | "db2" | "clickhouse" | "gbase",
      "db_info": {"host": ..., "port": ..., ...},   # 连接参数（含密码）
      "operation": "databases" | "objects" | "query" | "execute",
      "database": "可选库名",
      "sql": "query/execute 操作的 SQL",
      "params": [...] | {...},                      # 可选绑定参数
      "fetch_size": 200
    }

出参 JSON::

    {"ok": true, "databases": [...]}                         # databases
    {"ok": true, "tables": [...], "views": [...]}            # objects
    {"ok": true, "columns": [...], "rows": [[...]], "has_more": bool}  # query
    {"ok": true, "affected": 3, "message": "执行成功"}        # execute
    {"ok": false, "error": "..."}                             # 失败
"""

import json
import os
import sys

RESULT_PREFIX = "__DBCHECK_JDBC_EDITOR_RESULT__"


def _ensure_project_root_on_path():
    """开发态直接执行本文件时确保项目根目录在 sys.path 上。"""
    if getattr(sys, 'frozen', False):
        return
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _root not in sys.path:
        sys.path.insert(0, _root)


_ensure_project_root_on_path()


def _jsonable(value):
    """把 JDBC 返回的 Java/日期/Decimal 对象转成可 JSON 序列化的 Python 值。"""
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    # JPype Java 对象：优先走数值转换
    for meth in ('intValue', 'longValue', 'doubleValue', 'floatValue', 'booleanValue'):
        fn = getattr(value, meth, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
    # datetime / date / Decimal
    if hasattr(value, 'isoformat'):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def _connect(db_type, db_info):
    """按类型建 JDBC 连接（本进程内启动 JVM，主进程绝不做这件事）。"""
    host = db_info.get('host', '')
    port = int(db_info.get('port', 0) or 0)
    user = db_info.get('user', '')
    pwd = db_info.get('password', '') or ''
    driver_version = db_info.get('driver_version', '') or ''
    jdbc_url = db_info.get('jdbc_url') or None

    if db_type == 'oracle_jdbc':
        from plugins.available.oracle_jdbc.main_plugin import get_connection
        svc = (db_info.get('service_name') or db_info.get('sid')
               or db_info.get('database') or 'ORCL')
        return get_connection(
            host, port or 1521, user, pwd,
            service_name=svc,
            sysdba=bool(db_info.get('sysdba', False)),
            jdbc_url=jdbc_url,
            driver_version=driver_version,
            use_sid=bool(db_info.get('use_sid', False)),
        )
    if db_type == 'db2':
        from plugins.available.db2_jdbc.main_plugin import get_connection
        return get_connection(host, port or 50000, user, pwd,
                              database=db_info.get('database') or 'testdb')
    if db_type == 'clickhouse':
        from plugins.available.clickhouse_jdbc.main_plugin import get_connection
        return get_connection(host, port or 8123, user, pwd,
                              database=db_info.get('database') or 'default')
    if db_type == 'gbase':
        from modules.entrypoints.main_gbase import connect_gbase_jdbc
        conn, _basename = connect_gbase_jdbc(
            host, port or 5258, user, pwd,
            database=db_info.get('database') or 'gbase01',
            gbase_server_name=db_info.get('gbase_server_name') or 'gbase01',
            driver_version=driver_version,
        )
        return conn
    raise ValueError('不支持的子进程 JDBC 类型: %s' % db_type)


def _rows_from_cursor(cursor, fetch_size):
    """从游标取列名与行数据（统一转成 JSON 安全值）。"""
    description = getattr(cursor, 'description', None) or []
    columns = [d[0] for d in description]
    fetchmany = getattr(cursor, 'fetchmany', None)
    rows = fetchmany(fetch_size) if callable(fetchmany) else cursor.fetchall()
    out = []
    for row in (rows or []):
        if isinstance(row, dict):
            out.append([_jsonable(row.get(c)) for c in columns])
        else:
            out.append([_jsonable(v) for v in row])
    return columns, out, len(rows or []) >= fetch_size


def _run(payload):
    db_type = str(payload.get('db_type') or '').lower()
    db_info = payload.get('db_info') or {}
    operation = str(payload.get('operation') or 'query').lower()
    database = payload.get('database') or ''
    sql = payload.get('sql') or ''
    params = payload.get('params')
    fetch_size = int(payload.get('fetch_size') or 200)
    owner = (database or '').upper()

    conn = _connect(db_type, db_info)
    try:
        cursor = conn.cursor()
        try:
            if operation == 'databases':
                if db_type == 'oracle_jdbc':
                    cursor.execute("SELECT username FROM all_users ORDER BY username")
                elif db_type == 'db2':
                    cursor.execute("SELECT schemaname FROM syscat.schemata ORDER BY schemaname")
                elif db_type == 'clickhouse':
                    cursor.execute("SELECT name FROM system.databases ORDER BY name")
                elif db_type == 'gbase':
                    cursor.execute("SELECT name FROM sysmaster:sysdatabases ORDER BY name")
                else:
                    raise ValueError('databases 不支持的类型: %s' % db_type)
                _cols, rows, _more = _rows_from_cursor(cursor, fetch_size)
                return {'ok': True, 'databases': [r[0] for r in rows]}

            if operation == 'objects':
                if db_type == 'oracle_jdbc':
                    cursor.execute("SELECT table_name FROM all_tables WHERE owner = :owner ORDER BY table_name",
                                   {'owner': owner})
                    _c, tr, _m = _rows_from_cursor(cursor, fetch_size)
                    cursor.execute("SELECT view_name FROM all_views WHERE owner = :owner ORDER BY view_name",
                                   {'owner': owner})
                    _c2, vr, _m2 = _rows_from_cursor(cursor, fetch_size)
                    return {'ok': True, 'tables': [r[0] for r in tr], 'views': [r[0] for r in vr]}
                if db_type == 'clickhouse':
                    cursor.execute("SELECT name FROM system.tables WHERE database = :db ORDER BY name",
                                   {'db': database})
                    _c, tr, _m = _rows_from_cursor(cursor, fetch_size)
                    cursor.execute("SELECT name FROM system.tables WHERE database = :db AND engine LIKE '%View%' ORDER BY name",
                                   {'db': database})
                    _c2, vr, _m2 = _rows_from_cursor(cursor, fetch_size)
                    return {'ok': True, 'tables': [r[0] for r in tr], 'views': [r[0] for r in vr]}
                if db_type == 'db2':
                    cursor.execute("SELECT tabname FROM syscat.tables WHERE tabschema = ? AND type='T' ORDER BY tabname",
                                   (owner,))
                    _c, tr, _m = _rows_from_cursor(cursor, fetch_size)
                    cursor.execute("SELECT tabname FROM syscat.tables WHERE tabschema = ? AND type='V' ORDER BY tabname",
                                   (owner,))
                    _c2, vr, _m2 = _rows_from_cursor(cursor, fetch_size)
                    return {'ok': True, 'tables': [r[0] for r in tr], 'views': [r[0] for r in vr]}
                if db_type == 'gbase':
                    cursor.execute("SELECT tabname FROM systables WHERE owner = ? ORDER BY tabname", (owner,))
                    _c, tr, _m = _rows_from_cursor(cursor, fetch_size)
                    return {'ok': True, 'tables': [r[0] for r in tr], 'views': []}
                raise ValueError('objects 不支持的类型: %s' % db_type)

            if operation == 'query':
                cursor.execute(sql, params) if params else cursor.execute(sql)
                columns, rows, has_more = _rows_from_cursor(cursor, fetch_size)
                return {'ok': True, 'columns': columns, 'rows': rows, 'has_more': has_more}

            if operation == 'execute':
                # 写执行：按分号拆多条，逐条执行并累加受影响行数
                statements = [s.strip() for s in str(sql).split(';') if s.strip()]
                affected = 0
                for statement in statements:
                    cursor.execute(statement)
                    affected += int(getattr(cursor, 'rowcount', 0) or 0)
                conn.commit()
                return {'ok': True, 'affected': affected, 'message': '执行成功'}

            raise ValueError('不支持的操作: %s' % operation)
        finally:
            try:
                cursor.close()
            except Exception:
                pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def main():
    try:
        payload = json.loads(sys.stdin.read())
    except Exception as e:  # noqa: BLE001
        print(RESULT_PREFIX + json.dumps({'ok': False, 'error': 'bad payload: %s' % e}, ensure_ascii=False))
        return 2

    try:
        result = _run(payload)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        result = {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}

    print(RESULT_PREFIX + json.dumps(result, ensure_ascii=False))
    return 0 if result.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
