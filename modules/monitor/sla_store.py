# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
监控在线率（SLA）状态存储层 —— issue #69 / P0。

与 ``history_store.samples`` 的关系
-----------------------------------
``samples`` 是"指标快照白名单表"（15s 一轮、30 天），只能粗算状态；
本模块是独立的"可用性状态表"，只存三样东西：

1. ``sla_heartbeat``：每实例每分钟一条，记录该分钟最差状态；
2. ``sla_event``：仅在状态**迁移**时写一行，用于宕机起止配对。

硬性合规约束（与 history_store 一致）
-------------------------------------
- 底层 SQLite 单文件 ``<DATA_DIR>/sla_history.db``（DATA_DIR 见 modules/core/
  paths.py，支持 DBCHECK_DATA_DIR 环境变量），data/ 已在 .gitignore；
- **只存分类码**：iid / 时间 / state / reason_code / source；
  host / port / label / err / 密码 / 错误信息原文一律不落库；
- 实例展示名由 API 层按 iid 从已授权实例列表关联，不持久化名称。

状态语义
--------
OK       数据库可达（warn/crit 只是告警，不影响在线率）
DOWN     数据库不可达（含认证/配置错误，按用户确认的口径算不可用）
MONITOR  监控服务/采集链路自身异常（SSH、驱动、采集器异常、pending）
         不计入分母，避免把监控中断算成数据库宕机

同一分钟内若同时出现 OK 与 DOWN，按优先级 DOWN > MONITOR > OK 取最差值，
宁可低估在线率也不高估。
"""

import os
import re
import sqlite3
import threading
import time
import contextlib

from modules.core import paths

# SLA 库一律以 modules.core.paths.DATA_DIR 为准，禁止用 __file__ 上溯推算：
# frozen 打包下 __file__ 上溯得到 <exe>/_internal，会把 SLA 历史写进分发包
# 内部，手动覆盖解压升级即丢（历史数据无损的根因之一）。
# DATA_DIR 支持 DBCHECK_DATA_DIR 环境变量（指向数据根或 data 目录本身均可识别），
# Docker 默认落点即挂载卷 /app/data。
DB_PATH = str(paths.DATA_DIR / 'sla_history.db')

RETENTION_DAYS = int(os.environ.get('DBCHECK_SLA_RETENTION_DAYS', '90'))
BUCKET_SECONDS = 60
PURGE_INTERVAL = 3600

STATE_OK = 'OK'
STATE_DOWN = 'DOWN'
STATE_MONITOR = 'MONITOR'
_RANK = {STATE_OK: 1, STATE_MONITOR: 2, STATE_DOWN: 3}

# 监控链路自身异常的特征（只用于分类匹配，原文不落库）
_MONITOR_PAT = re.compile(
    r'ssh|tunnel|隧道|paramiko|modulenotfounderror|no module named|'
    r'\.jar\b|driver[^a-z]|驱动缺失|采集器|collector|批量子进程|'
    r'未覆盖该\s*sql|实例列表获取失败', re.I)
_AUTH_PAT = re.compile(
    r'access denied|authentication|ora-01017|login failed|'
    r'invalid password|password authentication|密码错误|用户名或密码', re.I)
_TUNNEL_PAT = re.compile(r'ssh|tunnel|隧道|paramiko', re.I)
_DRIVER_PAT = re.compile(r'\.jar\b|driver[^a-z]|模块|module', re.I)


def classify_frame(frame, collector_error=False):
    """把一轮采集帧分类为 ``(state, reason_code, source)``。

    纯函数，便于单测；不接触数据库，也不保留任何错误原文。
    """
    frame = frame or {}
    screen = frame.get('screen') or {}
    home = frame.get('home') or {}
    if collector_error or frame.get('_sla_collector_error'):
        return STATE_MONITOR, 'collector_error', 'unified'

    parts = []
    for v in (screen.get('err'), home.get('error'), screen.get('conn_err')):
        if v:
            parts.append(str(v))
    err_text = ' | '.join(parts)

    # err_kind=query 表示连接已建立、仅 SQL/权限失败：不记宕机
    kind = None
    for bucket in (frame.get('conn') or {}, frame.get('slow') or {}):
        for v in bucket.values():
            if isinstance(v, dict) and v.get('error'):
                kind = v.get('err_kind')
                break
        if kind:
            break

    status = str(screen.get('status') or '')
    if status == 'pending' and not err_text:
        # 首轮占位/本轮未落定：既不是 DB 故障也不是已证实的在线
        return STATE_MONITOR, 'pending', 'screen'
    if err_text and _MONITOR_PAT.search(err_text):
        if _TUNNEL_PAT.search(err_text):
            reason = 'ssh_tunnel'
        elif _DRIVER_PAT.search(err_text):
            reason = 'driver_missing'
        else:
            reason = 'collector_error'
        return STATE_MONITOR, reason, 'monitor'
    if (kind == 'query' and status != 'down'
            and home.get('available') is not False):
        # 连接已建立、仅 SQL/权限失败：实例在线，但标注原因便于下钻
        return STATE_OK, 'query_warn', 'db'
    if status == 'down' or home.get('available') is False:
        reason = 'db_auth' if err_text and _AUTH_PAT.search(err_text) else 'db_connect'
        return STATE_DOWN, reason, 'db'
    if status in ('warn', 'crit'):
        return STATE_OK, 'alert_' + status, 'db'
    return STATE_OK, 'ok', 'db'


class SLAStore:
    """SLA 状态存储：分钟心跳 + 状态迁移事件。"""

    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._lock = threading.RLock()
        self._last = {}
        self._last_purge = 0.0
        self._init_db()
        self._load_last()

    @contextlib.contextmanager
    def _conn(self):
        """连接上下文：保留 sqlite3 with 的 commit/rollback 语义，并关闭连接（#104）。"""
        c = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            c.execute('PRAGMA journal_mode=WAL')
            yield c
            c.commit()
        except Exception:
            try: c.rollback()
            except Exception: pass
            raise
        finally:
            c.close()

    def _init_db(self):
        with self._conn() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS sla_heartbeat (
                iid TEXT NOT NULL,
                bucket INTEGER NOT NULL,
                ts REAL NOT NULL,
                state TEXT NOT NULL,
                reason_code TEXT,
                source TEXT,
                rank INTEGER NOT NULL,
                PRIMARY KEY (iid, bucket)
            )''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_hb_bucket ON sla_heartbeat(bucket)')
            c.execute('''CREATE TABLE IF NOT EXISTS sla_event (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                iid TEXT NOT NULL,
                ts REAL NOT NULL,
                from_state TEXT,
                to_state TEXT NOT NULL,
                reason_code TEXT,
                source TEXT
            )''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_sla_event_iid_ts ON sla_event(iid, ts)')
        self.purge_older_than(RETENTION_DAYS)

    def _load_last(self):
        """进程重启后从心跳表恢复各实例最后一次状态，避免误报迁移事件。"""
        with self._conn() as c:
            rows = c.execute('''SELECT h.iid, h.state, h.reason_code, h.source
                FROM sla_heartbeat h
                JOIN (SELECT iid, MAX(bucket) AS mb FROM sla_heartbeat GROUP BY iid) m
                  ON m.iid = h.iid AND m.mb = h.bucket''').fetchall()
        self._last = {str(r[0]): (r[1], r[2] or '', r[3] or '') for r in rows}

    @staticmethod
    def _insert_event(c, iid, ts, from_state, to_state, reason_code, source):
        c.execute('''INSERT INTO sla_event
            (iid, ts, from_state, to_state, reason_code, source)
            VALUES (?, ?, ?, ?, ?, ?)''',
            (iid, ts, from_state, to_state, reason_code or '', source or ''))

    def record_frame(self, iid, frame, ts=None):
        state, reason, source = classify_frame(frame)
        return self.record(iid, state, reason, source, ts=ts)

    def record(self, iid, state, reason_code='', source='', ts=None):
        """记一条状态。每分钟同实例取最差值；状态迁移才写事件。"""
        iid = str(iid or '') if iid is not None else ''
        if not iid or state not in _RANK:
            return None
        ts = float(ts) if ts is not None else time.time()
        bucket = int(ts // BUCKET_SECONDS) * BUCKET_SECONDS
        with self._lock:
            with self._conn() as c:
                c.execute('''INSERT INTO sla_heartbeat
                    (iid, bucket, ts, state, reason_code, source, rank)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(iid, bucket) DO UPDATE SET
                        ts = excluded.ts,
                        state = CASE WHEN excluded.rank > sla_heartbeat.rank
                                     THEN excluded.state ELSE sla_heartbeat.state END,
                        reason_code = CASE WHEN excluded.rank > sla_heartbeat.rank
                                     THEN excluded.reason_code ELSE sla_heartbeat.reason_code END,
                        source = CASE WHEN excluded.rank > sla_heartbeat.rank
                                     THEN excluded.source ELSE sla_heartbeat.source END,
                        rank = MAX(sla_heartbeat.rank, excluded.rank)''',
                    (iid, bucket, ts, state, reason_code or '', source or '', _RANK[state]))
                prev = self._last.get(iid)
                if prev is None:
                    if state == STATE_DOWN:
                        self._insert_event(c, iid, ts, 'UNKNOWN', state,
                                           reason_code, source)
                elif prev[0] != state:
                    self._insert_event(c, iid, ts, prev[0], state,
                                       reason_code, source)
                self._last[iid] = (state, reason_code or '', source or '')

            now = time.time()
            if now - self._last_purge > PURGE_INTERVAL:
                try:
                    self.purge_older_than(RETENTION_DAYS)
                except Exception:
                    pass
                self._last_purge = now
        return state

    def record_collector_failure(self, iids, reason='collector_error'):
        """整轮采集失败：对已知实例写 MONITOR，不记 DB 宕机。"""
        for iid in (iids or []):
            try:
                self.record(iid, STATE_MONITOR, reason, 'unified')
            except Exception:
                pass

    def query_heartbeats(self, from_ts=None, to_ts=None, iids=None):
        where, args = [], []
        if from_ts is not None:
            where.append('bucket >= ?')
            args.append(int(float(from_ts) // BUCKET_SECONDS) * BUCKET_SECONDS)
        if to_ts is not None:
            where.append('bucket <= ?')
            args.append(int(float(to_ts) // BUCKET_SECONDS) * BUCKET_SECONDS)
        if iids is not None:
            ids = [str(i) for i in iids if str(i)]
            if not ids:
                return []
            where.append('iid IN (%s)' % ','.join('?' * len(ids)))
            args.extend(ids)
        sql = 'SELECT iid, bucket, ts, state, reason_code, source FROM sla_heartbeat'
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY iid, bucket'
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def query_events(self, from_ts=None, to_ts=None, iids=None):
        where, args = [], []
        if from_ts is not None:
            where.append('ts >= ?'); args.append(float(from_ts))
        if to_ts is not None:
            where.append('ts <= ?'); args.append(float(to_ts))
        if iids is not None:
            ids = [str(i) for i in iids if str(i)]
            if not ids:
                return []
            where.append('iid IN (%s)' % ','.join('?' * len(ids)))
            args.extend(ids)
        sql = '''SELECT id, iid, ts, from_state, to_state, reason_code, source
                 FROM sla_event'''
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY iid, ts, id'
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def purge_older_than(self, days=RETENTION_DAYS):
        cutoff = time.time() - max(1, int(days)) * 86400.0
        with self._conn() as c:
            c.execute('DELETE FROM sla_heartbeat WHERE ts < ?', (cutoff,))
            c.execute('DELETE FROM sla_event WHERE ts < ?', (cutoff,))


_store = None
_store_lock = threading.Lock()


def get_sla_store():
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = SLAStore()
    return _store


def reset_for_test(db_path):
    """测试用：按指定路径重建单例。"""
    global _store
    with _store_lock:
        _store = SLAStore(db_path=db_path)
    return _store
