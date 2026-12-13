# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""数据源启停及生命周期管理 —— SLA 停用扣减回归断言。

覆盖需求：停用期间排除出有效统计时长、与计划内维护重叠时不重复扣减、
整周期停用的数据源显示 N/A 而非 0%/100%、整体汇总排除无有效时长数据源、
正确处理跨天/跨月/跨周期、保留停用前真实故障记录。

运行：python scripts/verify_datasource_lifecycle_sla.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.monitor.sla_metrics import build_sla_report, _merge_intervals

FAILS = []


def check(name, cond, detail=''):
    print(('  PASS  ' if cond else '  FAIL  ') + name + (' | ' + detail if detail else ''))
    if not cond:
        FAILS.append(name)


def hb(iid, bucket, state, ts=None):
    """构造一条心跳记录（与 sla_heartbeat 表字段一致）。"""
    return {
        'iid': iid,
        'bucket': int(bucket),
        'ts': float(ts if ts is not None else bucket),
        'state': state,
        'reason_code': '',
        'source': 'unit-test',
    }


def ev(iid, ts, to_state, from_state=None, rid=None):
    """构造一条事件记录（与 sla_event 表字段一致）。"""
    return {
        'id': rid or 0,
        'iid': iid,
        'ts': float(ts),
        'from_state': from_state or '',
        'to_state': to_state,
        'reason_code': '',
        'source': 'unit-test',
    }


# 统一用一个基准时间，epoch 秒，1 分钟 = 60 秒
T0 = 1_700_000_000  # 任意基准，保证可复现


def _find(rows, iid):
    return next((r for r in rows if r['iid'] == str(iid)), None)


print('[1] 向后兼容：disabled_intervals=None 时结果与改造前一致')
# 无停用扣减：5 个连续 OK 分钟 → effective=5, sla_pct=100%
hbs5 = [hb('db1', T0 + i * 60, 'OK') for i in range(5)]
r = build_sla_report(T0, T0 + 6 * 60, iids=['db1'],
                     heartbeats=hbs5, events=[], disabled_intervals=None)
row = _find(r['instances'], 'db1')
check('无停用扣减时 effective 正确', row['effective_minutes'] == 5,
      'effective=%s' % row['effective_minutes'])
check('无停用扣减时 sla_pct=100%', row['sla_pct'] == 100.0)
check('无停用扣减时 disabled_minutes=0', row['disabled_minutes'] == 0)
check('整体汇总含 disabled_minutes=0', r['overall']['disabled_minutes'] == 0)

print('[2] 单次停用扣减：停用分钟不计入有效时长')
# db1：前 2 分钟 OK（t0,t60），停用 2 分钟（t120,t180），后 2 分钟 OK（t240,t300）
# 停用区间 [T0+120, T0+240)
hbs = [hb('db1', T0 + 0, 'OK'), hb('db1', T0 + 60, 'OK'),
       hb('db1', T0 + 120, 'OK'), hb('db1', T0 + 180, 'OK'),
       hb('db1', T0 + 240, 'OK'), hb('db1', T0 + 300, 'OK')]
r = build_sla_report(T0, T0 + 6 * 60, iids=['db1'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db1': [(T0 + 120, T0 + 240)]})
row = _find(r['instances'], 'db1')
check('停用分钟被扣减（有效时长减少）',
      row['effective_minutes'] == 4, 'effective=%s' % row['effective_minutes'])
check('停用分钟计入 disabled_minutes',
      row['disabled_minutes'] == 2, 'disabled=%s' % row['disabled_minutes'])
# 有效时长由 6 → 4，且 4 分钟全 OK → sla_pct=100%
check('停用扣减后在线率正确（4 分钟全 OK）',
      row['sla_pct'] == 100.0, 'sla_pct=%s' % row['sla_pct'])

print('[3] 多次启停：多段停用区间各自扣减')
# db1：OK t0..t540（10 个桶），中间停用两段 [t120,t180) 与 [t360,t420)
hbs = [hb('db1', T0 + i * 60, 'OK') for i in range(10)]  # t0..t540，10 个桶
r = build_sla_report(T0, T0 + 12 * 60, iids=['db1'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db1': [(T0 + 120, T0 + 180),
                                                 (T0 + 360, T0 + 420)]})
row = _find(r['instances'], 'db1')
# 10 个桶，停用 1+1=2 个桶（每段 1 分钟）→ 有效 8
check('多段停用各自扣减（有效时长）',
      row['effective_minutes'] == 8, 'effective=%s' % row['effective_minutes'])
check('多段停用 disabled_minutes 累计',
      row['disabled_minutes'] == 2, 'disabled=%s' % row['disabled_minutes'])

print('[4] 跨天跨月：区间 clamp 到统计窗口')
# db1 停用区间 [T0-100, T0+300)，窗口 [T0, T0+360)
# clamp 后应为 [T0, T0+300)，即前 5 分钟（t0..t240）停用，t300..t360 有效
hbs = [hb('db1', T0 + i * 60, 'OK') for i in range(7)]  # t0..t360
r = build_sla_report(T0, T0 + 6 * 60, iids=['db1'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db1': [(T0 - 100, T0 + 300)]})
row = _find(r['instances'], 'db1')
# 6 个桶中，t0..t240（5 个）落在 clamp 后停用区间内，t300..t360 有 2 个（t300,t360）有效
check('跨窗口停用 clamp 后有效时长正确',
      row['effective_minutes'] == 2, 'effective=%s' % row['effective_minutes'])
check('clamp 后 disabled_minutes 正确',
      row['disabled_minutes'] == 5, 'disabled=%s' % row['disabled_minutes'])

print('[5] 整周期停用：显示 N/A（insufficient），不补计 0% 或 100%')
# db1 全周期停用 [T0, T0+360)
hbs = [hb('db1', T0 + i * 60, 'OK') for i in range(6)]
r = build_sla_report(T0, T0 + 6 * 60, iids=['db1'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db1': [(T0, T0 + 360)]})
row = _find(r['instances'], 'db1')
check('整周期停用 effective=0', row['effective_minutes'] == 0,
      'effective=%s' % row['effective_minutes'])
check('整周期停用 sla_pct=None（N/A）', row['sla_pct'] is None,
      'sla_pct=%s' % row['sla_pct'])
check('整周期停用 insufficient=True', row['insufficient'] is True)
check('整周期停用进 insufficient 清单',
      any(x['iid'] == 'db1' for x in r['insufficient']))
# 整体汇总：整周期停用实例不进 Σ有效时长
check('整体汇总排除无有效时长数据源', r['overall']['effective_minutes'] == 0,
      'overall_eff=%s' % r['overall']['effective_minutes'])
check('整体汇总 sla_pct=None（无有效时长）',
      r['overall']['sla_pct'] is None,
      'overall_sla=%s' % r['overall']['sla_pct'])

print('[6] 停用前真实故障保留：宕机开始于停用前、恢复在停用期间')
# db1：t0 OK → t60 DOWN（停用前真实故障）→ t120 停用 [t120,t240) → t180 OK（恢复）
# 宕机开始事件 t60 不在停用区间内 → 应保留为宕机记录
hbs = [hb('db1', T0 + 0, 'OK'), hb('db1', T0 + 60, 'DOWN'),
       hb('db1', T0 + 120, 'OK'), hb('db1', T0 + 180, 'OK'),
       hb('db1', T0 + 240, 'OK')]
events = [ev('db1', T0 + 60, 'DOWN'), ev('db1', T0 + 180, 'OK')]
r = build_sla_report(T0, T0 + 5 * 60, iids=['db1'],
                     heartbeats=hbs, events=events,
                     disabled_intervals={'db1': [(T0 + 120, T0 + 240)]})
check('停用前真实故障保留为宕机记录',
      len(r['downtimes']) == 1, 'downtimes=%s' % len(r['downtimes']))
if r['downtimes']:
    d = r['downtimes'][0]
    check('宕机记录 down_ts 正确', d['down_ts'] == float(T0 + 60),
          'down_ts=%s' % d['down_ts'])
    check('宕机记录 recover_ts 正确', d['recover_ts'] == float(T0 + 180),
          'recover_ts=%s' % d['recover_ts'])
row = _find(r['instances'], 'db1')
# 有效分钟：t0(OK),t60(DOWN),t240(OK) 计入；t120,t180 停用 → 停用不计
check('停用前故障分钟计入有效时长',
      row['effective_minutes'] == 3, 'effective=%s' % row['effective_minutes'])
check('停用前故障分钟计入 down_minutes',
      row['down_minutes'] == 1, 'down=%s' % row['down_minutes'])
check('停用前故障计入整体宕机汇总',
      r['overall']['down_minutes'] == 1,
      'overall_down=%s' % r['overall']['down_minutes'])

print('[7] 停用期间宕机不计入宕机记录：宕机开始于停用区间内')
# db1：t0 OK → t60 停用 [t60,t180)，t120 DOWN（停用期间，不应计宕机）→ t180 OK
# 宕机开始事件 t120 落在停用区间内 → 不计入宕机记录
hbs = [hb('db1', T0 + 0, 'OK'), hb('db1', T0 + 60, 'OK'),
       hb('db1', T0 + 120, 'DOWN'), hb('db1', T0 + 180, 'OK'),
       hb('db1', T0 + 240, 'OK')]
events = [ev('db1', T0 + 120, 'DOWN'), ev('db1', T0 + 180, 'OK')]
r = build_sla_report(T0, T0 + 5 * 60, iids=['db1'],
                     heartbeats=hbs, events=events,
                     disabled_intervals={'db1': [(T0 + 60, T0 + 180)]})
check('停用期间宕机不计入宕机记录',
      len(r['downtimes']) == 0, 'downtimes=%s' % len(r['downtimes']))
row = _find(r['instances'], 'db1')
# 有效：t0(OK) 计入；t60,t120 停用；t180,t240(OK) 计入 → 有效 3
check('停用期间宕机分钟被扣减', row['effective_minutes'] == 3,
      'effective=%s' % row['effective_minutes'])
check('停用期间宕机不计入 down_minutes', row['down_minutes'] == 0,
      'down=%s' % row['down_minutes'])

print('[8] 与计划内维护重叠不重复扣减：_merge_intervals 合并')
# 生命周期停用 [t60,t180) + 维护窗口 [t120,t240) → 合并后 [t60,t240)
merged = _merge_intervals([(T0 + 60, T0 + 180), (T0 + 120, T0 + 240)])
check('重叠区间合并为单一区间', merged == [(T0 + 60, T0 + 240)],
      'merged=%s' % merged)
# 停用区间内重叠部分只扣一次：构造心跳验证
hbs = [hb('db1', T0 + i * 60, 'OK') for i in range(6)]  # t0..t300
r = build_sla_report(T0, T0 + 6 * 60, iids=['db1'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db1': [(T0 + 60, T0 + 180),
                                                 (T0 + 120, T0 + 240)]})
row = _find(r['instances'], 'db1')
# 合并后停用 [t60,t240)：t60,t120,t180 停用（3 个桶），t0,t240,t300 有效（3 个桶）
check('重叠区间合并后只扣一次', row['effective_minutes'] == 3,
      'effective=%s' % row['effective_minutes'])
check('重叠区间合并后 disabled_minutes 正确',
      row['disabled_minutes'] == 3, 'disabled=%s' % row['disabled_minutes'])

print('[9] 混合场景：多实例 + 部分停用 + 整周期停用共存')
# db1：正常监控无停用；db2：部分停用；db3：整周期停用
hbs = ([hb('db1', T0 + i * 60, 'OK') for i in range(5)]
       + [hb('db2', T0 + i * 60, 'OK') for i in range(5)]
       + [hb('db3', T0 + i * 60, 'OK') for i in range(5)])
r = build_sla_report(T0, T0 + 6 * 60, iids=['db1', 'db2', 'db3'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db2': [(T0 + 120, T0 + 240)],
                                         'db3': [(T0, T0 + 6 * 60)]})
b1 = _find(r['instances'], 'db1')
b2 = _find(r['instances'], 'db2')
b3 = _find(r['instances'], 'db3')
check('未停用实例不受影响（db1 有效）', b1['effective_minutes'] == 5)
check('部分停用实例扣减正确（db2 有效）', b2['effective_minutes'] == 3)
check('整周期停用实例 N/A（db3）', b3['sla_pct'] is None and b3['insufficient'])
# 整体汇总：db1+db2 有效（5+3=8），db3 排除
check('整体汇总排除整周期停用实例', r['overall']['effective_minutes'] == 8,
      'overall_eff=%s' % r['overall']['effective_minutes'])
# P1-3 口径：disabled_minutes 按审计区间时长直接计算（不依赖心跳桶计数）：
# db1 无停用=0，db2 停用 2 分钟=2，db3 整周期停用 6 分钟=6 → 累计 8
check('整体汇总 disabled_minutes 累计',
      r['overall']['disabled_minutes'] == 0 + 2 + 6,
      'overall_disabled=%s' % r['overall']['disabled_minutes'])

print('[10] 边界：停用区间恰好覆盖一个心跳桶（半开区间 [s,e)）')
# db1：t0 OK，t60 停用 [t60,t120)，t120 OK
hbs = [hb('db1', T0 + 0, 'OK'), hb('db1', T0 + 60, 'OK'),
       hb('db1', T0 + 120, 'OK')]
r = build_sla_report(T0, T0 + 3 * 60, iids=['db1'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db1': [(T0 + 60, T0 + 120)]})
row = _find(r['instances'], 'db1')
check('单桶停用扣减正确', row['effective_minutes'] == 2,
      'effective=%s' % row['effective_minutes'])
check('单桶停用 disabled_minutes=1', row['disabled_minutes'] == 1)

print('[11] 采样空洞：停用期间不产生采样空洞计数')
# db1：t0 OK，停用 [t60,t240)，t240 OK —— 中间 3 分钟被停用，不应计为 unknown
hbs = [hb('db1', T0 + 0, 'OK'), hb('db1', T0 + 240, 'OK')]
r = build_sla_report(T0, T0 + 5 * 60, iids=['db1'],
                     heartbeats=hbs, events=[],
                     disabled_intervals={'db1': [(T0 + 60, T0 + 240)]})
row = _find(r['instances'], 'db1')
# t0 有效（OK），t240 有效（OK），t60/t120/t180 停用
check('停用期间不产生采样空洞', row['unknown_minutes'] == 0,
      'unknown=%s' % row['unknown_minutes'])
check('停用期间空洞不计入有效时长', row['effective_minutes'] == 2,
      'effective=%s' % row['effective_minutes'])

print('')
if FAILS:
    print('FAILED %d: %s' % (len(FAILS), '; '.join(FAILS)))
    sys.exit(1)
print('ALL PASS')