# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
慢查询监控覆盖统计 —— 统一的「数据源 × 采集状态」统计口径。

背景
----
实时慢查询页的「监控数据源」卡片此前统计的是**窗口期内有慢查询记录的
数据源数**（前端对返回行按 source 去重），而不是被监控引擎实际采集的
数据源数。由此产生两类口径混淆：

1. 采集正常但窗口内没有新慢查询的数据源被漏计（无慢查询 ≠ 未监控）；
2. 采集失败（连接失败 / 权限不足 / 驱动异常）与「暂不支持慢查询采集」
   （db_type 无慢查询 SQL 模板）的数据源也被漏计，且无法区分原因。

本模块提供唯一的覆盖统计机制，供慢查询监控页与活跃连接监控页复用：

- 输入：数据源列表（instance_manager）、统一采集器最新帧
  （UnifiedStore.get_frames）、维护状态（MaintenanceStore）。
- 输出：汇总指标 + 每数据源明细，全部来自真实后端采集状态。

采集状态分类（slow_state / conn_state 共用同一状态机）
----------------------------------------------------
- disabled          已停用（enabled=False，生命周期停用，不参与采集）
- monitor_paused    监控已停用（collect_paused=True，数据源级采集暂停）
- maintenance_paused 维护暂停（维护窗口 continue_collect=0，计划内暂停采集）
- pending           等待首次采集（新增数据源待下一轮 / 监控未启动 / 未配 host）
- collecting        正常采集（采集帧无错误；窗口内无慢查询记录仍属正常）
- collect_error     采集异常（建连失败 / 权限不足 / 驱动异常 / SQL 执行失败）
- unsupported       暂不支持慢查询采集（db_type 无对应采集 SQL 模板）

覆盖率口径
----------
coverage_pct = normal / (should_collect - unsupported) × 100
即「应纳入采集且支持该采集项的数据源」中正常采集的占比：
- 「暂不支持」不计为采集失败（从分母中排除，避免拉低覆盖率误导用户）；
- 「等待首次采集」计入分母（属于临时未覆盖，下一轮采集后自愈）；
- 分母为 0 时返回 None（前端显示「—」，不显示 0% 误导）。

should_collect = enabled - paused，且满足不变式：
    should_collect = normal + collect_error + unsupported + pending
"""

# 采集状态码（前端按 i18n 键 monitor.cov_state_<state> 翻译展示）
STATE_DISABLED = 'disabled'
STATE_MONITOR_PAUSED = 'monitor_paused'
STATE_MAINT_PAUSED = 'maintenance_paused'
STATE_PENDING = 'pending'
STATE_COLLECTING = 'collecting'
STATE_COLLECT_ERROR = 'collect_error'
STATE_UNSUPPORTED = 'unsupported'

# 「不支持的类型」错误前缀：engine._collect_slow / _collect_conn 对无模板
# 的 db_type 返回 '不支持的类型: <db_type>'；统一采集器对模板隔离类型
# （uxdb_jdbc）也返回同前缀错误。两类都归入 unsupported 而非采集失败。
_UNSUPPORTED_PREFIX = '不支持的类型'


def _is_enabled(inst):
    """enabled 显式判断：旧数据可能缺字段，缺省按启用（与采集器口径一致）。"""
    return inst.get('enabled', True) is not False


def _has_host(inst):
    return bool((inst.get('host') or '').strip())


def _slow_supported(db_type):
    """该 db_type 是否具备慢查询采集 SQL 模板（归一后查 SLOW_QUERY_TEMPLATES）。

    仅用于无采集帧时的预期标注（pending 原因提示）；有帧时以帧内实际
    错误为准，避免模板注册表与运行时行为不一致时误判。
    """
    try:
        import modules.monitor.queries as mq
        return mq.normalize_db_type(db_type or '') in mq.SLOW_QUERY_TEMPLATES
    except Exception:
        return True  # 模板不可查时不武断标 unsupported


def _conn_supported(db_type):
    """该 db_type 是否具备连接数采集 SQL 模板（活跃连接监控复用）。"""
    try:
        import modules.monitor.queries as mq
        return mq.normalize_db_type(db_type or '') in mq.CONNECTION_TEMPLATES
    except Exception:
        return True


def _classify_channel(inst, frame, channel, paused_iids, maint_status,
                      monitor_running):
    """单数据源单通道（slow/conn）的采集状态分类。

    frame 为 UnifiedStore 中的完整帧（可能为 None / pending 占位帧）。
    返回 (state, reason, last_collect_ts, supported)。
    """
    iid = str(inst.get('id') or '')
    db_type = (inst.get('db_type') or '').strip().lower()
    supported = _slow_supported(db_type) if channel == 'slow' \
        else _conn_supported(db_type)

    # 1) 生命周期停用：不参与任何采集
    if not _is_enabled(inst):
        reason = (inst.get('disabled_reason') or '').strip() \
            or '数据源已停用（生命周期状态），不参与采集'
        return STATE_DISABLED, reason, 0.0, supported

    # 2) 数据源级采集暂停（监控已停用开关）
    if inst.get('collect_paused'):
        return STATE_MONITOR_PAUSED, \
            '监控已停用（collect_paused），本轮不采集', 0.0, supported

    # 3) 计划内维护且维护窗口配置为暂停采集
    mstatus = (maint_status or {}).get(iid, '')
    if mstatus == 'paused' or iid in (paused_iids or set()):
        return STATE_MAINT_PAUSED, \
            '计划内维护暂停采集（维护窗口 continue_collect=0）', 0.0, supported

    # 4) 尚无采集帧：等待首轮采集（新增数据源 / 监控未启动 / 未配 host）
    if frame is None:
        if not _has_host(inst):
            reason = '未配置主机地址，数据源未参与采集，请补全连接配置'
        elif not monitor_running:
            reason = '监控未启动，等待启动后首次采集'
        else:
            reason = '等待首次采集轮次（新增或刚恢复的数据源）'
        return STATE_PENDING, reason, 0.0, supported
    if frame.get('pending'):
        if not _has_host(inst):
            reason = '未配置主机地址，数据源未参与采集，请补全连接配置'
        else:
            reason = '等待首次采集轮次完成（占位帧）'
        return STATE_PENDING, reason, 0.0, supported

    # 5) 真实帧但本通道结果为空：采集线程异常路径（_error_frame 或
    #    _collect_instance 的 except 分支）——conn/slow 为空 dict，错误
    #    信息在 home.error / screen.err 中，应归类采集异常而非等待首轮。
    if not frame.get(channel):
        err = ((frame.get('home') or {}).get('error')
               or (frame.get('screen') or {}).get('err')
               or '采集线程异常，未产出该通道采集结果')
        return STATE_COLLECT_ERROR, str(err), \
            float(frame.get('ts_epoch') or 0.0), supported

    # 6) 有采集结果：按采集结果区分 正常 / 异常 / 暂不支持
    col = frame.get(channel) or {}
    err = col.get('error')
    last_ts = float(col.get('ts') or frame.get('ts_epoch') or 0.0)
    if err:
        if str(err).startswith(_UNSUPPORTED_PREFIX):
            return STATE_UNSUPPORTED, str(err), last_ts, False
        return STATE_COLLECT_ERROR, str(err), last_ts, True
    # 无错误即正常采集：窗口内无慢查询记录也计入正常（无记录 ≠ 未监控）
    return STATE_COLLECTING, '', last_ts, True


def build_coverage_report(instances, frames=None, paused_iids=None,
                          maint_status=None, monitor_running=False,
                          interval=15, last_collect_ts=0.0):
    """构建监控覆盖统计报告（纯函数，依赖全部显式传入，便于单元测试）。

    Args:
        instances: 数据源字典列表（instance_manager.get_all_instances 口径）。
        frames: {iid: frame} 统一采集器最新帧（UnifiedStore.get_frames 口径）。
        paused_iids: 维护窗口中 continue_collect=0 的 iid 集合。
        maint_status: {iid: 'maintaining'|'paused'} 维护状态映射。
        monitor_running: 统一采集器是否在运行。
        interval: 采集间隔（秒），透传给前端展示。
        last_collect_ts: 最近一轮采集完成时刻（epoch）。

    Returns:
        {'summary': {...}, 'details': [...]}，详见模块 docstring。
    """
    frames = frames or {}
    paused_iids = paused_iids or set()
    maint_status = maint_status or {}
    details = []
    counts = {
        STATE_DISABLED: 0, STATE_MONITOR_PAUSED: 0, STATE_MAINT_PAUSED: 0,
        STATE_PENDING: 0, STATE_COLLECTING: 0, STATE_COLLECT_ERROR: 0,
        STATE_UNSUPPORTED: 0,
    }
    conn_counts = {k: 0 for k in counts}

    for inst in instances:
        iid = str(inst.get('id') or '')
        frame = frames.get(iid) or frames.get(inst.get('id'))
        slow_state, slow_reason, slow_ts, slow_ok = _classify_channel(
            inst, frame, 'slow', paused_iids, maint_status, monitor_running)
        conn_state, conn_reason, conn_ts, conn_ok = _classify_channel(
            inst, frame, 'conn', paused_iids, maint_status, monitor_running)
        counts[slow_state] = counts.get(slow_state, 0) + 1
        conn_counts[conn_state] = conn_counts.get(conn_state, 0) + 1
        details.append({
            'id': iid,
            'name': inst.get('name') or iid,
            'db_type': (inst.get('db_type') or '').strip().lower(),
            'group': inst.get('group') or 'development',
            'host': inst.get('host') or '',
            'port': inst.get('port') or '',
            'enabled': _is_enabled(inst),
            'collect_paused': bool(inst.get('collect_paused')),
            'maintenance_status': (maint_status or {}).get(iid, ''),
            # 慢查询采集
            'slow_state': slow_state,
            'slow_reason': slow_reason,
            'slow_supported': slow_ok,
            'slow_last_collect_ts': slow_ts,
            # 活跃连接采集（复用同一状态机）
            'conn_state': conn_state,
            'conn_reason': conn_reason,
            'conn_supported': conn_ok,
            'conn_last_collect_ts': conn_ts,
        })

    total = len(details)
    enabled = sum(1 for d in details if d['enabled'])
    disabled = total - enabled
    paused = counts.get(STATE_MONITOR_PAUSED, 0) + counts.get(STATE_MAINT_PAUSED, 0)
    # 应纳入慢查询采集 = 启用 - 暂停（监控已停用 / 维护暂停）
    should_collect = enabled - paused
    normal = counts.get(STATE_COLLECTING, 0)
    error = counts.get(STATE_COLLECT_ERROR, 0)
    unsupported = counts.get(STATE_UNSUPPORTED, 0)
    pending = counts.get(STATE_PENDING, 0)
    # 覆盖率：暂不支持不计为失败（分母排除），等待首次采集计入分母
    denom = should_collect - unsupported
    coverage = round(normal / denom * 100, 1) if denom > 0 else None

    conn_denom = should_collect - conn_counts.get(STATE_UNSUPPORTED, 0)
    conn_coverage = round(conn_counts.get(STATE_COLLECTING, 0) / conn_denom * 100, 1) \
        if conn_denom > 0 else None

    return {
        'summary': {
            # 慢查询监控口径
            'total_sources': total,
            'enabled_sources': enabled,
            'disabled_sources': disabled,
            'paused_sources': paused,
            'should_collect_sources': should_collect,
            'normal_collect_sources': normal,
            'error_collect_sources': error,
            'unsupported_sources': unsupported,
            'pending_sources': pending,
            'coverage_pct': coverage,
            'coverage_formula': 'normal_collect / (should_collect - unsupported)',
            # 活跃连接监控口径（复用同一状态机）
            'conn_normal_sources': conn_counts.get(STATE_COLLECTING, 0),
            'conn_error_sources': conn_counts.get(STATE_COLLECT_ERROR, 0),
            'conn_unsupported_sources': conn_counts.get(STATE_UNSUPPORTED, 0),
            'conn_pending_sources': conn_counts.get(STATE_PENDING, 0),
            'conn_coverage_pct': conn_coverage,
            # 采集器运行状态
            'monitor_running': bool(monitor_running),
            'interval': int(interval or 15),
            'last_collect_ts': float(last_collect_ts or 0.0),
        },
        'details': details,
    }


def collect_coverage_report():
    """真实数据入口：从实例管理器 + 统一采集器 + 维护存储构建报告。

    供 /api/monitor/coverage 调用；单元测试直接调 build_coverage_report。
    任何依赖读取失败都不抛错，按空集合降级（报告仍完整可用）。
    """
    from modules.pro.instance_manager import get_instance_manager
    from modules.monitor.unified_collector import get_unified_collector

    im = get_instance_manager()
    # 覆盖统计不需要密码：mask_password=True 避免明文进入响应链路
    instances = im.get_all_instances(mask_password=True)

    collector = get_unified_collector()
    store = collector.store
    frames = store.get_frames()
    status = store.get_status()

    paused_iids, maint_status = set(), {}
    try:
        from modules.monitor.maintenance import get_maintenance_store
        mstore = get_maintenance_store()
        paused_iids = mstore.paused_set()
        maint_status = mstore.status_map()
    except Exception:
        pass

    return build_coverage_report(
        instances, frames=frames, paused_iids=paused_iids,
        maint_status=maint_status,
        monitor_running=bool(status.get('running')),
        interval=status.get('interval', 15),
        last_collect_ts=status.get('last_collect_ts', 0.0),
    )