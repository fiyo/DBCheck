# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
DBCheck 增强智能分析模块
========================
提供三个核心能力：
1. smart_analyze_mysql / smart_analyze_pg  —— 16+ 条风险规则 + 修复 SQL
2. HistoryManager   —— 历史指标存储与趋势数据生成
3. AIAdvisor        —— AI 诊断适配器（支持本地 Ollama 与在线模型）

安全说明：
- AI 诊断功能仅支持本地部署的 Ollama，不支持任何远程 AI API
- 所有数据在本地处理，不会发送到第三方服务器
"""

from modules.core.paths import PROJECT_ROOT, DBC_CONFIG_PATH
import os
import json
import time
import hashlib
from datetime import datetime

# 忽略的挂载点（外接 ISO/Media 光盘等分区，不应计入磁盘使用率）
IGNORE_MOUNTS = {'/mnt/iso', '/media', '/run/media', '/iso', '/cdrom'}


# ═══════════════════════════════════════════════════════
#  1. 智能风险分析（MySQL）
# ═══════════════════════════════════════════════════════

def smart_analyze_mysql(context: dict) -> list:
    """
    对 MySQL 巡检结果执行 15+ 条增强风险规则分析。

    在原有 3 条规则基础上扩展到覆盖：连接、缓存、日志、锁、
    慢查询、用户安全、复制、磁盘、内存等关键维度。

    每条结果字典包含：
        col1  - 风险项名称
        col2  - 风险等级（高风险/中风险/低风险/建议）
        col3  - 详细描述
        col4  - 处理优先级（高/中/低）
        col5  - 负责人（DBA/系统管理员）
        fix_sql - 修复参考 SQL（可直接复制执行，可为空字符串）
    """
    issues = []

    def _val(key, sub='Value', default=None):
        """从 context 中安全取单值"""
        data = context.get(key, [])
        if data and isinstance(data, list) and data[0]:
            return data[0].get(sub, default)
        return default

    def _mysql_version() -> int:
        """返回 MySQL 主版本号（5 或 8），用于版本差异化处理"""
        # context['version'] = [{'VERSION': '8.0.36'}] — 大写 VERSION 键
        _v_list = context.get('version')
        if _v_list and _v_list[0]:
            ver_str = str(_v_list[0].get('VERSION') or _v_list[0].get('version') or '')
        else:
            ver_str = ''
        if not ver_str or ver_str == 'Unknown':
            return 5  # 默认保守假设
        try:
            return int(ver_str.split('.')[0])
        except Exception:
            return 5

    def _int(v, default=0):
        try:
            return int(str(v).replace(',', ''))
        except Exception:
            return default

    def _float(v, default=0.0):
        try:
            return float(str(v).replace(',', '').replace('%', ''))
        except Exception:
            return default

    # ── 1. 连接数使用率 ──────────────────────────────────
    max_used = _int(_val('max_used_connections'))
    max_conn = _int(_val('max_connections'), 151)
    if max_conn > 0:
        conn_pct = max_used / max_conn * 100
        if conn_pct > 90:
            issues.append({
                'col1': '连接数使用率', 'col2': '高风险',
                'col3': f'历史最大连接数使用率高达 {conn_pct:.1f}%（{max_used}/{max_conn}），极有可能出现拒绝连接',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': f'SET GLOBAL max_connections = {min(max_conn * 2, 2000)};'
            })
        elif conn_pct > 80:
            issues.append({
                'col1': '连接数使用率', 'col2': '中风险',
                'col3': f'连接数使用率达 {conn_pct:.1f}%（{max_used}/{max_conn}），建议提前关注',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': f'SET GLOBAL max_connections = {int(max_conn * 1.5)};'
            })

    # ── 2. 当前活跃连接异常进程 ─────────────────────────
    processlist = context.get('processlist', [])
    long_queries = [p for p in processlist if _int(p.get('Time', 0)) > 60 and p.get('Command', '') not in ('Sleep', 'Binlog Dump')]
    if long_queries:
        issues.append({
            'col1': '长时间运行的 SQL', 'col2': '高风险',
            'col3': f'发现 {len(long_queries)} 个执行超过 60 秒的 SQL，可能导致锁等待和性能下降',
            'col4': '高', 'col5': 'DBA',
            'fix_sql': '\n'.join([f"KILL {p.get('Id', '')}; -- {str(p.get('Info',''))[:60]}" for p in long_queries[:5]])
        })

    # ── 3. 慢查询日志未开启 ──────────────────────────────
    slow_log = _val('slow_query_log')
    if slow_log and str(slow_log).upper() in ('OFF', '0'):
        issues.append({
            'col1': '慢查询日志未开启', 'col2': '建议',
            'col3': '慢查询日志已关闭，无法追踪性能问题，建议开启',
            'col4': '低', 'col5': 'DBA',
            'fix_sql': "SET GLOBAL slow_query_log = 'ON';\nSET GLOBAL long_query_time = 1;"
        })

    # ── 4. binlog 未开启（生产环境风险） ────────────────
    log_bin = _val('log_bin')
    if log_bin and str(log_bin).upper() in ('OFF', '0'):
        issues.append({
            'col1': 'binlog 未开启', 'col2': '中风险',
            'col3': 'binlog 未开启，无法实现基于时间点的数据恢复，生产环境建议开启',
            'col4': '中', 'col5': 'DBA',
            'fix_sql': '-- 需在 my.cnf 中添加：\n-- log_bin = /var/log/mysql/mysql-bin.log\n-- server-id = 1\n-- 然后重启 MySQL'
        })

    # ── 5. binlog 过期时间 ── [已移至 config_baseline，由基线检查统一管理]
    # ── 6. InnoDB 缓冲池大小 ── [已移至 config_baseline，由基线检查统一管理]

    # ── 7. 查询缓存行为检查（仅 MySQL 5.x，baseline 数值对比不覆盖此行为检查）
    mysql_ver = _mysql_version()
    if mysql_ver < 8:
        query_cache = context.get('query_cache', [])
        for row in query_cache:
            if row.get('Variable_name') == 'query_cache_type' and str(row.get('Value', '')).upper() == 'ON':
                issues.append({
                    'col1': '查询缓存已开启（不建议）', 'col2': '建议',
                    'col3': 'query_cache 在高并发场景下会造成严重锁竞争，MySQL 8.0 已彻底移除该特性，建议关闭',
                    'col4': '低', 'col5': 'DBA',
                    'fix_sql': "SET GLOBAL query_cache_type = 0;\nSET GLOBAL query_cache_size = 0;"
                })
                break

    # ── 8. 表锁等待比例 ──────────────────────────────────
    immediate = _int(_val('table_locks_immediate'))
    waited = _int(_val('table_locks_waited'))
    if immediate + waited > 0:
        lock_pct = waited / (immediate + waited) * 100
        if lock_pct > 5:
            issues.append({
                'col1': '表锁等待比例过高', 'col2': '高风险',
                'col3': f'表锁等待比例达 {lock_pct:.2f}%（等待次数 {waited}），存在大量锁竞争',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 排查锁等待来源：\nSHOW FULL PROCESSLIST;\nSHOW OPEN TABLES WHERE In_use > 0;\nSELECT * FROM information_schema.INNODB_LOCKS;'
            })

    # ── 8.1 InnoDB 锁等待链检测 ──────────────────────────
    lock_chain = context.get('innodb_lock_chain', [])
    if lock_chain:
        max_wait = max((int(row.get('waiting_seconds', 0) or 0) for row in lock_chain), default=0)
        if max_wait > 10:
            issues.append({
                'col1': f'InnoDB 锁等待链（{len(lock_chain)} 条）', 'col2': '高风险',
                'col3': f'发现 {len(lock_chain)} 条行锁等待链，最长等待 {max_wait} 秒（阻塞线程 {lock_chain[0].get("blocking_thread", "?")} → 被阻塞线程 {lock_chain[0].get("waiting_thread", "?")}），严重影响并发性能',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 查看阻塞会话详情：\nSELECT * FROM information_schema.INNODB_TRX WHERE trx_mysql_thread_id = {bt};\n-- 如需终止阻塞事务：\n-- KILL {bt};'.format(bt=lock_chain[0].get('blocking_thread', '?'))
            })
        elif max_wait > 0:
            issues.append({
                'col1': f'InnoDB 锁等待（{len(lock_chain)} 条）', 'col2': '中风险',
                'col3': f'发现 {len(lock_chain)} 条行锁等待，最长等待 {max_wait} 秒，建议关注阻塞事务',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 查看锁等待链：\nSELECT * FROM information_schema.INNODB_TRX;\nSELECT * FROM performance_schema.data_lock_waits;'
            })

    # ── 8.2 长事务检测 ──────────────────────────────────
    long_trx = context.get('innodb_long_trx', [])
    if long_trx:
        max_dur = max((int(row.get('trx_duration_sec', 0) or 0) for row in long_trx), default=0)
        issues.append({
            'col1': f'发现 {len(long_trx)} 个长事务（>60秒）', 'col2': '高风险',
            'col3': f'发现 {len(long_trx)} 个运行超过 60 秒的事务，最长持续 {max_dur} 秒（TRX_ID={long_trx[0].get("trx_id", "?")}），可能持有锁并导致其他会话阻塞',
            'col4': '高', 'col5': 'DBA',
            'fix_sql': '-- 查看长事务详情：\nSELECT trx_id, trx_mysql_thread_id, trx_query, TIMESTAMPDIFF(SECOND, trx_started, NOW()) AS duration_sec\nFROM information_schema.INNODB_TRX\nWHERE TIMESTAMPDIFF(SECOND, trx_started, NOW()) > 60;\n-- 如需终止：KILL <thread_id>;'
        })

    # ── 8.3 InnoDB 死锁检测 ──────────────────────────────
    deadlock_data = context.get('innodb_deadlock_status', [])
    if deadlock_data and isinstance(deadlock_data, list) and deadlock_data:
        first_row = deadlock_data[0] if deadlock_data else {}
        # SHOW ENGINE INNODB STATUS 返回 Status 列
        status_text = str(first_row.get('Status', first_row.get('status', '')))
        if 'LATEST DETECTED DEADLOCK' in status_text.upper():
            # 提取死锁时间戳
            import re
            deadlock_ts = ''
            ts_match = re.search(r'(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})', status_text)
            if ts_match:
                deadlock_ts = ts_match.group(1)
            issues.append({
                'col1': 'InnoDB 检测到死锁', 'col2': '高风险',
                'col3': f'InnoDB 引擎检测到死锁（时间：{deadlock_ts or "最近"}），死锁涉及的事务已被自动回滚，请检查应用层事务逻辑',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 查看死锁详情：\nSHOW ENGINE INNODB STATUS\\G\n-- 查看锁等待信息：\nSELECT * FROM performance_schema.data_lock_waits;'
            })

    # ── 8.4 锁类型分布 ──────────────────────────────────
    lock_stats = context.get('innodb_lock_type_stats', [])
    if lock_stats:
        total_locks = sum(int(row.get('lock_count', 0) or 0) for row in lock_stats)
        if total_locks > 50:
            stats_desc = ', '.join(f"{row.get('lock_mode','?')}x{row.get('lock_count','?')}" for row in lock_stats[:5])
            issues.append({
                'col1': f'InnoDB 锁数量较多（{total_locks} 个）', 'col2': '中风险',
                'col3': f'当前 InnoDB 持有 {total_locks} 个锁，分布：{stats_desc}，锁数量偏高可能影响并发性能',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 查看锁分布详情：\nSELECT lock_type, lock_mode, COUNT(*) AS cnt FROM performance_schema.data_locks GROUP BY lock_type, lock_mode ORDER BY cnt DESC;'
            })
    aborted = _int(_val('aborted_connections'))
    if aborted > 100:
        issues.append({
            'col1': '异常中止连接数较多', 'col2': '中风险',
            'col3': f'累计中止连接数达 {aborted}，可能存在连接池配置异常或网络问题',
            'col4': '中', 'col5': 'DBA',
            'fix_sql': '-- 查看详情：\nSHOW GLOBAL STATUS LIKE "Aborted%";\n-- 检查 interactive_timeout / wait_timeout 设置：\nSHOW VARIABLES LIKE "%timeout%";'
        })

    # ── 10. 数据库用户安全 ───────────────────────────────
    users = context.get('mysql_users', [])
    # mysql_users 查询返回列名：col1=用户, col2=主机, col4=插件, col7=是否设置密码(1/0)
    _SYS_USERS = ('mysql.sys', 'mysql.session', 'mysql.infoschema')
    for u in users:
        uname = str(u.get('col1') or u.get('User') or '')
        host = str(u.get('col2') or u.get('Host') or '')
        plugin = str(u.get('col4') or u.get('plugin') or '')
        # 空密码判定：优先使用查询内置的 col7（has_password 标志），回退到 authentication_string
        has_pwd = u.get('col7')
        if has_pwd is None:
            auth = str(u.get('authentication_string') or '')
            has_pwd = bool(auth.strip())
        if not has_pwd and uname and uname not in _SYS_USERS:
            issues.append({
                'col1': f'用户 {uname}@{host} 空密码', 'col2': '高风险',
                'col3': f'数据库用户 {uname}@{host} 未设置密码，存在严重安全风险',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': f"ALTER USER '{uname}'@'{host}' IDENTIFIED BY '强密码请替换';"
            })
        # 允许所有主机连接
        if host == '%' and uname == 'root':
            issues.append({
                'col1': 'root 用户允许所有主机连接', 'col2': '高风险',
                'col3': "root@'%' 允许从任意主机登录，存在严重安全风险，建议限制为本地",
                'col4': '高', 'col5': 'DBA',
                'fix_sql': "-- 删除 root@% 并仅保留 root@localhost：\nDROP USER 'root'@'%';\nCREATE USER 'root'@'localhost' IDENTIFIED BY '强密码请替换';\nGRANT ALL PRIVILEGES ON *.* TO 'root'@'localhost' WITH GRANT OPTION;"
            })

    # ── 11. 复制延迟 ─────────────────────────────────────
    slave_status = context.get('slave_status', [])
    if slave_status and slave_status[0]:
        lag = _int(slave_status[0].get('Seconds_Behind_Master', 0))
        sql_running = str(slave_status[0].get('Slave_SQL_Running', ''))
        io_running = str(slave_status[0].get('Slave_IO_Running', ''))
        if sql_running.upper() != 'YES' or io_running.upper() != 'YES':
            issues.append({
                'col1': '复制线程异常', 'col2': '高风险',
                'col3': f'复制状态异常：IO线程={io_running}，SQL线程={sql_running}',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': 'SHOW SLAVE STATUS\\G\n-- 如需重启复制：\nSTOP SLAVE; START SLAVE;'
            })
        elif lag > 60:
            issues.append({
                'col1': '主从复制延迟过高', 'col2': '中风险',
                'col3': f'从库延迟 {lag} 秒，数据同步滞后，读操作可能读到旧数据',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': 'SHOW SLAVE STATUS\\G\nSHOW PROCESSLIST;'
            })

    # ── 12. table_open_cache 命中率 ── [已移至 config_baseline，由基线检查统一管理]

    # ── 13. 内存使用率 ────────────────────────────────────
    mem_usage = _float(context.get('system_info', {}).get('memory', {}).get('usage_percent', 0))
    if mem_usage > 90:
        issues.append({
            'col1': '系统内存使用率', 'col2': '高风险',
            'col3': f'系统内存使用率 {mem_usage:.1f}%，超过 90% 可能触发 OOM Killer',
            'col4': '高', 'col5': '系统管理员',
            'fix_sql': ''
        })
    elif mem_usage > 80:
        issues.append({
            'col1': '系统内存使用率', 'col2': '中风险',
            'col3': f'系统内存使用率 {mem_usage:.1f}%，建议关注内存增长趋势',
            'col4': '中', 'col5': '系统管理员',
            'fix_sql': ''
        })

    # ── 14. 磁盘使用率 ────────────────────────────────────
    for disk in context.get('system_info', {}).get('disk_list', []):
        usage = _float(disk.get('usage_percent', 0))
        mp = disk.get('mountpoint', '/')
        if mp in IGNORE_MOUNTS:
            continue
        if usage > 90:
            issues.append({
                'col1': f'磁盘空间紧张 ({mp})', 'col2': '高风险',
                'col3': f'磁盘 {mp} 使用率 {usage:.1f}%，可能导致数据库写入失败',
                'col4': '高', 'col5': '系统管理员',
                'fix_sql': f'-- 清理旧 binlog：\nPURGE BINARY LOGS BEFORE DATE_SUB(NOW(), INTERVAL 3 DAY);\n-- 查看数据库占用：\nSELECT table_schema, ROUND(SUM(data_length+index_length)/1024/1024,2) AS mb FROM information_schema.tables GROUP BY 1 ORDER BY 2 DESC LIMIT 10;'
            })
        elif usage > 80:
            issues.append({
                'col1': f'磁盘空间预警 ({mp})', 'col2': '中风险',
                'col3': f'磁盘 {mp} 使用率 {usage:.1f}%，建议及时清理或扩容',
                'col4': '中', 'col5': '系统管理员',
                'fix_sql': ''
            })

    # ── 15. innodb_flush_log_at_trx_commit ── [已移至 config_baseline，由基线检查统一管理]

    # ── 16. 字符集不一致 ──────────────────────────────────
    charset = _val('character_set_database')
    if charset and charset.lower() not in ('utf8mb4', 'utf8'):
        issues.append({
            'col1': '数据库字符集非 UTF8', 'col2': '建议',
            'col3': f'当前字符集为 {charset}，建议统一使用 utf8mb4 以支持 emoji 和多语言',
            'col4': '低', 'col5': 'DBA',
            'fix_sql': "-- 修改 my.cnf：\n-- character-set-server = utf8mb4\n-- collation-server = utf8mb4_unicode_ci"
        })

    # ── 17. 慢查询深度分析（P2）─────────────────────────────
    # 利用 performance_schema.events_statements_summary_by_digest 数据
    sq_result = context.get('slow_query_result', {})
    if sq_result:
        ext_available = sq_result.get('extension_available', {})
        # performance_schema 未开启时给出建议
        if not ext_available.get('performance_schema', False):
            issues.append({
                'col1': 'performance_schema 未开启', 'col2': '建议',
                'col3': 'performance_schema 未开启，无法进行慢查询深度分析。建议在 my.cnf 中添加 performance_schema=ON 并重启',
                'col4': '低', 'col5': 'DBA',
                'fix_sql': '-- 在 my.cnf 中添加后重启：\n-- performance_schema=ON\n-- 或在线启用（部分参数）：\n-- SET GLOBAL performance_schema_events_statements_history_size = 10000;'
            })

        top_latency = sq_result.get('top_sql_by_latency', [])
        full_scan = sq_result.get('full_table_scan_sql', [])
        top_lock = sq_result.get('top_sql_by_lock', [])

        # Top SQL 整体延迟偏高
        if top_latency:
            max_latency = max((float(x.get('total_time_sec') or 0) for x in top_latency), default=0)
            if max_latency > 300:  # > 5 分钟总延迟
                issues.append({
                    'col1': 'Top SQL 总体延迟偏高', 'col2': '高风险',
                    'col3': f'Top SQL 最高累计延迟 {max_latency:.1f} 秒，需重点关注最慢的查询',
                    'col4': '高', 'col5': 'DBA',
                    'fix_sql': '-- 查看最慢的 SQL：\n-- SELECT * FROM performance_schema.events_statements_summary_by_digest\n--   ORDER BY SUM_TIMER_WAIT DESC LIMIT 10;'
                })

        # 全表扫描 SQL
        if full_scan:
            scan_count = len(full_scan)
            worst = full_scan[0] if full_scan else {}
            issues.append({
                'col1': f'发现 {scan_count} 条全表扫描 SQL', 'col2': '高风险',
                'col3': f'最严重 SQL 扫描了 {worst.get("rows_scanned", 0)} 行但只返回 {worst.get("rows_sent", 0)} 行，过滤率 {(1 - float(worst.get("rows_sent", 1) / max(worst.get("rows_scanned", 1), 1)))*100:.1f}%，建议添加合适索引',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 查看全表扫描 SQL：\nSELECT DIGEST_TEXT, COUNT_STAR, SUM_ROWS_EXAMINED, SUM_ROWS_SENT\nFROM performance_schema.events_statements_summary_by_digest\nWHERE DIGEST_TEXT IS NOT NULL\nORDER BY SUM_ROWS_EXAMINED DESC LIMIT 10;\n-- 建议：分析 SQL 添加合适索引，或使用 STRAIGHT_JOIN / FORCE INDEX 强制使用索引'
            })

        # 锁等待严重
        if top_lock:
            lock_count = len(top_lock)
            worst_lock = top_lock[0] if top_lock else {}
            issues.append({
                'col1': f'发现 {lock_count} 条高锁等待 SQL', 'col2': '中风险',
                'col3': f'最严重 SQL 累计锁等待 {worst_lock.get("total_lock_sec", 0):.3f} 秒，建议检查锁竞争',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 查看锁等待：\nSELECT * FROM performance_schema.events_statements_summary_by_digest\n  WHERE SUM_LOCK_TIME > 0\n  ORDER BY SUM_LOCK_TIME DESC LIMIT 10;\n-- 结合 PROCESSLIST 确认阻塞源：\n-- SHOW FULL PROCESSLIST;'
            })

        # AI 诊断结果（如有）
        ai_diag = sq_result.get('ai_diagnosis', '')
        ai_rec = sq_result.get('ai_recommend', '')
        if ai_diag:
            # col3 = 诊断分析（诊断结果页展示）；fix = 处置建议（处置方案页展示）
            issues.append({
                'col1': 'AI 慢查询诊断', 'col2': 'AI 建议',
                'col3': ai_diag,
                'fix': ai_rec,
                'col4': '参考', 'col5': 'AI (Ollama)',
                'fix_sql': ''
            })

    # ── 插件规则检查（Pro 版）────────────────────────────
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('mysql', context)
        if plugin_issues:
            issues.extend(plugin_issues)
    except Exception:
        pass
    # ── 插件规则检查（Pro 版）──────────────────────────────
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('postgresql', context)
        if plugin_issues:
            issues.extend(plugin_issues)
    except Exception:
        pass
    return issues


# ═══════════════════════════════════════════════════════
#  2. 智能风险分析（PostgreSQL）
# ═══════════════════════════════════════════════════════

def smart_analyze_pg(context: dict) -> list:
    """
    对 PostgreSQL 巡检结果执行 15+ 条增强风险规则分析。
    """
    issues = []

    def _float(v, default=0.0):
        try:
            return float(str(v).replace(',', '').replace('%', ''))
        except Exception:
            return default

    def _int(v, default=0):
        try:
            return int(str(v).replace(',', ''))
        except Exception:
            return default

    def _setting(name):
        for item in context.get('pg_settings_key', []):
            if item.get('name') == name:
                return item.get('setting', None)
        return None

    # ── 1. 连接数使用率 ──────────────────────────────────
    pg_conn = context.get('pg_connections', [])
    if pg_conn and pg_conn[0]:
        usage_pct = _float(pg_conn[0].get('usage_percent', 0))
        used = _int(pg_conn[0].get('used_connections', 0))
        max_conn = _int(pg_conn[0].get('max_connections', 100))
        if usage_pct > 90:
            issues.append({
                'col1': 'report.pg_issue_conn_usage_high', 'col2': 'report.risk_high',
                'col3': f'连接使用率 {usage_pct:.1f}%（{used}/{max_conn}），接近上限将拒绝新连接',
                'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': f"-- 修改 postgresql.conf：\n-- max_connections = {min(max_conn * 2, 1000)}\n-- 建议同时使用 PgBouncer 连接池"
            })
        elif usage_pct > 80:
            issues.append({
                'col1': 'report.pg_issue_conn_usage_high', 'col2': 'report.risk_mid',
                'col3': f'连接使用率 {usage_pct:.1f}%（{used}/{max_conn}），建议关注',
                'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "SELECT pid, usename, application_name, state, query_start, query FROM pg_stat_activity WHERE state != 'idle' ORDER BY query_start;"
            })

    # ── 2. 缓存命中率 ────────────────────────────────────
    cache_hit = context.get('pg_cache_hit', [])
    for row in cache_hit:
        hit_rate = _float(row.get('cache_hit_ratio', 100))
        if hit_rate < 95:
            issues.append({
                'col1': 'report.pg_issue_cache_hit_low', 'col2': 'report.risk_high',
                'col3': f'缓存命中率仅 {hit_rate:.1f}%（建议 > 99%），大量数据从磁盘读取',
                'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 增大 shared_buffers（建议物理内存的 25%）：\n-- shared_buffers = 4GB  # 修改 postgresql.conf 后重启"
            })

    # ── 3. shared_buffers 偏小 ───────────────────────────
    sb = _setting('shared_buffers')
    if sb:
        # 单位：8KB pages
        sb_pages = _int(sb)
        sb_gb = sb_pages * 8 / 1024 / 1024
        if 0 < sb_gb < 1:
            issues.append({
                'col1': 'report.pg_issue_shared_buffers_small', 'col2': 'report.risk_mid',
                'col3': f'shared_buffers = {sb} pages（约 {sb_gb:.2f} GB），建议设为物理内存的 25%',
                'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 修改 postgresql.conf：\n-- shared_buffers = 4GB\n-- 需要重启 PostgreSQL"
            })

    # ── 4. 长时间运行的查询 ───────────────────────────────
    pg_proc = context.get('pg_processlist', [])
    long_queries = []
    for p in pg_proc:
        state = str(p.get('state', ''))
        dur = str(p.get('duration', ''))
        if state == 'active' and dur:
            # duration 格式：'0:01:23.456' 或 '00:00:05'
            try:
                parts = dur.split(':')
                secs = int(parts[-1].split('.')[0]) + int(parts[-2]) * 60
                if len(parts) >= 3:
                    secs += int(parts[-3]) * 3600
                if secs > 60:
                    long_queries.append(p)
            except Exception:
                pass
    if long_queries:
        issues.append({
            'col1': 'report.pg_issue_long_query', 'col2': 'report.risk_high',
            'col3': f'发现 {len(long_queries)} 个执行超过 60 秒的查询，可能持有锁',
            'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
            'fix_sql': '\n'.join([f"SELECT pg_terminate_backend({p.get('pid', '')});  -- {str(p.get('query',''))[:60]}" for p in long_queries[:5]])
        })

    # ── 5. 锁等待 ─────────────────────────────────────────
    for p in pg_proc:
        if str(p.get('wait_event_type', '')) == 'Lock':
            issues.append({
                'col1': 'report.pg_issue_lock_wait', 'col2': 'report.risk_mid',
                'col3': '当前有进程在等待锁释放，可能影响业务响应速度',
                'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "SELECT blocked_locks.pid AS blocked_pid, blocking_locks.pid AS blocking_pid,\n  blocked_activity.query AS blocked_query, blocking_activity.query AS blocking_query\nFROM pg_catalog.pg_locks blocked_locks\nJOIN pg_catalog.pg_stat_activity blocked_activity ON blocked_activity.pid = blocked_locks.pid\nJOIN pg_catalog.pg_locks blocking_locks ON blocking_locks.locktype = blocked_locks.locktype\n  AND blocking_locks.granted\nJOIN pg_catalog.pg_stat_activity blocking_activity ON blocking_activity.pid = blocking_locks.pid\nWHERE NOT blocked_locks.granted;"
            })
            break

    # ── 5.1 PostgreSQL 阻塞链检测 ───────────────────────
    pg_blocking = context.get('pg_blocking_chain', [])
    if pg_blocking:
        max_wait = max((float(row.get('blocked_seconds', 0) or 0) for row in pg_blocking), default=0)
        if max_wait > 10:
            issues.append({
                'col1': f'PostgreSQL 阻塞链（{len(pg_blocking)} 条）', 'col2': 'report.risk_high',
                'col3': f'发现 {len(pg_blocking)} 条锁阻塞链，最长等待 {max_wait:.0f} 秒（阻塞 PID {pg_blocking[0].get("blocking_pid", "?")} → 被阻塞 PID {pg_blocking[0].get("blocked_pid", "?")}），影响并发性能',
                'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': f"-- 终止阻塞进程(谨慎):\n-- SELECT pg_terminate_backend({pg_blocking[0].get('blocking_pid', '?')});"
            })
        else:
            issues.append({
                'col1': f'PostgreSQL 锁阻塞（{len(pg_blocking)} 条）', 'col2': 'report.risk_mid',
                'col3': f'发现 {len(pg_blocking)} 条锁阻塞，最长等待 {max_wait:.0f} 秒',
                'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "SELECT blocked_locks.pid AS blocked, blocking_locks.pid AS blocking, blocked_locks.locktype, blocked_locks.mode FROM pg_locks blocked_locks JOIN pg_locks blocking_locks ON blocked_locks.locktype = blocking_locks.locktype WHERE NOT blocked_locks.granted;"
            })

    # ── 5.2 PostgreSQL 死锁统计 ─────────────────────────
    pg_deadlock = context.get('pg_deadlock_count', [])
    if pg_deadlock:
        total_deadlocks = sum(int(row.get('deadlocks', 0) or 0) for row in pg_deadlock)
        db_names = ', '.join(f"{row.get('datname','?')}({row.get('deadlocks','0')})" for row in pg_deadlock[:3])
        issues.append({
            'col1': f'PostgreSQL 死锁（{total_deadlocks} 次）', 'col2': 'report.risk_high',
            'col3': f'数据库累计检测到 {total_deadlocks} 次死锁：{db_names}，请检查应用事务逻辑',
            'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
            'fix_sql': "-- 查看当前锁等待：\nSELECT * FROM pg_locks WHERE NOT granted;\n-- 查看长时间运行的事务：\nSELECT pid, now()-xact_start AS duration, query FROM pg_stat_activity WHERE xact_start IS NOT NULL AND state != 'idle' ORDER BY duration DESC;"
        })

    # ── 5.3 PostgreSQL 长事务检测 ───────────────────────
    pg_long_xact = context.get('pg_long_xact', [])
    if pg_long_xact:
        max_dur = max((float(row.get('xact_seconds', 0) or 0) for row in pg_long_xact), default=0)
        issues.append({
            'col1': f'发现 {len(pg_long_xact)} 个长事务（>60秒）', 'col2': 'report.risk_high',
            'col3': f'发现 {len(pg_long_xact)} 个超过 60 秒的事务，最长持续 {max_dur:.0f} 秒（PID={pg_long_xact[0].get("pid", "?")}），可能导致 autovacuum 阻塞和表膨胀',
            'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
            'fix_sql': "-- 查看长事务详情：\nSELECT pid, now()-xact_start AS duration, state, query FROM pg_stat_activity WHERE xact_start IS NOT NULL AND state != 'idle' ORDER BY duration DESC;\n-- 终止(谨慎): SELECT pg_terminate_backend(pid);"
        })
    # ── 6. 表空间使用率 ──────────────────────────────────
    pg_ts = context.get('pg_tablespace_size', [])
    for ts in pg_ts:
        ts_name = ts.get('tablespace_name', '?')
        size_bytes = _int(ts.get('size_bytes', 0))
        size_pretty = ts.get('size_pretty', '?')
        if size_bytes > 100 * 1024 * 1024 * 1024:  # 100GB
            issues.append({
                'col1': f'表空间 {ts_name} 较大', 'col2': 'report.risk_suggest',
                'col3': f'表空间 {ts_name} 大小 {size_pretty}，建议定期清理或归档历史数据',
                'col4': 'report.pg_fallback_priority_low', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': f"-- 查看表空间 {ts_name} 下的大对象：\nSELECT schemaname, tablename, pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size\nFROM pg_tables WHERE tablespace = '{ts_name}'\nORDER BY 3 DESC;"
            })

    # ── 7. WAL 状态与归档进度 ───────────────────────────
    wal_status = context.get('pg_wal_status', [])
    if wal_status and wal_status[0]:
        ws = wal_status[0]
        is_recovery = ws.get('is_in_recovery', False)
        current_lsn = ws.get('current_wal_lsn', '')
        if not is_recovery:
            issues.append({
                'col1': 'WAL 状态（主库）', 'col2': 'report.risk_suggest',
                'col3': f'当前 WAL LSN：{current_lsn}',
                'col4': 'report.pg_fallback_priority_low', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 查看 WAL 状态：\nSELECT pg_current_wal_lsn(), pg_switch_wal();"
            })
        else:
            last_received = ws.get('last_received', '')
            last_replayed = ws.get('last_replayed', '')
            issues.append({
                'col1': 'WAL 复制状态（备库）', 'col2': 'report.risk_suggest',
                'col3': f'备库 WAL 接收：{last_received}，回放：{last_replayed}',
                'col4': 'report.pg_fallback_priority_low', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 查看复制状态：\nSELECT * FROM pg_stat_replication;"
            })

    # ── 8. 数据库年龄（xid 回卷风险）───────────────────
    pg_age = context.get('pg_database_age', [])
    for db in pg_age:
        age = _int(db.get('age', 0))
        datname = db.get('datname', '?')
        if age > 1500000000:
            issues.append({
                'col1': 'report.pg_issue_xid_age_high', 'col2': 'report.risk_high',
                'col3': f'数据库 {datname} 事务 ID 年龄 {age}（> 15 亿），存在回卷风险！需立即执行 VACUUM FREEZE',
                'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 立即执行 VACUUM FREEZE：\nVACUUM FREEZE;"
            })
        elif age > 500000000:
            issues.append({
                'col1': 'report.pg_issue_xid_age_mid', 'col2': 'report.risk_mid',
                'col3': f'数据库 {datname} 事务 ID 年龄 {age}（> 5 亿），建议关注',
                'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 建议执行 VACUUM：\nVACUUM;"
            })

    # ── 9. pg_stat_statements 启用状态检查 ────────────────
    pgs_stats = context.get('pg_stat_statements_status', [])
    if pgs_stats:
        preload_ok = any('pg_stat_statements' in str(row.get('setting', '')) for row in pgs_stats if row.get('name') == 'shared_preload_libraries')
        ext_ok = any(row.get('setting') == 'installed' for row in pgs_stats if row.get('name') == 'pg_stat_statements')
        if not preload_ok or not ext_ok:
            issues.append({
                'col1': 'report.pg_issue_pg_stat_statements_off', 'col2': 'report.risk_suggest',
                'col3': f'pg_stat_statements 未正确配置（shared_preload 包含: {preload_ok}, 扩展安装: {ext_ok}），无法使用慢查询分析',
                'col4': 'report.pg_fallback_priority_low', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 1. 修改 postgresql.conf：\n-- shared_preload_libraries = pg_stat_statements\n-- 2. 重启 PostgreSQL\n-- 3. 执行：CREATE EXTENSION pg_stat_statements;"
            })

    # ── 10. 无效索引检查 ────────────────────────────────
    invalid_idx = context.get('pg_invalid_indexes', [])
    if invalid_idx:
        idx_list = ', '.join([str(row.get('schemaname','?')) + '.' + str(row.get('indexname','?')) for row in invalid_idx[:5]])
        issues.append({
            'col1': 'report.pg_issue_invalid_indexes', 'col2': 'report.risk_high',
            'col3': f'发现 {len(invalid_idx)} 个无效索引（indisvalid=false），影响查询计划。示例：{idx_list}',
            'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
            'fix_sql': "-- 查看无效索引：\nSELECT schemaname, relname FROM pg_index JOIN pg_class ON pg_class.oid = pg_index.indexrelid WHERE NOT indisvalid;\n-- 重建索引：\nREINDEX INDEX schema.idxname;"
        })


    pg_users = context.get('pg_users', [])
    superusers = [u for u in pg_users if str(u.get('superuser', '')).upper() in ('T', 'TRUE', 'YES', '1')]
    if len(superusers) > 2:
        issues.append({
            'col1': 'report.pg_issue_superuser_many', 'col2': 'report.risk_mid',
            'col3': f'发现 {len(superusers)} 个超级用户，建议最小化权限，超级用户仅用于管理',
            'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_dba',
            'fix_sql': "-- 查看超级用户：\nSELECT usename, usesuper FROM pg_user WHERE usesuper;\n-- 撤销多余超级权限：\nALTER USER username NOSUPERUSER;"
        })

    # ── 7. 归档日志 ───────────────────────────────────────
    archive = _setting('archive_mode')
    if archive and str(archive).lower() == 'off':
        issues.append({
            'col1': 'report.pg_issue_archive_mode_off', 'col2': 'report.risk_suggest',
            'col3': 'archive_mode=off，无法实现 PITR（时间点恢复），生产环境建议开启',
            'col4': 'report.pg_fallback_priority_low', 'col5': 'report.pg_fallback_owner_dba',
            'fix_sql': "-- 修改 postgresql.conf：\n-- archive_mode = on\n-- archive_command = 'cp %p /path/to/archive/%f'\n-- wal_level = replica\n-- 需要重启 PostgreSQL"
        })

    # ── 8. 磁盘使用率 ────────────────────────────────────
    for disk in context.get('system_info', {}).get('disk_list', []):
        usage = _float(disk.get('usage_percent', 0))
        mp = disk.get('mountpoint', '/')
        if mp in IGNORE_MOUNTS:
            continue
        if usage > 90:
            issues.append({
                'col1': 'report.pg_issue_disk_usage_high', 'col2': 'report.risk_high',
                'col3': f'磁盘 {mp} 使用率 {usage:.1f}%，可能导致数据库停止写入',
                'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_sysadmin',
                'fix_sql': "-- 查找大表：\nSELECT schemaname, tablename, pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size\nFROM pg_tables ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC LIMIT 10;"
            })
        elif usage > 80:
            issues.append({
                'col1': 'report.pg_issue_disk_warning', 'col2': 'report.risk_mid',
                'col3': f'磁盘 {mp} 使用率 {usage:.1f}%',
                'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_sysadmin',
                'fix_sql': ''
            })

    # ── 9. 内存使用率 ────────────────────────────────────
    mem_usage = _float(context.get('system_info', {}).get('memory', {}).get('usage_percent', 0))
    if mem_usage > 90:
        issues.append({
            'col1': 'report.pg_issue_mem_usage_high', 'col2': 'report.risk_high',
            'col3': f'系统内存使用率 {mem_usage:.1f}%，可能触发 OOM Killer 杀掉 PG 进程',
            'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_sysadmin',
            'fix_sql': ''
        })

    # ── 10. 大量 dead tuples（需要 vacuum） ─────────────
    for db in context.get('pg_db_size', []):
        dead = _int(db.get('n_dead_tup', 0))
        live = _int(db.get('n_live_tup', 1))
        if live > 0 and dead / live > 0.2 and dead > 10000:
            dbname = db.get('datname', '?')
            issues.append({
                'col1': 'report.pg_issue_dead_tuples', 'col2': 'report.risk_mid',
                'col3': f'数据库 {dbname} dead tuples 占比 {dead/(live+dead)*100:.1f}%，建议执行 VACUUM',
                'col4': 'report.pg_fallback_priority_mid', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': f"VACUUM ANALYZE {dbname};\n-- 或全库：\nVACUUM VERBOSE ANALYZE;"
            })

    # ── 11. 慢查询深度分析（P2）─────────────────────────────
    sq_result = context.get('slow_query_result', {})
    if sq_result:
        ext_available = sq_result.get('extension_available', {})
        if not ext_available.get('pg_stat_statements', False):
            issues.append({
                'col1': 'report.pg_issue_pg_stat_statements_off', 'col2': 'report.risk_suggest',
                'col3': 'pg_stat_statements 扩展未开启，无法进行慢查询深度分析',
                'col4': 'report.pg_fallback_priority_low', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 在 postgresql.conf 中添加并重启：\n-- shared_preload_libraries = \'pg_stat_statements\'\n-- pg_stat_statements.track = all\n-- 然后执行：CREATE EXTENSION pg_stat_statements;"
            })

        top_latency = sq_result.get('top_sql_by_latency', [])
        top_io = sq_result.get('top_sql_by_io', [])
        long_running = sq_result.get('slow_queries_current', [])

        if top_latency:
            max_latency = max((float(x.get('total_time_sec') or 0) for x in top_latency), default=0)
            if max_latency > 300:
                issues.append({
                    'col1': 'report.pg_issue_slow_query_high_latency', 'col2': 'report.risk_high',
                    'col3': f'Top SQL 最高累计延迟 {max_latency:.1f} 秒，需重点关注',
                    'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
                    'fix_sql': "-- 查看最慢 SQL：\nSELECT query, calls, total_exec_time / 1000 AS total_sec,\n       mean_exec_time / 1000 AS mean_sec, rows\nFROM pg_stat_statements\nORDER BY total_exec_time DESC LIMIT 10;"
                })

        if top_io:
            high_io_count = len(top_io)
            worst_io = top_io[0] if top_io else {}
            issues.append({
                'col1': 'report.pg_issue_slow_query_high_io', 'col2': 'report.risk_high',
                'col3': f'发现 {high_io_count} 条高 IO SQL，最严重的读取了 {worst_io.get("rows_read", 0)} 个块',
                'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 查看高 IO SQL：\nSELECT query, calls, blk_read_time / 1000 AS read_ms,\n       blk_write_time / 1000 AS write_ms, shared_blks_read, shared_blks_written\nFROM pg_stat_statements\nWHERE (blk_read_time + blk_write_time) > 0\nORDER BY (blk_read_time + blk_write_time) DESC LIMIT 10;"
            })

        if long_running:
            issues.append({
                'col1': 'report.pg_issue_long_running_sql', 'col2': 'report.risk_high',
                'col3': f'当前有 {len(long_running)} 个长查询正在执行，最长等待锁或执行中',
                'col4': 'report.pg_fallback_priority_high', 'col5': 'report.pg_fallback_owner_dba',
                'fix_sql': "-- 查看长查询：\nSELECT pid, now()-query_start AS duration, state, left(query,100)\nFROM pg_stat_activity\nWHERE state != \'idle\' AND (now()-query_start) > interval \'5 seconds\'\nORDER BY duration DESC;\n-- 杀掉问题查询：\n-- SELECT pg_terminate_backend(pid);"
            })

        ai_diag = sq_result.get('ai_diagnosis', '')
        ai_rec = sq_result.get('ai_recommend', '')
        if ai_diag:
            issues.append({
                'col1': 'AI 慢查询诊断', 'col2': 'AI 建议',
                'col3': ai_diag,
                'fix': ai_rec,
                'col4': '参考', 'col5': 'AI (Ollama)',
                'fix_sql': ''
            })

    # ── 插件规则检查（Pro 版）──────────────────────────────
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('oracle', context)
        if plugin_issues:
            issues.extend(plugin_issues)
    except Exception:
        pass
    return issues


# ═══════════════════════════════════════════════════════
#  2b. Oracle 增强智能分析（20+ 条规则）
# ═══════════════════════════════════════════════════════

def smart_analyze_oracle(context: dict) -> list:
    """
    对 Oracle 巡检结果执行 20+ 条增强风险规则分析。
    覆盖：表空间、会话、锁、内存、Redo、归档、用户安全、无效对象等
    """
    issues = []

    def _float(v, default=0.0):
        try: return float(str(v).replace(',', '').replace('%', ''))
        except Exception: return default

    def _int(v, default=0):
        try: return int(str(v).replace(',', ''))
        except Exception: return default

    # ── 1. 表空间使用率（含自动扩展）─────────────
    for ts in context.get('ora_tablespace', []):
        tsname = ts.get('TABLESPACE_NAME', '?')
        used_pct = _float(ts.get('USED_PCT_WITH_MAXEXT', ts.get('USED_PCT', 0)))
        total_mb = _float(ts.get('TOTAL_MB', 0))
        if used_pct > 95:
            issues.append({
                'col1': f'表空间 {tsname} 严重不足', 'col2': '高风险',
                'col3': f'表空间 {tsname} 使用率 {used_pct:.1f}%（含自动扩展），即将满',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': f"-- 检查大对象：\nSELECT segment_name, segment_type, owner, bytes/1024/1024 AS mb\nFROM dba_segments WHERE tablespace_name='{tsname}' ORDER BY bytes DESC;\n-- 清理方案：\n-- 1) 删除不需要的对象\n-- 2) TRUNCATE 大表\n-- 3) ALTER TABLESPACE {tsname} ADD DATAFILE SIZE 1G AUTOEXTEND ON;"
            })
        elif used_pct > 85:
            issues.append({
                'col1': f'表空间 {tsname} 偏高', 'col2': '中风险',
                'col3': f'表空间 {tsname} 使用率 {used_pct:.1f}%（总容量 {total_mb:.0f} MB）',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': ''
            })

    # ── 2. TEMP 表空间使用率 ─────────────────────
    for tmp in context.get('ora_temp_ts', []):
        tmpname = tmp.get('TABLESPACE_NAME', '?')
        tmp_used = _float(tmp.get('USED_PCT', 0))
        if tmp_used > 80:
            issues.append({
                'col1': f'TEMP 表空间 {tmpname} 使用率偏高', 'col2': '中风险',
                'col3': f'TEMP 表空间 {tmpname} 使用率 {tmp_used:.1f}%，可能有大量排序/临时操作',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': "-- 查看 TEMP 使用者：\nSELECT s.sid, s.serial#, s.username, u.tablespace, u.segtype,\n       ROUND(u.blocks * p.value / 1024 / 1024, 2) AS mb_used\nFROM v$tempseg_usage u JOIN v$session s ON u.session_addr = s.saddr\nJOIN v$parameter p ON p.name='db_block_size'\nORDER BY mb_used DESC;"
            })

    # ── 3. 会话数接近上限 ───────────────────────
    sess = context.get('ora_sessions', [])
    limit = context.get('ora_session_limit', [])
    plimit = context.get('ora_process_limit', [])
    if sess and limit:
        total = _int(sess[0].get('TOTAL_SESSIONS', 0))
        active = _int(sess[0].get('ACTIVE_SESSIONS', 0))
        max_sess = _int(limit[0].get('SESSIONS_LIMIT', 0))
        max_proc = _int(plimit[0].get('PROCESSES_LIMIT', 0)) if plimit else 0
        if max_sess > 0:
            usage = (total / max_sess) * 100
            if usage > 90:
                issues.append({
                    'col1': '会话数严重超标', 'col2': '高风险',
                    'col3': f'当前会话数 {total}/{max_sess}（{usage:.1f}%），活跃会话 {active}',
                    'col4': '高', 'col5': 'DBA',
                    'fix_sql': '-- 查看会话详情：\nSELECT sid, serial#, username, status, machine, program, sql_id, logon_time FROM v$session WHERE type=\'USER\' AND username IS NOT NULL ORDER BY logon_time;'
                })
            elif usage > 80:
                issues.append({
                    'col1': '会话数偏高', 'col2': '中风险',
                    'col3': f'当前会话数 {total}/{max_sess}（{usage:.1f}%）',
                    'col4': '中', 'col5': 'DBA',
                    'fix_sql': ''
                })
        if max_proc > 0 and total > max_proc * 0.85:
            issues.append({
                'col1': '进程数可能超限', 'col2': '高风险',
                'col3': f'sessions={total}, processes上限={max_proc}，sessions 应小于 processes*1.5+22',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 调整参数：\nALTER SYSTEM SET processes=<新值> SCOPE=SPFILE;\nALTER SYSTEM SET sessions=<新值> SCOPE=SPFILE;\n-- 重启后生效'
            })

    # ── 4.1 锁等待 / 阻塞链 ──────────────────────
    blocked = context.get('ora_blocked', [])
    if blocked:
        b_count = len(blocked)
        max_wait = max((_float(b.get('SEC_IN_WAIT', 0)) for b in blocked), default=0)
        blocking_sid = blocked[0].get('BLOCKING_SID', '?') if blocked else '?'
        blocked_sid = blocked[0].get('BLOCKED_SID', '?') if blocked else '?'
        lock_type = blocked[0].get('LOCK_TYPE', '?') if blocked else '?'
        locked_obj = blocked[0].get('LOCKED_OBJECT', '') if blocked else ''
        obj_info = f'（对象: {locked_obj}）' if locked_obj else ''
        fix_lines = []
        for b in blocked[:5]:
            bsid = b.get("BLOCKED_SID", "")
            bserial = b.get("BLOCKED_SERIAL", "")
            fix_lines.append(
                f"ALTER SYSTEM KILL SESSION '{bsid},{bserial}' IMMEDIATE;"
                f" -- 杀掉被阻塞会话 {bsid}"
            )
        if max_wait > 60:
            issues.append({
                'col1': f'发现 {b_count} 组严重锁阻塞', 'col2': '高风险',
                'col3': f'{b_count} 个会话被锁阻塞，最长等待 {max_wait:.0f} 秒 {obj_info}（阻塞源 SID={blocking_sid} → 被阻塞 SID={blocked_sid}，锁类型={lock_type}），严重影响业务',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '\n'.join(fix_lines)
            })
        else:
            issues.append({
                'col1': f'发现 {b_count} 组锁阻塞', 'col2': '中风险',
                'col3': f'{b_count} 个会话被锁阻塞，最长等待 {max_wait:.0f} 秒 {obj_info}（锁类型={lock_type}）',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '\n'.join(fix_lines) if fix_lines else ''
            })

    # ── 4.2 死锁统计 ───────────────────────────────
    ora_deadlock = context.get('ora_deadlock', [])
    if ora_deadlock:
        total_deadlocks = sum(d.get('STAT_VALUE', 0) for d in ora_deadlock)
        d_names = ', '.join(f"{d.get('STAT_NAME','?')}={d.get('STAT_VALUE',0)}" for d in ora_deadlock[:5])
        if total_deadlocks > 0:
            issues.append({
                'col1': f'Oracle 死锁（{total_deadlocks} 次）', 'col2': '高风险',
                'col3': f'数据库累计检测到 {total_deadlocks} 次死锁：{d_names}，请检查应用并发事务逻辑',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': "-- 查看当前锁等待详情：\nSELECT s.sid, s.serial#, s.username, s.event, l.type, l.lmode, l.request\nFROM v$session s JOIN v$lock l ON s.sid = l.sid\nWHERE l.request > 0 ORDER BY s.seconds_in_wait DESC;\n-- 分析死锁日志：\n-- ALTER SYSTEM SET EVENTS '60 TRACE NAME SYSTEM_STATE LEVEL 10';\n-- 然后查看 trace 文件中 DEADLOCK DETECTED 段"
            })

    # ── 4.3 长事务检测 ─────────────────────────────
    ora_long_trx = context.get('ora_long_trx', [])
    if ora_long_trx:
        max_dur = max((_float(t.get('TRX_SECONDS', 0)) for t in ora_long_trx), default=0)
        total_undo = sum(int(t.get('UNDO_BLOCKS', 0) or 0) for t in ora_long_trx)
        first_sid = ora_long_trx[0].get('SID', '?') if ora_long_trx else '?'
        undo_warn = f'，占用 {total_undo} 个 Undo 块' if total_undo > 0 else ''
        issues.append({
            'col1': f'发现 {len(ora_long_trx)} 个长事务（>60秒）',
            'col2': '高风险',
            'col3': f'发现 {len(ora_long_trx)} 个超过 60 秒的事务，最长持续 {max_dur:.0f} 秒（SID={first_sid}）{undo_warn}，可能导致 Undo 表空间膨胀和 ORA-01555 错误',
            'col4': '高', 'col5': 'DBA',
            'fix_sql': "-- 查看长事务详情：\nSELECT s.sid, s.serial#, s.username, s.machine, s.program,\n       t.start_date, ROUND((SYSDATE-t.start_date)*86400) AS sec,\n       t.used_ublk, t.used_urec\nFROM v$transaction t JOIN v$session s ON s.saddr=t.ses_addr\nORDER BY t.start_date;\n-- 终止长事务(谨慎):\n-- ALTER SYSTEM KILL SESSION 'SID,SERIAL#' IMMEDIATE;"
        })

    # ── 5. SGA 总量检查 ───────────────────────────
    sga_total = context.get('ora_sga_total', [])
    if sga_total:
        sga_mb = _float(sga_total[0].get('SGA_TOTAL_MB', 0))
        mem_mb = _float(context.get('system_info', {}).get('memory', {}).get('total_mb', 0)) * 1000  # GB to MB approx
        if mem_mb > 100 and sga_mb > mem_mb * 0.8:
            issues.append({
                'col1': 'SGA 占用物理内存比例过高', 'col2': '中风险',
                'col3': f'SGA 总计 {sga_mb:.0f} MB，约占物理内存的 {(sga_mb/mem_mb)*100:.0f}%，可能导致操作系统换页',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 调整 SGA_TARGET（需重启）：\n-- ALTER SYSTEM SET sga_target = <较小值> SCOPE=SPFILE;\n-- 或启用 AMM: memory_target = 物理内存 * 70%'
            })

    # ── 6. Redo 日志组状态 ───────────────────────
    redo_logs = context.get('ora_redo_logs', [])
    inactive_count = sum(1 for r in redo_logs if str(r.get('STATUS','')).upper() == 'INACTIVE')
    current_logs = [r for r in redo_logs if str(r.get('STATUS','')).upper() == 'CURRENT']
    if redo_logs and inactive_count <= 1 and len(redo_logs) >= 3:
        issues.append({
            'col1': 'Redo 日志组可能过少或切换频繁', 'col2': '建议',
            'col3': f'Redo 共 {len(redo_logs)} 组，仅 {inactive_count} 组为 INACTIVE，可能需要增加日志组大小或数量',
            'col4': '低', 'col5': 'DBA',
            'fix_sql': '-- 查看日志切换频率：\nSELECT TO_CHAR(first_time,\'YYYY-MM-DD HH24\') AS hour, COUNT(*) AS switch_count\nFROM v$log_history GROUP BY TO_CHAR(first_time,\'YYYY-MM-DD HH24\') ORDER BY hour;\n-- 新增日志组：\n-- ALTER DATABASE ADD LOGFILE GROUP <N> SIZE 512M;\n'
        })
    for r in redo_logs:
        if str(r.get('STATUS','')).upper() not in ('CURRENT', 'ACTIVE', 'INACTIVE'):
            issues.append({
                'col1': f'Redo 日志组异常状态: {r.get("STATUS","")}', 'col2': '高风险',
                'col3': f'Group# {r.get("GROUP#")} 状态为 {r.get("STATUS","")}',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': ''
            })

    # ── 7. 归档模式与备份 ───────────────────────
    dbinfo = context.get('ora_database', [{}])
    if dbinfo and str(dbinfo[0].get('LOG_MODE','')).upper() == 'NOARCHIVELOG':
        issues.append({
            'col1': '数据库未开启归档模式', 'col2': '高风险',
            'col3': 'log_mode=NOARCHIVELOG，无法进行在线热备份和时间点恢复(PITR)',
            'col4': '高', 'col5': 'DBA',
            'fix_sql': '-- 开启归档模式（需要重启到 MOUNT 状态）：\n-- SHUTDOWN IMMEDIATE;\n-- STARTUP MOUNT;\n-- ALTER DATABASE ARCHIVELOG;\n-- ALTER DATABASE OPEN;\n-- 设置归档路径：\n-- ALTER SYSTEM SET log_archive_dest_1=\'LOCATION=/arch/orcl\' SCOPE=SPFILE;'
        })

    # 仅当上下文确实携带了备份数据时才判断备份情况。
    # 若 'ora_backup' 键缺失（该次巡检未采集备份数据），不能据此断言“无备份”，
    # 否则会产生固定误报，并导致通知/报告问题数与实际不符。
    if 'ora_backup' in context:
        backup = context.get('ora_backup') or []
        if not backup:
            issues.append({
                'col1': '未找到最近的 RMAN 备份记录', 'col2': '高风险',
                'col3': 'v$rman_backup_job_details 中无备份记录，请确认备份策略是否正常运行',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': ''
            })
        else:
            last_bk = backup[0]
            bk_time = str(last_bk.get('START_TIME', ''))
            if bk_time and '1970' in bk_time or '0001' in bk_time:
                pass  # 无效时间
            else:
                issues.append({  # 仅记录最近备份信息作为参考
                    'col1': 'RMAN 备份记录', 'col2': '信息',
                    'col3': f"最近一次备份: {bk_time}, 类型={last_bk.get('INPUT_TYPE','?'),}, 状态={last_bk.get('STATUS','?')}",
                    'col4': '低', 'col5': 'DBA', 'fix_sql': ''
                })

    # ── 8. Data Guard / ADG 同步延迟 ────────────
    dg = context.get('ora_dg_status', [{}])
    if dg and str(dg[0].get('DATABASE_ROLE','')).upper() != 'PRIMARY':
        role = dg[0].get('DATABASE_ROLE','')
        apply_info = context.get('ora_dg_apply', [])
        mrp_running = any(str(a.get('STATUS','')).upper() in ('APPLYING','MANAGED') for a in apply_info)
        if not mrp_running and apply_info:
            issues.append({
                'col1': f'Data Guard 备库 ({role}) MRP 未运行', 'col2': '高风险',
                'col3': f'MRP 进程状态非 APPLYING/MANAGED，备库可能未同步主库 Redo',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 在备库上启动实时应用：\nALTER DATABASE RECOVER MANAGED STANDBY DATABASE DISCONNECT USING CURRENT SESSION;\n-- 或查看告警日志排查原因'
            })
        # 检查保护模式
        prot_mode = str(dg[0].get('PROTECTION_MODE',''))
        if prot_mode and 'MAXIMUM PERFORMANCE' in prot_mode.upper():
            mode_text = "MAXIMUM PERFORMANCE(异步)"
            issues.append({
                'col1': 'Data Guard 保护模式较低', 'col2': '中风险',
                'col3': f'保护模式为 {mode_text}，故障切换时可能丢失数据',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 如业务允许零丢失，升级保护模式：\n-- 主库: ALTER DATABASE SET STANDBY DATABASE TO MAXIMIZE AVAILABILITY;  \n-- 需要配置 standby_redo_log 和确认网络带宽'
            } if False else {
                'col1': 'Data Guard 保护模式较低', 'col2': '中风险',
                'col3': f'保护模式为 {prot_mode}，如业务要求零数据丢失请考虑升级',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': ''
            })

    # ── 9. ASM 磁盘组 ─────────────────────────────
    asm_list = context.get('ora_asm_diskgroup', [])
    for asm in asm_list:
        asmname = asm.get('NAME', '?')
        asm_used = _float(asm.get('USED_PCT', 0))
        offline = _int(asm.get('OFFLINE_DISKS', 0))
        if asm_used > 90:
            issues.append({
                'col1': f'ASM 磁盘组 {asmname} 空间紧张', 'col2': '高风险',
                'col3': f'ASM 磁盘组 {asmname} 使用率 {asm_used:.1f}%',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': f"-- 查看 ASM 磁盘组使用情况：\nSELECT name, type, total_mb, free_mb, required_mirror_free_mb AS rmf_mb,\n       usable_file_mb, offline_disks FROM v$asm_diskgroup WHERE name='{asmname}';"
            })
        if offline > 0:
            issues.append({
                'col1': f'ASM 磁盘组 {asmname} 有离线磁盘', 'col2': '高风险',
                'col3': f'{offline} 个磁盘处于 OFFLINE 状态，存在冗余降级风险',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': f"-- 检查磁盘组冗余和磁盘状态：\nSELECT group_number, disk_number, name, header_status, mode_status, state, failgroup\nFROM v$asm_disk WHERE group_number=(SELECT group_number FROM v$asm_diskgroup WHERE name='{asmname}') ORDER BY disk_number;"
            })

    # ── 10. 闪回恢复区使用率 ─────────────────────
    fb_area = context.get('ora_flashback_area', [])
    for fb in fb_area:
        fb_used = _float(fb.get('USED_PCT', 0))
        if fb_used > 85:
            issues.append({
                'col1': '闪回恢复区(FRA)使用率偏高', 'col2': '高风险',
                'col3': f'FRA 使用率 {fb_used:.1f}%，可能影响备份和归档操作',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 查看FRA占用：\nSELECT file_type, percent_space_used, space_used/1024/1024 MB_used, number_of_files\nFROM v$recovery_file_dest_usage ORDER BY percent_space_used DESC;\n-- 解决方案：\n-- 1) 扩大 DB_RECOVERY_FILE_DEST_SIZE\n-- 2) 删除过期备份: RMAN> delete obsolete;\n-- 3) 调整保留策略: CONFIGURE RETENTION POLICY TO RECOVERY WINDOW OF 7 DAYS;'
            })

    # ── 11. 无效对象 ─────────────────────────────
    inv_cnt = context.get('ora_invalid_cnt', [])
    for inv in inv_cnt:
        cnt = _int(inv.get('INVALID_COUNT', 0))
        owner = inv.get('OWNER', '?')
        if cnt > 10:
            issues.append({
                'col1': f'用户 {owner} 有 {cnt} 个无效对象', 'col2': '中风险',
                'col3': f'Schema {owner} 存在 {cnt} 个 INVALID 对象，可能导致功能异常',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': f"-- 编译无效对象（推荐以 SYS 执行）：\nEXEC DBMS_UTILITY.compile_schema(schema=>'{owner}', compile_all=>FALSE);\n-- 或逐个编译：\n-- @?/rdbms/admin/utlrp.sql"
            })

    # ── 12. 用户密码策略 ─────────────────────────
    profile_pwd = context.get('ora_profile_pwd', [])
    unlimited_pwd = [p for p in profile_pwd if str(p.get('LIMIT','')).upper() in ('UNLIMITED', '') and p.get('RESOURCE_NAME') not in ('FAILED_LOGIN_ATTEMPTS',)]
    if unlimited_pwd:
        names = ', '.join(p['RESOURCE_NAME'] for p in unlimited_pwd[:3])
        issues.append({
            'col1': 'DEFAULT Profile 密码策略宽松', 'col2': '建议',
            'col3': f'DEFAULT Profile 的 {names} 设为 UNLIMITED，生产环境建议设置合理限制',
            'col4': '低', 'col5': 'DBA',
            'fix_sql': '-- 示例：修改密码有效期为 180 天\n-- ALTER PROFILE DEFAULT LIMIT PASSWORD_LIFE_TIME 180;\n-- ALTER PROFILE DEFAULT LIMIT PASSWORD_REUSE_TIME 365;\n-- ALTER PROFILE DEFAULT LIMIT PASSWORD_LOCK_TIME 1/24;'
        })

    # ── 13. 锁定/过期用户 ─────────────────────────
    users = context.get('ora_users', [])
    locked_users = [u for u in users if 'LOCKED' in str(u.get('ACCOUNT_STATUS',''))]
    expired_users = [u for u in users if 'EXPIRED' in str(u.get('ACCOUNT_STATUS',''))]
    if locked_users and len(locked_users) > 10:
        names = ','.join([u['USERNAME'] for u in locked_users[:5]]) + '...'
        issues.append({
            'col1': f'{len(locked_users)} 个用户被锁定', 'col2': '信息',
            'col3': f'锁定用户: {names} 等',
            'col4': '低', 'col5': 'DBA', 'fix_sql': ''
        })

    # ── 14. 统计信息陈旧 ─────────────────────────
    stale = context.get('ora_stale_stats', [])
    if stale:
        owners = set(s.get('OWNER','?') for s in stale)
        issues.append({
            'col1': f'统计信息陈旧（{len(stale)}个对象）', 'col2': '中风险',
            'col3': f'涉及 Schema: {", ".join(list(owners)[:5])}，共 {len(stale)} 张表统计信息已过时，CBO 可能生成次优执行计划',
            'col4': '中', 'col5': 'DBA',
            'fix_sql': '-- 收集全库统计信息（低峰期执行）：\nEXEC DBMS_STATS.GATHER_DATABASE_STATS(options => \'GATHER AUTO\', estimate_percent => DBMS_STATS.AUTO_SAMPLE_SIZE);\n-- 或针对特定 Schema：\nEXEC DBMS_STATS.GATHER_SCHEMA_STATS(ownname=>\'<SCHEMA_NAME>\', cascade=>TRUE);'
        })

    # ── 15. 系统资源（CPU/内存/磁盘）──────────────
    sys_info = context.get('system_info', {})
    mem = sys_info.get('memory', {})
    mem_usage = _float(mem.get('usage_percent', 0))
    if mem_usage > 90:
        issues.append({'col1': '系统内存使用率过高', 'col2': '高风险',
                       'col3': f'内存使用率 {mem_usage:.1f}%，Oracle 可能被 OOM Kill',
                       'col4': '高', 'col5': '系统管理员', 'fix_sql': ''})
    cpu_val = sys_info.get('cpu', {})
    cpu_usage = _float(cpu_val.get('usage_percent', 0)) if isinstance(cpu_val, dict) else 0
    if cpu_usage > 95:
        issues.append({'col1': '系统 CPU 过载', 'col2': '高风险',
                       'col3': f'CPU 使用率 {cpu_usage:.1f}%',
                       'col4': '高', 'col5': '系统管理员', 'fix_sql': ''})
    for disk in sys_info.get('disk_list', []):
        dusage = _float(disk.get('usage_percent', 0))
        mp = disk.get('mountpoint', '/')
        if mp in IGNORE_MOUNTS: continue
        if dusage > 90:
            issues.append({'col1': f'磁盘空间不足 ({mp})', 'col2': '高风险',
                           'col3': f'磁盘 {mp} 使用率 {dusage:.1f}%',
                           'col4': '高', 'col5': '系统管理员', 'fix_sql': ''})

    # ── 16. Undo 段争用（如果有 undo 信息）────────
    # （undo SQL 较复杂，如果采集失败则跳过）
    undo = context.get('ora_undo_info', [])
    if undo and len(undo) > 0:
        urow = undo[0] if isinstance(undo, list) else undo
        active_blks = _int(urow.get('ACTIVE_BLKS', 0))
        exp_blks = _int(urow.get('EXP_UNDO_BLKS', 0))
        if active_blks > 10000:
            issues.append({
                'col1': 'Undo 段活跃事务过多', 'col2': '中风险',
                'col3': f'当前活跃 Undo 块数 {active_blks}，可能有大事务长时间运行',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 查看长事务：\nSELECT sid, serial#, status, username, to_char(start_time,\'YYYY-MM-DD HH24:MI:SS\') start_time, elapsed_seconds, sql_id\nFROM v$transaction t JOIN v$session s ON t.addr = taddr\nWHERE t.status=\'ACTIVE\' ORDER BY start_time;'
            })

    # ── 17. 回收站占用空间 ───────────────────────
    rb = context.get('ora_recyclebin', [])
    if rb:
        total_rb_mb = sum(_float(r.get('SIZE_MB', 0)) for r in rb)
        if total_rb_mb > 500:
            issues.append({
                'col1': '回收站占用空间过大', 'col2': '中风险',
                'col3': f'回收站中共有 {len(rb)} 个对象，约 {total_rb_mb:.0f} MB',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 清空回收站（谨慎操作！）：\nPURGE RECYCLEBIN;\n-- 或清空特定用户的回收站：\nPURGE TABLESPACE <ts_name> USER <username>;'
            })

    # ── 18. open_cursors 参数 ────────────────────
    params = context.get('ora_params', [])
    oc_param = next((p for p in params if p.get('NAME')=='OPEN_CURSORS'), None)
    if oc_param:
        oc_val = _int(oc_param.get('VALUE', 300))
        if oc_val < 300:
            issues.append({
                'col1': 'open_cursors 参数偏小', 'col2': '建议',
                'col3': f'open_cursors={oc_val}，复杂应用建议设为 500-2000 以避免 ORA-01000 错误',
                'col4': '低', 'col5': 'DBA',
                'fix_sql': f'ALTER SYSTEM SET open_cursors=1000 SCOPE=BOTH;  -- 根据实际需求调整'
            })

    # ── 19. audit_trail 审计 ─────────────────────
    aud = next((p for p in params if p.get('NAME')=='AUDIT_TRAIL'), None)
    if aud and str(aud.get('VALUE','')).upper() == 'NONE':
        issues.append({
            'col1': '审计功能未开启', 'col2': '建议',
            'col3': 'audit_trail=NONE，无法追踪敏感操作（登录/DDL/DML），合规性要求建议开启',
            'col4': '低', 'col5': 'DBA',
            'fix_sql': '-- 开启标准审计（无需重启）：\nALTER SYSTEM SET audit_trail=DB SCOPE=SPFILE;\n-- 或仅审计特定操作：\nAUDIT CREATE SESSION, ALTER USER, DROP ANY TABLE;'
        })

    # ── 20. 数据文件脱机 ─────────────────────────
    datafiles = context.get('ora_datafiles', [])
    off_df = [d for d in datafiles if str(d.get('STATUS','')).upper() == 'OFFLINE']
    if off_df:
        fix_lines = []
        for d in off_df[:3]:
            fname = d.get("FILE_NAME", "?")
            fix_lines.append(f"-- 尝试联机:\n-- ALTER DATABASE DATAFILE '{fname}' ONLINE;")
        issues.append({
            'col1': f'{len(off_df)} 个数据文件处于 OFFLINE', 'col2': '高风险',
            'col3': ', '.join(f"{d.get('FILE_NAME','?')} ({d.get('TABLESPACE_NAME','?')})" for d in off_df[:3]),
            'col4': '高', 'col5': 'DBA',
            'fix_sql': '\n'.join(fix_lines)
        })

    # ── 插件规则检查（Pro 版）──────────────────────────────
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins("oracle", context)
        if plugin_issues:
            issues.extend(plugin_issues)
    except Exception:
        pass
    return issues


# ═══════════════════════════════════════════════════════
#  3. 历史记录管理器
# ═══════════════════════════════════════════════════════

class HistoryManager:
    """
    将每次巡检的关键指标持久化到 SQLite 数据库，
    支持同一数据库实例的历史对比和趋势数据生成。

    文件位于：<base_dir>/data/history.db
    """

    def __init__(self, base_dir: str):
        # 使用组合模式：内部持有 SQLiteHistoryManager 实例
        # 避免直接继承导致的 MRO 问题
        try:
            from modules.inspection.db_history import SQLiteHistoryManager
            self._inner = SQLiteHistoryManager(base_dir)
        except Exception:
            self._inner = None

    def save_snapshot(self, db_type: str, host: str, port, label: str, context: dict):
        if self._inner is None:
            return None
        return self._inner.save_snapshot(db_type, host, port, label, context)

    def get_trend(self, db_type: str, host: str, port):
        if self._inner is None:
            return {}
        return self._inner.get_trend(db_type, host, port)

    def get_comparison(self, db_type: str, host: str, port):
        if self._inner is None:
            return {}
        return self._inner.get_comparison(db_type, host, port)

    def list_instances(self):
        if self._inner is None:
            return []
        return self._inner.list_instances()

    def delete_instance(self, key: str):
        """删除指定实例的所有趋势数据"""
        if self._inner is None:
            return
        return self._inner.delete_instance(key)






# ═══════════════════════════════════════════════════════
#  4. AI 诊断适配器
# ═══════════════════════════════════════════════════════
#
# 安全策略：
# 1. 支持本地 Ollama（backend='ollama'）、在线模型（online_enabled 时 backend 取 online_backend）或关闭（'disabled'）
# 2. 必须在 dbc_config.json 的 ai 字段中设置 "online_enabled": true 才能调用远程模型
# 3. 远程模型支持 OpenAI 协议兼容的 API（OpenAI/DeepSeek/自定义端点）
# 4. Ollama 支持本地和远程地址（已移除本地限制）
#
# 配置优先级：代码传参 > dbc_config.json 的 ai 字段 > 环境变量
#

def _is_localhost_url(url: str) -> bool:
    """校验 URL 是否为本地地址"""
    if not url:
        return True  # 空值走默认 localhost
    import re as _re
    parsed = _re.match(r'https?://([^:/]+)', url.strip())
    if not parsed:
        return False
    host = parsed.group(1).lower()
    return host in ('localhost', '127.0.0.1', '::1', '0.0.0.0') or host.startswith('127.')


# ---------------------------------------------------------------------------
# 本地 Ollama 访问的健壮性辅助
# ---------------------------------------------------------------------------
# Windows + 系统 HTTP 代理（HTTP_PROXY/HTTPS_PROXY）环境下，Python urllib 默认会
# 把「非 NO_PROXY 的地址」甩给代理。本机 LAN IP（如 192.168.x.x）不在 NO_PROXY 中，
# 于是访问本机 Ollama 的请求被代理拦截 → 代理连不上本机 IP → 返回 404 / 超时。
# 此外 Windows 本机通过自身 LAN IP 做 loopback 自连常被防火墙/网络栈拒绝（10061）。
# 解决办法：本机地址一律归一化为 127.0.0.1，并用绕过代理的 opener 直连。
# ---------------------------------------------------------------------------

def _get_local_hosts():
    """返回本机所有可能的 host 名 / IP（用于判断 Ollama 地址是否指向本机）"""
    hosts = {'localhost', '127.0.0.1', '::1', '[::1]', '0.0.0.0'}
    try:
        import socket as _s
        # 主机名解析到的所有 IP
        try:
            for info in _s.getaddrinfo(_s.gethostname(), None):
                hosts.add(info[4][0])
        except Exception:
            pass
        # 主出口 IP（最常见的本机 LAN IP）
        try:
            _sock = _s.socket(_s.AF_INET, _s.SOCK_DGRAM)
            _sock.connect(('8.8.8.8', 80))
            hosts.add(_sock.getsockname()[0])
            _sock.close()
        except Exception:
            pass
    except Exception:
        pass
    return hosts


_LOCAL_HOSTS = None


def _is_local_host(host):
    global _LOCAL_HOSTS
    h = (host or '').lower().strip()
    if h in ('localhost', '127.0.0.1', '::1', '[::1]', '0.0.0.0') or h.startswith('127.'):
        return True
    if _LOCAL_HOSTS is None:
        _LOCAL_HOSTS = _get_local_hosts()
    return h in _LOCAL_HOSTS


def _normalize_ollama_url(api_url):
    """将本机 Ollama 地址归一化为 127.0.0.1。

    仅当 host 确为本机时才改写；远程 Ollama 地址（如另一台 GPU 机器的 IP）保持原样。
    """
    import re as _re
    if not api_url:
        return api_url
    m = _re.match(r'^(https?://)([^/:]+)(.*)$', api_url.strip())
    if not m:
        return api_url
    scheme, host, rest = m.group(1), m.group(2), m.group(3)
    if _is_local_host(host):
        return scheme + '127.0.0.1' + rest
    return api_url


def _no_proxy_opener():
    """返回一个绕过系统代理的 urllib Opener（用于访问本机服务）"""
    import urllib.request
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _friendly_ai_failure(e, backend):
    """将 AI 诊断底层异常翻译成面向用户的友好描述，避免暴露内部 URL / 堆栈 / WinError。

    - 用户侧只看到中文原因，不含 http://... 地址、<urlopen error ...> 或 File ".../urllib/..." 堆栈；
    - 原始异常与完整 traceback 仅记入 logging debug 级（默认不输出到控制台），保留排查线索。
    """
    import logging
    logging.getLogger(__name__).debug("AI 诊断失败 [%s]: %s", backend, e, exc_info=True)

    s = str(e)
    low = s.lower()
    if '10061' in s or 'connection refused' in low or '由于目标计算机积极拒绝' in s \
            or 'connectionrefusederror' in low:
        return 'AI 服务连接被拒绝（请确认 Ollama / 在线模型服务已启动且地址可达）'
    if 'timed out' in low or 'timeout' in low or '超时' in s:
        return 'AI 服务响应超时（请检查网络或增大超时时间）'
    if '401' in s or '403' in s or 'unauthorized' in low or 'authentication' in low \
            or 'api key' in low or 'api_key' in low or '鉴权' in s:
        return 'AI 服务鉴权失败（请检查 API Key / Token 是否正确）'
    if 'name or service not known' in low or 'getaddrinfo' in low or '无法解析' in s \
            or 'no address associated' in low:
        return 'AI 服务地址无法解析（请检查服务地址拼写）'
    if 'ssl' in low or 'certificate' in low or 'cert' in low:
        return 'AI 服务 SSL / 证书校验失败'
    return 'AI 服务调用失败，请检查 AI 服务配置、网络与模型名称'


class AIAdvisor:
    """
    AI 诊断适配器。

    支持模式：
    - ollama   : Ollama（默认 http://localhost:11434，支持本地和远程地址）
    - openai   : OpenAI 协议兼容的远程模型（需在 dbc_config.json 的 ai 字段中启用 online_enabled）
    - disabled : 关闭 AI 诊断

    在线模型安全策略：
    - 默认不启用（online_enabled: false），防止数据外泄
    - 需用户明确在 AI 设置页开启「启用在线模型」开关
    - 开启后可调用 OpenAI / DeepSeek 等兼容 /v1/chat/completions 的 API
    """

    METRIC_LABELS_ZH = {
        'mem_usage': '内存使用率',
        'cpu_usage': 'CPU 使用率',
        'disk_usage_max': '磁盘最大使用率',
        'connections': '当前连接数',
        'max_connections': '最大连接数配置',
        'max_used_connections': '历史最大连接数',
        'cache_hit_ratio': '缓冲区命中率',
        'queries_total': '累计查询次数',
        'risk_count': '风险项数量',
        'health_status': '健康状态',
        # ── Oracle 专用指标 ──────────────────────────────────────
        'db_version': '数据库版本',
        'hostname': '主机名',
        'uptime': '运行时长',
        'tablespace_count': '表空间数量',
        'tablespace_usage_top5': '表空间使用率 Top5',
        'wait_events_top5': '等待事件 Top5',
        'blocked_sessions': '阻塞会话',
        'top_sql_top5': 'Top SQL 前5',
        # ── SQL Server 专用指标 ──────────────────────────────────
        'connection_usage_pct': '连接使用率',
        'wait_type': '等待类型',
        'wait_time_ms': '等待时间(毫秒)',
        'waiting_tasks_count': '等待任务数',
        # ── 慢查询深度分析（P2）─────────────────────────────────
        'slow_query_top3': '慢查询 Top 3',
        'slow_query_count': '慢查询样本数',
    }

    METRIC_LABELS_EN = {
        'mem_usage': 'Memory Usage',
        'cpu_usage': 'CPU Usage',
        'disk_usage_max': 'Max Disk Usage',
        'connections': 'Current Connections',
        'max_connections': 'Max Connections Config',
        'max_used_connections': 'Peak Connections Used',
        'cache_hit_ratio': 'Buffer Cache Hit Ratio',
        'queries_total': 'Total Queries',
        'risk_count': 'Risk Count',
        'health_status': 'Health Status',
        # ── Oracle-specific metrics ────────────────────────────────
        'db_version': 'DB Version',
        'hostname': 'Hostname',
        'uptime': 'Uptime',
        'tablespace_count': 'Tablespace Count',
        'tablespace_usage_top5': 'Top 5 Tablespace Usage',
        'wait_events_top5': 'Top 5 Wait Events',
        'blocked_sessions': 'Blocked Sessions',
        'top_sql_top5': 'Top 5 SQL by Buffer Gets',
        # ── SQL Server-specific metrics ────────────────────────────
        'connection_usage_pct': 'Connection Usage %',
        'wait_type': 'Wait Type',
        'wait_time_ms': 'Wait Time (ms)',
        'waiting_tasks_count': 'Waiting Tasks Count',
        # ── Slow Query Deep Analysis (P2) ─────────────────────────
        'slow_query_top3': 'Slow Query Top 3',
        'slow_query_count': 'Slow Query Sample Count',
    }

    def __init__(self, backend: str = None, api_key: str = None,
                 api_url: str = None, model: str = None,
                 rag_enabled: bool = True):
        # ── 加载 dbc_config.json 的 ai 字段获取在线模型开关 ──
        _online_enabled = False
        _online_backend = 'openai'
        _online_api_url = 'https://api.openai.com/v1'
        _online_model = 'gpt-4o-mini'
        _config_api_key = ''
        _config_rag = {}
        _cfg = {}  # ai 配置段；文件缺失/解析失败时保持空 dict，避免后续引用 NameError
        try:
            import os as _os
            _cfg_path = DBC_CONFIG_PATH
            if _os.path.exists(_cfg_path):
                import json as _json
                with open(_cfg_path, 'r', encoding='utf-8') as _f:
                    _full_cfg = _json.load(_f)
                _cfg = _full_cfg.get('ai', {})
                _online_enabled = _cfg.get('online_enabled', False)
                _online_backend = _cfg.get('online_backend', 'openai')
                # 规范化：去除首尾空白，避免用户粘贴 API 地址时带入的前导/尾随空格导致请求 URL 非法（静默失败）
                _online_api_url = (_cfg.get('online_api_url') or 'https://api.openai.com/v1').strip()
                _online_model = (_cfg.get('online_model') or 'gpt-4o-mini').strip()
                _config_api_key = _cfg.get('api_key', '')
                _config_rag = _cfg.get('rag', {})
        except Exception:
            pass  # 配置文件读取失败时不阻塞

        # ── 安全限制：默认只允许 ollama 或 disabled ──
        raw_backend = (backend or os.environ.get('DBCHECK_AI_BACKEND', 'disabled')).lower()

        if raw_backend == 'openai':
            if not _online_enabled:
                # 已配置本地模型（Ollama）时不再提示「启用在线模型」——本地模型的实际启用由
                # run_ai_diagnosis 的 backend 解析保证，此处仅禁用本次传入的 openai 后端
                _local_model_cfg = _cfg.get('backend', 'ollama') if isinstance(_cfg, dict) else 'ollama'
                if _local_model_cfg == 'ollama':
                    raw_backend = 'disabled'
                else:
                    print("⚠️  在线模型未启用（online_enabled=false），已禁用 AI 诊断。请在 AI 设置中开启「启用在线模型」")
                    raw_backend = 'disabled'
            # else: allow openai backend
        elif raw_backend not in ('ollama', 'disabled'):
            print(f"⚠️  不支持的 backend '{raw_backend}'，已禁用 AI 诊断")
            raw_backend = 'disabled'
        self.backend = raw_backend

        # ── URL 校验：在线模型不限制地址，Ollama 支持本地和远程地址 ──
        resolved_url = api_url or os.environ.get('DBCHECK_AI_URL', 'http://localhost:11434')
        # 注：已移除 Ollama 必须为本地地址的限制，支持配置远程 Ollama 服务
        if self.backend == 'openai':
            # 在线模型：优先使用代码传参，其次 dbc_config.json 的 ai 字段中的 online_api_url
            if not api_url:
                resolved_url = _online_api_url or 'https://api.openai.com/v1'

        # ── API Key：在线模型需要，Ollama 不需要 ──
        if self.backend == 'openai':
            self.api_key = api_key or _config_api_key or os.environ.get('DBCHECK_AI_API_KEY', '')
            if not self.api_key:
                print("⚠️  在线模型已启用但未配置 API Key，AI 诊断可能失败")
        else:
            self.api_key = ''

        # 规范化：去除首尾空白（防御真实配置 / 传参中可能携带的空格，避免请求 URL 非法而静默失败）
        self.api_url = (resolved_url or '').strip()

        # ── 模型选择 ──
        if self.backend == 'openai':
            self.model = model or _online_model or 'gpt-4o-mini'
        elif self.backend == 'ollama':
            self.model = model or os.environ.get('DBCHECK_AI_MODEL', 'qwen3:8b')
            if not model and not os.environ.get('DBCHECK_AI_MODEL'):
                self.model = 'qwen3:8b'
        else:
            self.model = model or ''

        # ── RAG 知识库初始化（静默降级，失败不影响 AI 诊断主流程）─────────
        self.rag_enabled = False
        self.rag_retriever = None
        if rag_enabled and self.backend in ('ollama', 'openai'):
            # 加载 RAG 配置
            rag_cfg_enabled = _config_rag.get('enabled', True) if _config_rag else True
            if rag_cfg_enabled:
                self._init_rag(_config_rag)

    def _init_rag(self, rag_config: dict = None):
        """初始化 RAG 知识库（失败时静默降级）"""
        try:
            from modules.rag import RAGRetriever, VectorStore, OllamaEmbedding
            vs = VectorStore()
            embedding_model_name = rag_config.get('embedding_model', 'nomic-embed-text') if rag_config else 'nomic-embed-text'

            # 在线模型使用 OpenAI embedding，本地 Ollama 使用 OllamaEmbedding
            if self.backend == 'openai':
                # 使用 OpenAI 兼容的 embedding API
                from modules.rag import OpenAIEmbedding
                emb = OpenAIEmbedding(
                    api_url=self.api_url,
                    api_key=self.api_key,
                    model=embedding_model_name or 'text-embedding-3-small'
                )
            else:
                emb = OllamaEmbedding(api_url=self.api_url, model=embedding_model_name)

            self.rag_retriever = RAGRetriever(vs, emb)
            self.rag_enabled = True
            print("[AIAdvisor] RAG 知识库已启用")
        except Exception as e:
            self.rag_enabled = False
            self.rag_retriever = None
            import sys
            if '-v' in sys.argv or '--verbose' in sys.argv:
                print(f"[AIAdvisor] RAG 初始化跳过: {e}")

    @property
    def enabled(self) -> bool:
        return self.backend != 'disabled'

    def _build_prompt(self, db_type: str, label: str, metrics: dict, issues: list,
                      lang: str = 'zh', rag_context: str = '',
                      mode: str = 'advice') -> str:
        """构建发给 LLM 的诊断 Prompt，支持中英文；按 mode 分支（诊断/建议）。"""
        labels = self.METRIC_LABELS_ZH if lang == 'zh' else self.METRIC_LABELS_EN
        sep = '=' * 60

        metric_lines = []
        for k, v in metrics.items():
            lbl = labels.get(k, k)
            if v is not None:
                metric_lines.append(f"  - {lbl}: {v}")

        issue_lines = []
        for i, iss in enumerate(issues[:10], 1):
            issue_lines.append(f"  {i}. [{iss.get('col2','')}] {iss.get('col1','')}: {iss.get('col3','')}")

        # Oracle 专属详细信息节（由 main_oracle_full.py 预构建）
        oracle_extra = ""
        # 慢查询深度分析节（MySQL/PG P2）
        slow_query_extra = ""
        if 'slow_query_top3' in metrics and metrics['slow_query_top3']:
            sq_val = metrics['slow_query_top3']
            if lang == 'zh':
                slow_query_extra += f"\n【慢查询 Top 3】\n{sq_val}"
            else:
                slow_query_extra += f"\n[Slow Query Top 3]\n{sq_val}"
        if lang == 'zh':
            if 'wait_events_top5' in metrics and metrics['wait_events_top5'] not in ('N/A', None, ''):
                oracle_extra += f"\n【等待事件 Top5】\n{metrics['wait_events_top5']}"
            if 'blocked_sessions' in metrics and metrics['blocked_sessions'] not in ('N/A', None, ''):
                oracle_extra += f"\n【阻塞会话】\n  {metrics['blocked_sessions']}"
            if 'top_sql_top5' in metrics and metrics['top_sql_top5'] not in ('N/A', None, ''):
                oracle_extra += f"\n【Top SQL（Buffer Gets 前5）】\n{metrics['top_sql_top5']}"
        else:
            if 'wait_events_top5' in metrics and metrics['wait_events_top5'] not in ('N/A', None, ''):
                oracle_extra += f"\n[Top 5 Wait Events]\n{metrics['wait_events_top5']}"
            if 'blocked_sessions' in metrics and metrics['blocked_sessions'] not in ('N/A', None, ''):
                oracle_extra += f"\n[Blocked Sessions]\n  {metrics['blocked_sessions']}"
            if 'top_sql_top5' in metrics and metrics['top_sql_top5'] not in ('N/A', None, ''):
                oracle_extra += f"\n[Top SQL by Buffer Gets]\n{metrics['top_sql_top5']}"

        if lang == 'zh':
            db_type_name = {'mysql': 'MySQL', 'pg': 'PostgreSQL', 'oracle': 'Oracle',
                            'sqlserver': 'SQL Server', 'tidb': 'TiDB', 'ivorysql': 'IvorySQL',
                            'halodb': 'HaloDB',
                            'kingbase': 'KingbaseES', 'gbase': 'GBase 8s'}.get(db_type, db_type.upper())
            if mode == 'diagnosis':
                tail = (
                    f"{sep}\n【四、诊断要求】\n{sep}\n"
                    "请基于以上巡检数据，**定位问题的根因（Root Cause）**并给出诊断结论"
                    "（本模式聚焦根因定位，不展开优化方案；优化方案由「建议」模式提供）。要求：\n"
                    "1. **问题定位**：明确指出哪些指标/风险项异常，异常表现是什么。\n"
                    "2. **根因推断**：结合版本号、等待事件、阻塞会话、Top SQL 等证据，"
                    "逐条推断最可能的根因，并给出推理链。\n"
                    "3. **影响分析**：评估该问题对业务/性能的影响范围与严重程度。\n"
                    "4. **证据引用**：若【参考文档】中有相关内容，请标注「（参考文档）」；"
                    "否则基于你的专业知识给出诊断。\n"
                    "5. 最后给出该数据库的整体健康评价（优秀/良好/一般/危险）及主要关注点。\n\n"
                    "格式要求（直接输出 Markdown，不要加「以下是」等前缀）：\n"
                    "## 根因诊断\n\n[按证据逐条给出：问题 → 根因 → 影响]\n\n"
                    "## 整体评价\n\n[一句话整体评价]"
                )
            else:
                tail = (
                    f"{sep}\n【四、诊断要求】\n{sep}\n"
                    "请基于以上巡检数据，给出 4~6 条专业优化建议，要求：\n"
                    "1. **版本适配**：严格根据【关键指标】中的数据库版本号，确保所有建议的参数名、SQL 语法、功能特性均适用于当前版本。若某参数在当前版本已弃用（Deprecated），必须推荐该版本的正确替代方案，并明确说明替代原因。\n"
                    "2. **优先分析【等待事件 Top5】**:识别主要等待类型（如 db file sequential read、log file sync、buffer busy waits 等），给出具体优化方向\n"
                    "3. **如存在【阻塞会话】**:分析阻塞原因（锁竞争、热块更新等）并给出解决思路\n"
                    "4. **针对【Top SQL】**:评估是否存在全表扫描、大量磁盘读等问题，给出优化建议\n"
                    "5. **结合【关键指标】和【风险项】综合判断**:给出整体健康评价\n"
                    "6. **参数调优建议**：涉及配置参数调整时，必须给出参数在当前版本中的确切名称、推荐值范围及生效方式（动态/需重启）\n"
                    "7. **引用依据**：若【参考文档】中有相关内容，请在建议中标注「（参考文档）」；若无参考文档，基于你的专业知识给出建议\n"
                    "8. 每条建议必须包含：问题定位 → 原因分析 → 具体修复方案（或参数调整参考值）\n"
                    "9. 最后给出该数据库的整体健康评价（优秀/良好/一般/危险）及主要关注点\n\n"
                    "格式要求（直接输出 Markdown，不要加「以下是」等前缀）：\n"
                    "## 重点关注\n\n[Top SQL 和等待事件的深度分析]\n\n## 优化建议\n\n"
                    "1. [建议1]\n2. [建议2]\n...\n\n## 整体评价\n\n[一句话整体评价]"
                )
            prompt = f"""你是一位拥有20年经验的 {db_type_name} 数据库资深DBA，擅长数据库性能分析及优化，对 {db_type_name} 的配置参数体系特别熟悉。你的诊断需要结合官方文档及下方提供的 RAG 参考文档，充分考虑当前数据库版本特性，给出适合当前版本的专业建议（例如：在 MySQL 8.0 中 expire_logs_days 已被弃用，应建议使用 binlog_expire_logs_seconds 替代）。以下是对 {db_type_name} 数据库「{label}」的全面巡检结果，请进行深度诊断。

{sep}
【一、关键健康指标】
{sep}
{chr(10).join(metric_lines) or '  (无)'}

{sep}
【二、发现的风险项】
{sep}
{chr(10).join(issue_lines) or '  未发现明显风险项'}

{slow_query_extra if slow_query_extra else ''}
{oracle_extra if oracle_extra else ''}
{sep}
【三、参考文档（RAG 知识库）】
{rag_context if rag_context else '  （未加载任何参考文档）'}
{sep}
{tail}"""
        else:
            db_type_name = db_type.upper()
            if mode == 'diagnosis':
                tail = (
                    f"{sep}\n[IV. Diagnosis Requirements]\n{sep}\n"
                    "Based on the inspection data above, **locate the root cause (Root Cause)** "
                    "and provide a diagnosis conclusion (this mode focuses on root cause; "
                    "optimization recommendations are provided by the 'advice' mode). Requirements:\n"
                    "1. **Problem Identification**: clearly state which metrics/risk items are abnormal and how.\n"
                    "2. **Root Cause Inference**: combine version, wait events, blocked sessions, Top SQL "
                    "to infer the most likely root cause with a reasoning chain.\n"
                    "3. **Impact Analysis**: assess the business/performance impact and severity.\n"
                    "4. **Evidence citation**: if [Reference Documents] contain relevant info, mark with '(see reference docs)'.\n"
                    "5. Provide an overall health rating (Excellent/Good/Fair/Critical) and main concerns.\n\n"
                    "Format requirement (output Markdown directly, no prefixes):\n"
                    "## Root Cause Diagnosis\n\n[issue -> root cause -> impact]\n\n## Overall Assessment\n\n[one-sentence assessment]"
                )
            else:
                tail = (
                    f"{sep}\n[IV. Diagnosis Requirements]\n{sep}\n"
                    "Based on the inspection data above, provide 4~6 professional optimization recommendations:\n"
                    "1. **Version compatibility**: Strictly base all recommendations on the database version "
                    "from [Key Health Metrics]. If a parameter is deprecated, recommend the correct replacement and explain why.\n"
                    "2. Prioritize analysis of [Top 5 Wait Events]: identify major wait types and provide optimization directions.\n"
                    "3. If [Blocked Sessions] exist: analyze the cause and propose solutions.\n"
                    "4. For [Top SQL]: evaluate full table scans, high disk reads, etc., and provide optimization recommendations.\n"
                    "5. Combine [Key Metrics] and [Risk Items] for an overall health assessment.\n"
                    "6. **Parameter tuning**: specify the exact parameter name, recommended value range, and how it takes effect (dynamic/restart).\n"
                    "7. **Reference citations**: mark recommendations with '(see reference docs)' when relevant.\n"
                    "8. Each recommendation must include: Problem Identification -> Cause Analysis -> Specific Fix.\n"
                    "9. Provide an overall health rating (Excellent/Good/Fair/Critical) and main concerns.\n\n"
                    "Format requirement (output Markdown directly, no prefixes like 'Here are'):\n"
                    "## Key Concerns\n\n[In-depth analysis of Top SQL and wait events]\n\n"
                    "## Optimization Recommendations\n\n1. [Recommendation 1]\n2. [Recommendation 2]\n...\n\n"
                    "## Overall Assessment\n\n[One-sentence overall assessment]"
                )
            prompt = f"""You are a senior DBA with 20 years of experience specializing in the {db_type_name} database, expert in performance analysis, optimization, and deep knowledge of configuration parameters. Your diagnosis must reference official documentation and the RAG knowledge base provided below, fully consider the current database version, and provide version-appropriate recommendations (e.g., in MySQL 8.0, expire_logs_days is deprecated; recommend binlog_expire_logs_seconds instead). Below is the comprehensive inspection report for the {db_type.upper()} database "{label}". Please provide an in-depth diagnosis.

{sep}
[I. Key Health Metrics]
{sep}
{chr(10).join(metric_lines) or '  (none)'}

{sep}
[II. Detected Risk Items]
{sep}
{chr(10).join(issue_lines) or '  No significant risks found.'}

{slow_query_extra if slow_query_extra else ''}
{oracle_extra if oracle_extra else ''}
{sep}
[III. Reference Documents (RAG Knowledge Base)]
{rag_context if rag_context else '  (No reference documents loaded)'}
{sep}
{tail}"""
        return prompt

    def diagnose(self, db_type: str, label: str, context: dict, issues: list,
                 timeout: int = 30, lang: str = 'zh', mode: str = 'advice') -> str:
        """
        调用 AI 后端进行诊断分析。

        :param db_type: 'mysql'、'pg'、'oracle' 或 'sqlserver'
        :param label: 数据库标签名
        :param context: MySQL/PG/SQLServer: getData.checkdb() 返回的 context；
                        Oracle: 预构建的 metrics dict（含 wait_events_top5/top_sql_top5 等）
        :param issues: smart_analyze_* 返回的风险列表
        :param timeout: 请求超时秒数
        :param lang: 'zh' 或 'en'，决定 AI 提示词语言
        :return: AI 生成的建议文本；调用失败时返回以「⚠」开头的错误说明串（非空），便于前端错误卡与 Word 报告暴露真实失败原因
        """
        if not self.enabled:
            return ''

        # ── 判断传入的是预构建 metrics（Oracle）还是原始 context（MySQL/PG/SQLServer）──
        _is_oracle_metrics = 'wait_events_top5' in context or 'top_sql_top5' in context

        if _is_oracle_metrics:
            metrics = context
        else:
            sys_info = context.get('system_info', {})
            hs_default = 'Unknown' if lang == 'en' else '未知'
            # ── 提取数据库版本号，确保 AI 能按版本适配建议 ──
            _v_list = context.get('version')
            if _v_list and _v_list[0]:
                _version_raw = _v_list[0].get('VERSION') or _v_list[0].get('version') or 'Unknown'
            else:
                _version_raw = 'Unknown'
            metrics = {
                'db_version': _version_raw,
                'mem_usage': sys_info.get('memory', {}).get('usage_percent', 0),
                'cpu_usage': sys_info.get('cpu', {}).get('usage_percent', 0) if isinstance(sys_info.get('cpu'), dict) else 0,
                'disk_usage_max': max((d.get('usage_percent', 0) for d in sys_info.get('disk_list', [])
                                       if d.get('mountpoint', '/') not in IGNORE_MOUNTS), default=0),
                'risk_count': len(issues),
                'health_status': context.get('health_status', hs_default),
            }
            if db_type == 'mysql':
                metrics['connections'] = context.get('threads_connected', [{}])[0].get('Value', 0) if context.get('threads_connected') else 0
                metrics['max_connections'] = context.get('max_connections', [{}])[0].get('Value', 0) if context.get('max_connections') else 0
                # MySQL 慢查询深度分析指标（P2）
                sq = context.get('slow_query_result', {})
                if sq and sq.get('top_sql_by_latency'):
                    top3 = sq['top_sql_by_latency'][:3]
                    metrics['slow_query_top3'] = '\n'.join([
                        f"  - latency={x.get('total_time_sec', 0):.3f}s, "
                        f"exec={x.get('exec_count', 0)}, "
                        f"scan={x.get('rows_scanned', 0)}, "
                        f"sql={x.get('query_text', '')[:100]}"
                        for x in top3
                    ])
                    metrics['slow_query_count'] = len(sq.get('top_sql_by_latency', []))
            elif db_type == 'sqlserver':
                # SQL Server 连接统计
                conn_data = context.get('connections', [])
                if conn_data and isinstance(conn_data, list) and len(conn_data) > 0:
                    first_conn = conn_data[0] if isinstance(conn_data[0], dict) else {}
                    metrics['connections'] = first_conn.get('total_connections', 0)
                    metrics['max_connections'] = first_conn.get('max_connections', 0)
                    metrics['connection_usage_pct'] = first_conn.get('connection_usage_pct', 0)
                # SQL Server 等待事件 Top5
                wait_stats = context.get('wait_stats', [])
                if wait_stats:
                    wait_top5 = []
                    for w in wait_stats[:5]:
                        if isinstance(w, dict):
                            wait_top5.append({
                                'wait_type': w.get('wait_type', ''),
                                'wait_time_ms': w.get('wait_time_ms', 0),
                                'waiting_tasks_count': w.get('waiting_tasks_count', 0)
                            })
                    if wait_top5:
                        metrics['wait_events_top5'] = wait_top5
            else:
                pg_conn = context.get('pg_connections', [{}])
                if pg_conn and pg_conn[0]:
                    metrics['connections'] = pg_conn[0].get('used_connections', 0)
                    metrics['max_connections'] = pg_conn[0].get('max_connections', 0)
                    metrics['cache_hit_ratio'] = context.get('pg_cache_hit', [{}])[0].get('cache_hit_ratio', 0) if context.get('pg_cache_hit') else 0
                # PostgreSQL 慢查询深度分析指标（P2）
                sq = context.get('slow_query_result', {})
                if sq and sq.get('top_sql_by_latency'):
                    top3 = sq['top_sql_by_latency'][:3]
                    metrics['slow_query_top3'] = '\n'.join([
                        f"  - time={x.get('total_time_sec', 0):.3f}s, "
                        f"calls={x.get('exec_count', 0)}, "
                        f"rows={x.get('rows', 0)}, "
                        f"sql={x.get('query_text', '')[:100]}"
                        for x in top3
                    ])
                    metrics['slow_query_count'] = len(sq.get('top_sql_by_latency', []))

        # ── RAG 知识库检索（在构建 Prompt 前执行）─────────────────────
        rag_context = ''
        if self.rag_enabled and self.rag_retriever:
            try:
                rag_results = self.rag_retriever.retrieve_for_diagnosis(
                    db_type, metrics, issues, top_k=3)
                rag_context = self.rag_retriever.format_rag_context(rag_results, lang)
            except Exception:
                pass  # RAG 失败不影响 AI 诊断主流程

        prompt = self._build_prompt(db_type, label, metrics, issues, lang, rag_context, mode)

        try:
            if self.backend == 'ollama':
                return self._call_ollama(prompt, timeout)
            elif self.backend == 'openai':
                return self._call_openai(prompt, timeout)
            else:
                return ''
        except Exception as e:
            # 不把内部异常 / 完整 traceback 抛给用户：
            #  - 后台仅记 debug 级日志（保留排查线索，不污染控制台）
            #  - 用户侧给出友好原因，不再暴露内部 URL / WinError / 堆栈路径
            reason = _friendly_ai_failure(e, self.backend)
            print(f"⚠️  AI 诊断调用失败 [{self.backend}]：{reason}")
            return f"⚠ AI 诊断调用失败：{reason}"

    def _call_llm(self, prompt: str, timeout: int = 60, response_format=None) -> str:
        """通用 LLM 调用入口，根据 backend 自动路由到对应后端方法。

        response_format: 可选，Ollama 的 `format` 约束（JSON Schema / "json"），
        用于强制模型只输出合法 JSON，解决小模型不遵守 JSON 输出指令的问题。
        """
        if self.backend == 'ollama':
            return self._call_ollama(prompt, timeout, response_format=response_format)
        elif self.backend == 'openai':
            return self._call_openai(prompt, timeout, response_format=response_format)
        else:
            return ''

    def _call_ollama(self, prompt: str, timeout: int, response_format=None) -> str:
        """调用本地 Ollama API

        关键点：本机 Ollama 地址（localhost / 127.0.0.1 / 本机 LAN IP）一律归一化为
        127.0.0.1，并用绕过系统代理的 opener 直连，避免：
          1) 系统 HTTP 代理拦截非 NO_PROXY 的 LAN IP → 404 / 超时；
          2) Windows 本机经 LAN IP 自连 loopback 被拒（10061）。
        """
        import urllib.request
        import json as _json

        # 本机地址归一化为 127.0.0.1，并绕过代理直连
        base = _normalize_ollama_url((self.api_url or '').rstrip('/'))
        opener = _no_proxy_opener()

        # 尝试新版 /api/chat/completions 端点（qwen3 需要）
        url = base + '/api/chat/completions'
        payload = {
            'model': self.model,
            'messages': [{'role': 'user', 'content': prompt}],
            'stream': False,
            'think': False,
            'options': {
                'temperature': 0.3,
                'num_ctx': 8192,
                'num_predict': 4096,
            }
        }
        # 强制 JSON 输出（structured outputs）：解决小模型不遵守 JSON 指令的问题
        if response_format:
            payload['format'] = response_format
        payload = _json.dumps(payload).encode('utf-8')

        def _do_request(req_url, req_payload):
            req = urllib.request.Request(req_url, data=req_payload, method='POST')
            req.add_header('Content-Type', 'application/json')
            with opener.open(req, timeout=max(timeout, 300)) as resp:
                return _json.loads(resp.read().decode('utf-8'))

        try:
            data = _do_request(url, payload)
            # 新版 API 格式
            msg = data.get('message', {})
            return msg.get('content', '').strip()
        except Exception as e:
            # Fallback: 尝试旧版 /api/generate 端点
            old_url = base + '/api/generate'
            old_payload = {
                'model': self.model,
                'prompt': prompt,
                'stream': False,
                'think': False,
                'options': {
                    'temperature': 0.3,
                    'num_ctx': 8192,
                    'num_predict': 4096,
                }
            }
            if response_format:
                old_payload['format'] = response_format
            old_payload = _json.dumps(old_payload).encode('utf-8')
            try:
                data = _do_request(old_url, old_payload)
                raw = data.get('response', '').strip()
                import re
                raw = re.sub(r'<\|reserved_for_thinking\|>[\s\S]*?<\|end_of_thought\|>', '', raw)
                return raw
            except Exception as e2:
                # 抛出包含已尝试地址的可读错误，便于定位
                raise RuntimeError(
                    f'Ollama 调用失败（已尝试 {url} 与 {old_url}，均失败）：{e2}'
                ) from e2

    def _call_openai(self, prompt: str, timeout: int, response_format=None) -> str:
        """调用 OpenAI 协议兼容的远程 API（/v1/chat/completions）"""
        import urllib.request
        import json as _json
        # 规范化 URL：去掉首尾空白与尾部斜杠，确保以 /v1 结尾，追加 /chat/completions
        url = self.api_url.strip().rstrip('/')
        if not url.endswith('/v1'):
            if '/v1/' in url:
                url = url[:url.index('/v1') + 3]
            else:
                url = url + '/v1'
        url = url + '/chat/completions'

        body = {
            'model': self.model,
            'messages': [
                {'role': 'user', 'content': prompt}
            ],
            'temperature': 0.3,
            # 确保长诊断（慢查询 Top 5、整体路线图等）不被截断
            'max_tokens': 4096,
        }
        # 统一入口会传入 response_format；OpenAI 协议支持 json_object / json_schema
        if response_format:
            rf = response_format
            if isinstance(rf, dict):
                rf_type = rf.get('type', '')
                if rf_type in ('json_object', 'json_schema'):
                    body['response_format'] = rf
                elif rf_type:
                    # Ollama 风格的 JSON Schema（如 crawler 的 {"type":"array", ...}）
                    # 包装为 OpenAI structured outputs 格式
                    body['response_format'] = {
                        'type': 'json_schema',
                        'json_schema': {
                            'name': 'result',
                            'strict': True,
                            'schema': rf,
                        }
                    }
            elif isinstance(rf, str) and rf.lower() == 'json':
                body['response_format'] = {'type': 'json_object'}
        payload = _json.dumps(body).encode('utf-8')

        req = urllib.request.Request(url, data=payload, method='POST')
        req.add_header('Content-Type', 'application/json')
        if self.api_key:
            req.add_header('Authorization', f'Bearer {self.api_key}')

        import urllib.error
        try:
            with urllib.request.urlopen(req, timeout=max(timeout, 300)) as resp:
                data = _json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            # 服务端返回 4xx/5xx：默认 urllib 只抛 "HTTP Error 500:"（reason 为空、响应体被丢弃），
            # 真实错误原因（如上下文超长、模型名不匹配）藏在响应体里。这里读出并带进异常，
            # 让 diagnose() 的 except 能打印出可诊断的信息。
            _body = ''
            try:
                _body = e.read().decode('utf-8', errors='replace')
            except Exception:
                pass
            _detail = _body[:2000] if _body else (e.reason or '')
            raise RuntimeError(f"AI 诊断 HTTP {e.code} @ {url}: {_detail}") from e
        # OpenAI 协议响应格式: choices[0].message.content
        # ── 失败原因显式暴露：避免 HTTP 200 时的静默吞错 ──
        # 1) HTTP 200 但响应体含 error（兼容网关/代理常用 200 返回错误体）
        _error = data.get('error')
        if _error:
            if isinstance(_error, dict):
                _err_msg = _error.get('message') or str(_error)
            else:
                _err_msg = str(_error)
            raise RuntimeError("AI 服务返回错误: " + _err_msg)
        # 2) choices 为空：模型名不匹配 / API Key 无效 / 网络异常 / 超时
        choices = data.get('choices', [])
        if not choices:
            raise RuntimeError(
                "AI 服务返回空结果（choices 为空），请检查模型名称/API Key/网络或适当增大超时")
        # 3) choices 非空但 content 为 None/空/纯空白（可能触发内容过滤或 max_tokens 不足）
        _content = choices[0].get('message', {}).get('content')
        if _content is None or str(_content).strip() == '':
            raise RuntimeError(
                "AI 返回内容为空（可能触发内容过滤或 max_tokens 不足），finish_reason=%s"
                % choices[0].get('finish_reason'))
        return str(_content).strip()


# ═══════════════════════════════════════════════════════
#  4. 智能风险分析（DM8、SQL Server、TiDB）
# ═══════════════════════════════════════════════════════

def smart_analyze_dm(context: dict) -> list:
    """
    对 DM8 巡检结果执行基础风险规则分析。
    DM8 与 Oracle 类似，支持表空间、内存、参数、锁诊断等检查。
    """
    issues = []

    def _val(key, sub="Value", default=None):
        data = context.get(key, [])
        if data and isinstance(data, list) and data[0]:
            return data[0].get(sub, default)
        return default

    def _int(v, default=0):
        try:
            return int(str(v).replace(",", ""))
        except Exception:
            return default

    # ── 1. 表空间使用率 ──────────────────────────────────
    tablespaces = context.get("tablespace", [])
    for ts in tablespaces:
        usage = _int(ts.get("USAGE_PCT", 0))
        if usage > 85:
            issues.append({
                'col1': f"表空间使用率 - {ts.get('TABLESPACE_NAME', '')}",
                'col2': '高风险' if usage > 95 else '中风险',
                'col3': f"表空间 {ts.get('TABLESPACE_NAME', '')} 使用率 {usage}%，可能导致数据无法写入",
                'col4': '高' if usage > 95 else '中',
                'col5': 'DBA',
                'fix_sql': f"-- 请联系 DBA 扩展表空间 {ts.get('TABLESPACE_NAME', '')}"
            })

    # ── 2. 锁阻塞链（DM8 12.1）────────────────────────
    blocking = context.get("dm_lock_blocking", [])
    if blocking and isinstance(blocking, list):
        for b in blocking:
            if not isinstance(b, dict): continue
            waiter_user = b.get('waiter_user', '')
            blocker_user = b.get('blocker_user', '')
            wait_ms = _int(b.get('wait_ms', 0))
            lock_type = b.get('lock_type', '')
            issues.append({
                'col1': f"锁阻塞链 - {waiter_user} 等待 {blocker_user}",
                'col2': '高风险' if wait_ms > 10000 else '中风险',
                'col3': f"会话 {waiter_user} 被 {blocker_user} 阻塞，"
                         f"等待时间 {wait_ms}ms，锁类型 {lock_type}",
                'col4': '高' if wait_ms > 10000 else '中',
                'col5': 'DBA',
                'fix_sql': f"-- 查询阻塞会话: SELECT * FROM V$SESSIONS WHERE USER_NAME='{blocker_user}';\n"
                           f"-- 必要时联系用户提交或回滚事务"
            })

    # ── 3. 死锁检测（DM8 12.2）─────────────────────────
    deadlock = context.get("dm_lock_deadlock", [])
    if deadlock and isinstance(deadlock, list):
        dl_count = _int(deadlock[0].get('deadlock_count', 0)) if deadlock else 0
        if dl_count > 0:
            issues.append({
                'col1': '死锁检测',
                'col2': '高风险',
                'col3': f"检测到 {dl_count} 个死锁，事务相互等待，需立即处理",
                'col4': '高',
                'col5': 'DBA',
                'fix_sql': "-- 查询死锁事务: SELECT * FROM V$TRXWAIT WHERE ...;\n"
                           "-- 必要时 KILL 其中一个事务（谨慎操作）"
            })

    # ── 4. 长事务（>60秒）（DM8 12. 3）────────────────
    long_trx = context.get("dm_lock_long_trx", [])
    if long_trx and isinstance(long_trx, list):
        for lt in long_trx:
            if not isinstance(lt, dict): continue
            user = lt.get('USER_NAME', '')
            duration = _int(lt.get('duration_sec', 0))
            trx_id = lt.get('trx_id', '')
            if duration > 60:
                issues.append({
                    'col1': f"长事务 - {user} ({duration}s)",
                    'col2': '高风险' if duration > 300 else '中风险',
                    'col3': f"用户 {user} 的事务（ID={trx_id}）已运行 {duration} 秒，"
                             f"可能持有锁未释放",
                    'col4': '高' if duration > 300 else '中',
                    'col5': 'DBA',
                    'fix_sql': f"-- 查询事务详情: SELECT * FROM V$TRX WHERE ID={trx_id};\n"
                               f"-- 必要时联系用户提交或回滚事务"
                })

    # ── 5. 无效索引检查 ──────────────────────────
    invalid_idx = context.get("dm_invalid_indexes", [])
    for idx in invalid_idx:
        if not isinstance(idx, dict):
            continue
        owner = idx.get('OWNER', '')
        idx_name = idx.get('INDEX_NAME', '')
        tbl_name = idx.get('TABLE_NAME', '')
        status = idx.get('STATUS', '')
        issues.append({
            'col1': f"无效索引 - {owner}.{idx_name}",
            'col2': '中风险',
            'col3': f"索引 {owner}.{idx_name}（表 {tbl_name}）状态为 {status}，可能导致查询性能下降或执行计划异常",
            'col4': '中',
            'col5': 'DBA',
            'fix_sql': f"-- 重建索引:\nALTER INDEX {owner}.{idx_name} REBUILD;"
        })

    # ── 6. 归档状态检查 ────────────────────────────
    arch_config = context.get("dm_arch_config", [])
    arch_enabled = False
    for ac in (arch_config or []):
        if not isinstance(ac, dict):
            continue
        if str(ac.get('NAME')).upper() == 'ARCH_MODE' and str(ac.get('VALUE')).upper() == 'Y':
            arch_enabled = True
            break
    if not arch_enabled:
        issues.append({
            'col1': '归档未启用',
            'col2': '高风险',
            'col3': '数据库未启用归档模式，一旦发生介质故障将无法恢复到任意时间点，只能恢复到最近一次全量备份',
            'col4': '高',
            'col5': 'DBA',
            'fix_sql': "-- 启用归档（需要重启）:\n-- 1. 配置 dm.ini 中 ARCH_INI=1 并设置归档路径\n-- 2. 将数据库切换到 MOUNT 状态\n-- 3. ALTER DATABASE ARCHIVELOG;\n-- 4. ALTER DATABASE OPEN;"
        })

    # ── 7. 备份状态检查 ────────────────────────────
    backup_info = context.get("dm_backup", [])
    if not backup_info or not isinstance(backup_info, list) or len(backup_info) == 0:
        issues.append({
            'col1': '未找到备份记录',
            'col2': '高风险',
            'col3': '数据库中未找到任何备份记录，数据面临严重风险，请立即执行全量备份',
            'col4': '高',
            'col5': 'DBA',
            'fix_sql': "-- 立即执行全量备份:\nBACKUP DATABASE FULL TO 'BACKUP_001' BACKUPSET '/dm/backup/full';"
        })
    else:
        # 取最近一次备份，检查是否超过 7 天
        last_backup = backup_info[0] if backup_info else {}
        backup_time_str = str(last_backup.get('BACKUP_TIME', '')) if isinstance(last_backup, dict) else ''
        if backup_time_str and backup_time_str not in ('None', ''):
            try:
                from datetime import datetime, timedelta
                # DM8 BACKUP_TIME 格式：YYYY-MM-DD HH:MI:SS
                bt = datetime.strptime(backup_time_str[:19], '%Y-%m-%d %H:%M:%S')
                days_ago = (datetime.now() - bt).days
                if days_ago > 7:
                    issues.append({
                        'col1': '备份过期',
                        'col2': '中风险',
                        'col3': f"最近一次备份时间为 {backup_time_str}，距今已 {days_ago} 天，建议每天执行一次全量或增量备份",
                        'col4': '中',
                        'col5': 'DBA',
                        'fix_sql': f"-- 执行增量备份:\nBACKUP DATABASE INCREMENT TO 'INC_{days_ago}' BACKUPSET '/dm/backup/inc';"
                    })
            except Exception:
                pass

    return issues


def smart_analyze_sqlserver(context: dict) -> list:
    """
    对 SQL Server 巡检结果执行基础风险规则分析。
    """
    issues = []
    # TODO: 添加完整的 SQL Server 风险规则
    return issues


def smart_analyze_tidb(context: dict) -> list:
    """
    对 TiDB 巡检结果执行风险规则分析。
    TiDB 专用规则：集群拓扑、TiKV 状态、PD 状态、DDL 任务、SQL 执行统计、连接数、慢查询、用户安全。
    """
    issues = []

    # 调试：打印关键数据 key
    _keys = ['max_used_connections', 'max_connections', 'slow_query_log', 'mysql_users',
             'tikv_store', 'ddl_jobs', 'stmt_summary', 'stmt_summary_top_latency']
    for k in _keys:
        v = context.get(k, None)
        if v:
            print(f"[INFO] smart_analyze_tidb: {k} = {type(v).__name__}[{len(v) if isinstance(v, (list, dict)) else 'N/A'}]")
        else:
            print(f"[INFO] smart_analyze_tidb: {k} = None/empty")

    def _val(key, sub='Value', default=None):
        data = context.get(key, [])
        if data and isinstance(data, list) and data[0]:
            return data[0].get(sub, default)
        return default

    def _int(v, default=0):
        try:
            return int(str(v).replace(',', ''))
        except Exception:
            return default

    def _float(v, default=0.0):
        try:
            return float(str(v).replace(',', '').replace('%', ''))
        except Exception:
            return default

    # ── 1. 连接数使用率 ──
    max_used = _int(_val('max_used_connections'))
    max_conn = _int(_val('max_connections'), 151)
    if max_conn > 0 and max_used > 0:
        conn_pct = max_used / max_conn * 100
        if conn_pct > 90:
            issues.append({
                'col1': '连接数使用率', 'col2': '高风险',
                'col3': f'历史最大连接数使用率 {conn_pct:.1f}%（{max_used}/{max_conn}），可能拒绝连接',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': f'SET GLOBAL max_connections = {min(max_conn * 2, 2000)};'
            })
        elif conn_pct > 80:
            issues.append({
                'col1': '连接数使用率', 'col2': '中风险',
                'col3': f'连接数使用率 {conn_pct:.1f}%（{max_used}/{max_conn}），建议关注',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': f'SET GLOBAL max_connections = {int(max_conn * 1.5)};'
            })

    # ── 2. 慢查询日志未开启 ──
    slow_log = _val('slow_query_log')
    if slow_log and str(slow_log).upper() in ('OFF', '0'):
        issues.append({
            'col1': '慢查询日志未开启', 'col2': '建议',
            'col3': '慢查询日志已关闭，无法追踪性能问题',
            'col4': '低', 'col5': 'DBA',
            'fix_sql': "SET GLOBAL slow_query_log = 'ON';\nSET GLOBAL long_query_time = 1;"
        })

    # ── 3. 数据库用户安全 ──
    users = context.get('mysql_users', [])
    # mysql_users 查询返回列名：col1=用户, col2=主机, col7=是否设置密码(1/0)
    _SYS_USERS = ('mysql.sys', 'mysql.session', 'mysql.infoschema')
    for u in users:
        uname = str(u.get('col1') or u.get('User') or '')
        host = str(u.get('col2') or u.get('Host') or '')
        # 空密码判定：优先使用查询内置的 col7（has_password 标志），回退到 authentication_string
        has_pwd = u.get('col7')
        if has_pwd is None:
            auth = str(u.get('authentication_string') or '')
            has_pwd = bool(auth.strip())
        if not has_pwd and uname and uname not in _SYS_USERS:
            issues.append({
                'col1': f'用户 {uname}@{host} 空密码', 'col2': '高风险',
                'col3': f'用户 {uname}@{host} 未设置密码，存在安全风险',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': f"ALTER USER '{uname}'@'{host}' IDENTIFIED BY '强密码请替换';"
            })
        if host == '%' and uname == 'root':
            issues.append({
                'col1': 'root 用户允许所有主机连接', 'col2': '高风险',
                'col3': "root@'%' 允许从任意主机登录，建议限制",
                'col4': '高', 'col5': 'DBA',
                'fix_sql': "DROP USER 'root'@'%';"
            })

    # ── 4. TiKV 存储节点状态 ──
    tikv_stores = context.get('tikv_store', [])
    if tikv_stores:
        down_stores = [s for s in tikv_stores if str(s.get('state_name', '')).upper() in ('DOWN', 'OFFLINE')]
        if down_stores:
            issues.append({
                'col1': f'TiKV 节点异常（{len(down_stores)} 个）', 'col2': '高风险',
                'col3': f'发现 {len(down_stores)} 个 TiKV 节点处于 DOWN/OFFLINE 状态，数据可能不可用',
                'col4': '高', 'col5': 'DBA',
                'fix_sql': '-- 检查 TiKV 节点状态：\nSELECT * FROM information_schema.TIKV_STORES;\n-- 检查存储容量：\nSELECT store_id, store_address, capacity, available FROM information_schema.TIKV_STORES;'
            })
        total_stores = len(tikv_stores)
        if total_stores < 3:
            issues.append({
                'col1': 'TiKV 节点数量不足', 'col2': '中风险',
                'col3': f'TiKV 集群仅有 {total_stores} 个节点，生产环境建议至少 3 个节点保证高可用',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 生产环境 TiKV 节点建议 >= 3，使用 TiUP 扩容：\n-- tiup cluster scale-out <cluster-name> <topology.yaml>'
            })

    # ── 5. TiKV 存储空间 ──
    for store in tikv_stores:
        capacity = _float(store.get('capacity', 0))
        used = _float(store.get('used_size', 0))
        addr = store.get('store_address', '?')
        if capacity > 0:
            usage_pct = used / capacity * 100
            if usage_pct > 85:
                cap_gb = capacity / 1024 / 1024 / 1024
                used_gb = used / 1024 / 1024 / 1024
                issues.append({
                    'col1': f'TiKV 存储使用率 {addr}', 'col2': '高风险' if usage_pct > 90 else '中风险',
                    'col3': f'TiKV {addr} 存储使用率 {usage_pct:.1f}%（{used_gb:.1f}GB/{cap_gb:.1f}GB），建议扩容',
                    'col4': '高' if usage_pct > 90 else '中', 'col5': 'DBA',
                    'fix_sql': '-- 使用 TiUP 扩容 TiKV：\n-- tiup cluster scale-out <cluster-name> <topology.yaml>'
                })

    # ── 6. DDL 任务阻塞检测 ──
    ddl_jobs = context.get('ddl_jobs', [])
    if ddl_jobs:
        running = [j for j in ddl_jobs if str(j.get('STATE', '')).lower() in ('running', 'queueing')]
        if running:
            longest = max((j for j in running), key=lambda j: _int(j.get('UPDATED_AT', '')))
            issues.append({
                'col1': f'DDL 任务阻塞（{len(running)} 个）', 'col2': '中风险',
                'col3': f'发现 {len(running)} 个运行中/排队中的 DDL 任务，可能影响集群性能',
                'col4': '中', 'col5': 'DBA',
                'fix_sql': '-- 查看 DDL 任务：\nSELECT JOB_ID, SCHEMA_NAME, TABLE_NAME, JOB_TYPE, STATE FROM information_schema.DDL_JOBS;'
            })

    # ── 7. SQL 执行统计 ──
    stmt_summary = context.get('stmt_summary', [])
    if stmt_summary:
        for row in stmt_summary[:5]:
            exec_count = _int(row.get('exec_count', 0))
            avg_latency = _float(row.get('avg_latency', 0))
            digest_text = str(row.get('digest_text', '')[:80])
            if avg_latency > 0.5 and exec_count > 100:
                issues.append({
                    'col1': f'高频慢查询（{exec_count} 次）', 'col2': '中风险',
                    'col3': f'SQL 执行 {exec_count} 次，平均延迟 {avg_latency:.3f} 秒：{digest_text}',
                    'col4': '中', 'col5': 'DBA',
                    'fix_sql': f'-- 分析执行计划：\n-- EXPLAIN {digest_text[:60]};\n-- 检查索引：\n-- SHOW INDEX FROM <表名>;'
                })

    # ── 8. 系统内存使用率 ──
    mem_usage = _float(context.get('system_info', {}).get('memory', {}).get('usage_percent', 0))
    if mem_usage > 90:
        issues.append({
            'col1': '系统内存使用率', 'col2': '高风险',
            'col3': f'系统内存使用率 {mem_usage:.1f}%，可能触发 OOM',
            'col4': '高', 'col5': '系统管理员',
            'fix_sql': ''
        })
    elif mem_usage > 80:
        issues.append({
            'col1': '系统内存使用率', 'col2': '中风险',
            'col3': f'系统内存使用率 {mem_usage:.1f}%，建议关注',
            'col4': '中', 'col5': '系统管理员',
            'fix_sql': ''
        })

    # ── 9. 磁盘使用率 ──
    for disk in context.get('system_info', {}).get('disk_list', []):
        usage = _float(disk.get('usage_percent', 0))
        mp = disk.get('mountpoint', '/')
        from modules.inspection.analyzer import IGNORE_MOUNTS
        if mp in IGNORE_MOUNTS:
            continue
        if usage > 90:
            issues.append({
                'col1': f'磁盘空间紧张 ({mp})', 'col2': '高风险',
                'col3': f'磁盘 {mp} 使用率 {usage:.1f}%，可能导致写入失败',
                'col4': '高', 'col5': '系统管理员',
                'fix_sql': '-- 清理旧数据或扩容磁盘'
            })
        elif usage > 80:
            issues.append({
                'col1': f'磁盘空间预警 ({mp})', 'col2': '中风险',
                'col3': f'磁盘 {mp} 使用率 {usage:.1f}%，建议及时清理',
                'col4': '中', 'col5': '系统管理员',
                'fix_sql': ''
            })

    print(f"[INFO] smart_analyze_tidb: 完成，发现 {len(issues)} 个问题")
    return issues


def smart_analyze_ivorysql(context: dict) -> list:
    """
    对 IvorySQL 巡检结果执行风险规则分析。
    IvorySQL 兼容 PostgreSQL 协议，复用 PG 规则。
    """
    # 复用 PostgreSQL 的风险规则
    return smart_analyze_pg(context)


def smart_analyze_yashandb(context: dict) -> list:
    """
    对崖山 YashanDB 巡检结果执行基础风险规则分析。
    YashanDB 与 Oracle 兼容，复用 DM8 规则作为基础。
    """
    return smart_analyze_dm(context)


def smart_analyze_kingbase(context: dict) -> list:
    """
    对 KingbaseES 巡检结果执行风险规则分析。
    KingbaseES 兼容 PostgreSQL 协议，复用 PG 规则。
    """
    # 复用 PostgreSQL 的风险规则
    return smart_analyze_pg(context)


def smart_analyze_gbase(context: dict) -> list:
    """
    对 GBase 8s 巡检结果执行风险规则分析。
    GBase 8s 基于 IBM Informix，使用 Informix 系系统表。

    context 中查询结果的格式：list of dicts，例如：
      context['gbase_current_sessions'] == [{'session_count': 5}]
      context['gbase_max_connections'] == [{'cf_name': 'MAXCONNECTIONS', 'cf_effective': '100'}]
    """
    issues = []

    # ── 规则1：连接数使用率过高 ──────────────────────────
    try:
        rows_s = context.get('gbase_current_sessions') or []
        rows_m = context.get('gbase_max_connections') or []
        if rows_s and rows_m:
            cur = int((rows_s[0] or {}).get('session_count') or 0)
            mx  = int((rows_m[0] or {}).get('cf_effective') or 0)
            if mx > 0:
                pct = cur * 100 // mx
                if pct >= 80:
                    issues.append({
                        'rule_id':   'GBASE-001',
                        'level':     'warning' if pct < 90 else 'critical',
                        'title':     f'连接数使用率过高（{pct}%，当前 {cur}/{mx}）',
                        'title_en':  f'High session usage ({pct}%, current {cur}/{mx})',
                        'advice':    '检查应用连接池配置，考虑增加 MAXCONNECTIONS 或排查连接泄漏',
                        'advice_en': 'Check connection pool config; consider increasing MAXCONNECTIONS or troubleshooting connection leaks',
                    })
    except Exception:
        pass

    # ── 规则2：dbspace 配置检查 ──────────────────────────
    try:
        rows = context.get('gbase_dbspace_usage') or []
        dbspace_names = []
        for row in rows:
            name = row.get('dbspace_name') or row.get('name')
            if name:
                dbspace_names.append(name)
        if len(dbspace_names) == 0:
            issues.append({
                'rule_id':   'GBASE-002',
                'level':     'warning',
                'title':     '未检测到任何 dbspace 配置信息',
                'title_en':  'No dbspace configuration detected',
                'advice':    '请确认 sysmaster.sysdbspaces 表可正常访问',
                'advice_en': 'Confirm that sysmaster.sysdbspaces table is accessible',
            })
        elif len(dbspace_names) == 1:
            issues.append({
                'rule_id':   'GBASE-002',
                'level':     'info',
                'title':     f'仅检测到 1 个 dbspace（{dbspace_names[0]}），建议将数据和日志分离存储',
                'title_en':  f'Only 1 dbspace detected ({dbspace_names[0]}), consider separating data and log storage',
                'advice':    '建议创建专用日志 dbspace（plogspace）和临时 dbspace，提升 I/O 性能和数据安全',
                'advice_en': 'Consider creating dedicated log dbspace and temp dbspace for better I/O performance',
            })
    except Exception:
        pass

    # ── 规则3：实例状态异常 ─────────────────────────────
    inst = context.get('gbase_instance_status') or []
    if not inst:
        # 查询结果为空，可能是查询失败
        issues.append({
            'rule_id':   'GBASE-003',
            'level':     'critical',
            'title':     '实例状态检查失败，数据库可能异常',
            'title_en':  'Instance status check failed, database may be abnormal',
            'advice':    '检查 GBase 8s 服务状态（onstat -）、日志文件，确认数据库正常运行',
            'advice_en': 'Check GBase 8s service status (onstat -), log files, confirm database is running normally',
        })

    return issues


# ═══════════════════════════════════════════════════════
#  5. 综合分析入口（供 main_mysql.py / main_pg.py 调用）
# ═══════════════════════════════════════════════════════


def smart_analyze_mongodb(context: dict) -> list:
    """MongoDB 智能风险分析：运行 mongodb.yaml 内置规则（80 条，db_types=[mongodb]）。

    与 mysql/pg 等一致，规则主体放在插件规则引擎（pro/rules/builtin/mongodb.yaml），
    此处仅负责调用 analyze_with_plugins 汇总规则命中项。
    """
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('mongodb', context)
    except Exception as e:
        print(f"[WARN] smart_analyze_mongodb plugin rules failed: {e}")
        plugin_issues = []
    return plugin_issues


def smart_analyze_db2(context: dict) -> list:
    """DB2 智能风险分析：运行 db2.yaml 内置规则（db_types=[db2]）。

    与 mongodb/oracle_jdbc 一致，规则主体放在插件规则引擎
    （pro/rules/builtin/db2.yaml），此处仅负责调用 analyze_with_plugins
    汇总规则命中项；任何异常均降级为空列表，保证巡检不中断。
    """
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('db2', context)
    except Exception as e:
        print(f"[WARN] smart_analyze_db2 plugin rules failed: {e}")
        plugin_issues = []
    return plugin_issues


def smart_analyze_clickhouse(context: dict) -> list:
    """ClickHouse 智能风险分析：运行 clickhouse.yaml 内置规则（db_types=[clickhouse]）。

    与 db2/oracle_jdbc/mongodb 一致，规则主体放在插件规则引擎
    （pro/rules/builtin/clickhouse.yaml），此处仅负责调用 analyze_with_plugins
    汇总规则命中项；任何异常均降级为空列表，保证巡检不中断。
    """
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('clickhouse', context)
    except Exception as e:
        print(f"[WARN] smart_analyze_clickhouse plugin rules failed: {e}")
        plugin_issues = []
    return plugin_issues


def smart_analyze_redis(context: dict) -> list:
    """Redis 单机智能风险分析：运行 redis.yaml 内置规则（db_types=[redis, redis-cluster]）。

    与 mongodb/oracle_jdbc/db2 一致，规则主体放在插件规则引擎
    （pro/rules/builtin/redis.yaml），此处仅负责调用 analyze_with_plugins
    汇总规则命中项；任何异常均降级为空列表，保证巡检不中断。
    """
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('redis', context)
    except Exception as e:
        print(f"[WARN] smart_analyze_redis plugin rules failed: {e}")
        plugin_issues = []
    return plugin_issues


def smart_analyze_redis_cluster(context: dict) -> list:
    """Redis 集群智能风险分析：运行 redis-cluster.yaml + redis.yaml 内置规则。

    redis.yaml 的 db_types 已含 redis-cluster，故调用 analyze_with_plugins('redis-cluster')
    会同时命中通用规则与集群专属规则；任何异常均降级为空列表。
    """
    try:
        from modules.pro.rule_engine import analyze_with_plugins
        plugin_issues = analyze_with_plugins('redis-cluster', context)
    except Exception as e:
        print(f"[WARN] smart_analyze_redis_cluster plugin rules failed: {e}")
        plugin_issues = []
    return plugin_issues


def smart_analyze_mariadb_extras(context: dict, conn=None) -> list:
    """
    MariaDB 专有参数/特性补充检查（低风险探测，不覆盖 MySQL 主规则结果）。

    设计原则：
    - 仅做「探测是否启用」式检查：先查询再判断，未启用的特性不产出任何项。
    - 所有检查项等级统一为「提示/低」，避免干扰主规则（smart_analyze_mysql）的风险评级。
    - 容错：无可用连接（conn 为空且 context 中无连接）时返回空列表，不抛异常。

    检查项（每一项均先查询再判断，不启用则不产出）：
    1. Aria 存储引擎状态 + aria_* 相关变量（如 aria_pagecache_buffer_size）
    2. 线程池 thread_pool（SHOW VARIABLES LIKE 'thread_pool_size' 存在且 >0 才检查）
    3. TokuDB / Spider 引擎（information_schema.engines 中存在才检查）
    4. query_cache 已移除残留（MariaDB 11.0+ 移除，旧配置变量被引用则告警）
    5. wsrep / Galera 集群状态（仅当 SHOW VARIABLES LIKE 'wsrep%' 返回非空才检查）

    :param context: checkdb() 返回的上下文（兼容性参数，预留）
    :param conn: 可选，MariaDB 连接对象；若为空则尝试从 context 中取
                 ('conn' / '_conn' / 'connection')。
    :return: 风险项列表，结构同 smart_analyze_mysql 的 issue 字典
             (col1/col2/col3/col4/col5/fix_sql)
    """
    extras = []

    # 解析连接：优先用显式传入的 conn，否则从 context 中尝试获取
    if conn is None:
        conn = context.get('conn') or context.get('_conn') or context.get('connection')
    if conn is None:
        # 无可用连接，无法探测，直接返回空（不报错）
        return extras

    def _query(sql):
        """执行查询并返回 list[dict]；出错返回空列表。"""
        try:
            cur = conn.cursor()
            cur.execute(sql)
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description] if cur.description else []
            cur.close()
            return [dict(zip(cols, row)) for row in rows]
        except Exception:
            return []

    def _var_like(pattern):
        """SHOW VARIABLES LIKE pattern，返回 [(Variable_name, Value), ...]"""
        try:
            cur = conn.cursor()
            cur.execute("SHOW VARIABLES LIKE %s", (pattern,))
            rows = cur.fetchall()
            cur.close()
            return rows
        except Exception:
            return []

    def _var_value(pattern):
        rows = _var_like(pattern)
        if rows and len(rows[0]) >= 2:
            return rows[0][1]
        return None

    # ── 1. Aria 存储引擎状态 ──
    try:
        aria_enabled = _var_value('aria_enabled')
        # Aria 默认内置于 MariaDB（aria_enabled 通常为 ON），仅当启用且配置了
        # 独立缓冲时才给出优化建议，否则不产出。
        if str(aria_enabled).upper() in ('ON', '1', 'TRUE'):
            aria_pcache = _var_value('aria_pagecache_buffer_size')
            extras.append({
                'col1': 'Aria 存储引擎已启用',
                'col2': '低风险',
                'col3': ('MariaDB 内置 Aria 存储引擎处于启用状态（aria_enabled=ON）。'
                         '若实例大量使用 Aria 表，建议按需调大 aria_pagecache_buffer_size'
                         '（当前值：%s），以提升 Aria 索引缓存命中率。' % (aria_pcache,)),
                'col4': '低',
                'col5': 'DBA',
                'fix_sql': "SET GLOBAL aria_pagecache_buffer_size = <size>;  -- 需结合实例内存评估",
            })
    except Exception:
        pass

    # ── 2. 线程池（Thread Pool）──
    try:
        tp_size = _var_value('thread_pool_size')
        if tp_size is not None and str(tp_size).isdigit() and int(tp_size) > 0:
            extras.append({
                'col1': '线程池已启用 (thread_pool_size>0)',
                'col2': '低风险',
                'col3': ('检测到线程池已启用（thread_pool_size=%s）。线程池适合高并发短连接'
                         '场景，建议结合业务并发量评估 thread_pool_size 与 thread_pool_oversubscribe'
                         ' 是否合理，避免连接被长时间阻塞。' % (tp_size,)),
                'col4': '低',
                'col5': 'DBA',
                'fix_sql': "SET GLOBAL thread_pool_size = <n>;  -- 通常建议接近 CPU 核数",
            })
    except Exception:
        pass

    # ── 3. TokuDB / Spider 引擎 ──
    try:
        engines = _query("SELECT ENGINE, SUPPORT FROM information_schema.engines")
        engine_map = {str(e.get('ENGINE', '')).upper(): str(e.get('SUPPORT', '')).upper() for e in engines}
        for eng in ('TOKUDB', 'SPIDER'):
            sup = engine_map.get(eng)
            if sup and sup != 'NO':
                extras.append({
                    'col1': '%s 引擎可用' % eng,
                    'col2': '低风险',
                    'col3': ('检测到 %s 存储引擎可用（SUPPORT=%s）。该引擎为特性扩展，'
                             '若未实际使用请确认是否必要，避免引入额外维护与版本升级兼容性风险。' % (eng, sup)),
                    'col4': '低',
                    'col5': 'DBA',
                    'fix_sql': '',
                })
    except Exception:
        pass

    # ── 4. query_cache 已移除残留（MariaDB 11.0+ 已彻底移除）──
    try:
        # 11.0+ 已移除 query_cache_*；仍能查到旧变量，说明版本较旧或存在误用引用
        qc_rows = _var_like('query_cache%')
        if qc_rows:
            qc_info = '; '.join('%s=%s' % (r[0], r[1]) for r in qc_rows if len(r) >= 2)
            extras.append({
                'col1': 'query_cache 旧配置仍存在',
                'col2': '低风险',
                'col3': ('探测到 query_cache 相关变量（%s）。MariaDB 10.1.7 起 query cache 默认禁用，'
                         '11.0+ 已彻底移除；若实例仍大量依赖 query cache 配置，'
                         '升级到 11.0+ 时会失效，建议评估移除。' % (qc_info,)),
                'col4': '低',
                'col5': 'DBA',
                'fix_sql': "SET GLOBAL query_cache_type = 0;  -- 如未使用，建议关闭/移除相关配置",
            })
    except Exception:
        pass

    # ── 5. wsrep / Galera 集群状态 ──
    try:
        wsrep_rows = _var_like('wsrep%')
        if wsrep_rows:
            # 集群已启用：仅当 wsrep 相关变量非空/非 OFF 时检查健康
            wsrep_on = _var_value('wsrep_on')
            wsrep_ready = _var_value('wsrep_ready')
            cluster_size = _var_value('wsrep_cluster_size')
            notes = []
            if str(wsrep_on).upper() == 'ON':
                notes.append('wsrep_on=ON')
            if wsrep_ready is not None and str(wsrep_ready).upper() != 'ON':
                notes.append('wsrep_ready=%s（非 ON，集群可能未就绪）' % wsrep_ready)
            if cluster_size is not None and str(cluster_size).isdigit() and int(cluster_size) < 2:
                notes.append('wsrep_cluster_size=%s（单节点，存在脑裂/可用性风险）' % cluster_size)
            detail = '；'.join(notes) if notes else 'wsrep 变量存在，集群相关参数已加载'
            extras.append({
                'col1': 'Galera 集群 (wsrep) 已启用',
                'col2': '低风险',
                'col3': ('检测到 wsrep/Galera 集群相关变量（集群大小=%s）。%s。'
                         '建议关注 wsrep_cluster_size、wsrep_ready、wsrep_local_state_comment'
                         ' 等集群健康指标，确保节点同步正常。' % (cluster_size, detail)),
                'col4': '低',
                'col5': 'DBA',
                'fix_sql': '',
            })
    except Exception:
        pass

    return extras


def smart_analyze_mariadb(context: dict) -> list:
    """
    MariaDB 智能分析入口（供 web_ui.py 按名调用）。

    MariaDB 与 MySQL 协议/参数高度兼容，直接复用 MySQL 风险分析主规则，
    并叠加 MariaDB 专有参数补充检查（低风险探测，无实时连接时不产出）。

    :param context: checkdb()/巡检返回的上下文
    :return: 风险项列表（col1/col2/col3/col4/col5/fix_sql）
    """
    issues = smart_analyze_mysql(context)
    try:
        extras = smart_analyze_mariadb_extras(context)
        if extras:
            issues = issues + extras
    except Exception as e:  # 补充检查异常不影响主规则
        print(f"[WARN] smart_analyze_mariadb extras failed: {e}")
    return issues


def run_full_analysis(db_type: str, host: str, port, label: str,
                      context: dict, base_dir: str,
                      ai_backend: str = None, ai_key: str = None,
                      ai_url: str = None, ai_model: str = None) -> dict:
    """
    一键执行完整增强分析（智能规则 + 历史存储 + AI诊断）。

    :param db_type: 'mysql'、'pg' 或 'oracle'
    :param host/port/label: 数据库信息
    :param context: checkdb() 返回的 context
    :param base_dir: 项目根目录（用于存储 history.json）
    :param ai_*: AI 诊断配置（支持本地 Ollama 或在线模型，在线模型需在 dbc_config.json 启用 online_enabled）
    :return: {
        'issues': [...],       # 增强风险列表
        'ai_advice': str,      # AI 建议文本（未启用时为空字符串）
        'trend': {...},        # 历史趋势数据
        'comparison': {...},   # 与上次对比
    }

    安全说明：本地 Ollama 模式下数据不外传；启用在线模型时会按配置发送至远端 API，请知悉。
    """
    # 1. 增强智能分析
    if db_type == 'mysql':
        issues = smart_analyze_mysql(context)
    elif db_type == 'mariadb':
        # MariaDB 与 MySQL 协议/参数高度兼容，直接复用 MySQL 风险分析主规则（不另起平行逻辑）
        issues = smart_analyze_mysql(context)
        # MariaDB 专有参数补充检查（低风险探测），结果挂到 result['mariadb_extras']
        mariadb_extras = smart_analyze_mariadb_extras(context)
    elif db_type == 'oceanbase':
        # OceanBase MySQL 租户与 MySQL 协议/参数高度兼容，直接复用 MySQL 风险分析主规则
        issues = smart_analyze_mysql(context)
        # OceanBase 专有 YAML 规则（db_types:[oceanbase]），复用 MySQL context 键
        try:
            from modules.pro.rule_engine import analyze_with_plugins
            plugin_issues = analyze_with_plugins('oceanbase', context)
            if plugin_issues:
                issues.extend(plugin_issues)
        except Exception:
            pass
    elif db_type == 'pg':
        issues = smart_analyze_pg(context)
    elif db_type == 'oracle':
        issues = smart_analyze_oracle(context)
    elif db_type == 'dm':
        issues = smart_analyze_dm(context)
    elif db_type == 'sqlserver':
        issues = smart_analyze_sqlserver(context)
    elif db_type == 'tidb':
        issues = smart_analyze_tidb(context)
    elif db_type == 'ivorysql':
        issues = smart_analyze_ivorysql(context)
    elif db_type == 'halodb':
        # HaloDB（羲和）为 PG14 内核血统，复用 PG 智能分析
        issues = smart_analyze_pg(context)
    elif db_type == 'yashandb':
        issues = smart_analyze_yashandb(context)
    elif db_type == 'gbase':
        issues = smart_analyze_gbase(context)
    elif db_type == 'kingbase':
        issues = smart_analyze_kingbase(context)
    elif db_type == 'db2':
        issues = smart_analyze_db2(context)
    elif db_type == 'clickhouse':
        issues = smart_analyze_clickhouse(context)
    else:
        issues = []  # 未知类型，返回空列表

    # 2. 保存历史并获取趋势
    hm = HistoryManager(base_dir)
    hm.save_snapshot(db_type, host, port, label, context)
    trend = hm.get_trend(db_type, host, port)
    comparison = hm.get_comparison(db_type, host, port)

    # 3. AI 诊断（可选）
    advisor = AIAdvisor(backend=ai_backend, api_key=ai_key, api_url=ai_url, model=ai_model)
    ai_advice = ''
    if advisor.enabled:
        print(f"🤖 正在调用 AI 诊断（{advisor.backend} / {advisor.model}）...")
        ai_advice = advisor.diagnose(db_type, label, context, issues)

    result = {
        'issues': issues,
        'ai_advice': ai_advice,
        'trend': trend,
        'comparison': comparison,
    }
    # MariaDB 专有参数检查作为补充信息挂到 mariadb_extras，不覆盖 MySQL 主规则结果
    if db_type == 'mariadb':
        result['mariadb_extras'] = mariadb_extras
    return result


def run_ai_diagnosis(db_type, label, context, issues=None, lang='zh', timeout=600):
    """统一的 AI 诊断调用接口（所有插件 / 内置引擎共用，避免重复实现与静默失败）。

    自动读取 dbc_config.json 的 ai 配置、构造 AIAdvisor 并调用 diagnose。
    返回诊断文本；未启用时返回空字符串，调用失败时返回以「⚠」开头的错误说明串（非空），并打印分级日志
    （[AI] / [WARN] / [ERROR]），这些前缀不在前端日志过滤列表，巡检日志面板可见。

    :param db_type: 数据库类型标识('mysql','pg','oracle','hgdb','redis','db2','clickhouse','mongodb','uxdb',...)
    :param label:   数据库标签（host / 实例名），用于 Prompt 展示
    :param context: 采集得到的 context dict（diagnose 内部按需提取指标）
    :param issues:  风险项列表（auto_analyze 结果）；省略时从 context['auto_analyze'] 取
    :param lang:    语言 'zh' / 'en'
    :param timeout: 请求超时（秒）
    :return:        诊断文本或 ''
    """
    if issues is None:
        issues = context.get('auto_analyze', []) or []
    try:
        _backend = 'openai'
        try:
            import os as _os, json as _json
            _p = DBC_CONFIG_PATH
            if _os.path.exists(_p):
                with open(_p, 'r', encoding='utf-8') as _f:
                    _ai = _json.load(_f).get('ai', {})
                # 与 modules/web/app.py 的 AWR 步骤解析保持一致：
                # 在线模型开启 → 用 online_backend；未开启 → 回落到本地 backend（默认 ollama）
                _online_on = _ai.get('online_enabled', False)
                _backend = (_ai.get('online_backend', 'openai') or 'openai') if _online_on \
                    else (_ai.get('backend', 'ollama') or 'ollama')
                _api_url = _ai.get('api_url', '')  # Ollama URL
                _model = _ai.get('model', '')  # Ollama model
        except Exception:
            pass
        advisor = AIAdvisor(backend=_backend, api_url=_api_url, model=_model)
        if not advisor.enabled:
            print(f"[AI] 诊断被禁用（backend={advisor.backend}）；请确认 dbc_config.json 的 ai.online_enabled=true 且 backend={_backend}")
            return ''
        print(f"[AI] 诊断已启用，准备调用 backend={advisor.backend} model={advisor.model} url={advisor.api_url}")
        advice = advisor.diagnose(db_type, label, context, issues, lang=lang, timeout=timeout)
        if not advice:
            print(f"[WARN] AI 诊断返回空字符串（db_type={db_type}）；请检查 API 地址/密钥/网络/模型")
        else:
            print(f"[AI] 诊断完成，长度={len(advice)}")
        return advice or ''
    except Exception as e:
        # 外层兜底：不向用户暴露内部异常 / 完整堆栈，仅给出友好提示并跳过 AI 诊断
        _friendly_ai_failure(e, 'unknown')
        print("[ERROR] AI 诊断流程异常，已跳过 AI 诊断（详见 debug 日志）")
        return ''


# ═══════════════════════════════════════════════════════
#  问题清单汇总（Web UI / 定时巡检 / CLI 统一口径）
# ═══════════════════════════════════════════════════════

# db_type 别名 → smart_analyze_* 函数名后缀
_ISSUE_ANALYZER_ALIASES = {
    'postgresql': 'pg',
    'postgres': 'pg',
    'sqlserver_jdbc': 'sqlserver',
    'oracle_full': 'oracle',
    'dm8': 'dm',
    # OceanBase 兼容 MySQL 协议：Web UI 任务配置使用 smart_analyze_mysql，
    # 此处保持一致，确保报告/通知/历史/智能分析推导到同一分析函数。
    'oceanbase': 'mysql',
}


def collect_issues(db_type: str, context, analyzer_fn: str = '') -> list:
    """汇总一次巡检发现的问题清单（统计口径与 Web UI「智能分析」保持一致）。

    合并来源（按 col1 去重，保留出现顺序）：
      1. context['auto_analyze'] —— 检查器/配置基线已产生的风险
      2. context['issues']       —— 部分检查器返回的问题列表
      3. smart_analyze_<db_type>(context) —— 增强智能分析规则

    历史问题：`modules/inspection/run.py::_record_inspection` 之前只读取
    `ret['issues']`，既没有读取 `auto_analyze`，也没有把它写入巡检历史，
    导致 Oracle 等「问题放在 context['auto_analyze']」的路径在
    「数据库巡检历史 → 问题列表」中被显示为「无问题」。统一收敛到本函数后，
    Web UI 一次性巡检、定时巡检告警、CLI 巡检记录三处口径一致。

    参数:
        db_type:     数据库类型简称（mysql / pg / oracle / dm / ...），
                     兼容 'postgresql'、'sqlserver_jdbc' 等别名
        context:     巡检结果上下文（checkdb / single_inspection 返回值）
        analyzer_fn: 显式指定分析函数名（可选，优先于按 db_type 推导）

    返回:
        元素为 dict 的问题列表；空列表表示「未发现可统计问题」，
        不代表巡检失败。
    """
    items, seen = [], set()

    def _add(seq):
        if not isinstance(seq, (list, tuple)):
            return
        for it in seq:
            if isinstance(it, str):
                it = {'description': it}
            if not isinstance(it, dict):
                continue
            key = it.get('col1') or it.get('description') or it.get('title') or ''
            if key:
                if key in seen:
                    continue
                seen.add(key)
            items.append(it)

    if not isinstance(context, dict):
        return items

    _add(context.get('auto_analyze'))
    _add(context.get('issues'))

    # 推导并合并「智能分析」结果（best-effort，异常/签名不符时忽略）
    fn_name = analyzer_fn or ''
    if not fn_name:
        _t = str(db_type or '').strip().lower()
        _suffix = _ISSUE_ANALYZER_ALIASES.get(_t, _t)
        if _suffix:
            fn_name = 'smart_analyze_%s' % _suffix

    fn = globals().get(fn_name) if fn_name else None
    if callable(fn):
        try:
            import inspect as _inspect
            # 仅调用「只依赖 context」的分析函数，避免误传缺失的连接参数
            required = [p for p in _inspect.signature(fn).parameters.values()
                        if p.default is p.empty]
            if len(required) <= 1:
                _add(fn(context))
        except Exception:
            pass

    return items

