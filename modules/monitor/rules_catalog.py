# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""统一监控规则归集服务（Monitoring Rules Catalog）。

把分散在监控阈值、巡检 YAML 规则、巡检代码内置判定、参数基线种子、
插件基线数据与参数建议中的规则归集为统一的结构化清单，供
「监控规则管理」页面查询、筛选、统计与导出。

设计约束（与需求文档一致）：
- 只读：不执行数据库采集 SQL、不动态执行任意 Python/规则表达式；
- 复用现有机制：数据库类型来自 dbtype_registry（内置+插件），
  巡检 YAML 经 RuleEngine 同款 safe_load 读取，参数基线/建议读取
  既有种子函数，插件基线读取 enabled 插件目录数据文件；
- 缓存：进程内缓存，源文件 mtime 变化时自动失效重采；
- 容错：任一来源读取失败仅影响该分类，不让整页崩溃。

规则统一字段见 :func:`_rule` 构造器文档字符串。
"""

import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from modules.core import paths

# ── 分类定义（顺序即页面标签顺序；'all' 为虚拟分类）──────────────
RULE_CATEGORIES = [
    ('all',            '全部规则'),
    ('realtime',       '实时监控'),
    ('inspection',     '巡检规则'),
    ('builtin',        '内置判定'),
    ('param_baseline', '参数基线'),
    ('plugin_baseline', '插件基线'),
    ('param_suggestion', '参数建议'),
]
CATEGORY_KEYS = [c[0] for c in RULE_CATEGORIES if c[0] != 'all']
CATEGORY_LABELS = dict(RULE_CATEGORIES)

# 风险等级枚举 → 中文标签（前端另有多语言映射，这里给出默认中文）
RISK_LABELS = {
    'critical': '严重',
    'high':     '高风险',
    'medium':   '中风险',
    'low':      '低风险',
    'info':     '信息/建议',
    'graded':   '分级(预警/严重)',
    'dynamic':  '动态分级',
    'n_a':      '不适用',
}

# 启用状态枚举（仅依据实际配置/规则定义/默认值判断，与接入能力无关）
#   enabled  启用（绿色标签）      disabled 禁用（灰色标签）
#   n_a      不适用（中性灰标签，如占位规则）
#   pending  无法确认配置（界面显示「—」）
ENABLED_STATES = ('enabled', 'disabled', 'pending', 'n_a')
_ENABLED_STATE_LABELS = {'enabled': '启用', 'disabled': '停用',
                         'pending': '—', 'n_a': '不适用'}


def enabled_state_label(st: str) -> str:
    """启用状态展示标签（与页面/导出统一口径）。"""
    return _ENABLED_STATE_LABELS.get(st, st or '—')

# ── 生效状态枚举（effect_state）──────────────────────────────────
# 判定口径（源码可验证的证据维度）：
#   active         已生效：规则定义 + 采集逻辑 + 阈值判定 + 执行链路接入
#                  均有源码依据，且无特殊运行依赖。
#   defined        已定义：定义与判定逻辑完整、链路已接入，但输出为
#                  建议/推荐性质（无阈值通过/失败判定），如参数建议。
#   conditional    条件生效：触发依赖架构/平台/权限/版本等条件
#                  （如复制拓扑、Windows 服务采集通道）。
#   not_connected  未接入：规则定义存在，但采集字段或执行链路缺失，
#                  静态源码可确认无法触发（如巡检 context 缺键）。
#   placeholder    占位规则：规则位已预留但实现为占位/空（空 YAML 壳、
#                  空分析函数）。
#   pending        待核实：定义存在且链路合理，但是否实际加载/执行
#                  无法由静态源码确认（如未被插件代码引用的基线文件）。
EFFECT_STATES = ('active', 'defined', 'conditional',
                 'not_connected', 'placeholder', 'pending')
EFFECT_LABELS = {
    'active':        '已生效',
    'defined':       '已定义',
    'conditional':   '条件生效',
    'not_connected': '未接入',
    'placeholder':   '占位规则',
    'pending':       '待核实',
}

# 数据库类型别名归一（目录展示口径对齐「数据源管理」的标准类型）
_DB_TYPE_ALIAS = {
    'postgresql': 'pg',
    'dm8': 'dm',
    'mssql': 'sqlserver',
    'percona': 'mysql',
    'highgo': 'hgdb',
    'opengauss': 'pg',
    'greenplum': 'pg',
    'gbase8s': 'gbase',
    # 与 queries.normalize_db_type 口径一致：*_jdbc 插件类型归一到基础类型
    # （db2_jdbc → db2，系统 DB2 即 JDBC 插件类型）
    'db2_jdbc': 'db2',
    # YashanDB 原生驱动模块名为 yasdb（app.py import yasdb），
    # 来源数据若使用驱动名则归一到标准类型 yashandb
    'yasdb': 'yashandb',
}


def norm_db_type(t: str) -> str:
    """把各来源的数据库类型键归一为数据源管理标准类型。"""
    t = (t or '').strip().lower()
    return _DB_TYPE_ALIAS.get(t, t)


def _rule(uid, db_types, category, rule_id, name, *,
          name_en='', metric='', unit='', condition_text='', operator='',
          expected='', warn_threshold='', crit_threshold='',
          current_threshold='', risk='medium', enabled=True,
          enabled_state='enabled', source='', source_label='',
          collect_method='', collect_cycle='',
          in_realtime=False, in_inspection=False, in_alert=False,
          has_collect=True, ui_configurable=False,
          effect_state='active', effect_conditions='', alert_capable=False,
          config_method='', source_line='',
          description='', remark='', alert_message='') -> Dict[str, Any]:
    """构造统一规则条目。

    字段口径：
    - uid            全局唯一标识：{category}:{scope}:{rule_id}
    - db_types       适用数据库类型列表（标准类型键）
    - category       规则分类（RULE_CATEGORIES）
    - rule_id        来源中的规则 ID / 参数名（跨数据库不唯一，故 uid 需含 scope）
    - name           中文名称（表格主显示）
    - condition_text 判定条件的中文描述（表格主显示）
    - operator       判断运算符（>=、<=、=、!=、>、<、LIKE、动态 等）
    - expected       正常期望值
    - warn/crit_threshold  预警/严重阈值（无则空串）
    - current_threshold    当前生效阈值（仅实时监控类从运行时配置读取）
    - risk           风险等级枚举（RISK_LABELS）
    - enabled_state  enabled / disabled / pending（待核实）
    - in_realtime / in_inspection / in_alert  参与环节
    - has_collect    True / False / 'pending'（待核实）
    - ui_configurable 是否支持现有界面配置
    """
    dt = sorted({norm_db_type(x) for x in db_types if x})
    return {
        'uid': uid,
        'db_types': dt,
        'category': category,
        'category_label': CATEGORY_LABELS.get(category, category),
        'rule_id': rule_id,
        'name': name,
        'name_en': name_en,
        'metric': metric,
        'unit': unit,
        'condition_text': condition_text,
        'operator': operator,
        'expected': str(expected) if expected not in (None, '') else '',
        'warn_threshold': str(warn_threshold) if warn_threshold not in (None, '') else '',
        'crit_threshold': str(crit_threshold) if crit_threshold not in (None, '') else '',
        'current_threshold': str(current_threshold) if current_threshold not in (None, '') else '',
        'risk': risk,
        'risk_label': RISK_LABELS.get(risk, risk),
        'enabled': bool(enabled),
        'enabled_state': enabled_state if enabled_state in ENABLED_STATES else 'enabled',
        'enabled_state_label': enabled_state_label(
            enabled_state if enabled_state in ENABLED_STATES else 'enabled'),
        'source': source,
        'source_label': source_label,
        'source_line': str(source_line) if source_line not in (None, '') else '',
        'collect_method': collect_method,
        'collect_cycle': collect_cycle,
        'in_realtime': bool(in_realtime),
        'in_inspection': bool(in_inspection),
        'in_alert': bool(in_alert),
        'has_collect': has_collect,
        'ui_configurable': bool(ui_configurable),
        'effect_state': effect_state if effect_state in EFFECT_STATES else 'active',
        'effect_state_label': EFFECT_LABELS.get(effect_state, effect_state),
        'effect_conditions': effect_conditions,
        'alert_capable': alert_capable,
        'config_method': config_method,
        'description': description,
        'remark': remark,
        # 原始运行时告警消息模板（只读保留，不作为判定条件展示）
        'alert_message': alert_message,
    }


# ═══════════════════════════════════════════════════════════
#  1. 实时监控（大屏阈值 + 服务告警规则）
# ═══════════════════════════════════════════════════════════

# 大屏采集家族 → 标准数据源类型（与 screen_metrics._DB_FAMILY +
# queries.normalize_db_type + native_collect.NATIVE_DB_TYPES 对齐）
_FAMILY_TYPES = {
    'mysql': ['mysql', 'mariadb', 'oceanbase', 'tidb', 'starrocks', 'tdsqlc_mysql'],
    'pg':    ['pg', 'ivorysql', 'kingbase', 'halodb', 'hgdb', 'uxdb', 'vastbase'],
    'oracle': ['oracle', 'oracle_jdbc'],
    'sqlserver': ['sqlserver', 'sqlserver_jdbc'],
    'dm': ['dm'],
    'gbase': ['gbase'],
    'db2': ['db2'],
    'clickhouse': ['clickhouse'],
}
_ALL_SQL_TYPES = (
    _FAMILY_TYPES['mysql'] + _FAMILY_TYPES['pg'] + _FAMILY_TYPES['oracle']
    + _FAMILY_TYPES['sqlserver'] + ['dm', 'gbase', 'db2', 'clickhouse', 'yashandb']
)
_NOSQL_TYPES = ['mongodb', 'redis', 'redis-cluster']

_RT_SOURCE = 'modules/monitor/screen_metrics.py'
_RT_SOURCE_LABEL = '实时监控阈值配置'
_RT_CYCLE = '随大屏监控采集周期（默认 10s，可在监控设置调整）'


def _collect_realtime(th: Dict[str, Any]) -> List[Dict]:
    """实时监控类规则：4 组大屏全局阈值（按语义展开）+ 2 条服务告警规则。

    阈值当前值读取 monitor_thresholds.json（DATA_DIR 用户副本优先，
    回退出厂默认），与 ScreenCollector._load_thresholds 同口径；
    服务规则阈值来自 metrics_collector._SERVICE_THRESHOLDS_DEFAULT。
    附件清单遗漏的 2 条服务规则（service_stopped / service_mem_high）在此补充。
    """
    out = []
    w_conn = th.get('warn_conn_util', 80.0)
    c_conn = th.get('crit_conn_util', 95.0)
    w_tbs = th.get('warn_tbs_free', 30.0)
    c_tbs = th.get('crit_tbs_free', 15.0)
    w_lag = th.get('warn_repl_lag', 30.0)
    c_lag = th.get('crit_repl_lag', 300.0)
    w_lock = th.get('warn_locks', 10.0)
    w_mem = th.get('warn_service_mem_mb', 1024.0)
    c_mem = th.get('crit_service_mem_mb', 4096.0)
    stop_lvl = th.get('service_stop_level', 'crit')
    stop_risk = 'critical' if str(stop_lvl).lower() == 'crit' else 'high'

    # 注意：category 以位置参数传入，不放这里以免与位置参数冲突
    # 实时阈值规则均参与大屏状态派生与告警事件（alert_capable=True）
    common = dict(source=_RT_SOURCE, source_label=_RT_SOURCE_LABEL,
                  collect_cycle=_RT_CYCLE, alert_capable=True,
                  config_method='阈值来自 monitor_thresholds.json 运行时配置'
                                '（DATA_DIR 用户副本优先于出厂默认）；规则定义只读，'
                                '阈值可通过配置文件调整。')

    # R1 连接使用率（全部类型：SQL 族走连接模板，NoSQL 走原生采集）
    out.append(_rule(
        'realtime:global:conn_util',
        _ALL_SQL_TYPES + _NOSQL_TYPES, 'realtime', 'conn_util', '连接使用率',
        metric='当前连接数（会话数）与最大连接容量之比',
        unit='%', operator='>=',
        condition_text=f'使用率 ≥ {w_conn:g}% 预警 · ≥ {c_conn:g}% 严重',
        expected=f'≤ {w_conn:g}%', warn_threshold=w_conn, crit_threshold=c_conn,
        current_threshold=f'预警 {w_conn:g}% / 严重 {c_conn:g}%',
        risk='graded', in_realtime=True, in_alert=True,
        ui_configurable=True,
        collect_method='SQL 族：information_schema/pg_stat_activity 等连接视图；'
                       'NoSQL：mongo serverStatus.connections / redis INFO clients',
        description='反映实例连接容量压力，使用率过高会拒绝新连接。',
        remark='MySQL 族与 NoSQL 采集通道不同但共用同一组阈值。'
               'YashanDB 未注册大屏采集模板，连接指标采集能力待核实。',
        effect_state='active', **common))

    # R2a 表空间剩余率（Oracle / DM / DB2）
    out.append(_rule(
        'realtime:oracle_dm_db2:tbs_free',
        ['oracle', 'oracle_jdbc', 'dm', 'db2'], 'realtime', 'tbs_free', '表空间剩余率',
        metric='有数据的表空间中剩余率最小值', unit='%', operator='<=',
        condition_text=f'剩余率 ≤ {w_tbs:g}% 预警 · ≤ {c_tbs:g}% 严重',
        expected=f'≥ {w_tbs:g}%', warn_threshold=w_tbs, crit_threshold=c_tbs,
        current_threshold=f'预警 {w_tbs:g}% / 严重 {c_tbs:g}%',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='大屏采集通道查询表空间容量视图（DBA_TABLESPACE/表空间剩余百分比）',
        description='表空间剩余空间不足会导致写入失败或扩展受阻。',
        remark='取全部表空间中剩余率最小值参与判定。',
        effect_state='active', **common))

    # R2b SQL Server 文件剩余可扩展比例（复用空间规则）
    out.append(_rule(
        'realtime:sqlserver:tbs_free',
        ['sqlserver', 'sqlserver_jdbc'], 'realtime', 'tbs_free', '文件剩余可扩展比例',
        metric='数据库文件剩余可扩展空间比例（复用空间规则）', unit='%',
        operator='<=',
        condition_text=f'剩余比例 ≤ {w_tbs:g}% 预警 · ≤ {c_tbs:g}% 严重',
        expected=f'≥ {w_tbs:g}%', warn_threshold=w_tbs, crit_threshold=c_tbs,
        current_threshold=f'预警 {w_tbs:g}% / 严重 {c_tbs:g}%',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='大屏采集通道查询 sys.database_files 等文件容量视图',
        description='文件自动扩展余量不足时，大事务或增长可能失败。',
        remark='文件未设置明确上限时可能无有效百分比（显示 —）。',
        effect_state='active', **common))

    # R2c Redis 内存剩余率（复用空间规则）
    out.append(_rule(
        'realtime:redis:tbs_free',
        ['redis', 'redis-cluster'], 'realtime', 'tbs_free', '内存剩余率',
        metric='已用内存与 maxmemory 上限之比（复用空间规则）', unit='%',
        operator='<=',
        condition_text=f'剩余率 ≤ {w_tbs:g}% 预警 · ≤ {c_tbs:g}% 严重',
        expected=f'≥ {w_tbs:g}%', warn_threshold=w_tbs, crit_threshold=c_tbs,
        current_threshold=f'预警 {w_tbs:g}% / 严重 {c_tbs:g}%',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='原生采集通道 redis INFO memory（used_memory / maxmemory）',
        description='内存接近上限会触发键淘汰或 OOM。',
        remark='需要实例设置 maxmemory 上限，否则无有效百分比。',
        effect_state='active', **common))

    # R3a MySQL 族复制延迟
    out.append(_rule(
        'realtime:mysql_family:repl_lag',
        ['mysql', 'mariadb', 'tidb', 'oceanbase', 'tdsqlc_mysql'], 'realtime', 'repl_lag', '主从复制延迟',
        metric='复制延迟秒数（MySQL 采集族取首行 seconds_behind）', unit='秒',
        operator='>=',
        condition_text=f'延迟 ≥ {w_lag:g}s 预警 · ≥ {c_lag:g}s 严重',
        expected=f'< {w_lag:g}s', warn_threshold=w_lag, crit_threshold=c_lag,
        current_threshold=f'预警 {w_lag:g}s / 严重 {c_lag:g}s',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='SHOW SLAVE STATUS / SHOW REPLICA STATUS（Seconds_Behind_Master）',
        description='复制延迟过大会导致读库数据陈旧、切换风险升高。',
        remark='衍生类型（OceanBase/TiDB/TDSQL-C）能否返回有效数据取决于实际复制架构和版本。',
        effect_state='conditional',
        effect_conditions='需要复制/容灾拓扑（主从、Data Guard 等）；无复制架构时该指标为空、不参与判定。',
        **common))

    # R3b PG 族流复制回放延迟
    out.append(_rule(
        'realtime:pg_family:repl_lag',
        _FAMILY_TYPES['pg'], 'realtime', 'repl_lag', '流复制回放延迟',
        metric='备库回放延迟（PG 采集族取最大 replay_lag）', unit='秒',
        operator='>=',
        condition_text=f'延迟 ≥ {w_lag:g}s 预警 · ≥ {c_lag:g}s 严重',
        expected=f'< {w_lag:g}s', warn_threshold=w_lag, crit_threshold=c_lag,
        current_threshold=f'预警 {w_lag:g}s / 严重 {c_lag:g}s',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='pg_stat_replication 回放延迟字段（NULL 按 0 处理）',
        description='回放延迟过大说明备库跟不上主库写入。',
        remark='衍生库需验证视图兼容性；uxdb 走 JDBC 通道时通用模板隔离，大屏增量不采集（能力缺失）。',
        effect_state='conditional',
        effect_conditions='需要流复制拓扑；uxdb 经 JDBC 通道时大屏增量不采集（能力缺失待核实）。',
        **common))

    # R3c Oracle DG 复制延迟
    out.append(_rule(
        'realtime:oracle:repl_lag',
        ['oracle', 'oracle_jdbc'], 'realtime', 'repl_lag', 'DG 复制延迟',
        metric='Data Guard 传输延迟与应用延迟中较大有效值', unit='秒',
        operator='>=',
        condition_text=f'延迟 ≥ {w_lag:g}s 预警 · ≥ {c_lag:g}s 严重',
        expected=f'< {w_lag:g}s', warn_threshold=w_lag, crit_threshold=c_lag,
        current_threshold=f'预警 {w_lag:g}s / 严重 {c_lag:g}s',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='v$archive_dest / v$archive_dest_status 传输与应用延迟解析',
        description='DG 延迟过大影响容灾 RPO。',
        remark='仅 Data Guard 环境有值；非 DG 环境该指标为空不参与判定。',
        effect_state='conditional',
        effect_conditions='仅 Data Guard 环境有值；非 DG 环境指标为空不参与判定。',
        **common))

    # R3d 其他复制延迟（DM/DB2/ClickHouse/MongoDB）
    out.append(_rule(
        'realtime:dm_db2_clickhouse_mongodb:repl_lag',
        ['dm', 'db2', 'clickhouse', 'mongodb'], 'realtime', 'repl_lag', '复制延迟',
        metric='各库原生复制延迟（HADR / 副本集 optime 差 / replica 延迟）',
        unit='秒', operator='>=',
        condition_text=f'延迟 ≥ {w_lag:g}s 预警 · ≥ {c_lag:g}s 严重',
        expected=f'< {w_lag:g}s', warn_threshold=w_lag, crit_threshold=c_lag,
        current_threshold=f'预警 {w_lag:g}s / 严重 {c_lag:g}s',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='DM HADR 视图 / DB2 HADR 快照 / ClickHouse system.replicas / MongoDB replSetGetStatus',
        description='复制链路延迟影响高可用与数据一致性。',
        remark='仅在获得有效复制数据时适用；无复制架构的实例该指标为空。',
        effect_state='conditional',
        effect_conditions='需要对应库的复制架构（HADR/副本集/replica）；无复制架构时指标为空。',
        **common))

    # R3e Redis 主从状态与延迟
    out.append(_rule(
        'realtime:redis:repl_lag',
        ['redis', 'redis-cluster'], 'realtime', 'repl_lag', '主从复制延迟',
        metric='非集群主节点读取 slave lag；集群按成员分别采集', unit='秒',
        operator='>=',
        condition_text=f'延迟 ≥ {w_lag:g}s 预警 · ≥ {c_lag:g}s 严重',
        expected=f'< {w_lag:g}s', warn_threshold=w_lag, crit_threshold=c_lag,
        current_threshold=f'预警 {w_lag:g}s / 严重 {c_lag:g}s',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='原生采集通道 redis INFO replication',
        description='主从延迟过大影响读扩展一致性。',
        remark='主从断链时可能使用 999999 占位值，不代表真实延迟。',
        effect_state='conditional',
        effect_conditions='需要主从/集群拓扑；断链时占位值 999999 不代表真实延迟。',
        **common))

    # R4a 锁等待/阻塞数
    out.append(_rule(
        'realtime:global:lock_waits',
        (_FAMILY_TYPES['pg'] + _FAMILY_TYPES['oracle'] + _FAMILY_TYPES['sqlserver']
         + ['dm', 'gbase', 'db2']), 'realtime', 'lock_waits', '锁等待或阻塞数',
        metric='等待锁、阻塞请求或被阻塞会话数量', unit='个', operator='>=',
        condition_text=f'阻塞数 ≥ {w_lock:g} 预警 · 无独立严重值',
        expected=f'< {w_lock:g}', warn_threshold=w_lock, crit_threshold='',
        current_threshold=f'预警 {w_lock:g}',
        risk='high', enabled_state='enabled', in_realtime=True, in_alert=True,
        ui_configurable=True,
        collect_method='pg_locks / v$session 阻塞链 / sys.dm_tran_locks 等锁视图统计',
        description='锁等待堆积会造成 SQL 排队与吞吐下降。',
        remark='不同库统计口径不同（等待锁/阻塞请求/被阻塞会话），须以实际采集通道为准。',
        effect_state='active', **common))

    # R4b ClickHouse 未完成 mutation 数（复用锁等待阈值）
    out.append(_rule(
        'realtime:clickhouse:lock_waits',
        ['clickhouse'], 'realtime', 'lock_waits', '未完成 mutation 数',
        metric='system.mutations 中未完成 mutation 数量（复用锁等待阈值）',
        unit='个', operator='>=',
        condition_text=f'mutation 数 ≥ {w_lock:g} 预警 · 无独立严重值',
        expected=f'< {w_lock:g}', warn_threshold=w_lock, crit_threshold='',
        current_threshold=f'预警 {w_lock:g}',
        risk='high', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='system.mutations 状态统计',
        description='mutation 积压说明后台合并任务跟不上写入。',
        remark='该值并非行锁等待数量，复用 warn_locks 阈值。',
        effect_state='active', **common))

    # R5 服务停止告警（附件遗漏，本次补充；来源 metrics_collector.evaluate_host_service_alerts）
    out.append(_rule(
        'realtime:host:service_stopped',
        _ALL_SQL_TYPES + _NOSQL_TYPES, 'realtime', 'service_stopped', '数据库服务停止告警',
        metric='宿主上数据库服务（Windows 服务/进程口径）运行状态', unit='',
        operator='=', expected='Running',
        condition_text='自动启动（Auto）服务未运行即告警；手动启动服务停止仅在被显式点名时告警；Disabled 永不告警',
        warn_threshold='', crit_threshold=stop_lvl,
        current_threshold=f'告警级别 {stop_lvl}',
        risk=stop_risk, in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='宿主采集：服务/进程状态（status、start_mode）',
        description='服务停止是最直接的可用性故障，需第一时间告警。',
        source='modules/pro/metrics_collector.py',
        source_label='服务告警规则（宿主采集）',
        collect_cycle=_RT_CYCLE,
        alert_capable=True,
        config_method='告警级别 service_stop_level 来自 monitor_thresholds.json '
                      '运行时配置；服务发现口径由宿主采集通道决定（只读）。',
        effect_state='conditional',
        effect_conditions='依赖宿主服务采集通道：Windows 经 PowerShell CIM/Get-Process 产出 host_services；'
                           '纯 Linux 通道无服务数据、规则不触发；共享宿主进程（svchost）无法按服务拆分。',
        remark='阈值 service_stop_level 与大屏阈值同文件（monitor_thresholds.json）。附件清单遗漏，本次补充。'))

    # R6 服务内存过高（附件遗漏，本次补充）
    out.append(_rule(
        'realtime:host:service_mem_high',
        _ALL_SQL_TYPES + _NOSQL_TYPES, 'realtime', 'service_mem_high', '数据库服务内存过高',
        metric='数据库服务对应进程工作集内存', unit='MB', operator='>=',
        condition_text=f'工作集内存 ≥ {w_mem:g}MB 预警 · ≥ {c_mem:g}MB 严重',
        expected=f'< {w_mem:g}MB', warn_threshold=w_mem, crit_threshold=c_mem,
        current_threshold=f'预警 {w_mem:g}MB / 严重 {c_mem:g}MB',
        risk='graded', in_realtime=True, in_alert=True, ui_configurable=True,
        collect_method='宿主采集：服务对应进程工作集内存（两帧采样）',
        description='服务内存持续过高提示泄漏或配置不当，可能诱发 OOM。',
        source='modules/pro/metrics_collector.py',
        source_label='服务告警规则（宿主采集）',
        collect_cycle=_RT_CYCLE,
        alert_capable=True,
        config_method='阈值 warn_service_mem_mb / crit_service_mem_mb 来自 '
                      'monitor_thresholds.json 运行时配置（只读）。',
        effect_state='conditional',
        effect_conditions='依赖宿主进程工作集内存采集（Windows PowerShell / Linux psutil 通道）；'
                           '共享宿主进程无法精确拆分到单个服务。',
        remark='共享宿主进程（如 svchost.exe）无法精确拆分到单个服务，告警文案已标注口径。附件清单遗漏，本次补充。'))

    return out


# ═══════════════════════════════════════════════════════════
#  2. 巡检规则（pro/rules/builtin/*.yaml，经 RuleEngine 加载）
# ═══════════════════════════════════════════════════════════

_OP_RE = re.compile(r'(<=|>=|==|!=|<|>|=~|\bLIKE\b|\bis\b|\bin\b)')


def _extract_operator(condition: str) -> str:
    """从 YAML condition 表达式提取首个比较运算符（仅展示用，不执行）。"""
    if not condition:
        return ''
    m = _OP_RE.search(condition)
    return m.group(1) if m else ''


def _collect_inspection_yaml() -> List[Dict]:
    """巡检 YAML 规则：复用 RuleEngine 的加载方式（safe_load + overrides）。"""
    try:
        from modules.pro.rule_engine import RuleEngine
        eng = RuleEngine()
    except Exception as e:  # 容错：YAML/引擎异常不影响其他分类
        print(f'[RulesCatalog] 巡检规则加载失败: {e}')
        return []
    disabled = set((eng.overrides or {}).get('disabled_ids', []) or [])
    out = []
    for r in eng.builtin_rules + eng.custom_rules:
        rid = str(r.get('id') or '').strip()
        if not rid:
            continue
        src = str(r.get('_source') or '')
        scope = os.path.splitext(os.path.basename(src))[0] or 'builtin'
        enabled = bool(r.get('enabled', True)) and rid not in disabled
        state = 'enabled' if enabled else 'disabled'
        name = str(r.get('name_zh') or r.get('name') or rid)
        desc = str(r.get('description_zh') or r.get('description') or '')
        cond = str(r.get('condition') or '')
        sev = str(r.get('severity') or 'medium').lower()
        if sev not in RISK_LABELS:
            sev = 'medium'
        out.append(_rule(
            f'inspection:{scope}:{rid}', r.get('db_types') or [], 'inspection',
            rid, name,
            condition_text=desc or cond, operator=_extract_operator(cond),
            expected='', risk=sev, enabled=enabled, enabled_state=state,
            source=src.replace('\\', '/'), source_label='巡检规则 YAML',
            collect_method='巡检 context 数据键（由巡检引擎采集后经规则引擎求值）',
            collect_cycle='随数据库巡检执行（手动/定时巡检）',
            in_inspection=True, has_collect='pending', ui_configurable=False,
            effect_state='active', alert_capable=False,
            config_method='规则定义在巡检 YAML（modules/pro/rules/builtin/）；'
                          '可在 overrides.yaml 通过 disabled_ids 禁用规则。',
            description=desc,
            remark='默认启用不代表当前部署启用；overrides.yaml 可禁用。实际采集能力取决于巡检 context 是否提供对应数据键（待核实）。'))
    # 占位声明：oceanbase_oracle.yaml 显式标注为规则占位壳（0 条规则）
    out.append(_rule(
        'inspection:oceanbase_oracle:placeholder',
        ['oceanbase'], 'inspection', 'placeholder',
        'OceanBase Oracle 租户规则占位',
        condition_text='（占位规则：尚未定义具体巡检规则）',
        expected='', risk='n_a', enabled=True, enabled_state='n_a',
        source='modules/pro/rules/builtin/oceanbase_oracle.yaml',
        source_label='巡检规则 YAML',
        collect_method='—（占位，暂无采集逻辑）', collect_cycle='—',
        in_inspection=True, has_collect='pending', ui_configurable=False,
        effect_state='placeholder', alert_capable=False,
        effect_conditions='占位规则：YAML 显式声明为 OceanBase Oracle 租户（企业版）'
                           '规则占位壳，尚未定义具体规则，待补充后方可生效。',
        config_method='占位规则：待补充 YAML 规则定义并接入巡检链路后方可配置。',
        description='OceanBase Oracle 租户（企业版）规则占位壳：当前无生效规则，'
                    '待补充规则定义后接入巡检链路。',
        remark='占位规则（placeholder）：规则位已预留但实现为空。'))
    return out


# ═══════════════════════════════════════════════════════════
#  3. 内置判定（analyzer.py smart_analyze_* 结构化元数据）
# ═══════════════════════════════════════════════════════════

def _resolve_data_file(*rel_parts: str) -> str:
    """解析随包数据文件路径，兼容源码运行与 PyInstaller 冻结打包两种形态。

    候选顺序：
    1. 本文件同目录（源码运行 / one-folder 下模块资源随包复制的场景）；
    2. ``paths.PROJECT_ROOT/<rel>``（frozen one-folder 的资源根 _internal）；
    3. ``sys._MEIPASS/<rel>``（one-file 模式解压目录）。
    返回第一个存在的路径；都不存在时返回候选 1（保持原行为，由调用方容错）。
    """
    cands = [os.path.join(os.path.dirname(os.path.abspath(__file__)), *rel_parts),
             os.path.join(str(paths.PROJECT_ROOT), *rel_parts)]
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        cands.append(os.path.join(str(meipass), *rel_parts))
    for p in cands:
        if os.path.isfile(p):
            return p
    return cands[0]


_BUILTIN_JSON = _resolve_data_file('builtin_logic_rules.json')

# 内置判定复用关系（源码事实：smart_analyze_* 直接转调）
_BUILTIN_REUSE = {
    'pg': ['ivorysql', 'kingbase', 'halodb'],   # ivorysql/kingbase/halodb 复用 PG 规则
    'dm': ['yashandb'],                         # yashandb 复用 DM8 规则
    'mysql': ['mariadb', 'oceanbase'],          # mariadb 复用 MySQL 主规则 + extras；
                                               # oceanbase(MySQL 租户) 复用 MySQL 主规则
}

# Oracle 内置判定接入状态（源码审计结论）：
# smart_analyze_oracle 定义了 34 条判定，但主巡检链路（CLI/Web/AI 三链路共用
# main_oracle_full.py 构建的 context）仅提供 8 个 ora_ 键：
#   ora_version / ora_tablespace / ora_sessions / ora_sga_total /
#   ora_session_limit / ora_blocked / ora_deadlock / ora_long_trx（+ system_info）
# 下列规则依赖的 context 键未被任何采集链路提供，静态源码可确认当前无法触发
# （not_connected）；未列出的规则（bl_01/02/04/05/07-11/27-29）接入正常（active）。
_ORACLE_NOT_CONNECTED = {
    'oracle_bl_03': '巡检 context 未提供 ora_temp_ts 键（TEMP 表空间数据），判定分支永不执行。',
    'oracle_bl_06': '巡检 context 未提供 ora_process_limit 键（进程数上限），判定分支永不执行。',
    'oracle_bl_12': '巡检 context 未提供 ora_redo_logs 键（Redo 日志组），判定分支永不执行。',
    'oracle_bl_13': '巡检 context 未提供 ora_redo_logs 键（Redo 日志组状态），判定分支永不执行。',
    'oracle_bl_14': '巡检 context 未提供 ora_database 键（归档模式），判定分支永不执行。',
    'oracle_bl_15': '巡检 context 未提供 ora_backup 键（RMAN 备份），判定分支永不执行。',
    'oracle_bl_16': '巡检 context 未提供 ora_backup 键（RMAN 备份记录），判定分支永不执行。',
    'oracle_bl_17': '巡检 context 未提供 ora_dg_status / ora_dg_apply 键（DG 状态与应用），判定分支永不执行。',
    'oracle_bl_18': '巡检 context 未提供 ora_dg_status 键（DG 保护模式），判定分支永不执行。',
    'oracle_bl_19': '巡检 context 未提供 ora_dg_status 键（DG 保护模式），判定分支永不执行。',
    'oracle_bl_20': '巡检 context 未提供 ora_asm_diskgroup 键（ASM 磁盘组），判定分支永不执行。',
    'oracle_bl_21': '巡检 context 未提供 ora_asm_diskgroup 键（ASM 离线磁盘），判定分支永不执行。',
    'oracle_bl_22': '巡检 context 未提供 ora_flashback_area 键（闪回恢复区），判定分支永不执行。',
    'oracle_bl_23': '巡检 context 未提供 ora_invalid_cnt 键（无效对象），判定分支永不执行。',
    'oracle_bl_24': '巡检 context 未提供 ora_profile_pwd 键（Profile 密码策略），判定分支永不执行。',
    'oracle_bl_25': '巡检 context 未提供 ora_users 键（用户锁定状态），判定分支永不执行。',
    'oracle_bl_26': '巡检 context 未提供 ora_stale_stats 键（陈旧统计信息），判定分支永不执行。',
    'oracle_bl_30': '巡检 context 未提供 ora_undo_info 键（Undo 段），判定分支永不执行。',
    'oracle_bl_31': '巡检 context 未提供 ora_recyclebin 键（回收站），判定分支永不执行。',
    'oracle_bl_32': '巡检 context 未提供 ora_params 键（open_cursors 参数），判定分支永不执行。',
    'oracle_bl_33': '巡检 context 未提供 ora_params 键（audit_trail 参数），判定分支永不执行。',
    'oracle_bl_34': '巡检 context 未提供 ora_datafiles 键（数据文件状态），判定分支永不执行。',
}


def _collect_builtin_logic() -> List[Dict]:
    """内置判定：读取 builtin_logic_rules.json 元数据（与 analyzer.py 一致性由测试保障）。"""
    try:
        with open(_BUILTIN_JSON, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        print(f'[RulesCatalog] 内置判定元数据加载失败: {e}')
        return []
    out = []
    for r in data.get('rules') or []:
        dts = list(r.get('db_types') or [])
        # 按复用关系扩展适用类型（remark 说明来源）
        extra = []
        for d in dts:
            extra += _BUILTIN_REUSE.get(norm_db_type(d), [])
        all_types = sorted(set(dts + extra))
        reuse_note = ''
        if extra:
            reuse_note = '复用关系：' + '、'.join(
                f'{k} → {"/".join(v)}' for k, v in _BUILTIN_REUSE.items()
                if k in {norm_db_type(x) for x in dts})
        risk = str(r.get('risk') or 'medium')
        if risk not in RISK_LABELS:
            risk = 'medium'
        remark_parts = []
        if r.get('risk_note'):
            remark_parts.append(str(r['risk_note']))
        if reuse_note:
            remark_parts.append(reuse_note)
        if risk == 'dynamic':
            remark_parts.append('风险等级随指标值动态变化')
        # 生效状态：默认 active；Oracle 未接入判定集按源码审计结论标 not_connected
        rid_str = str(r.get('rule_id'))
        effect_state = 'active'
        effect_conditions = ''
        if rid_str in _ORACLE_NOT_CONNECTED:
            effect_state = 'not_connected'
            effect_conditions = _ORACLE_NOT_CONNECTED[rid_str]
            remark_parts.append('未接入：规则定义存在但巡检 context 缺少对应数据键')
        # 判定条件展示口径：condition（可读判定逻辑）为主，
        # 运算符/期望值/阈值取审计字段；原始告警模板保留在 alert_message。
        cond = str(r.get('condition') or r.get('condition_text') or '')
        op = str(r.get('operator') or '').strip()
        if not op:
            op = _extract_operator(cond) or _extract_operator(
                str(r.get('condition_raw') or ''))
        if not op:
            op = '动态' if risk in ('dynamic', 'graded') else ''
        out.append(_rule(
            f"builtin:{r.get('func', 'generic')}:{rid_str}",
            all_types, 'builtin',
            rid_str, str(r.get('name') or rid_str),
            name_en=str(r.get('name_raw') or ''),
            metric=str(r.get('metric') or ''), unit=str(r.get('unit') or ''),
            condition_text=cond, operator=op,
            expected=str(r.get('expected') or ''),
            warn_threshold=str(r.get('warn_threshold') or ''),
            crit_threshold=str(r.get('crit_threshold') or ''),
            risk=risk,
            source=str(r.get('source') or 'modules/inspection/analyzer.py'),
            source_label=f"巡检代码内置判定（{r.get('func', '?')}）",
            collect_method='巡检 context 数据键（smart_analyze 代码分支判断）',
            collect_cycle='随数据库巡检执行（手动/定时巡检）',
            in_inspection=True, has_collect='pending', ui_configurable=False,
            effect_state=effect_state, effect_conditions=effect_conditions,
            alert_capable=False,
            config_method='判定逻辑硬编码于 analyzer.py 对应 smart_analyze_* 函数；'
                          '阈值未开放界面配置（修改需改源码）。',
            source_line=str(r.get('line') or ''),
            description=str(r.get('description') or cond),
            alert_message=str(r.get('alert_message') or ''),
            remark='；'.join(remark_parts)))
    # 占位声明：smart_analyze_sqlserver 为空实现（源码事实），SQL Server 族
    # 无内置判定规则（附件亦无该类），以占位条目显式标注避免误判为遗漏。
    out.append(_rule(
        'builtin:smart_analyze_sqlserver:placeholder',
        ['sqlserver', 'sqlserver_jdbc'], 'builtin', 'placeholder',
        'SQL Server 内置判定占位',
        condition_text='（占位规则：分析函数为空实现，尚无内置判定）',
        expected='', risk='n_a', enabled=True, enabled_state='n_a',
        source='modules/inspection/analyzer.py',
        source_label='巡检代码内置判定（smart_analyze_sqlserver）',
        collect_method='—（占位，暂无判定逻辑）', collect_cycle='—',
        in_inspection=True, has_collect='pending', ui_configurable=False,
        effect_state='placeholder', alert_capable=False,
        effect_conditions='占位规则：smart_analyze_sqlserver 当前为空实现，'
                           '待补充判定逻辑后方可生效。',
        config_method='占位规则：待补充 smart_analyze_sqlserver 判定逻辑。',
        description='SQL Server 族内置判定占位：分析函数存在但为空实现，'
                    '当前无生效的内置判定规则。',
        remark='占位规则（placeholder）：函数位已预留但实现为空；'
               'SQL Server 规则以巡检 YAML/参数基线/插件基线为主。'))
    return out


# ═══════════════════════════════════════════════════════════
#  4. 参数基线（inspection/dal.py 内置种子）
# ═══════════════════════════════════════════════════════════

_RISK_LEVEL_MAP = {'HIGH': 'high', 'MEDIUM': 'medium', 'LOW': 'low',
                   'CRITICAL': 'critical', 'INFO': 'info'}


def _map_risk_level(lv: str) -> str:
    return _RISK_LEVEL_MAP.get(str(lv or '').upper(), 'medium')


def _collect_param_baseline() -> List[Dict]:
    """参数基线：dal._builtin_default_baselines() 出厂种子（只读，不查用户库）。"""
    try:
        from modules.inspection.dal import _builtin_default_baselines
        seeds = _builtin_default_baselines()
    except Exception as e:
        print(f'[RulesCatalog] 参数基线种子加载失败: {e}')
        return []
    out = []
    for db_type, items in seeds.items():
        for it in items:
            pn = str(it.get('param_name') or '')
            if not pn:
                continue
            op = str(it.get('operator') or '')
            exp = str(it.get('expected_value') or '')
            risk = _map_risk_level(it.get('risk_level'))
            out.append(_rule(
                f'param_baseline:{norm_db_type(db_type)}:{pn}', [db_type],
                'param_baseline', pn, pn,
                name_en=pn,
                condition_text=f'{op} {exp}'.strip(), operator=op,
                expected=exp, risk=risk,
                source='modules/inspection/dal.py', source_label='参数基线种子（内置默认）',
                collect_method=f"巡检执行 query_sql：{str(it.get('query_sql') or '')[:120]}",
                collect_cycle='随数据库巡检执行（参数基线检查）',
                in_inspection=True, has_collect=True, ui_configurable=True,
                effect_state='active', alert_capable=False,
                config_method='出厂种子来自 dal._builtin_default_baselines()；'
                              '用户可在「基线配置管理」页查看/修改当前配置值。',
                description=str(it.get('description_zh') or it.get('description_en') or ''),
                remark='出厂默认值；用户可在「基线配置管理」页查看/修改当前配置值。'))
    return out


# ═══════════════════════════════════════════════════════════
#  5. 插件基线（plugins/enabled/*/baseline*.json）
# ═══════════════════════════════════════════════════════════

def _collect_plugin_baseline() -> List[Dict]:
    """插件基线：复用 pluginkit 插件发现，读取 enabled 插件目录的基线数据文件。"""
    try:
        from modules.pluginkit.loader import discover_plugins
        plugins = [p for p in discover_plugins() if p.get('enabled') and p.get('db_type')]
    except Exception as e:
        print(f'[RulesCatalog] 插件发现失败: {e}')
        return []
    out = []
    for p in plugins:
        pdir = p.get('path') or os.path.join('plugins', 'enabled', str(p.get('db_type')))
        if not os.path.isabs(pdir):
            pdir = os.path.join(str(paths.PROJECT_ROOT), pdir)
        db_type = str(p.get('db_type'))
        try:
            files = sorted(f for f in os.listdir(pdir)
                           if f.startswith('baseline') and f.endswith('.json'))
        except Exception:
            continue
        # 读取插件主源码，判断基线文件是否被实际引用（未引用 → 待核实）
        try:
            with open(os.path.join(pdir, 'main_plugin.py'), 'r', encoding='utf-8') as f:
                plugin_src = f.read()
        except Exception:
            plugin_src = ''
        for fname in files:
            fpath = os.path.join(pdir, fname)
            try:
                with open(fpath, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            except Exception as e:
                print(f'[RulesCatalog] 插件基线读取失败 {fpath}: {e}')
                continue
            items = data if isinstance(data, list) else (data.get('baselines') or [])
            referenced = fname in plugin_src
            for it in items:
                if not isinstance(it, dict):
                    continue
                pn = str(it.get('param_name') or '')
                if not pn:
                    continue
                op = str(it.get('operator') or '')
                exp = str(it.get('expected_value') or '')
                risk = _map_risk_level(it.get('risk_level'))
                remark = ''
                state = 'enabled'
                if not referenced:
                    state = 'pending'
                    remark = (f'基线文件 {fname} 未被插件代码引用'
                              '（疑似遗留文件），是否实际生效待核实。')
                vmin = it.get('expected_value_min')
                vmax = it.get('expected_value_max')
                cond = f'{op} {exp}'.strip()
                if vmin is not None or vmax is not None:
                    cond += f'（范围 {vmin if vmin is not None else ""}~{vmax if vmax is not None else ""}）'
                out.append(_rule(
                    f'plugin_baseline:{db_type}:{fname}:{pn}', [db_type],
                    'plugin_baseline', pn, pn, name_en=pn,
                    condition_text=cond, operator=op, expected=exp, risk=risk,
                    enabled=(state == 'enabled'), enabled_state=state,
                    source=f'plugins/enabled/{os.path.basename(os.path.dirname(pdir))}/{fname}'
                           .replace('\\\\', '/'),
                    source_label='插件参数基线',
                    collect_method=f"插件巡检执行 query_sql：{str(it.get('query_sql') or '')[:110]}",
                    collect_cycle='随插件巡检执行',
                    in_inspection=True, has_collect=True, ui_configurable=False,
                    effect_state=('active' if referenced else 'pending'),
                    alert_capable=False,
                    effect_conditions=('' if referenced else
                                       f'基线文件 {fname} 未被插件主代码引用，是否随巡检执行待核实。'),
                    config_method='基线定义在插件目录的 baseline*.json；'
                                  '界面未开放配置，修改需编辑插件文件。',
                    description=str(it.get('description_zh') or it.get('description_en') or ''),
                    remark=remark))
    return out


# ═══════════════════════════════════════════════════════════
#  6. 参数建议（inspection/config_baseline.py *_BASELINE_RULES）
# ═══════════════════════════════════════════════════════════

# 各建议清单 → 适用的标准数据库类型（按 baseline.reuse 复用关系扩展）
_SUGGESTION_SCOPE = {
    'MYSQL_BASELINE_RULES': ['mysql', 'mariadb', 'oceanbase', 'starrocks', 'tdsqlc_mysql'],
    'PG_BASELINE_RULES': ['pg', 'ivorysql', 'kingbase', 'halodb',
                          'hgdb', 'uxdb', 'vastbase'],
    'ORACLE_BASELINE_RULES': ['oracle', 'oracle_jdbc'],
    'DM_BASELINE_RULES': ['dm'],
    'SQLSERVER_BASELINE_RULES': ['sqlserver'],
    'TIDB_BASELINE_RULES': ['tidb'],
    'YASHANDB_BASELINE_RULES': ['yashandb'],
}


def _collect_param_suggestion() -> List[Dict]:
    """参数建议：config_baseline 的 *_BASELINE_RULES 推荐值定义（只读元数据）。"""
    try:
        import modules.inspection.config_baseline as cb
    except Exception as e:
        print(f'[RulesCatalog] 参数建议加载失败: {e}')
        return []
    out = []
    for list_name, scope in _SUGGESTION_SCOPE.items():
        rules = getattr(cb, list_name, None)
        if not isinstance(rules, list):
            continue
        for tup in rules:
            try:
                pname, sql, _calc, unit, desc = (list(tup) + [None] * 5)[:5]
            except Exception:
                continue
            if not pname:
                continue
            out.append(_rule(
                f'param_suggestion:{list_name.split("_")[0].lower()}:{pname}',
                scope, 'param_suggestion', str(pname), str(pname), name_en=str(pname),
                unit=str(unit or ''),
                condition_text=f'推荐值按实例规模动态计算（{desc}）' if desc else '推荐值按实例规模动态计算',
                operator='≈', expected='动态推荐值', risk='n_a',
                source='modules/inspection/config_baseline.py',
                source_label='参数建议（推荐值计算）',
                collect_method=f'巡检时连接实例读取当前值并与推荐值对比：{str(sql or "")[:100]}',
                collect_cycle='随数据库巡检执行（配置基线检查）',
                in_inspection=True, has_collect=True, ui_configurable=False,
                effect_state='defined', alert_capable=False,
                effect_conditions='输出为参数推荐建议（非阈值告警）；推荐值按实例规模动态计算，无通过/失败判定。',
                config_method='推荐值由 config_baseline.py 按实例规模（数据量/QPS/内存）'
                              '动态计算；不支持手工配置。',
                description=str(desc or ''),
                remark='参数推荐值不是监控告警阈值；推荐值由函数按实例规模（数据量/QPS/内存）计算。'))
    return out


# ═══════════════════════════════════════════════════════════
#  归集入口（带缓存与失效检测）
# ═══════════════════════════════════════════════════════════

_CACHE: Dict[str, Any] = {'ts': 0.0, 'rules': [], 'sigs': None}
_CACHE_TTL = 60.0  # 秒；TTL 内直接命中缓存，避免每次请求重扫文件


def _source_signature() -> Tuple[float, ...]:
    """所有规则来源文件的 mtime 签名（变化 → 缓存失效重采）。"""
    root = str(paths.PROJECT_ROOT)
    sigs = []
    watched = [
        os.path.join(root, 'modules', 'monitor', 'monitor_thresholds.json'),
        os.path.join(root, 'modules', 'monitor', 'builtin_logic_rules.json'),
        os.path.join(str(paths.DATA_DIR), 'monitor_thresholds.json'),
    ]
    for p in watched:
        try:
            sigs.append(os.path.getmtime(p))
        except OSError:
            sigs.append(0.0)
    # YAML 目录与插件基线目录用 (文件名, mtime) 对签名
    for d in (os.path.join(root, 'modules', 'pro', 'rules', 'builtin'),):
        try:
            for f in sorted(os.listdir(d)):
                if f.endswith(('.yaml', '.yml')):
                    fp = os.path.join(d, f)
                    sigs.append(os.path.getmtime(fp))
        except OSError:
            pass
    try:
        plug_root = os.path.join(root, 'plugins', 'enabled')
        for pb in sorted(os.listdir(plug_root)):
            pd = os.path.join(plug_root, pb)
            if not os.path.isdir(pd):
                continue
            for f in sorted(os.listdir(pd)):
                if f.startswith('baseline') and f.endswith('.json'):
                    sigs.append(os.path.getmtime(os.path.join(pd, f)))
    except OSError:
        pass
    return tuple(sigs)


def _load_runtime_thresholds() -> Dict[str, Any]:
    """读取大屏/服务阈值当前运行时值（DATA_DIR 用户副本 → 出厂默认）。"""
    th: Dict[str, Any] = {}
    factory = os.path.join(str(paths.PROJECT_ROOT), 'modules', 'monitor',
                           'monitor_thresholds.json')
    user = os.path.join(str(paths.DATA_DIR), 'monitor_thresholds.json')
    for p in (user, factory):
        try:
            with open(p, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict):
                th.update(d)
                break
        except Exception:
            continue
    return th


def get_rules_catalog(force: bool = False) -> List[Dict]:
    """返回统一规则清单（全量）。带 TTL + 源文件签名缓存。"""
    now = time.time()
    if (not force and _CACHE['rules']
            and now - _CACHE['ts'] < _CACHE_TTL
            and _CACHE['sigs'] == _source_signature()):
        return _CACHE['rules']
    th = _load_runtime_thresholds()
    rules: List[Dict] = []
    # 每个分类独立容错：任一来源失败不影响整页
    for collector in (_collect_realtime, _collect_inspection_yaml,
                      _collect_builtin_logic, _collect_param_baseline,
                      _collect_plugin_baseline, _collect_param_suggestion):
        try:
            rules += collector(th) if collector is _collect_realtime else collector()
        except Exception as e:
            print(f'[RulesCatalog] 分类 {collector.__name__} 采集失败: {e}')
    _CACHE.update({'ts': now, 'rules': rules, 'sigs': _source_signature()})
    return rules


def get_db_type_options() -> List[Dict]:
    """数据库类型下拉选项：复用数据源管理注册机制（内置+插件），不写死前端。"""
    try:
        from modules.db_types.dbtype_registry import load_all_db_types
        metas = load_all_db_types()
    except Exception as e:
        print(f'[RulesCatalog] 数据库类型加载失败: {e}')
        metas = []
    opts = []
    for m in metas:
        opts.append({
            'db_type': m.db_type,
            'label': m.label or m.db_type,
            'is_plugin': m.is_plugin,
            'compat_tag': m.compat_tag or '',
        })
    return opts


def category_counts(rules: List[Dict], db_type: str = '') -> Dict[str, int]:
    """按分类统计数量（含 all）。db_type 非空时只统计该类型。"""
    counts = {k: 0 for k, _ in RULE_CATEGORIES}
    for r in rules:
        if db_type and db_type not in r['db_types']:
            continue
        counts['all'] = counts.get('all', 0) + 1
        counts[r['category']] = counts.get(r['category'], 0) + 1
    return counts


def effect_state_counts(rules: List[Dict], db_type: str = '') -> Dict[str, int]:
    """按生效状态统计数量。db_type 非空时只统计该类型。"""
    counts = {k: 0 for k in EFFECT_STATES}
    for r in rules:
        if db_type and db_type not in r['db_types']:
            continue
        st = r.get('effect_state') or 'active'
        counts[st] = counts.get(st, 0) + 1
    return counts


def query_rules(rules: List[Dict], *, db_type: str = '', category: str = '',
                risk: str = '', enabled_state: str = '', effect_state: str = '',
                q: str = '', sort: str = '', desc: bool = False,
                page: int = 1, page_size: int = 50) -> Dict[str, Any]:
    """组合筛选 + 排序 + 分页。返回 {items, total, page, page_size, counts}。"""
    matched = filter_rules(rules, db_type=db_type, category=category,
                           risk=risk, enabled_state=enabled_state,
                           effect_state=effect_state, q=q)
    # 分类统计随当前筛选结果（含关键字搜索）动态联动；
    # type_counts 保留该数据库类型全量口径（供「数据库规则总数」展示）。
    counts = category_counts(matched)
    type_counts = category_counts(rules, db_type=db_type)
    # 排序
    if sort:
        reverse = desc
        if sort == 'seq':
            matched = sorted(matched, key=lambda r: r['uid'], reverse=reverse)
        elif sort == 'db_type':
            matched = sorted(matched, key=lambda r: (r['db_types'][0] if r['db_types'] else ''), reverse=reverse)
        elif sort == 'category':
            matched = sorted(matched, key=lambda r: (CATEGORY_KEYS.index(r['category'])
                                                     if r['category'] in CATEGORY_KEYS else 99), reverse=reverse)
        elif sort == 'risk':
            order = {'critical': 0, 'high': 1, 'medium': 2, 'low': 3, 'info': 4,
                     'graded': 5, 'dynamic': 6, 'n_a': 7}
            matched = sorted(matched, key=lambda r: order.get(r['risk'], 9), reverse=reverse)
        elif sort == 'name':
            matched = sorted(matched, key=lambda r: r['name'], reverse=reverse)
    total = len(matched)
    page = max(1, int(page or 1))
    page_size = int(page_size or 50)
    if page_size not in (20, 50, 100, 200):
        page_size = 50
    start = (page - 1) * page_size
    return {
        'items': matched[start:start + page_size],
        'total': total,
        'page': page,
        'page_size': page_size,
        'pages': max(1, (total + page_size - 1) // page_size),
        'counts': counts,
        'type_counts': type_counts,
    }


def filter_rules(rules: List[Dict], *, db_type: str = '', category: str = '',
                 risk: str = '', enabled_state: str = '', effect_state: str = '',
                 q: str = '') -> List[Dict]:
    """组合筛选（无分页），供查询与导出共用。"""
    out = rules
    if db_type:
        out = [r for r in out if db_type in r['db_types']]
    if category and category != 'all':
        out = [r for r in out if r['category'] == category]
    if risk:
        out = [r for r in out if r['risk'] == risk]
    if enabled_state:
        out = [r for r in out if r['enabled_state'] == enabled_state]
    if effect_state:
        out = [r for r in out if r['effect_state'] == effect_state]
    if q:
        ql = q.strip().lower()
        filtered = []
        for r in out:
            hay = ' '.join([
                r['name'], r.get('name_en') or '', r['rule_id'],
                r.get('metric') or '', r.get('unit') or '',
                r.get('operator') or '', r.get('expected') or '',
                r.get('warn_threshold') or '', r.get('crit_threshold') or '',
                r.get('current_threshold') or '',
                r['condition_text'], r.get('description') or '',
                r.get('category_label') or '', r.get('risk_label') or '',
                r.get('effect_state_label') or '',
                r.get('effect_conditions') or '', r.get('remark') or '',
                r.get('source_label') or '', r.get('source') or '',
                ' '.join(r['db_types']),
            ]).lower()
            if ql in hay:
                filtered.append(r)
        out = filtered
    return out


def get_rule(uid: str) -> Optional[Dict]:
    """按 uid 取单条规则详情。"""
    for r in get_rules_catalog():
        if r['uid'] == uid:
            return r
    return None


# ═══════════════════════════════════════════════════════════
#  导出（Excel / JSON）
# ═══════════════════════════════════════════════════════════

# 导出列定义：(表头, 取值键, 是否特殊渲染)
EXPORT_COLUMNS = [
    ('序号',              '_seq',        False),
    ('数据库类型',        'db_types',    True),
    ('规则分类',          'category_label', False),
    ('规则名称',          'name',        False),
    ('规则唯一标识',      'uid',         False),
    ('指标说明',          'metric',      False),
    ('指标单位',          'unit',        False),
    ('判断条件',          'condition_text', False),
    ('正常期望值',        'expected',    False),
    ('预警阈值',          'warn_threshold', False),
    ('严重阈值',          'crit_threshold', False),
    ('当前生效阈值',      'current_threshold', False),
    ('风险等级',          'risk_label',  True),
    ('启用状态',          'enabled_state_label', False),
    ('告警消息模板(原始)', 'alert_message', False),
    ('是否支持实时告警',  'alert_capable', True),
    ('规则来源',          'source_label', False),
    ('是否参与实时监控',  'in_realtime', True),
    ('是否参与数据库巡检', 'in_inspection', True),
    ('是否参与外部告警',  'in_alert',    True),
    ('备注',              'remark',      False),
]

_RISK_FILL = {
    'critical': 'FDE2E2', 'high': 'FDE2E2', 'medium': 'FFF3CD',
    'low': 'DDEBF7', 'info': 'E2E3E5', 'graded': 'E2E3E5',
    'dynamic': 'E2E3E5', 'n_a': 'F2F2F2',
}


def _export_row_values(r: Dict, seq: int) -> List[Any]:
    """把统一规则条目转成导出行（含展示口径转换）。"""
    vals = []
    for _header, key, _special in EXPORT_COLUMNS:
        if key == '_seq':
            vals.append(seq)
        elif key == 'db_types':
            vals.append('、'.join(r['db_types']) if r['db_types'] else '—')
        elif key == 'risk_label':
            vals.append(r.get('risk_label') or r.get('risk') or '—')
        elif key == 'enabled_state_label':
            # 启用状态中文标签（含 n_a 不适用）；pending 显示「—」
            vals.append(enabled_state_label(r.get('enabled_state')))
        elif key == 'alert_capable':
            vals.append('是' if r.get('alert_capable') else '否')
        elif key in ('in_realtime', 'in_inspection', 'in_alert'):
            vals.append('是' if r.get(key) else '否')
        else:
            v = r.get(key)
            vals.append(v if v not in (None, '') else '—')
    return vals


def _sheet_safe(value: str, used: set) -> str:
    """Excel 工作表名合法化（≤31字符，去除 []:*?/\\ ，去重）。"""
    s = re.sub(r'[\[\]:*?/\\]', '-', str(value or 'Sheet')).strip() or 'Sheet'
    s = s[:31]
    base, i = s, 2
    while s.lower() in used:
        suffix = f'~{i}'
        s = base[:31 - len(suffix)] + suffix
        i += 1
    used.add(s.lower())
    return s


def build_export_workbook(rules: List[Dict], *, all_databases: bool = False):
    """生成 Excel 导出工作簿（BytesIO）。

    - 全部数据库导出：第一个工作表「规则汇总」（各类型×分类统计），
      随后按数据库类型分工作表；
    - 单类型/筛选导出：仅一个明细工作表。
    样式：表头加粗+背景色、冻结表头、自动筛选、自动列宽、长文本换行、
    风险等级着色；字符串以 = + - @ 开头时加前缀防公式注入。
    """
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head_font = Font(bold=True, color='FFFFFF', size=11)
    head_fill = PatternFill('solid', fgColor='102E42')
    thin = Side(style='thin', color='D9D9D9')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical='top')

    def _fill_sheet(ws, rows_data, headers):
        for c, h in enumerate(headers, 1):
            cell = ws.cell(row=1, column=c, value=h)
            cell.font = head_font
            cell.fill = head_fill
            cell.alignment = Alignment(wrap_text=True, vertical='center')
            cell.border = border
        for ridx, row in enumerate(rows_data, 2):
            for cidx, v in enumerate(row, 1):
                if isinstance(v, str) and v[:1] in ('=', '+', '-', '@'):
                    v = "'" + v  # 防 Excel 公式注入
                cell = ws.cell(row=ridx, column=cidx, value=v)
                cell.alignment = wrap
                cell.border = border
        ws.freeze_panes = 'A2'
        if rows_data:
            ws.auto_filter.ref = f'A1:{get_column_letter(len(headers))}{len(rows_data) + 1}'
        # 自动列宽（按内容估算，中文字符按 2 倍宽）
        widths = {}
        for cidx, h in enumerate(headers, 1):
            w = sum(2 if ord(ch) > 127 else 1 for ch in str(h))
            for row in rows_data[:200]:
                if cidx <= len(row):
                    v = row[cidx - 1]
                    lw = max(sum(2 if ord(ch) > 127 else 1 for ch in str(part))
                             for part in str(v).split('\n')) if v is not None else 0
                    w = max(w, lw)
            widths[cidx] = min(max(w + 2, 8), 60)
        for cidx, w in widths.items():
            ws.column_dimensions[get_column_letter(cidx)].width = w

    headers = [h for h, _k, _s in EXPORT_COLUMNS]
    used_names = set()

    if all_databases:
        # 规则汇总 sheet
        ws = wb.active
        ws.title = _sheet_safe('规则汇总', used_names)
        sum_headers = ['数据库类型', '全部规则', '实时监控', '巡检规则', '内置判定',
                       '参数基线', '插件基线', '参数建议']
        sum_rows = []
        types = sorted({t for r in rules for t in r['db_types']})
        for t in types:
            sub = [r for r in rules if t in r['db_types']]
            cc = category_counts(sub)
            sum_rows.append([t, cc.get('all', 0)] +
                            [cc.get(k, 0) for k in CATEGORY_KEYS])
        sum_rows.append(['合计（去重）', len(rules)] +
                        [sum(1 for r in rules if r['category'] == k) for k in CATEGORY_KEYS])
        _fill_sheet(ws, sum_rows, sum_headers)
        # 按数据库类型分 sheet
        for t in types:
            sub = [r for r in rules if t in r['db_types']]
            w = wb.create_sheet(_sheet_safe(t, used_names))
            _fill_sheet(w, [_export_row_values(r, i + 1) for i, r in enumerate(sub)],
                        headers)
    else:
        ws = wb.active
        ws.title = _sheet_safe('规则清单', used_names)
        _fill_sheet(ws, [_export_row_values(r, i + 1) for i, r in enumerate(rules)],
                    headers)

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def build_export_json(rules: List[Dict], *, scope: str, db_type: str = '',
                      category: str = '') -> Dict[str, Any]:
    """生成规范化 JSON 导出载荷（不含敏感信息；为后续导入/迁移保留扩展字段）。

    用户侧导出不包含生效状态/接入状态字段（内部核查字段仅存于接口与报告）；
    接口兼容性：API /api/monitor/rules* 仍返回完整内部字段。
    """
    _effect_keys = ('effect_state', 'effect_state_label', 'effect_conditions')
    return {
        'format': 'raccoonx-monitoring-rules',
        'format_version': 1,
        'exported_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'scope': scope,
        'filter': {'db_type': db_type or 'all', 'category': category or 'all'},
        'counts': {'total': len(rules), **category_counts(rules)},
        'rules': [{k: v for k, v in r.items() if k not in _effect_keys}
                  for r in rules],
    }