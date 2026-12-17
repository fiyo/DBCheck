# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
数据源维护模式（Maintenance Mode）—— 计划内维护的监控/告警/SLA 联动。

背景
----
数据库计划内维护（版本升级、数据迁移、服务器重启等）期间，实例会短暂不可达。
若不做任何处理，统一采集器会把这类「计划内停机」记成 DOWN 并触发宕机告警，
既误报故障，又污染 SLA 在线率。本模块提供一套可持久化、可审计、与现有
采集/告警/SLA 链路解耦的维护模式机制。

设计原则（对齐仓库既有约束）
---------------------------
- 复用现有机制：监控启停复用 instances.enabled 语义的「采集暂停」；告警静默、
  SLA 排除均在本模块集中判定，采集器 / 告警器 / SLA 只在本模块暴露的纯函数
  处接入，不各自复制逻辑。
- 状态持久化：维护窗口与维护记录均落 SQLite（data/maintenance.db），服务重启
  后从库恢复，不丢状态；实例上的「采集暂停」开关落在 instances 表既有列。
- 兼容迁移：不改动 instances 表既有列语义；维护记录为独立新表，旧库无感。

维护窗口（maintenance_window）字段
---------------------------------
- mode            'immediate' 立即维护 / 'scheduled' 预约维护
- start_ts/end_ts 计划起止（epoch 秒）；immediate 时 start_ts=创建时刻，
  end_ts 可为空；手动/自动结束时 end_ts 为空则回填实际结束时刻
  （end_ts=COALESCE(end_ts, actual_end_ts)），保证 SLA 排除区间有界
- reason          维护原因（文本）
- operator        操作人（登录用户名，审计用）
- continue_collect 维护期间是否继续采集（默认 True）
- pause_alert     维护期间是否暂停告警（默认 True）
- sla_exclude     计划内维护时段是否排除在 SLA 统计外（默认 True）
- status          'pending' 预约待生效 / 'active' 生效中 / 'ended' 已结束 /
                  'cancelled' 已取消
- end_reason      结束方式：'auto' 到期自动 / 'manual' 手动结束 / 'cancel' 取消
- actual_start_ts / actual_end_ts 实际起止（epoch 秒）

状态判定（纯函数，供采集/告警/SLA 调用）
--------------------------------------
- monitor_paused(iid)   是否处于「采集已暂停」的维护中（监控已停用）
- alert_silenced(iid)   是否处于「告警已暂停」的维护中
- is_maintaining(iid)   是否处于任一生效中的维护窗口（维护中）
- sla_excluded_ranges(iid) 需从 SLA 有效时长中排除的 [start,end] 区间列表
"""

import os
import sqlite3
import threading
import time
import uuid
import contextlib
from datetime import datetime

# 与 sla_store 一致的状态常量语义（本模块只引用，不重复定义采集状态）
STATUS_PENDING = 'pending'    # 预约待生效
STATUS_ACTIVE = 'active'      # 生效中（维护进行中）
STATUS_ENDED = 'ended'        # 已结束
STATUS_CANCELLED = 'cancelled'  # 已取消（未开始即取消）

# 维护记录保留天数（与 SLA 心跳一致的清理节奏；维护记录属审计数据，保留更久）
RETENTION_DAYS = 365
PURGE_INTERVAL = 3600.0


def _now_ts():
    return time.time()


def _iso(ts=None):
    ts = float(ts) if ts is not None else _now_ts()
    return datetime.fromtimestamp(ts).isoformat()


class MaintenanceStore:
    """维护窗口 + 维护记录存储（SQLite，线程安全，单例见 get_maintenance_store）。"""

    def __init__(self, db_path=None):
        if db_path is None:
            from modules.core import paths
            db_path = os.path.join(str(paths.DATA_DIR), 'maintenance.db')
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path) or '.', exist_ok=True)
        self._lock = threading.RLock()
        self._last_purge = 0.0
        self._init_db()

    @contextlib.contextmanager
    def _conn(self):
        """连接上下文：保留 sqlite3 with 的 commit/rollback 语义，并关闭连接（#104）。"""
        c = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            c.execute('PRAGMA journal_mode=WAL')
            c.row_factory = sqlite3.Row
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
            c.execute('''CREATE TABLE IF NOT EXISTS maintenance_window (
                id TEXT PRIMARY KEY,
                iid TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'immediate',
                start_ts REAL NOT NULL,
                end_ts REAL,
                reason TEXT DEFAULT '',
                operator TEXT DEFAULT '',
                continue_collect INTEGER DEFAULT 1,
                pause_alert INTEGER DEFAULT 1,
                sla_exclude INTEGER DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending',
                end_reason TEXT DEFAULT '',
                actual_start_ts REAL,
                actual_end_ts REAL,
                created_at TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            )''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mw_iid ON maintenance_window(iid)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mw_status ON maintenance_window(status)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mw_start ON maintenance_window(start_ts)')
            # 维护记录：窗口结束/取消后归档一条，供历史查询与审计。
            # 与窗口表分表，保证「真实历史故障/维护记录不得追溯删除」。
            c.execute('''CREATE TABLE IF NOT EXISTS maintenance_record (
                id TEXT PRIMARY KEY,
                window_id TEXT,
                iid TEXT NOT NULL,
                name TEXT DEFAULT '',
                db_type TEXT DEFAULT '',
                reason TEXT DEFAULT '',
                operator TEXT DEFAULT '',
                planned_start_ts REAL,
                planned_end_ts REAL,
                actual_start_ts REAL,
                actual_end_ts REAL,
                end_reason TEXT DEFAULT '',
                continue_collect INTEGER DEFAULT 1,
                pause_alert INTEGER DEFAULT 1,
                sla_exclude INTEGER DEFAULT 1,
                sla_exempt_minutes REAL DEFAULT 0,
                created_at TEXT DEFAULT ''
            )''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mr_iid ON maintenance_record(iid)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mr_start ON maintenance_record(actual_start_ts)')
        self.purge_older_than(RETENTION_DAYS)

    def purge_older_than(self, days=RETENTION_DAYS):
        now = _now_ts()
        cutoff = now - days * 86400.0
        with self._lock:
            with self._conn() as c:
                # 只清理已结束/已取消的窗口与记录，生效中的永不删。
                c.execute("DELETE FROM maintenance_window WHERE status IN ('ended','cancelled') AND start_ts < ?", (cutoff,))
                c.execute("DELETE FROM maintenance_record WHERE COALESCE(actual_start_ts, planned_start_ts) < ?", (cutoff,))

    # ── 窗口生命周期 ────────────────────────────────────────
    def create_window(self, iid, mode='immediate', start_ts=None, end_ts=None,
                      reason='', operator='', continue_collect=True,
                      pause_alert=True, sla_exclude=True, name='', db_type=''):
        """创建一条维护窗口。immediate 立即生效；scheduled 预约待生效。"""
        iid = str(iid or '')
        if not iid:
            raise ValueError('iid 不能为空')
        now = _now_ts()
        mode = 'scheduled' if mode == 'scheduled' else 'immediate'
        if mode == 'immediate':
            start_ts = now
            status = STATUS_ACTIVE
            actual_start = now
        else:
            start_ts = float(start_ts) if start_ts else now
            status = STATUS_PENDING if start_ts > now else STATUS_ACTIVE
            actual_start = now if status == STATUS_ACTIVE else None
        wid = uuid.uuid4().hex
        with self._lock:
            with self._conn() as c:
                c.execute('''INSERT INTO maintenance_window
                    (id, iid, mode, start_ts, end_ts, reason, operator,
                     continue_collect, pause_alert, sla_exclude, status,
                     actual_start_ts, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    (wid, iid, mode, start_ts,
                     float(end_ts) if end_ts else None, reason or '', operator or '',
                     1 if continue_collect else 0, 1 if pause_alert else 0,
                     1 if sla_exclude else 0, status, actual_start,
                     _iso(now), _iso(now)))
            self._bump_rev()
        return self.get_window(wid)

    def get_window(self, wid):
        wid = str(wid or '')
        with self._conn() as c:
            r = c.execute('SELECT * FROM maintenance_window WHERE id=?', (wid,)).fetchone()
        return dict(r) if r else None

    def list_windows(self, iid=None, status=None, include_ended=True):
        sql = 'SELECT * FROM maintenance_window'
        where, args = [], []
        if iid:
            where.append('iid=?'); args.append(str(iid))
        if status:
            where.append('status=?'); args.append(status)
        if not include_ended:
            where.append("status IN ('pending','active')")
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY start_ts DESC'
        with self._conn() as c:
            rows = c.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def active_windows(self, iid=None):
        """当前处于 pending/active 的窗口（含未到点的预约）。"""
        return self.list_windows(iid=iid, include_ended=False)

    def _activate_due(self, c, now):
        """把到点的 pending 窗口置为 active（单事务内批量）。

        actual_start_ts 取计划 start_ts 而非「发现时刻 now」：窗口生效语义
        由 start_ts 决定，采集器停机数小时后再激活也不改审计口径。
        """
        c.execute("""UPDATE maintenance_window SET status='active',
                     actual_start_ts=start_ts, updated_at=?
                     WHERE status='pending' AND start_ts<=?""",
                  (_iso(now), now))

    def end_window(self, wid, end_reason='manual', operator=''):
        """结束（或取消未开始的）维护窗口，归档一条维护记录。"""
        wid = str(wid or '')
        now = _now_ts()
        with self._lock:
            with self._conn() as c:
                w = c.execute('SELECT * FROM maintenance_window WHERE id=?', (wid,)).fetchone()
                if not w:
                    return None
                w = dict(w)
                if w['status'] not in (STATUS_PENDING, STATUS_ACTIVE):
                    return w  # 已结束/已取消，幂等返回
                planned_end = w.get('end_ts')
                if w['status'] == STATUS_PENDING:
                    actual_start = None
                    actual_end = None
                    final_status = STATUS_CANCELLED
                else:
                    actual_start = w.get('actual_start_ts') or w.get('start_ts') or now
                    actual_end = now
                    final_status = STATUS_ENDED
                # end_ts=COALESCE(end_ts, ?)：手动结束时回填计划结束时间。
                # 立即维护窗口建窗时 end_ts 为 NULL，若不回填，SLA 排除区间
                # 的 end 会按「未结束」处理、一直延伸到报表查询时刻，把维护
                # 结束后的真实故障也排除掉（SLA 虚高）。已有计划 end_ts 的
                # 窗口保留计划值（COALESCE 取首个非空）。取消未开始的窗口
                # actual_end 为 NULL，end_ts 维持原值，且 cancelled 状态本
                # 就不参与 SLA 排除。
                c.execute('''UPDATE maintenance_window SET status=?, end_reason=?,
                             end_ts=COALESCE(end_ts, ?), actual_end_ts=?,
                             updated_at=? WHERE id=?''',
                          (final_status, end_reason or '',
                           float(actual_end) if actual_end else None,
                           float(actual_end) if actual_end else None,
                           _iso(now), wid))
                exempt = self._exempt_minutes(w, actual_start, actual_end, now)
                self._insert_record(c, w, actual_start, actual_end,
                                    end_reason, exempt, now)
            self._bump_rev()
        return self.get_window(wid)

    def expire_due(self):
        """到期处理：到点的 pending 激活；到 end_ts 的 active 自动结束。

        由采集循环每轮调用（幂等）。返回本次自动结束的窗口列表。
        """
        now = _now_ts()
        ended = []
        with self._lock:
            with self._conn() as c:
                self._activate_due(c, now)
                rows = c.execute("""SELECT * FROM maintenance_window
                    WHERE status='active' AND end_ts IS NOT NULL AND end_ts<=?""",
                                 (now,)).fetchall()
                for w in rows:
                    w = dict(w)
                    wid = w['id']
                    actual_start = w.get('actual_start_ts') or w.get('start_ts') or now
                    # 到期自动结束：实际结束时刻按计划 end_ts（窗口生效语义由
                    # end_ts 决定；采集器停机延迟处理也不污染审计与 SLA 豁免时长）。
                    actual_end = float(w.get('end_ts') or now)
                    c.execute('''UPDATE maintenance_window SET status='ended',
                                 end_reason='auto', actual_end_ts=?, updated_at=?
                                 WHERE id=?''', (float(actual_end), _iso(now), wid))
                    exempt = self._exempt_minutes(w, actual_start, actual_end, now)
                    self._insert_record(c, w, actual_start, actual_end, 'auto', exempt, now)
                    ended.append(wid)
                c.execute("UPDATE maintenance_window SET status='cancelled', updated_at=? "
                          "WHERE status='pending' AND end_ts IS NOT NULL AND end_ts<=?",
                          (_iso(now), now))
            if ended:
                self._bump_rev()
        return ended

    # ── 记录与审计 ──────────────────────────────────────────
    def _insert_record(self, c, w, actual_start, actual_end, end_reason, exempt, now):
        rid = uuid.uuid4().hex
        c.execute('''INSERT INTO maintenance_record
            (id, window_id, iid, name, db_type, reason, operator,
             planned_start_ts, planned_end_ts, actual_start_ts, actual_end_ts,
             end_reason, continue_collect, pause_alert, sla_exclude,
             sla_exempt_minutes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (rid, w['id'], w['iid'], w.get('name', ''), w.get('db_type', ''),
             w.get('reason', ''), w.get('operator', ''),
             w.get('start_ts'), w.get('end_ts'), actual_start, actual_end,
             end_reason or '', w.get('continue_collect', 1),
             w.get('pause_alert', 1), w.get('sla_exclude', 1),
             exempt, _iso(now)))

    @staticmethod
    def _exempt_minutes(w, actual_start, actual_end, now):
        """本窗口实际计入 SLA 豁免的分钟数（仅 sla_exclude 开启时）。"""
        if not w.get('sla_exclude'):
            return 0.0
        s = actual_start or w.get('start_ts') or now
        e = actual_end or now
        return round(max(0.0, e - s) / 60.0, 2)

    def list_records(self, iid=None, from_ts=None, to_ts=None, limit=200):
        sql = 'SELECT * FROM maintenance_record'
        where, args = [], []
        if iid:
            where.append('iid=?'); args.append(str(iid))
        if from_ts is not None:
            where.append('COALESCE(actual_start_ts, planned_start_ts) >= ?'); args.append(float(from_ts))
        if to_ts is not None:
            where.append('COALESCE(actual_start_ts, planned_start_ts) <= ?'); args.append(float(to_ts))
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY COALESCE(actual_start_ts, planned_start_ts) DESC LIMIT ?'
        args.append(int(limit))
        with self._conn() as c:
            rows = c.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    # ── 状态判定（采集/告警/SLA 调用的纯函数入口）─────────────
    def monitor_paused(self, iid):
        """该实例是否处于「采集已暂停」的维护中（监控已停用）。"""
        iid = str(iid or '')
        now = _now_ts()
        with self._conn() as c:
            r = c.execute("""SELECT 1 FROM maintenance_window
                WHERE iid=? AND status='active' AND continue_collect=0
                  AND start_ts<=? AND (end_ts IS NULL OR end_ts>?) LIMIT 1""",
                          (iid, now, now)).fetchone()
        return bool(r)

    def alert_silenced(self, iid):
        """该实例是否处于「告警已暂停」的维护中。"""
        iid = str(iid or '')
        now = _now_ts()
        with self._conn() as c:
            r = c.execute("""SELECT 1 FROM maintenance_window
                WHERE iid=? AND status='active' AND pause_alert=1
                  AND start_ts<=? AND (end_ts IS NULL OR end_ts>?) LIMIT 1""",
                          (iid, now, now)).fetchone()
        return bool(r)

    def is_maintaining(self, iid):
        """该实例是否处于任一生效中的维护窗口（维护中，含继续采集）。"""
        iid = str(iid or '')
        now = _now_ts()
        with self._conn() as c:
            r = c.execute("""SELECT 1 FROM maintenance_window
                WHERE iid=? AND status='active'
                  AND start_ts<=? AND (end_ts IS NULL OR end_ts>?) LIMIT 1""",
                          (iid, now, now)).fetchone()
        return bool(r)

    def sla_excluded_ranges(self, iid):
        """该实例需从 SLA 有效时长排除的 [start,end] 区间列表（仅 sla_exclude=1）。

        end 取 COALESCE(end_ts, actual_end_ts)：手动结束的立即维护窗口建窗时
        end_ts 为 NULL，用实际结束时刻兜底，避免 SLA 侧把「未结束」区间一直
        延伸到报表查询时刻。生效中且未设计划结束的窗口 end 仍为 None，
        SLA 侧按「延伸至查询时刻」处理（维护尚在进行，语义正确）。
        """
        iid = str(iid or '')
        with self._conn() as c:
            rows = c.execute("""SELECT start_ts,
                                       COALESCE(end_ts, actual_end_ts) AS end_ts
                                FROM maintenance_window
                                WHERE iid=? AND sla_exclude=1
                                  AND status IN ('active','ended')""",
                          (iid,)).fetchall()
        out = []
        for r in rows:
            s = float(r['start_ts'])
            e = float(r['end_ts']) if r['end_ts'] else None
            out.append((s, e))
        return out

    def status_map(self):
        """{iid: 'maintaining'|'paused'} 供大屏/数据源列表一次性叠加状态。

        同时处于多种状态时按「采集已暂停 > 维护中」取最高优先级展示。
        """
        now = _now_ts()
        result = {}
        with self._conn() as c:
            rows = c.execute("""SELECT iid, continue_collect FROM maintenance_window
                WHERE status='active' AND start_ts<=? AND (end_ts IS NULL OR end_ts>?)""",
                          (now, now)).fetchall()
        for r in rows:
            iid = str(r['iid'])
            paused = not r['continue_collect']
            if iid not in result or (paused and result[iid] != 'paused'):
                result[iid] = 'paused' if paused else 'maintaining'
        return result

    def paused_set(self):
        """当前处于「采集已暂停」维护的 iid 集合（单条 SQL，供采集循环每轮调用）。"""
        now = _now_ts()
        with self._conn() as c:
            rows = c.execute("""SELECT DISTINCT iid FROM maintenance_window
                WHERE status='active' AND continue_collect=0
                  AND start_ts<=? AND (end_ts IS NULL OR end_ts>?)""",
                          (now, now)).fetchall()
        return {str(r['iid']) for r in rows}

    def silenced_set(self):
        """当前处于「告警已暂停」维护的 iid 集合（单条 SQL，供告警评估每轮调用）。"""
        now = _now_ts()
        with self._conn() as c:
            rows = c.execute("""SELECT DISTINCT iid FROM maintenance_window
                WHERE status='active' AND pause_alert=1
                  AND start_ts<=? AND (end_ts IS NULL OR end_ts>?)""",
                          (now, now)).fetchall()
        return {str(r['iid']) for r in rows}

    def _bump_rev(self):
        """复用 instances.db.rev 戳：维护开关影响采集器，需让采集进程感知。

        采集器本就按 rev 戳惰性失效实例缓存；维护状态变化时推高同一戳，
        使采集循环下一轮重新读取实例与（间接）维护判定。"""
        try:
            from modules.pro.instance_manager import get_instance_manager
            mgr = get_instance_manager()
            mgr._bump_rev(mgr.instances_db)
        except Exception:
            pass


_store = None
_store_lock = threading.Lock()


def get_maintenance_store():
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = MaintenanceStore()
    return _store


def reset_for_test(db_path):
    """测试用：按指定路径重建单例。"""
    global _store
    with _store_lock:
        _store = MaintenanceStore(db_path=db_path)
    return _store
