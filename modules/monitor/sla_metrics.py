# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
在线率（SLA）统计纯函数 —— issue #69 / P0。

统计口径（已与 issue 讨论确认）
------------------------------
- 时间粒度：1 分钟。心跳由 ``sla_store`` 每分钟每实例取最差状态。
- 有效时长 = OK + DOWN 分钟。MONITOR（监控自身异常）与采样空洞
  （相邻心跳间隔 > 2 分钟）一律排除，不进分母。
- 单实例在线率 = (有效 - DOWN) / 有效。
- **整体在线率 = 1 - ΣDOWN / Σ有效**，按时长累加，不是各实例百分比求平均。
- 实例新增/删除按首末心跳截断，不向前/向后补 100%。
- 升级前没有分类数据的实例：有效时长为 0 → 标 ``insufficient``，
  不参与整体计算，也不做粗估（SLA 考核数据必须可追溯）。
- **维护模式联动**（sla_exclude=1 的维护窗口）：窗口覆盖的分钟桶（按
  bucket 对齐，天然处理跨天/跨月/重叠窗口）从有效时长中排除，维护期间
  的 DOWN 不计入宕机；维护次数/累计维护时长/监控停用时长另行统计。

本模块不访问实例明细库，展示名/分组由调用方（API 层）按 iid 注入。
"""

from modules.monitor.sla_store import (
    BUCKET_SECONDS, STATE_DOWN, STATE_MONITOR, STATE_OK,
    get_sla_store,
)


def _round_pct(n, d):
    return round(float(n) * 100.0 / float(d), 4) if d else None


def build_sla_report(from_ts, to_ts, iids=None, instances=None,
                     heartbeats=None, events=None,
                     maintenance=None, maintenance_stats=None):
    """生成 SLA 报表数据。

    :param from_ts/to_ts: epoch 秒
    :param iids: 已通过可见性过滤的实例 id 列表；None 表示从心跳推断
    :param instances: {iid: {'name','group','db_type'}}，仅用于展示
    :param heartbeats/events: 可注入的原始数据，便于单测；None 时读 store
    :param maintenance: {iid: [(start,end), ...]} 维护排除区间（仅
        sla_exclude=1 的窗口；None 时自动从 maintenance store 读取）。
        区间按分钟桶对齐后从有效时长中排除（跨天/跨月/重叠窗口天然去重）。
    :param maintenance_stats: {iid: {...}} 维护统计（由调用方预聚合；None
        时自动从 maintenance store 读取）
    :return: dict(overall, instances, downtimes, insufficient)
    """
    from_ts = float(from_ts)
    to_ts = float(to_ts)
    if to_ts <= from_ts:
        raise ValueError('结束时间必须晚于开始时间')

    if heartbeats is None:
        heartbeats = get_sla_store().query_heartbeats(from_ts, to_ts, iids=iids)
    if events is None:
        events = get_sla_store().query_events(from_ts, to_ts, iids=iids)
    if iids is None:
        iids = sorted({str(h['iid']) for h in heartbeats})
    iids = [str(i) for i in iids]
    instances = {str(k): (v or {}) for k, v in (instances or {}).items()}

    # — 维护模式联动：排除区间 + 维护统计（可注入，默认读 maintenance store）—
    if maintenance is None or maintenance_stats is None:
        try:
            from modules.monitor.maintenance import get_maintenance_store
            mstore = get_maintenance_store()
            if maintenance is None:
                maintenance = {iid: mstore.sla_excluded_ranges(iid)
                               for iid in iids}
            if maintenance_stats is None:
                maintenance_stats = _maintenance_stats_for(iids, from_ts,
                                                           to_ts, mstore)
        except Exception:
            maintenance = maintenance or {}
            maintenance_stats = maintenance_stats or {}
    maintenance = {str(k): list(v or []) for k, v in (maintenance or {}).items()}
    maintenance_stats = {str(k): dict(v or {})
                         for k, v in (maintenance_stats or {}).items()}

    # — 按实例聚合心跳 —
    by_iid = {iid: [] for iid in iids}
    for h in heartbeats:
        iid = str(h['iid'])
        if iid not in by_iid:
            by_iid[iid] = []
        by_iid[iid].append(h)

    rows = []
    for iid in iids:
        hbs = sorted(by_iid.get(iid) or [], key=lambda r: int(r['bucket']))
        # 维护排除区间 → 分钟桶集合（bucket 对齐，跨窗口重叠自动去重）
        excl_buckets = _excluded_buckets(maintenance.get(iid) or [], from_ts,
                                         to_ts)
        down_min = mon_min = ok_min = unknown_min = excl_min = 0
        prev_bucket = None
        for h in hbs:
            b = int(h['bucket'])
            if prev_bucket is not None and b - prev_bucket > BUCKET_SECONDS:
                unknown_min += (b - prev_bucket) // BUCKET_SECONDS - 1
            state = str(h.get('state') or '')
            if b in excl_buckets:
                # 计划内维护时段：不计入任何口径（维护不得误计为宕机）
                excl_min += 1
                prev_bucket = b
                continue
            if state == STATE_DOWN:
                down_min += 1
            elif state == STATE_MONITOR:
                mon_min += 1
            elif state == STATE_OK:
                ok_min += 1
            prev_bucket = b
        effective = ok_min + down_min
        info = instances.get(iid) or {}
        mstat = maintenance_stats.get(iid) or {}
        rows.append({
            'iid': iid,
            'name': info.get('name') or iid,
            'group': info.get('group') or 'development',
            'db_type': info.get('db_type') or '',
            'sla_pct': _round_pct(effective - down_min, effective),
            'effective_minutes': effective,
            'down_minutes': down_min,
            'monitor_minutes': mon_min,
            'unknown_minutes': unknown_min,
            'maintenance_minutes': excl_min,
            'maintenance_count': int(mstat.get('maintenance_count') or 0),
            'maintenance_total_minutes': round(
                float(mstat.get('maintenance_total_minutes') or 0.0), 2),
            'downtime_count': 0,   # 事件配对后回填
            'insufficient': effective == 0,
            'first_ts': hbs[0].get('ts') if hbs else None,
            'last_ts': hbs[-1].get('ts') if hbs else None,
        })

    # — 事件配对：DOWN → (OK|MONITOR) 记一次宕机 —
    # 维护区间内的宕机事件不配对（计划内维护不得误计为非计划宕机）。
    downtimes = []
    open_map = {}
    for e in sorted(events or [], key=lambda r: (str(r['iid']), float(r['ts']), r.get('id') or 0)):
        iid = str(e['iid'])
        if iid not in by_iid and iid not in instances:
            continue
        if _in_maintenance(iid, e, maintenance):
            continue
        to_state = str(e.get('to_state') or '')
        if to_state == STATE_DOWN:
            if iid not in open_map:
                open_map[iid] = e
        elif to_state in (STATE_OK, STATE_MONITOR):
            start = open_map.pop(iid, None)
            if start is None:
                continue
            # 配对起点在维护区间内：同样不配对（维护期间的宕机事件）
            if _in_maintenance(iid, start, maintenance):
                continue
            info = instances.get(iid) or {}
            start_ts = float(start['ts'])
            end_ts = float(e['ts'])
            downtimes.append({
                'iid': iid,
                'name': info.get('name') or iid,
                'group': info.get('group') or 'development',
                'db_type': info.get('db_type') or '',
                'down_ts': start_ts,
                'recover_ts': end_ts,
                'duration_minutes': round(max(0.0, end_ts - start_ts) / 60.0, 2),
                'reason_code': start.get('reason_code') or '',
                'recover_reason': to_state,
                'ongoing': False,
            })
    for iid, start in open_map.items():
        info = instances.get(iid) or {}
        start_ts = float(start['ts'])
        downtimes.append({
            'iid': iid,
            'name': info.get('name') or iid,
            'group': info.get('group') or 'development',
            'db_type': info.get('db_type') or '',
            'down_ts': start_ts,
            'recover_ts': None,
            'duration_minutes': round(max(0.0, to_ts - start_ts) / 60.0, 2),
            'reason_code': start.get('reason_code') or '',
            'recover_reason': '',
            'ongoing': True,
        })
    downtimes.sort(key=lambda r: (r['iid'], r['down_ts']))
    counts = {}
    for d in downtimes:
        counts[d['iid']] = counts.get(d['iid'], 0) + 1
    for r in rows:
        r['downtime_count'] = counts.get(r['iid'], 0)

    # — 整体汇总：按累计时长加权，不是百分比求平均 —
    eff_total = sum(r['effective_minutes'] for r in rows)
    down_total = sum(r['down_minutes'] for r in rows)
    insufficient = [r for r in rows if r['insufficient']]
    monitor_total = sum(r['monitor_minutes'] for r in rows)
    unknown_total = sum(r['unknown_minutes'] for r in rows)
    maint_total = sum(r['maintenance_minutes'] for r in rows)
    maint_count_total = sum(r['maintenance_count'] for r in rows)
    maint_min_total = sum(r['maintenance_total_minutes'] for r in rows)
    overall = {
        'sla_pct': _round_pct(eff_total - down_total, eff_total),
        'effective_minutes': eff_total,
        'down_minutes': down_total,
        'monitor_minutes': monitor_total,
        'unknown_minutes': unknown_total,
        'maintenance_minutes': maint_total,
        'maintenance_count': maint_count_total,
        'maintenance_total_minutes': round(maint_min_total, 2),
        'downtime_count': len(downtimes),
        'instance_count': len(rows),
        'insufficient_count': len(insufficient),
    }
    return {
        'from': from_ts, 'to': to_ts,
        'overall': overall,
        'instances': rows,
        'downtimes': downtimes,
        'insufficient': [{'iid': r['iid'], 'name': r['name'],
                          'reason': 'no_classified_data'} for r in insufficient],
    }


# ── 维护模式联动辅助（纯函数；区间/统计均可注入，便于单测）──────


def _bucket_floor(ts):
    """epoch 秒 → 分钟桶起点（与 sla_store.bucket 同口径）。"""
    return int(float(ts) // BUCKET_SECONDS) * BUCKET_SECONDS


def _excluded_buckets(ranges, from_ts, to_ts):
    """维护区间 → 落在统计范围内且被区间覆盖的分钟桶集合。

    区间按分钟桶对齐（向上取整到完整覆盖的桶），跨天/跨月/重叠窗口
    经集合去重后天然合并，不会重复计数。end 为 None（未结束）视为
    延伸至统计范围末尾。
    """
    out = set()
    lo = _bucket_floor(from_ts)
    hi = _bucket_floor(to_ts)   # 统计范围内最后一个分钟桶
    for r in ranges or []:
        s, e = (r[0], r[1]) if isinstance(r, (tuple, list)) and len(r) == 2 \
            else (r.get('start'), r.get('end'))
        if s is None:
            continue
        s = float(s)
        b = _bucket_floor(s)
        if e is None:
            # 未结束窗口：排除范围延伸至统计范围末尾（含最后一个桶）
            end_b = hi
        else:
            e = float(e)
            end_b = _bucket_floor(e + BUCKET_SECONDS - 1)   # 完整覆盖的最后一个桶
        while b <= end_b and b <= hi:
            if b >= lo:
                out.add(b)
            b += BUCKET_SECONDS
    return out


def _in_maintenance(iid, e, maintenance):
    """宕机事件是否落在该实例的维护排除区间内（计划内维护不配对）。"""
    ranges = maintenance.get(str(iid)) or []
    ts = float(e.get('ts') or 0)
    for r in ranges:
        s, en = (r[0], r[1]) if isinstance(r, (tuple, list)) and len(r) == 2 \
            else (r.get('start'), r.get('end'))
        if s is None:
            continue
        if ts >= float(s) and (en is None or ts < float(en)):
            return True
    return False


def _maintenance_stats_for(iids, from_ts, to_ts, mstore):
    """从 maintenance store 聚合 {iid: 维护统计}（仅统计实际发生的窗口）。

    - maintenance_count：统计范围内实际发生并结束的维护次数
      （end_reason ∈ manual/auto；cancel 是未开始的预约取消，不计入）
    - maintenance_total_minutes：已结束窗口累计实际时长（分钟）
    """
    out = {}
    for iid in iids:
        try:
            recs = mstore.list_records(iid=iid, from_ts=from_ts, to_ts=to_ts,
                                       limit=10000)
        except Exception:
            recs = []
        count = 0
        minutes = 0.0
        for r in recs or []:
            if str(r.get('end_reason') or '') not in ('manual', 'auto'):
                continue
            s = r.get('actual_start_ts') or r.get('planned_start_ts')
            e = r.get('actual_end_ts') or r.get('planned_end_ts')
            if s is None or e is None:
                continue
            s = float(s)
            e = float(e)
            if e <= s:
                continue
            count += 1
            minutes += max(0.0, e - s) / 60.0
        out[str(iid)] = {'maintenance_count': count,
                         'maintenance_total_minutes': round(minutes, 2)}
    return out
