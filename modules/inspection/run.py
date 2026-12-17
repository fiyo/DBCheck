#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
DBCheck 非交互式巡检脚本
=======================
通过命令行参数直接执行巡检，无需交互输入。

支持三种模式：
1. 完整巡检（默认）：生成完整 Word 巡检报告
2. 配置基线检查（--check-config）：检查配置参数与推荐值的差距
3. 索引健康分析（--check-indexes）：分析缺失/冗余/未使用索引
4. PDF 导出（--to-pdf）：将已生成的 DOCX 报告转换为 PDF


用法（完整巡检）:
  python run_inspection.py --type mysql --host 127.0.0.1 --port 3306 \
      --user root --password secret --label "生产库" --inspector "张三"

用法（配置基线检查）:
  python run_inspection.py --type mysql --host 127.0.0.1 --port 3306 \
      --user root --password secret --label "生产库" --check-config

用法（索引健康分析）:
  python run_inspection.py --type mysql --host 127.0.0.1 --port 3306 \
      --user root --password secret --label "生产库" --check-indexes

用法（PDF 导出）:
  python run_inspection.py --to-pdf /path/to/report.docx
"""


from modules.core.paths import PROJECT_ROOT
import argparse
import os
import sys
import traceback
from datetime import datetime
from modules.core import paths

paths.ensure_migrated()

SCRIPT_DIR = str(PROJECT_ROOT)
ENTRYPOINT_DIR = os.path.join(str(PROJECT_ROOT), "modules", "entrypoints")


def _record_inspection(db_type, db_info, ret, report_path):
    """保存巡检记录到 Pro 模块"""
    try:
        import sys
        sys.path.insert(0, SCRIPT_DIR)
        from modules.pro import get_instance_manager
        from modules.inspection.analyzer import collect_issues
        import hashlib

        if not isinstance(ret, dict):
            ret = {}

        # 汇总本次巡检发现的问题（与 Web UI「智能分析」同一口径）。
        # 修复历史缺陷：此前仅从 ret['issues'] 取问题、且未把 auto_analyze
        # 写入巡检历史，导致 Oracle 等「问题存放在 context['auto_analyze']」
        # 的巡检在「数据库巡检历史 → 问题列表」中显示为“无问题”。
        issues = collect_issues(db_type, ret)

        # 计算风险数量：优先沿用检查器给出的 risk_count，否则按问题条数
        risk_count = ret.get('risk_count', 0) or len(issues)

        # 根据健康状态计算评分
        health_status = ret.get('health_status', '')
        if '优秀' in health_status or 'Excellent' in health_status:
            health_score = 100
        elif '良好' in health_status or 'Good' in health_status:
            health_score = 80
        elif '一般' in health_status or 'Fair' in health_status:
            health_score = 60
        elif '需关注' in health_status or 'Attention' in health_status:
            health_score = 40
        else:
            health_score = max(0, 100 - risk_count * 5)

        # 计算风险等级
        if health_score >= 85:
            risk_level = 'healthy'
        elif health_score >= 70:
            risk_level = 'low'
        elif health_score >= 50:
            risk_level = 'medium'
        elif health_score >= 30:
            risk_level = 'high'
        else:
            risk_level = 'critical'

        # 生成实例ID
        raw = f"{db_type}-{db_info.get('host')}-{db_info.get('port')}".encode()
        instance_id = hashlib.md5(raw).hexdigest()[:12]

        im = get_instance_manager()
        im.record_inspection(
            instance_id=instance_id,
            instance_name=db_info.get('label', db_info.get('host', 'unknown')),
            db_type=db_type,
            health_score=health_score,
            risk_count=risk_count,
            risk_level=risk_level,
            report_path=report_path,
            duration=0,
            # 把问题明细一并落库，供「数据库巡检历史 → 问题列表」展示；
            # 未取到问题时传 None，避免误记为“0 个问题”。
            auto_analyze=issues or None
        )
    except Exception as e:
        import logging
        logging.getLogger('run_inspection').warning('Pro 巡检记录保存失败: %s', e)


def run_mysql(db_info, inspector_name, ssh_info=None):
    """执行 MySQL 巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_mysql", os.path.join(ENTRYPOINT_DIR, "main_mysql.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)
    mod.infos = _FakeInfos()

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"MySQL巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        ssh_info or {},
        db_info.get('template_id'),
        db_info.get('database')
    )
    if data is None or data.conn_db2 is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('mysql', db_info, ret, ofile)

    return ofile, file_name, ret


def run_mariadb(db_info, inspector_name, ssh_info=None):
    """执行 MariaDB 巡检（复用 MySQL 连接逻辑，仅模块/模板标识为 mariadb）"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_mariadb", os.path.join(ENTRYPOINT_DIR, "main_mariadb.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)
    mod.infos = _FakeInfos()

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"MariaDB巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        ssh_info or {},
        db_info.get('template_id'),
        db_info.get('database')
    )
    if data is None or data.conn_db2 is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('mariadb', db_info, ret, ofile)

    return ofile, file_name, ret


def run_oceanbase(db_info, inspector_name, ssh_info=None):
    """执行 OceanBase（MySQL 租户）巡检（复用 main_oceanbase 的连接与模板逻辑）"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_oceanbase", os.path.join(ENTRYPOINT_DIR, "main_oceanbase.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)
    mod.infos = _FakeInfos()

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"OceanBase巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        database=db_info.get('database', 'sys'),
        ssh_info=ssh_info or {}
    )
    if data is None or data.conn_db2 is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('oceanbase', db_info, ret, ofile)

    return ofile, file_name, ret


def run_pg(db_info, inspector_name, ssh_info=None):
    """执行 PostgreSQL 巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_pg", os.path.join(ENTRYPOINT_DIR, "main_pg.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)
    mod.infos = _FakeInfos()

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"PostgreSQL巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        database=db_info.get('database', 'postgres'),
        ssh_info=ssh_info or {}
    )
    if data is None or data.conn_db2 is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('pg', db_info, ret, ofile)

    return ofile, file_name, ret


def run_oracle_full(db_info, inspector_name, ssh_info=None):
    """执行 Oracle 全面巡检（修复：使用 single_inspection() 匹配 web UI 模式）"""
    import importlib.util, re, glob, time

    spec = importlib.util.spec_from_file_location(
        "main_oracle_full", os.path.join(ENTRYPOINT_DIR, "main_oracle_full.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # ── 构造 args 对象（与 web_ui.py 完全对齐）────────────────────
    class _Args:
        pass
    args = _Args()
    args.host          = db_info['host']
    args.port          = int(db_info.get('port', 1521) or 1521)
    args.password      = db_info['password']
    # 解析 "user as sysdba" 语法
    _raw_user = db_info.get('user', 'sys').strip()
    _sysdba_from_user = bool(re.search(r'\s+as\s+sysdba\b', _raw_user, re.IGNORECASE))
    args.user = re.sub(r'\s+as\s+sysdba\b', '', _raw_user, flags=re.IGNORECASE).strip()
    args.sysdba = bool(db_info.get('sysdba', _sysdba_from_user or args.user.upper() == 'SYS'))
    # Oracle 连接方式：优先 service_name，其次 sid
    args.servicename = db_info.get('service_name') or None
    args.sid = db_info.get('sid') or None
    if not args.sid and not args.servicename:
        args.sid = db_info.get('database', 'orcl')
    # SSH
    if ssh_info:
        args.ssh_host = ssh_info.get('ssh_host', '')
        args.ssh_port = int(ssh_info.get('ssh_port', 22) or 22)
        args.ssh_user = ssh_info.get('ssh_user', '')
        args.ssh_pass = ssh_info.get('ssh_password', '')
        args.ssh_key  = ssh_info.get('ssh_key_file', '')
        args.ssh_key_password  = ssh_info.get('ssh_key_password', '')
    else:
        args.ssh_host = ''
        args.ssh_port = 22
        args.ssh_user = ''
        args.ssh_pass = ''
        args.ssh_key  = ''
        args.ssh_key_password = ''
    # 输出目录
    args.output     = str(paths.REPORTS_DIR)
    args.zip        = False
    args.inspector  = inspector_name or ''
    args.desensitize = bool(db_info.get('desensitize', False))

    # ── 调用 single_inspection() ─────────────────────────────
    reports_dir = args.output
    os.makedirs(reports_dir, exist_ok=True)
    _t_start = time.time()
    ret = mod.single_inspection(args)
    if ret is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    # ── 定位刚生成的报告文件 ─────────────────────────────
    # 首选：single_inspection 已把报告绝对路径写入返回的 context。
    # 报告文件名来自 i18n 模板（如 "Oracle巡检报告_{ip}_{name}_{ts}.docx"），
    # 早期版本在此处按硬编码中文模式 "Oracle全面巡检报告_{label}_*.docx" 匹配，
    # 与实际生成的文件名不符，导致巡检成功后仍误报“Word 报告渲染失败”。
    ofile = None
    file_name = None
    _ctx_report = ret.get('_oracle_report_docx') if isinstance(ret, dict) else None
    if _ctx_report and os.path.exists(_ctx_report):
        ofile = _ctx_report
        file_name = os.path.basename(ofile)
    else:
        # 兜底：取本次巡检期间新生成的最新 .docx（与语言/文件名模板无关）
        recent = []
        for p in glob.glob(os.path.join(reports_dir, '*.docx')):
            try:
                if os.path.getmtime(p) >= _t_start - 5:
                    recent.append(p)
            except OSError:
                continue
        if recent:
            ofile = max(recent, key=os.path.getmtime)
            file_name = os.path.basename(ofile)

    # ── 保存巡检记录到 Pro 模块 ─────────────────────────────
    _record_inspection('oracle', db_info, ret, ofile)

    return ofile, file_name, ret


def run_dm(db_info, inspector_name, ssh_info=None):
    """执行 DM8 达梦巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_dm", os.path.join(ENTRYPOINT_DIR, "main_dm.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"DM8巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        ssh_info or {}
    )
    if data is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('dm', db_info, ret, ofile)

    return ofile, file_name, ret


def run_sqlserver(db_info, inspector_name, ssh_info=None):
    """执行 SQL Server 巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_sqlserver", os.path.join(ENTRYPOINT_DIR, "main_sqlserver.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    data = mod.DBCheckSQLServer(
        host=db_info['host'],
        port=db_info['port'],
        user=db_info['user'],
        password=db_info['password'],
        database=db_info.get('database'),
        label=db_info['label'],
        inspector=inspector_name,
        ssh_host=ssh_info.get('ssh_host') if ssh_info else None,
        ssh_user=ssh_info.get('ssh_user') if ssh_info else None,
        ssh_password=ssh_info.get('ssh_password') if ssh_info else None,
        ssh_key_file=ssh_info.get('ssh_key_file') if ssh_info else None
    )

    if not data.checkdb():
        raise RuntimeError("巡检执行失败")

    # SQL Server 的 _save_report 会自动生成报告
    if not data.report_path or not os.path.exists(data.report_path):
        raise RuntimeError("报告生成失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('sqlserver', db_info, data.data, data.report_path)

    return data.report_path, os.path.basename(data.report_path), data.data


def run_tidb(db_info, inspector_name, ssh_info=None):
    """执行 TiDB 巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_tidb", os.path.join(ENTRYPOINT_DIR, "main_tidb.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)
    mod.infos = _FakeInfos()

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"TiDB巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        ssh_info or {},
        db_info.get('template_id'),
        db_info.get('database')
    )
    if data is None or data.conn_db2 is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('tidb', db_info, ret, ofile)

    return ofile, file_name, ret


def run_ivorysql(db_info, inspector_name, ssh_info=None):
    """执行 IvorySQL 巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_ivorysql", os.path.join(ENTRYPOINT_DIR, "main_ivorysql.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)
    mod.infos = _FakeInfos()

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"IvorySQL巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        database=db_info.get('database', 'postgres'),
        ssh_info=ssh_info or {},
        label=db_info.get('label')
    )
    if data is None or data.conn_db2 is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    _record_inspection('ivorysql', db_info, ret, ofile)

    return ofile, file_name, ret


def run_halodb(db_info, inspector_name, ssh_info=None):
    """执行 HaloDB（羲和）巡检（PG14 内核，复用 PG 驱动）"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_halodb", os.path.join(ENTRYPOINT_DIR, "main_halodb.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)
    mod.infos = _FakeInfos()

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"HaloDB巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        database=db_info.get('database', 'halo'),
        ssh_info=ssh_info or {},
        label=db_info.get('label'),
        template_id=db_info.get('template_id')
    )
    if data is None or data.conn_db2 is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    # 保存巡检记录到 Pro 模块
    _record_inspection('halodb', db_info, ret, ofile)

    return ofile, file_name, ret


def run_yashandb(db_info, inspector_name, ssh_info=None):
    """执行崖山 YashanDB 巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_yashandb", os.path.join(ENTRYPOINT_DIR, "main_yashandb.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"YashanDB巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        ssh_info or {}
    )
    if data is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    _record_inspection('yashandb', db_info, ret, ofile)

    return ofile, file_name, ret


def run_gbase(db_info, inspector_name, ssh_info=None):
    """执行 GBase 8s 巡检"""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "main_gbase", os.path.join(ENTRYPOINT_DIR, "main_gbase.py"))
    mod = importlib.util.module_from_spec(spec)

    class _FakeInfos:
        label = db_info.get('label', 'DBCheck')
        sqltemplates = 'builtin'
        batch = False
    mod.infos = _FakeInfos()
    spec.loader.exec_module(mod)

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"GBase巡检报告_{db_info['label']}_{timestamp}.docx"
    output_file = os.path.join(reports_dir, file_name)

    inspector = mod.GBaseInspector(
        db_info['host'], db_info['port'], db_info['user'], db_info['password'],
        db_info.get('database'), ssh_info
    )
    ok, ver = inspector.connect()
    if not ok:
        print(f"[GBase] 连接失败: {ver}")
        sys.exit(1)
    inspector.collect_data()
    inspector_name = inspector_name or 'DBCheck'
    template_id = db_info.get('template_id')
    if template_id:
        inspector.template_id = template_id
    ret = inspector.generate_report(output_file, inspector_name)
    if not ret:
        raise RuntimeError("Word 报告渲染失败")

    _record_inspection('gbase', db_info, ret, output_file)
    return output_file, file_name, ret



def run_kingbase(db_info, inspector_name, ssh_info=None):
    """执行 KingbaseES 巡检"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("main_kingbase", os.path.join(ENTRYPOINT_DIR, "main_kingbase.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    file_name = f"KingbaseES巡检报告_{db_info['label']}_{timestamp}.docx"
    ofile = os.path.join(reports_dir, file_name)

    data = mod.getData(
        db_info['host'], db_info['port'],
        db_info['user'], db_info['password'],
        db_info.get('database', 'kingbase'),
        ssh_info or {}
    )
    if data is None:
        raise RuntimeError("无法建立数据库连接，请检查连接参数")

    ret = data.checkdb('builtin')
    if not ret:
        raise RuntimeError("巡检执行失败（checkdb 返回空）")

    ret.update({"co_name": [{'CO_NAME': db_info['label']}]})
    ret.update({"port": [{'PORT': db_info['port']}]})
    ret.update({"ip": [{'IP': db_info['host']}]})

    success = data.generate_report(ofile, inspector_name)

    if not success:
        raise RuntimeError("Word 报告渲染失败")

    _record_inspection('kingbase', db_info, ret, ofile)

    return ofile, file_name, ret


def run_config_baseline(db_info, db_type, output_format='txt'):
    """
    执行配置基线检查。
    
    参数:
        db_info: 数据库连接信息字典
        db_type: 数据库类型 ('mysql', 'pg')
        output_format: 输出格式 ('txt', 'pdf')
    
    返回:
        (文件路径, 文件名)
    """
    import importlib.util
    
    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    if db_type in ('mysql', 'mariadb', 'oceanbase'):
        import pymysql
        conn_kwargs = dict(
            host=db_info['host'],
            port=db_info['port'],
            user=db_info['user'],
            password=db_info['password'],
            charset='utf8mb4'
        )
        if db_type == 'oceanbase':
            # OceanBase MySQL 租户：database 即租户名（默认 sys）
            conn_kwargs['database'] = db_info.get('database', 'sys')
        conn = pymysql.connect(**conn_kwargs)
        db_label = {'mysql': 'MySQL', 'mariadb': 'MariaDB', 'oceanbase': 'OceanBase'}[db_type]
    elif db_type == 'pg':
        import psycopg2
        conn = psycopg2.connect(
            host=db_info['host'],
            port=db_info['port'],
            user=db_info['user'],
            password=db_info['password'],
            database=db_info.get('database', 'postgres')
        )
        db_label = 'PostgreSQL'
    else:
        raise ValueError(f"不支持的数据库类型: {db_type}")
    
    # 导入配置基线模块
    sys.path.insert(0, SCRIPT_DIR)
    from modules.inspection.config_baseline import get_config_baseline, format_config_baseline_report, generate_config_baseline_pdf_report    
    # 执行配置基线检查（#104：异常路径也要关闭会话）
    try:
        report = get_config_baseline(db_type, conn)
    finally:
        conn.close()
    
    if output_format == 'pdf':
        file_name = f"{db_label}配置基线报告_{db_info['label']}_{timestamp}.pdf"
        ofile = os.path.join(reports_dir, file_name)
        success, result = generate_config_baseline_pdf_report(report, ofile, db_type)
        if not success:
            raise RuntimeError(result)
    else:
        # 文本格式输出到控制台并保存
        report_text = format_config_baseline_report(report, db_type)
        file_name = f"{db_label}配置基线报告_{db_info['label']}_{timestamp}.txt"
        ofile = os.path.join(reports_dir, file_name)
        with open(ofile, 'w', encoding='utf-8') as f:
            f.write(report_text)
        print(report_text)
    
    return ofile, file_name


def run_index_health(db_info, db_type, output_format='txt'):
    """
    执行索引健康分析。
    
    参数:
        db_info: 数据库连接信息字典
        db_type: 数据库类型 ('mysql', 'pg')
        output_format: 输出格式 ('txt', 'pdf')
    
    返回:
        (文件路径, 文件名)
    """
    import importlib.util
    
    reports_dir = str(paths.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    if db_type in ('mysql', 'mariadb', 'oceanbase'):
        import pymysql
        conn_kwargs = dict(
            host=db_info['host'],
            port=db_info['port'],
            user=db_info['user'],
            password=db_info['password'],
            charset='utf8mb4'
        )
        if db_type == 'oceanbase':
            # OceanBase MySQL 租户：database 即租户名（默认 sys）
            conn_kwargs['database'] = db_info.get('database', 'sys')
        conn = pymysql.connect(**conn_kwargs)
        db_label = {'mysql': 'MySQL', 'mariadb': 'MariaDB', 'oceanbase': 'OceanBase'}[db_type]
    elif db_type == 'pg':
        import psycopg2
        conn = psycopg2.connect(
            host=db_info['host'],
            port=db_info['port'],
            user=db_info['user'],
            password=db_info['password'],
            database=db_info.get('database', 'postgres')
        )
        db_label = 'PostgreSQL'
    else:
        raise ValueError(f"不支持的数据库类型: {db_type}")
    
    # 导入索引健康分析模块
    sys.path.insert(0, SCRIPT_DIR)
    from modules.inspection.index_health import get_index_health, format_index_health_report, generate_index_health_pdf_report
    
    # 执行索引健康分析（#104：异常路径也要关闭会话）
    try:
        report = get_index_health(db_type, conn)
    finally:
        conn.close()
    
    if output_format == 'pdf':
        file_name = f"{db_label}索引健康分析_{db_info['label']}_{timestamp}.pdf"
        ofile = os.path.join(reports_dir, file_name)
        success, result = generate_index_health_pdf_report(report, ofile, db_type)
        if not success:
            raise RuntimeError(result)
    else:
        # 文本格式输出到控制台并保存
        report_text = format_index_health_report(report, db_type)
        file_name = f"{db_label}索引健康分析_{db_info['label']}_{timestamp}.txt"
        ofile = os.path.join(reports_dir, file_name)
        with open(ofile, 'w', encoding='utf-8') as f:
            f.write(report_text)
        print(report_text)
    
    return ofile, file_name


def convert_to_pdf(docx_path):
    """
    将 DOCX 文件转换为 PDF。
    
    参数:
        docx_path: DOCX 文件路径
    
    返回:
        (成功标志, PDF文件路径或错误信息)
    """
    sys.path.insert(0, SCRIPT_DIR)
    from modules.web.pdf_export import convert_docx_to_pdf
    
    success, result = convert_docx_to_pdf(docx_path)
    if success:
        return result
    else:
        raise RuntimeError(result)


def main():
    parser = argparse.ArgumentParser(
        description="RaccoonX 数据库巡检工具（无交互版）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
支持三种模式：
1. 完整巡检（默认）：生成完整 Word 巡检报告
2. 配置基线检查（--check-config）：检查配置参数与推荐值的差距
3. 索引健康分析（--check-indexes）：分析缺失/冗余/未使用索引

示例（完整巡检）:
  python run_inspection.py --type mysql --host localhost --port 3306 \\
      --user root --password mypass --label "生产MySQL" --inspector "张三"

示例（配置基线检查）:
  python run_inspection.py --type mysql --host localhost --port 3306 \\
      --user root --password mypass --label "生产MySQL" --check-config

示例（索引健康分析）:
  python run_inspection.py --type mysql --host localhost --port 3306 \\
      --user root --password mypass --label "生产MySQL" --check-indexes

示例（PDF 导出）:
  python run_inspection.py --to-pdf /path/to/report.docx
"""
    )
    
    # 模式选择
    parser.add_argument('--to-pdf', metavar='DOCX_PATH',
                        help='将 DOCX 报告转换为 PDF')
    parser.add_argument('--check-config', action='store_true',
                        help='执行配置基线与合规检查（支持 MySQL/PostgreSQL）')
    parser.add_argument('--check-indexes', action='store_true',
                        help='执行索引健康分析（支持 MySQL/PostgreSQL）')
    parser.add_argument('--output-format', default='txt', choices=['txt', 'pdf'],
                        help='配置基线/索引分析输出格式（默认 txt）')
    
    # 数据库连接参数（完整巡检模式需要）
    parser.add_argument('--type', required=False, choices=['mysql', 'pg', 'oracle', 'sqlserver', 'dm', 'tidb', 'ivorysql', 'halodb', 'gbase', 'yashandb', 'kingbase', 'oceanbase'],
                        help='数据库类型: mysql / pg / oracle / sqlserver / dm / tidb / ivorysql / halodb / gbase / yashandb / kingbase（完整巡检必需）')
    parser.add_argument('--host', help='数据库主机 IP 或域名')
    parser.add_argument('--port', type=int, default=None,
                        help='数据库端口（默认: MySQL/TiDB 3306/4000, PG 5432, Oracle 1521, SQL Server 1433, DM8 5236）')
    parser.add_argument('--user', help='数据库用户名')
    parser.add_argument('--password', help='数据库密码')
    parser.add_argument('--database', default=None,
                        help='数据库名（PG/SQL Server 专有，默认 postgres/master）')
    parser.add_argument('--service-name', default=None,
                        help='Oracle 服务名（与 --sid 二选一）')
    parser.add_argument('--sid', default=None,
                        help='Oracle SID（与 --service-name 二选一）')
    parser.add_argument('--sysdba', action='store_true',
                        help='Oracle 以 SYSDBA 身份连接（sys 用户自动启用，无需此参数）')
    parser.add_argument('--label', help='数据库标签（用于报告命名，如"生产库-MySQL"）')
    parser.add_argument('--inspector', help='巡检人员姓名')
    parser.add_argument('--ssh-host', default=None, help='SSH 主机 IP（可选）')
    parser.add_argument('--ssh-port', type=int, default=22, help='SSH 端口（默认 22）')
    parser.add_argument('--ssh-user', default=None, help='SSH 用户名（可选）')
    parser.add_argument('--ssh-password', default=None, help='SSH 密码（可选）')
    parser.add_argument('--ssh-key', default=None,
                        help='SSH 私钥文件路径（可选，与密码二选一）')

    args = parser.parse_args()
    
    # ── PDF 转换模式 ────────────────────────────────────────
    if args.to_pdf:
        print(f"\n[PDF 转换] 源文件: {args.to_pdf}")
        print("-" * 50)
        try:
            pdf_path = convert_to_pdf(args.to_pdf)
            print("-" * 50)
            print(f"✅ PDF 转换成功！")
            print(f"📄 PDF 路径: {pdf_path}")
        except Exception as e:
            print("-" * 50)
            print(f"❌ PDF 转换失败: {e}")
            print(traceback.format_exc())
            sys.exit(1)
        return
    
    # ── 配置基线 / 索引分析模式 ────────────────────────────
    if args.check_config or args.check_indexes:
        # 验证必需参数
        if not args.type or not args.host or not args.user or not args.password:
            print("错误: 配置基线/索引分析模式需要 --type, --host, --user, --password 参数")
            sys.exit(1)
        
        if args.type not in ('mysql', 'pg', 'oceanbase'):
            print(f"错误: {args.type} 暂不支持配置基线/索引分析（仅支持 MySQL/PostgreSQL/OceanBase）")
            sys.exit(1)
        
        if args.port is None:
            defaults = {'mysql': 3306, 'pg': 5432, 'tidb': 4000, 'oceanbase': 2881}
            args.port = defaults.get(args.type, 3306)
        
        db_info = {
            'label':    args.label or args.host,
            'host':     args.host,
            'port':     args.port,
            'user':     args.user,
            'password': args.password,
        }
        if args.database:
            db_info['database'] = args.database
        
        type_labels = {'mysql': 'MySQL', 'pg': 'PostgreSQL', 'oceanbase': 'OceanBase'}
        mode_labels = {'check_config': '配置基线检查', 'check_indexes': '索引健康分析'}
        
        if args.check_config:
            mode = '配置基线检查'
        else:
            mode = '索引健康分析'
        
        print(f"\n[{type_labels.get(args.type)}] {mode}: {db_info['label']} ({args.host}:{args.port})")
        print("-" * 50)
        
        try:
            if args.check_config:
                ofile, fname = run_config_baseline(db_info, args.type, args.output_format)
            else:
                ofile, fname = run_index_health(db_info, args.type, args.output_format)
            
            print("-" * 50)
            print(f"✅ {mode}完成！")
            print(f"📄 报告路径: {ofile}")
        except Exception as e:
            print("-" * 50)
            print(f"❌ {mode}失败: {e}")
            print(traceback.format_exc())
            sys.exit(1)
        return
    
    # ── 完整巡检模式 ────────────────────────────────────────
    # 验证必需参数
    required_missing = []
    for param in ['type', 'host', 'user', 'password', 'label', 'inspector']:
        if not getattr(args, param):
            required_missing.append(f'--{param}')
    
    if required_missing:
        print(f"错误: 完整巡检模式缺少必需参数: {', '.join(required_missing)}")
        print("或使用 --check-config / --check-indexes 进入单项检查模式")
        sys.exit(1)
    
    if args.port is None:
        defaults = {'mysql': 3306, 'pg': 5432, 'oracle': 1521, 'sqlserver': 1433, 'dm': 5236, 'tidb': 4000, 'ivorysql': 5432, 'halodb': 5432, 'kingbase': 54321, 'gbase': 5258, 'oceanbase': 2881}
        args.port = defaults.get(args.type, 3306)

    db_info = {
        'label':        args.label,
        'host':         args.host,
        'port':         args.port,
        'user':         args.user,
        'password':     args.password,
        'service_name': args.service_name or None,
        'sid':          args.sid or None,
        'sysdba':       bool(args.sysdba),
    }
    if args.database:
        db_info['database'] = args.database

    ssh_info = None
    if args.ssh_host:
        ssh_info = {
            'ssh_host':     args.ssh_host,
            'ssh_port':     args.ssh_port,
            'ssh_user':     args.ssh_user,
            'ssh_password': args.ssh_password or '',
            'ssh_key_file': args.ssh_key or '',
        }

    type_labels = {'mysql': 'MySQL', 'pg': 'PostgreSQL', 'oracle': 'Oracle', 'sqlserver': 'SQL Server', 'dm': 'DM8', 'tidb': 'TiDB', 'ivorysql': 'IvorySQL', 'halodb': 'HaloDB', 'kingbase': 'KingbaseES', 'gbase': 'GBase 8s', 'oceanbase': 'OceanBase'}
    print(f"\n[{type_labels.get(args.type, args.type)}] 开始巡检: {args.label} ({args.host}:{args.port})")
    print("-" * 50)

    try:
        if args.type == 'mysql':
            ofile, fname = run_mysql(db_info, args.inspector, ssh_info)
        elif args.type == 'oceanbase':
            ofile, fname = run_oceanbase(db_info, args.inspector, ssh_info)
        elif args.type == 'pg':
            ofile, fname = run_pg(db_info, args.inspector, ssh_info)
        elif args.type == 'oracle':
            ofile, fname = run_oracle_full(db_info, args.inspector, ssh_info)
        elif args.type == 'sqlserver':
            ofile, fname = run_sqlserver(db_info, args.inspector, ssh_info)
        elif args.type == 'dm':
            ofile, fname = run_dm(db_info, args.inspector, ssh_info)
        elif args.type == 'tidb':
            ofile, fname = run_tidb(db_info, args.inspector, ssh_info)
        elif args.type == 'ivorysql':
            ofile, fname = run_ivorysql(db_info, args.inspector, ssh_info)
        elif args.type == 'halodb':
            ofile, fname = run_halodb(db_info, args.inspector, ssh_info)
        elif args.type == 'gbase':
            ofile, fname = run_gbase(db_info, args.inspector, ssh_info)
        elif args.type == 'yashandb':
            ofile, fname = run_yashandb(db_info, args.inspector, ssh_info)
        elif args.type == 'kingbase':
            ofile, fname = run_kingbase(db_info, args.inspector, ssh_info)


        print("-" * 50)
        print(f"✅ 巡检完成！")
        print(f"📄 报告路径: {ofile}")
    except Exception as e:
        print("-" * 50)
        print(f"❌ 巡检失败: {e}")
        print(traceback.format_exc())
        sys.exit(1)


if __name__ == '__main__':
    main()
