# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""升级历史持久化：``<DATA_DIR>/update_history.json``。

需求「升级历史及结果」+「完整记录操作人员/时间/版本/结果」的落点：
- 只追加（append-only）：每次升级开始/结果各记一条或更新同一条记录；
- 原子写：先写 ``.tmp`` 再 ``os.replace``，避免写一半崩溃产生半截 JSON；
- 保留最近 ``MAX_RECORDS`` 条（默认 200），超出裁剪最旧；
- 线程安全：模块级 ``threading.Lock``（gevent 下多线程/多 worker 安全）。

记录字段（全部为可 JSON 序列化的标量/短字符串）::

    {
      'id': 'upg_20260604120000_ab12',   # 时间戳+随机后缀，全局唯一
      'started_at': ISO, 'finished_at': ISO 或 None,
      'from_version': 'v26.12.12.0', 'to_version': 'v26.12.13.0',
      'channel': 'release'|'preview'|'upload',
      'source': 'github'|'upload',        # 在线下载 or 离线上传
      'package': 发行包文件名,
      'status': 'started'|'success'|'failed'|'rolled_back',
      'operator': 触发升级的用户名（或 'system'）,
      'message': 失败原因/备注（成功可为空）,
      'duration_s': 耗时秒（finished 时计算）,
    }

数据文件位于 DATA_DIR（支持 DBCHECK_DATA_DIR），升级不覆盖、Docker
重建容器不丢失。
"""

import json
import os
import threading
import time
import uuid

from modules.core import paths

HISTORY_FILE = paths.DATA_DIR / 'update_history.json'
MAX_RECORDS = 200

_lock = threading.Lock()

STATUS_STARTED = 'started'
STATUS_SUCCESS = 'success'
STATUS_FAILED = 'failed'
STATUS_ROLLED_BACK = 'rolled_back'
TERMINAL_STATUSES = (STATUS_SUCCESS, STATUS_FAILED, STATUS_ROLLED_BACK)

# worker 被强杀 / 机器重启后 started 记录会永久挂着，导致升级入口一直 409。
# 超过此时长仍未回写终态的记录自动判失败（升级从下载完成到 worker 收尾
# 通常在数分钟内完成，30 分钟足够宽松）。
STALE_AFTER_S = 1800


def _now_iso():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def new_upgrade_id():
    return 'upg_%s_%s' % (time.strftime('%Y%m%d%H%M%S'),
                          uuid.uuid4().hex[:6])


def _read_raw():
    try:
        if HISTORY_FILE.exists():
            with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
    except Exception:  # noqa: BLE001
        pass
    return []


def _write_raw(records):
    """原子写；失败仅告警（历史记录丢失不应阻断升级主流程）。"""
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(HISTORY_FILE) + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(records[-MAX_RECORDS:], f, ensure_ascii=False, indent=1)
        os.replace(tmp, str(HISTORY_FILE))
    except Exception as e:  # noqa: BLE001
        print(f'[update][WARN] 升级历史写入失败（不阻断升级）: {e}')


def record_start(upgrade_id, from_version, to_version, channel, source,
                 package, operator):
    """升级开始时记录一条 ``started``。返回该记录。"""
    entry = {
        'id': upgrade_id,
        'started_at': _now_iso(),
        'finished_at': None,
        'from_version': from_version,
        'to_version': to_version,
        'channel': channel,
        'source': source,
        'package': package,
        'status': STATUS_STARTED,
        'operator': operator or 'system',
        'message': '',
        'duration_s': None,
    }
    with _lock:
        records = _read_raw()
        records.append(entry)
        _write_raw(records)
    return entry


def record_result(upgrade_id, status, message=''):
    """升级结束时更新对应记录的状态/结果。找不到记录则追加一条。"""
    with _lock:
        records = _read_raw()
        target = None
        for r in reversed(records):
            if r.get('id') == upgrade_id:
                target = r
                break
        if target is None:
            target = {
                'id': upgrade_id,
                'started_at': _now_iso(),
                'from_version': '', 'to_version': '',
                'channel': '', 'source': '', 'package': '',
                'operator': 'system', 'message': '', 'duration_s': None,
            }
            records.append(target)
        target['status'] = status
        target['finished_at'] = _now_iso()
        target['message'] = (message or '')[:500]
        try:
            # strptime 返回 struct_time（无 total_seconds），用 mktime 求差
            t0 = time.strptime(target['started_at'][:19], '%Y-%m-%dT%H:%M:%S')
            t1 = time.strptime(target['finished_at'][:19], '%Y-%m-%dT%H:%M:%S')
            target['duration_s'] = max(0, int(time.mktime(t1) - time.mktime(t0)))
        except (ValueError, KeyError, TypeError):
            pass
        _write_raw(records)
        return target


def get_history(limit=50):
    """读取升级历史（最新在前）。"""
    with _lock:
        records = _read_raw()
    records = list(reversed(records))
    return records[:max(1, int(limit))]


def _started_age_s(record):
    ts = str(record.get('started_at') or '')[:19]
    try:
        t0 = time.mktime(time.strptime(ts, '%Y-%m-%dT%H:%M:%S'))
        return max(0.0, time.time() - t0)
    except (ValueError, TypeError):
        return 0.0


def get_active_upgrade(stale_after_s=STALE_AFTER_S):
    """当前是否有进行中的升级；过期的 started 记录自动收敛为 failed。

    注意：不能在持锁状态下调用 record_result（模块锁非可重入），先收集陈旧
    ID，释放锁后再逐个收敛。
    """
    stale_ids = []
    active = None
    with _lock:
        records = _read_raw()
        for r in reversed(records):
            if r.get('status') != STATUS_STARTED:
                continue
            if stale_after_s and _started_age_s(r) > stale_after_s:
                stale_ids.append(r.get('id'))
                continue
            active = r
            break
    for upgrade_id in stale_ids:
        if upgrade_id:
            record_result(upgrade_id, STATUS_FAILED,
                          '升级 Worker 超时未回写结果，自动判定失败（可重新发起升级）')
    return active