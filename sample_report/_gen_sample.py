# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck
# 临时脚本：用模拟数据生成 SLA 报告 HTML 样例（非交付物，可随时删除）。

import os
import time

from modules.monitor.sla_html_report import render_sla_html
from modules.config.version import __version__, EDITION

NOW = int(time.time())
TO = NOW
FROM = NOW - 30 * 86400  # 近 30 天
FULL = 30 * 1440  # 30 天满覆盖 = 43200 分钟


def make_instance(iid, name, group, db, down_min, mon_min=0, insuf=False):
    eff = 0 if insuf else FULL - down_min - mon_min
    ok = max(0, eff - down_min)
    sla = round(ok * 100.0 / eff, 4) if eff else None
    return {
        'iid': iid, 'name': name, 'group': group, 'db_type': db,
        'sla_pct': sla, 'effective_minutes': eff, 'down_minutes': down_min,
        'monitor_minutes': mon_min, 'unknown_minutes': 0,
        'downtime_count': 0, 'insufficient': insuf,
        'first_ts': FROM, 'last_ts': TO,
    }


instances = []
# 28 个高可用实例（0 宕机，100%）
for i in range(28):
    group = 'production' if i < 20 else ('test' if i < 25 else 'development')
    db = ['MySQL', 'PostgreSQL', 'Oracle', 'SQL Server', 'Redis'][i % 5]
    instances.append(make_instance(
        'iid-%02d' % i,
        'db-prod-%s-%02d' % (db.lower(), i),
        group, db, 0))

# 2 个长名称实例（测试换行）
instances.append(make_instance(
    'iid-long-01',
    'raccoonx-core-business-master-mysql-01-replica-prod-east-1',
    'production', 'MySQL', 12))
instances.append(make_instance(
    'iid-long-02',
    '青耀电气印尼分公司数据中心生产环境订单业务库主节点-oracle-11g-r2-standby',
    'production', 'Oracle', 5))

# 4 个有宕机的实例
for i, (dn, mins) in enumerate([
    ('db-prod-mysql-30', 45),
    ('db-prod-pgsql-31', 8),
    ('db-prod-oracle-32', 120),
    ('db-prod-sqlserv-33', 3),
]):
    instances.append(make_instance(
        'iid-%02d' % (34 + i), dn, 'production',
        ['MySQL', 'PostgreSQL', 'Oracle', 'SQL Server'][i], mins))

# 3 个数据不足实例（有效时长 0）
for i in range(3):
    instances.append(make_instance(
        'iid-insuf-%d' % i,
        'db-prod-new-%02d' % i, 'development', 'Redis', 0, insuf=True))

# 宕机事件（对应上面 4 个宕机实例）
downtimes = []
dt_specs = [
    ('iid-34', 'db-prod-mysql-30', 'MySQL', 45, 'timeout', False),
    ('iid-35', 'db-prod-pgsql-31', 'PostgreSQL', 8, 'conn_refused', False),
    ('iid-36', 'db-prod-oracle-32', 'Oracle', 120, 'instance_down', False),
    ('iid-long-01', 'raccoonx-core-business-master-mysql-01-replica-prod-east-1',
     'MySQL', 12, 'timeout', False),
    ('iid-33', 'db-prod-sqlserv-33', 'SQL Server', 3, 'timeout', True),
]
base = NOW - 3 * 86400
for k, (iid, name, db, dur, reason, ongoing) in enumerate(dt_specs):
    start = base + k * 3600 * 7
    instances_by_iid = {r['iid']: r for r in instances}
    grp = instances_by_iid.get(iid, {}).get('group', 'production')
    downtimes.append({
        'iid': iid, 'name': name, 'group': grp, 'db_type': db,
        'down_ts': start, 'recover_ts': None if ongoing else start + dur * 60,
        'duration_minutes': dur, 'reason_code': reason,
        'recover_reason': '' if ongoing else 'OK',
        'ongoing': ongoing,
    })

# 回填 downtime_count
for r in instances:
    r['downtime_count'] = sum(1 for d in downtimes if d['iid'] == r['iid'])

eff_total = sum(r['effective_minutes'] for r in instances)
down_total = sum(r['down_minutes'] for r in instances)
insuf_count = sum(1 for r in instances if r['insufficient'])
mon_total = sum(r['monitor_minutes'] for r in instances)
unknown_total = sum(r['unknown_minutes'] for r in instances)

report = {
    'from': FROM, 'to': TO,
    'overall': {
        'sla_pct': round((eff_total - down_total) * 100.0 / eff_total, 4) if eff_total else None,
        'effective_minutes': eff_total,
        'down_minutes': down_total,
        'monitor_minutes': mon_total,
        'unknown_minutes': unknown_total,
        'downtime_count': len(downtimes),
        'instance_count': len(instances),
        'insufficient_count': insuf_count,
    },
    'instances': instances,
    'downtimes': downtimes,
    'insufficient': [{'iid': r['iid'], 'name': r['name'],
                      'reason': 'no_classified_data'}
                     for r in instances if r['insufficient']],
}

labels = {
    'title': '在线率报表（SLA）',
    'title_report': '数据库在线率统计报告（SLA）',
    'title_sub_en': 'Database Availability Report',
    'logo_subtitle': '基于 AI 的智能数据库巡检平台',
    'version_label': '平台版本',
    'range_label': '统计起止时间',
    'generated': '生成时间',
    'scope_label': '统计分组',
    'card_overall': '整体在线率',
    'card_instances': '受监控实例',
    'card_downtime': '累计宕机次数',
    'card_unavailable': '累计不可用时长',
    'kpi_overall_sub': '有效监控 {eff} 分钟 · 排除监控异常 {mon} 分钟',
    'kpi_instances_sub': '{n} 个数据不足',
    'kpi_downtime_sub': '累计不可用 {down} 分钟',
    'kpi_down_sub': '采样空洞排除 {unk} 分钟',
    'chart_title': '各实例在线率',
    'table_instance': '实例明细',
    'table_downtime': '宕机记录',
    'col_instance': '实例',
    'col_group': '分组',
    'col_sla': '在线率(%)',
    'col_effective': '有效监控(分钟)',
    'col_down': '不可用(分钟)',
    'col_monitor': '监控异常(分钟)',
    'col_unknown': '采样空洞(分钟)',
    'col_count': '宕机次数',
    'col_status': '数据状态',
    'col_down_at': '宕机时间',
    'col_recover_at': '恢复时间',
    'col_duration': '不可用时长(分钟)',
    'col_reason': '原因码',
    'col_ongoing': '是否恢复',
    'status_ok': '正常',
    'status_insufficient': '数据不足',
    'no_data': '暂无在线率数据，请先启动监控采集。',
    'no_downtime': '指定时间范围内没有宕机记录。',
    'insufficient_tip': '部分实例无升级前的历史分类数据，未计入整体在线率（升级后开始累计）。',
    'coverage_tip': ('数据覆盖不足：累计有效监控时长仅为查询周期的 {cov}%，统计结果'
                     '可能受监控采集中断或实例长期离线影响，请结合业务确认后再做结论。'),
    'sort_asc': '↑ 低 → 高',
    'sort_desc': '↓ 高 → 低',
    'filter_group': '全部分组',
    'ongoing': '进行中',
    'recovered': '已恢复',
    'method_title': '统计口径说明',
    'method_note': ('统计以 1 分钟为粒度：有效监控时长 = 正常 + 不可用分钟数；监控异常'
                    '（MONITOR）与采样空洞分钟数一律排除，不进分母。单实例在线率 = '
                    '（有效时长 − 不可用时长）÷ 有效时长；整体在线率 = 1 − Σ不可用时长 ÷ '
                    'Σ有效时长，按累计时长加权，而非各实例百分比求平均。实例按首末心跳'
                    '截断，统计周期不代表全周期都在监控，实际覆盖以各实例有效监控时长为准。'),
    'gap_note': ('数据不足的实例（无有效分类监控数据）不计入整体在线率，也不做 100% '
                 '估计；监控异常与采样空洞按排除处理，不认定为正常在线。本报告为导出'
                 '时刻的静态数据快照，不随平台实时数据变化。'),
    'print_btn': '打印 / 另存为 PDF',
    'search_ph': '搜索实例名称…',
    'footer_static': '静态数据快照 · 可离线打开 · 无需登录平台',
}

meta = {
    'from_ts': FROM, 'to_ts': TO,
    'generated': time.strftime('%Y-%m-%d %H:%M:%S'),
    'scope_label': '全部分组',
    'group_labels': {'production': '生产', 'test': '测试', 'development': '开发'},
    'version': __version__, 'edition': EDITION,
    'lang': 'zh', 'labels': labels,
}

html = render_sla_html(report, meta)
out_dir = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(out_dir, 'sla_report_sample.html'), 'w', encoding='utf-8') as f:
    f.write(html)
print('WROTE', os.path.join(out_dir, 'sla_report_sample.html'), 'bytes=%d' % len(html))
print('overall=', report['overall'])
