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

本模块不访问实例明细库，展示名/分组由调用方（API 层）按 iid 注入。
"""

from modules.monitor.sla_store import (
    BUCKET_SECONDS, STATE_DOWN, STATE_MONITOR, STATE_OK,
    get_sla_store,
)


def _round_pct(n, d):
    return round(float(n) * 100.0 / float(d), 4) if d else None


def build_sla_report(from_ts, to_ts, iids=None, instances=None,
                     heartbeats=None, events=None):
    """生成 SLA 报表数据。

    :param from_ts/to_ts: epoch 秒
    :param iids: 已通过可见性过滤的实例 id 列表；None 表示从心跳推断
    :param instances: {iid: {'name','group','db_type'}}，仅用于展示
    :param heartbeats/events: 可注入的原始数据，便于单测；None 时读 store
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
        down_min = mon_min = ok_min = unknown_min = 0
        prev_bucket = None
        for h in hbs:
            b = int(h['bucket'])
            if prev_bucket is not None and b - prev_bucket > BUCKET_SECONDS:
                unknown_min += (b - prev_bucket) // BUCKET_SECONDS - 1
            state = str(h.get('state') or '')
            if state == STATE_DOWN:
                down_min += 1
            elif state == STATE_MONITOR:
                mon_min += 1
            elif state == STATE_OK:
                ok_min += 1
            prev_bucket = b
        effective = ok_min + down_min
        info = instances.get(iid) or {}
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
            'downtime_count': 0,   # 事件配对后回填
            'insufficient': effective == 0,
            'first_ts': hbs[0].get('ts') if hbs else None,
            'last_ts': hbs[-1].get('ts') if hbs else None,
        })

    # — 事件配对：DOWN → (OK|MONITOR) 记一次宕机 —
    downtimes = []
    open_map = {}
    for e in sorted(events or [], key=lambda r: (str(r['iid']), float(r['ts']), r.get('id') or 0)):
        iid = str(e['iid'])
        if iid not in by_iid and iid not in instances:
            continue
        to_state = str(e.get('to_state') or '')
        if to_state == STATE_DOWN:
            if iid not in open_map:
                open_map[iid] = e
        elif to_state in (STATE_OK, STATE_MONITOR):
            start = open_map.pop(iid, None)
            if start is None:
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
    overall = {
        'sla_pct': _round_pct(eff_total - down_total, eff_total),
        'effective_minutes': eff_total,
        'down_minutes': down_total,
        'monitor_minutes': monitor_total,
        'unknown_minutes': unknown_total,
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
