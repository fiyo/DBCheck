# coding: utf-8
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
监控告警通知（状态机去重 + 通知策略）
====================================
大屏采样器每轮产出各实例快照（status: ok/warn/crit/down/unsupported），
本模块按实例跟踪告警状态，只在「状态迁移」时经既有通知配置分发：

- 无告警 → 有告警：发送告警通知（含主机、库名、告警原因）
- 告警等级变化（warn→crit→down 等）：发送变化通知（升级不受低级别
  冷却/确认次数限制，及时送达）
- 有告警 → 恢复正常：发送恢复通知（仅对已发送过异常通知的事件）
- 状态不变：静默（同一告警绝不重复发送；可配重复间隔再提醒）

告警通知策略（notification.alert_policy，见 modules/notify）：
- events       多选事件编码：warn / crit / down_risk / down / recovery /
               collect_error（与大屏状态码一致，不另造级别）
- groups       环境过滤：production / test / development（数据源真实
               group 字段）。默认显式全选全部环境；旧版空列表（空 = 全部
               环境）在读取时预转换为显式全选，保证升级后告警不漏发。
- confirm_count        连续异常确认次数（防抖，默认 1 = 立即通知）
- repeat_interval_s    持续异常重复通知间隔秒（默认 0 = 不重复）
- down_confirm_count   宕机事件独立确认次数（默认 1，重大故障不被普通
                       指标防抖延迟）
未配置 alert_policy 时从旧版 notification.monitor_alert（enabled +
min_level）推导等价策略，保证升级后保持原有通知行为。

宕机风险（down_risk）判定规则（可解释，非虚假预测）：
跟踪连接利用率 / 最差表空间剩余率 / 复制延迟三项关键可用性指标，
某指标连续 _RISK_TRENDS 轮持续恶化，且按当前速率线性外推在接下来
_RISK_HORIZON 轮内将触及严重阈值，即标记「宕机风险」（每 episode 只
报一次）。仅基于真实采集到的指标值；采集失败 / 权限异常不参与外推，
也不被误判为数据库宕机（那属于 collect_error / down 事件）。

防刷屏约定：
- 服务启动首轮：已处于告警的实例合并发一封「启动告警摘要」（不逐个刷屏）
- 新实例首采只记录状态不发送；同一状态每轮静默（绝不重复发送）
- 实例被删除时若处于告警，直接清状态（不发恢复）

敏感信息约定：通知正文只含实例名 / 地址 / 库类型 / 环境 / 指标值与阈值，
绝不携带数据库密码、Webhook 密钥等凭据。
"""

import threading
import datetime

# 大屏状态 → 通知等级（None = 正常不通知）
_LEVEL_RANK = {'ok': 0, 'unsupported': 0, 'warn': 1, 'crit': 2, 'down': 3}
_LEVEL_WORD = {'warn': '警告', 'crit': '严重', 'down': '宕机'}
# 大屏状态 → 告警事件编码（与 modules/notify.ALERT_EVENT_CODES 一致）
_EVENT_OF_STATUS = {'warn': 'warn', 'crit': 'crit', 'down': 'down'}
# 环境编码 → 通知正文显示名（数据源 group 字段为标准环境 code）
_GROUP_WORD = {'production': '生产环境', 'test': '测试环境',
                'development': '开发环境'}
# 宕机风险派生参数（可解释规则，非预测模型）
_RISK_TRENDS = 3      # 指标需连续恶化的轮数
_RISK_HORIZON = 5     # 线性外推在随后 N 轮内触及严重阈值即判「宕机风险」


def _cfg():
    """读取 monitor_alert 开关 + 生效策略（缺省 enabled=True / min_level='warn'）。"""
    try:
        from modules.notify import _load_config, get_alert_policy
        c = (_load_config().get('monitor_alert') or {})
        policy = get_alert_policy()
    except Exception:
        c = {}
        try:
            from modules.notify import derive_legacy_alert_policy
            policy = derive_legacy_alert_policy({})
        except Exception:
            policy = {'events': ['warn', 'crit', 'down', 'recovery'],
                      'groups': [], 'confirm_count': 1,
                      'repeat_interval_s': 0, 'down_confirm_count': 1}
    return {
        'enabled': c.get('enabled', True),
        'min_level': c.get('min_level', 'warn'),
        'policy': policy,
    }


def _group_word(snap):
    """快照 group 字段 → 环境显示名（未知值原样透出，不猜测）。"""
    g = str((snap or {}).get('group') or 'development').strip().lower()
    return _GROUP_WORD.get(g, g or '-')


def _summarize(s):
    """把快照压成一短语（用于主题，一眼明确问题）。"""
    if s.get('status') == 'down':
        err = str(s.get('err') or '连接失败').splitlines()[0]
        return err[:40]
    parts = []
    conn_util = (s.get('conn') or {}).get('usage_pct') or 0
    if conn_util >= 80:
        parts.append('连接利用率 %d%%' % round(conn_util))
    worst_tbs, worst_name = None, ''
    for t in (s.get('tbs') or []):
        fp = t.get('free_pct')
        if fp is not None and (worst_tbs is None or fp < worst_tbs):
            worst_tbs, worst_name = fp, t.get('name') or ''
    if worst_tbs is not None and worst_tbs <= 30:
        parts.append('表空间 %s 剩余 %d%%' % (worst_name, round(worst_tbs)))
    lag = s.get('repl_lag_s')
    if lag is not None and lag >= 30:
        parts.append('复制延迟 %ds' % lag)
    locks = s.get('lock_waits') or 0
    if locks >= 10:
        parts.append('锁等待 %d 个' % locks)
    if not parts:
        parts.append('状态 ' + str(s.get('status')))
    return '，'.join(parts)


def _thresholds():
    """大屏当前生效阈值（用于通知正文标注触发阈值）；读取失败回退默认值。"""
    try:
        from modules.monitor.screen_metrics import get_screen_collector
        return get_screen_collector().get_thresholds() or {}
    except Exception:
        return {}


def _detail_lines(s):
    """通知正文明细行（markdown/HTML 共用的纯文本行，含触发阈值）。"""
    ths = _thresholds()
    lines = ['状态: ' + _LEVEL_WORD.get(s.get('status'), s.get('status'))]
    if s.get('err'):
        lines.append('错误: ' + str(s['err']).splitlines()[0][:200])
    conn = s.get('conn') or {}
    if conn.get('usage_pct') is not None:
        lines.append('连接: %s/%s（利用率 %d%%，预警阈值 %d%%，严重阈值 %d%%）' % (
            conn.get('total', '-'), conn.get('max_conn', '-'),
            round(conn.get('usage_pct') or 0),
            round(ths.get('warn_conn_util', 80)), round(ths.get('crit_conn_util', 95))))
    warn_tbs = ths.get('warn_tbs_free', 30)
    for t in (s.get('tbs') or []):
        if t.get('free_pct') is not None and t['free_pct'] <= warn_tbs:
            lines.append('表空间 %s 剩余 %d%%（预警阈值 %d%%，严重阈值 %d%%）' % (
                t.get('name') or '-', round(t['free_pct']),
                round(warn_tbs), round(ths.get('crit_tbs_free', 15))))
    warn_lag = ths.get('warn_repl_lag', 30)
    if s.get('repl_lag_s') is not None and s['repl_lag_s'] >= warn_lag:
        lines.append('复制延迟: %ds（预警阈值 %ds，严重阈值 %ds）' % (
            s['repl_lag_s'], round(warn_lag), round(ths.get('crit_repl_lag', 300))))
    warn_locks = ths.get('warn_locks', 10)
    if (s.get('lock_waits') or 0) >= warn_locks:
        lines.append('锁等待: %d 个（预警阈值 %d）' % (s['lock_waits'], round(warn_locks)))
    return lines


def _risk_explain(meta):
    """宕机风险派生的可解释文案（指标趋势 + 线性外推）。"""
    meta = meta or {}
    metric = meta.get('risk_metric') or ''
    word = {'conn_util': '连接利用率', 'tbs_free': '表空间剩余率',
            'repl_lag': '复制延迟'}.get(metric, metric or '指标')
    trend = meta.get('risk_trend') or []
    crit = meta.get('risk_crit')
    rounds = meta.get('risk_rounds')
    if not trend or crit is None:
        return '指标连续恶化，外推即将触及严重阈值'
    return ('%s连续 %d 轮恶化（%s），按当前速率外推约 %.0f 轮后触及严重阈值 %s'
            % (word, len(trend), ' → '.join(str(round(v, 1)) for v in trend),
               rounds or 0, round(crit, 1)))


def _render_html(inst_line, level_word, detail_lines, since_ts, recovered=False):
    dur = _duration(datetime.datetime.now().timestamp() - since_ts) if since_ts else ''
    rows = ''.join(
        '<tr><td style="padding:6px 12px;border:1px solid #ddd;" colspan="2">%s</td></tr>'
        % d for d in detail_lines)
    color = '#1a7f37' if recovered else '#c62828'
    head = '已恢复正常' if recovered else '触发告警'
    dur_note = ('持续异常 %s，现已恢复。' % dur) if recovered else ('发生时间: %s' % _now_str())
    return (
        '<h2 style="margin:0 0 4px;color:%s;">DBCheck 告警通知 - %s</h2>'
        '<p style="margin:0 0 12px;color:#555;">%s</p>'
        '<p style="margin:0 0 8px;font-family:Arial,sans-serif;"><b>实例</b>: %s</p>'
        '<table style="border-collapse:collapse;font-family:Arial,sans-serif;">%s</table>'
        '<p style="margin-top:12px;color:#555;">%s</p>'
    ) % (color, level_word, head, inst_line, rows, dur_note)


def _duration(sec):
    sec = int(max(sec, 0))
    if sec >= 3600:
        return '%d小时%d分' % (sec // 3600, sec % 3600 // 60)
    if sec >= 60:
        return '%d分%d秒' % (sec // 60, sec % 60)
    return '%d秒' % sec


def _now_str():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


class AlertTracker:
    """按实例的告警状态机（线程安全）+ 通知策略过滤。

    策略只控制「外部消息发送」：状态跟踪、大屏状态、SLA 落库不受影响
    （那些由统一采集器独立维护）。
    """

    def __init__(self):
        self._lock = threading.Lock()
        # iid → {'level': 'ok'|'warn'|'crit'|'down', 'since': ts|None,
        #        'notified': 是否已发过异常通知, 'pending': 待确认轮数,
        #        'last_notify': 最近一次通知时刻}
        # level='ok' 表示正常；since 为进入告警的时间（恢复通知算持续时长）
        self._state = {}
        # 上一轮被冻结的 iid 集合：用于识别「冻结刚结束」的实例（解冻迁移轮）。
        # 冻结期无历史状态（新实例立即进维护 / 服务重启期间冻结）且解冻时仍
        # 故障的实例，需按正常口径补发告警，避免被「首采只记录不发送」吞掉。
        self._frozen_prev = set()
        # 服务启动后的首轮采样：已处于告警的实例合并发一封摘要（不逐个刷屏）
        self._first_round = True
        # 宕机风险派生：iid → {'history': {指标: [值...]}, 'flagged': bool}
        self._risk = {}
        # 已发送「监控采集异常」通知的实例集合（每 episode 去重）
        self._cerr_flagged = set()

    def update(self, snaps, frozen=None):
        """每轮采样后评估：snaps 为本轮全部实例快照 dict 列表。

        状态迁移即触发通知（异步线程发送，不阻塞采集循环）。

        frozen: 本轮需冻结告警状态的 iid 集合（维护模式专用）——
        - 在快照中的实例：保留既有状态，跳过评估与通知（维护期间不静默丢状态，
          维护结束后按维护前状态重判，避免漏报与重复告警）；
        - 不在快照中的实例（如采集已暂停）：状态同样保留，不被「已删除实例」
          清理逻辑移除。
        """
        cfg = _cfg()
        if not cfg['enabled']:
            return
        policy = cfg.get('policy') or {}
        selected = set(policy.get('events') or [])
        groups = set(policy.get('groups') or [])   # 空 = 全部环境
        confirm = int(policy.get('confirm_count', 1) or 1)
        repeat_iv = int(policy.get('repeat_interval_s', 0) or 0)
        down_confirm = int(policy.get('down_confirm_count', 1) or 1)
        frozen = frozen or set()
        events = []   # (kind, iid, snap|None, meta)
        startup_alerts = []   # 首轮已处于告警的快照（合并为一封启动摘要）
        now = datetime.datetime.now().timestamp()
        with self._lock:
            first = self._first_round
            seen = set()
            for s in snaps:
                iid = s.get('id')
                if not iid:
                    continue
                seen.add(iid)
                if iid in frozen:
                    # 维护静默/监控停用：保留状态，本轮不评估不通知
                    continue
                level = s.get('status')
                rank = _LEVEL_RANK.get(level, 0)
                alerting = rank >= 1
                # 环境过滤只控制外部通知发送；状态跟踪不受影响
                notify_ok = (not groups) or (
                    str(s.get('group') or 'development').strip().lower() in groups)
                prev = self._state.get(iid)
                if prev is None:
                    # 首采只记录不逐个发送；首轮已告警的实例进启动摘要
                    st = self._mk_state(level, alerting, now)
                    self._state[iid] = st
                    if first and alerting:
                        # 与启动摘要发送口径一致：必须同时过环境过滤与事件类型过滤。
                        # 否则不在策略内的等级（如仅选 down 时的 warn）会被标记
                        # notified=True，但 _notify_startup 实际并不发送，待其恢复时
                        # 反而误发一条「恢复通知」（声称曾发过异常通知）。
                        code = _EVENT_OF_STATUS.get(level)
                        if notify_ok and code in selected:
                            st['notified'] = True
                            startup_alerts.append(s)
                    elif alerting and notify_ok:
                        # 非首轮新出现的告警实例，按正常口径告警（不漏报）：
                        # - 运行期新增数据源首采即故障（若只在首汇总计，后续轮次
                        #   无状态迁移事件，持续故障将永不告警）；
                        # - 「停用→重新启用」后采集到的实例（停用期间状态被清理，
                        #   重新启用立即宕机不应静默）；
                        # - 停用期间被移除、重新启用后重新进入监控的实例；
                        # - 冻结期无历史状态（新实例立即进维护/重启期间冻结）、
                        #   解冻时仍故障的实例。
                        need = down_confirm if level == 'down' else confirm
                        code = _EVENT_OF_STATUS.get(level)
                        if code in selected:
                            if need <= 1:
                                st['notified'] = True
                                st['last_notify'] = now
                                events.append(('alert', iid, s,
                                               {'level': level, 'since': now}))
                            else:
                                st['pending'] = 1   # 待连续确认，暂不通知
                    self._evaluate_risk(iid, s, now, selected, notify_ok, events)
                    self._evaluate_collect_error(iid, s, selected, notify_ok, events)
                    continue
                was_alert = prev['level'] != 'ok'
                if was_alert and not alerting:
                    # 告警 → 恢复：仅对已发送过异常通知的事件发恢复通知，
                    # 并结束该告警事件（清状态）。
                    if prev.get('notified') and 'recovery' in selected and notify_ok:
                        events.append(('recover', iid, s, prev))
                    self._state.pop(iid, None)
                    self._risk.pop(iid, None)
                    self._cerr_flagged.discard(iid)
                elif not was_alert and alerting:
                    # 正常 → 告警：确认次数防抖（宕机事件用独立确认次数）
                    need = down_confirm if level == 'down' else confirm
                    st = self._mk_state(level, True, now)
                    self._state[iid] = st
                    code = _EVENT_OF_STATUS.get(level)
                    if notify_ok and code in selected:
                        if need <= 1:
                            st['notified'] = True
                            st['last_notify'] = now
                            events.append(('alert', iid, s,
                                           {'level': level, 'since': now}))
                        else:
                            st['pending'] = 1
                elif was_alert and alerting:
                    st = self._state[iid]
                    if prev['level'] != level:
                        # 等级变化（warn→crit→down 等）：升级通知立即发送，
                        # 不受低级别冷却/确认次数限制。
                        code = _EVENT_OF_STATUS.get(level)
                        if notify_ok and code in selected:
                            events.append(('change', iid, s,
                                           {'level': level,
                                            'since': prev.get('since') or now,
                                            'prev_level': prev['level']}))
                            st.update({'notified': True, 'pending': 0,
                                       'last_notify': now})
                        else:
                            st.update({'notified': prev.get('notified', False),
                                       'pending': 0,
                                       'last_notify': prev.get('last_notify')})
                        st['level'] = level
                        st['since'] = prev.get('since') or now
                    else:
                        # 状态不变：持续异常去重（默认绝不重复发送）
                        if not st.get('notified') and notify_ok:
                            code = _EVENT_OF_STATUS.get(level)
                            if code in selected:
                                need = down_confirm if level == 'down' else confirm
                                st['pending'] = st.get('pending', 1) + 1
                                if st['pending'] >= need:
                                    st['notified'] = True
                                    st['last_notify'] = now
                                    events.append(('alert', iid, s,
                                                   {'level': level,
                                                    'since': st.get('since') or now}))
                        elif st.get('notified') and repeat_iv > 0 and notify_ok:
                            # 重复通知间隔：持续异常按间隔再提醒（0 = 不重复）
                            if _EVENT_OF_STATUS.get(level) in selected and (
                                    not st.get('last_notify')
                                    or now - st['last_notify'] >= repeat_iv):
                                st['last_notify'] = now
                                events.append(('repeat', iid, s,
                                               {'level': level,
                                                'since': st.get('since') or now}))
                # 宕机风险派生 + 采集异常事件（独立于状态迁移，按 episode 去重）
                self._evaluate_risk(iid, s, now, selected, notify_ok, events)
                self._evaluate_collect_error(iid, s, selected, notify_ok, events)
            # 已删除实例：清状态（处于告警也不发恢复）。
            # frozen 实例（维护中/采集暂停）例外：状态保留待维护结束重判。
            for gone in [k for k in self._state
                         if k not in seen and k not in frozen]:
                self._state.pop(gone, None)
            for gone in [k for k in self._risk
                         if k not in seen and k not in frozen]:
                self._risk.pop(gone, None)
            for gone in [k for k in self._cerr_flagged
                         if k not in seen and k not in frozen]:
                self._cerr_flagged.discard(gone)
            self._frozen_prev = set(frozen)
            self._first_round = False
        for ev in events:
            threading.Thread(target=self._dispatch, args=ev, daemon=True,
                             name='alert-notify').start()
        if first and startup_alerts:
            threading.Thread(target=self._dispatch_startup,
                             args=(startup_alerts, policy),
                             daemon=True, name='alert-notify-startup').start()

    @staticmethod
    def _mk_state(level, alerting, now=None):
        now = now or datetime.datetime.now().timestamp()
        return {'level': level if alerting else 'ok',
                'since': now if alerting else None,
                'notified': False,
                'pending': 0,
                'last_notify': None}

    # ── 宕机风险派生 ──────────────────────────────────────
    def _evaluate_risk(self, iid, s, now, selected, notify_ok, events):
        """宕机风险（down_risk）判定：可解释规则，非虚假预测。

        跟踪连接利用率 / 最差表空间剩余率 / 复制延迟三项关键可用性指标，
        某指标连续 _RISK_TRENDS 轮持续恶化，且线性外推在随后 _RISK_HORIZON
        轮内触及严重阈值 → 标记「宕机风险」（每 episode 只报一次）。
        仅使用本轮真实采集到的指标值；采集失败 / 权限异常不参与外推，
        也不把全部严重告警直接认定为宕机风险。
        """
        if 'down_risk' not in selected or not notify_ok:
            return
        ths = _thresholds()
        rec = self._risk.setdefault(iid, {'history': {}, 'flagged': False})
        level = s.get('status')
        still_worsening = False
        fired = False
        for name, (val, worse_up, crit) in self._risk_metrics(s, ths).items():
            hist = rec['history'].setdefault(name, [])
            hist.append(val)
            if len(hist) > _RISK_TRENDS:
                del hist[:-_RISK_TRENDS]
            # 判断该指标是否「持续恶化」（既用于触发，也用于 episode 结束判断）：
            # 越大越糟 → 非递减且净上升；越小越糟 → 非递增且净下降。
            if len(hist) >= 2:
                if worse_up:
                    worsening = (all(hist[i] <= hist[i + 1]
                                     for i in range(len(hist) - 1))
                                 and hist[-1] > hist[0])
                else:
                    worsening = (all(hist[i] >= hist[i + 1]
                                     for i in range(len(hist) - 1))
                                 and hist[-1] < hist[0])
            else:
                worsening = False
            if worsening:
                still_worsening = True
            if fired or rec['flagged'] or len(hist) < _RISK_TRENDS or not worsening:
                continue
            slope = (hist[-1] - hist[0]) / (len(hist) - 1)
            if slope == 0:
                continue
            rounds = (crit - hist[-1]) / slope
            if 0 < rounds <= _RISK_HORIZON:
                rec['flagged'] = True
                fired = True   # 每轮最多报一个风险指标
                events.append(('risk', iid, s, {
                    'level': level, 'since': now,
                    'risk_metric': name, 'risk_val': hist[-1],
                    'risk_crit': crit, 'risk_rounds': rounds,
                    'risk_trend': list(hist)}))
                # 风险预警也是异常通知：标记后恢复时才会发恢复通知
                st = self._state.get(iid)
                if st and st['level'] != 'ok':
                    st['notified'] = True
        # episode 结束：升级为更高级别事件（crit/down/unsupported）接管，或指标
        # 不再持续恶化（趋势阶段结束）→ 清空派生状态，允许新 episode 重新派生。
        # 注意 'ok' 状态不清空——宕机风险常在阈值状态变化之前就已出现（这正是
        # 风险预警的价值），若按 'ok' 清空则历史无法累积、风险永远无法触发。
        if level in ('crit', 'down', 'unsupported') or (
                rec['flagged'] and not still_worsening):
            rec['history'] = {}
            rec['flagged'] = False

    @staticmethod
    def _risk_metrics(s, ths):
        """从快照提取三项关键可用性指标：{名: (值, 越大越糟?, 严重阈值)}。"""
        out = {}
        conn_util = (s.get('conn') or {}).get('usage_pct')
        if conn_util is not None:
            out['conn_util'] = (float(conn_util), True,
                                float(ths.get('crit_conn_util', 95.0)))
        worst = None
        for t in (s.get('tbs') or []):
            fp = t.get('free_pct')
            if fp is not None and (worst is None or fp < worst):
                worst = fp
        if worst is not None:
            out['tbs_free'] = (float(worst), False,
                               float(ths.get('crit_tbs_free', 15.0)))
        lag = s.get('repl_lag_s')
        if lag is not None:
            out['repl_lag'] = (float(lag), True,
                               float(ths.get('crit_repl_lag', 300.0)))
        return out

    # ── 监控采集异常事件 ──────────────────────────────────
    def _evaluate_collect_error(self, iid, s, selected, notify_ok, events):
        """监控采集异常（collect_error）：实例可达但采集不完整
        （SQL/权限/采集失败 → degraded / stat_hint / conn_err 且非宕机）。

        这类异常是独立事件编码，不与阈值告警混同，更不被误判为数据库
        宕机（down 仅由探活连接失败判定，见 screen_metrics）。每 episode
        只报一次，采集恢复干净后自动清除标记。
        """
        if 'collect_error' not in selected or not notify_ok:
            return
        level = s.get('status')
        bad = bool(s.get('degraded') or s.get('stat_hint')
                   or (s.get('conn_err') and level != 'down'))
        if bad and iid not in self._cerr_flagged:
            self._cerr_flagged.add(iid)
            events.append(('collect_error', iid, s,
                           {'level': level, 'since': None}))
            # 采集异常也是异常通知：标记后恢复时才会发恢复通知
            st = self._state.get(iid)
            if st and st['level'] != 'ok':
                st['notified'] = True
        elif not bad:
            self._cerr_flagged.discard(iid)

    # ── 通知分发 ──
    def _dispatch(self, kind, iid, snap, meta):
        try:
            self._notify(kind, iid, snap, meta)
        except Exception as e:  # noqa: BLE001
            print('[alert] 通知发送失败 %s: %s' % (snap.get('label', iid), e), flush=True)

    def _dispatch_startup(self, snaps, policy):
        """服务启动摘要：首轮已处于告警的实例合并为一封（不逐个刷屏）。"""
        try:
            self._notify_startup(snaps, policy)
        except Exception as e:  # noqa: BLE001
            print('[alert] 启动摘要发送失败: %s' % e, flush=True)

    def _notify_startup(self, snaps, policy=None):
        from modules.notify import EmailNotifier, WebhookNotifier, _load_config
        cfg = _load_config()
        selected = set((policy or {}).get('events')
                       or ['warn', 'crit', 'down', 'recovery'])
        rows = []
        for s in snaps:
            code = _EVENT_OF_STATUS.get(s.get('status'))
            if code not in selected:
                continue   # 启动摘要同样受事件策略过滤
            name = s.get('name') or s.get('label') or str(s.get('id'))
            addr = '%s:%s' % (s.get('host') or '?', s.get('port') or '?')
            word = _LEVEL_WORD.get(s.get('status'), str(s.get('status')))
            detail = str(s.get('err') or '').splitlines()[0][:80] if s.get('err') else ''
            rows.append((name, addr, word, detail, _group_word(s)))

        n = len(rows)
        subject = '[DBCheck][告警] 服务启动时 %d 个实例处于异常状态' % n
        md_lines = ['### DBCheck 启动告警摘要', '- **异常实例**: %d 个' % n]
        md_lines += ['- **%s（%s / %s）** %s%s' % (nm, ad, gw, wd, (' — ' + dt) if dt else '')
                     for nm, ad, wd, dt, gw in rows]
        md = '\n'.join(md_lines)
        tr_rows = ''.join(
            '<tr><td style="padding:6px 12px;border:1px solid #ddd;">%s</td>'
            '<td style="padding:6px 12px;border:1px solid #ddd;">%s</td></tr>'
            % ('%s（%s / %s）' % (nm, ad, gw),
               '<span style="color:#c62828;font-weight:bold;">%s</span>%s'
               % (wd, (' — ' + dt) if dt else ''))
            for nm, ad, wd, dt, gw in rows)
        html = (
            '<h2 style="margin:0 0 4px;color:#c62828;">DBCheck 启动告警摘要</h2>'
            '<p style="margin:0 0 12px;color:#555;">服务启动时以下 %d 个实例处于异常状态：</p>'
            '<table style="border-collapse:collapse;font-family:Arial,sans-serif;">%s</table>'
            '<p style="margin-top:12px;color:#555;">时间: %s</p>'
        ) % (n, tr_rows, _now_str())

        ecfg = cfg.get('email') or {}
        if ecfg.get('host') and ecfg.get('user') and ecfg.get('recipients'):
            ok, err = EmailNotifier(ecfg).send_alert_mail(subject, html)
            if not ok:
                print('[alert] 启动摘要邮件发送失败: %s' % err, flush=True)
        wcfg = cfg.get('webhook') or {}
        if wcfg.get('url'):
            if not WebhookNotifier(wcfg).send_markdown(subject, md):
                print('[alert] 启动摘要 Webhook 发送失败', flush=True)
        print('[alert] %s' % subject, flush=True)

    def _notify(self, kind, iid, snap, meta):
        from modules.notify import EmailNotifier, WebhookNotifier, _load_config
        cfg = _load_config()
        name = snap.get('name') or snap.get('label') or str(iid)
        addr = '%s:%s' % (snap.get('host') or '?', snap.get('port') or '?')
        db_type = snap.get('db_type') or ''
        level = snap.get('status')
        word = _LEVEL_WORD.get(level, str(level))
        gw = _group_word(snap)
        since = (meta or {}).get('since')
        inst_line = '%s（%s / %s / %s）' % (name, db_type or '-', addr, gw)

        # 正文通用字段：告警级别 / 数据源名称 / 数据库类型 / 所属环境 /
        # 异常原因 / 告警状态 / 发生时间。绝不携带密码、Webhook 密钥等敏感信息。
        if kind == 'recover':
            dur = _duration(datetime.datetime.now().timestamp() - since) if since else ''
            subject = '[DBCheck][恢复] %s(%s) 已恢复正常' % (name, addr)
            md_lines = ['### DBCheck 恢复通知',
                        '- **告警级别**: %s' % word,
                        '- **实例**: %s' % inst_line,
                        '- **告警状态**: 已恢复正常',
                        '- **恢复时间**: %s' % _now_str()]
            if dur:
                md_lines.append('- **故障持续时长**: %s' % dur)
            md = '\n'.join(md_lines)
            html = _render_html(inst_line, word,
                                ['状态: 已恢复正常',
                                 '恢复时间: %s' % _now_str()],
                                since or 0, recovered=True)
        elif kind == 'risk':
            subject = '[DBCheck][宕机风险] %s(%s) %s' % (word, name, _summarize(snap))
            md_lines = ['### DBCheck 宕机风险预警 - %s' % word,
                        '- **实例**: %s' % inst_line,
                        '- **告警级别**: %s' % word,
                        '- **告警状态**: 宕机风险（指标持续恶化）',
                        '- **风险依据**: %s' % _risk_explain(meta),
                        '- **异常指标**: %s' % _summarize(snap),
                        '- **发生时间**: %s' % _now_str()]
            md = '\n'.join(md_lines)
            html = _render_html(inst_line, '宕机风险',
                                ['状态: 宕机风险（指标持续恶化）',
                                 '风险依据: %s' % _risk_explain(meta)]
                                + _detail_lines(snap), since or 0)
        elif kind == 'collect_error':
            subject = '[DBCheck][采集异常] %s(%s) 监控采集不完整' % (word, name)
            reason = str(snap.get('err') or snap.get('conn_err')
                         or snap.get('stat_hint') or '采集不完整').splitlines()[0][:200]
            md_lines = ['### DBCheck 监控采集异常',
                        '- **实例**: %s' % inst_line,
                        '- **告警级别**: %s' % word,
                        '- **告警状态**: 监控采集异常（实例可达，采集不完整）',
                        '- **异常原因**: %s' % reason,
                        '- **发生时间**: %s' % _now_str()]
            md = '\n'.join(md_lines)
            html = _render_html(inst_line, '采集异常',
                                ['状态: 监控采集异常（实例可达）',
                                 '异常原因: %s' % reason], since or 0)
        elif kind == 'repeat':
            subject = '[DBCheck][%s] %s(%s) 持续异常再提醒' % (word, name, addr)
            md_lines = ['### DBCheck 告警通知 - %s（持续异常）' % word,
                        '- **实例**: %s' % inst_line,
                        '- **告警级别**: %s' % word,
                        '- **告警状态**: 持续异常（重复提醒）']
            md_lines += ['- %s' % d for d in _detail_lines(snap)]
            md_lines += ['- **发生时间**: %s' % _now_str()]
            md = '\n'.join(md_lines)
            html = _render_html(inst_line, word, _detail_lines(snap), since or 0)
        else:
            # alert / change
            summary = _summarize(snap)
            subject = '[DBCheck][%s] %s(%s) %s' % (word, name, addr, summary)
            detail = _detail_lines(snap)
            action = {'alert': '触发告警', 'change': '告警变化（%s → %s）' % (
                _LEVEL_WORD.get((meta or {}).get('prev_level'),
                                (meta or {}).get('prev_level', '')), word)}.get(
                kind, '告警')
            md_lines = ['### DBCheck 告警通知 - %s' % word,
                        '- **实例**: %s' % inst_line,
                        '- **告警级别**: %s' % word]
            md_lines += ['- %s' % d for d in detail]
            md_lines += ['- **%s**' % action,
                         '- **发生时间**: %s' % (
                             datetime.datetime.fromtimestamp(since).strftime(
                                 '%Y-%m-%d %H:%M:%S') if since else _now_str())]
            md = '\n'.join(md_lines)
            html = _render_html(inst_line, word, detail, since or 0)

        # 邮件（配置齐全才发）
        ecfg = cfg.get('email') or {}
        if ecfg.get('host') and ecfg.get('user') and ecfg.get('recipients'):
            ok, err = EmailNotifier(ecfg).send_alert_mail(subject, html)
            if not ok:
                print('[alert] 邮件发送失败 %s: %s' % (name, err), flush=True)
        # IM Webhook（企业微信/钉钉/自定义）
        wcfg = cfg.get('webhook') or {}
        if wcfg.get('url'):
            if not WebhookNotifier(wcfg).send_markdown(subject, md):
                print('[alert] Webhook 发送失败 %s' % name, flush=True)
        print('[alert] %s' % subject, flush=True)


_tracker = None
_tracker_lock = threading.Lock()


def get_alert_tracker():
    global _tracker
    with _tracker_lock:
        if _tracker is None:
            _tracker = AlertTracker()
        return _tracker