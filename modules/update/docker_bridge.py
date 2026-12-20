# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""Docker sidecar 自动升级桥接层。

Web 主容器**不持有** docker.sock；它与 sidecar 只通过共享卷交换两个 JSON：

- ``command.json``：本模块写、sidecar 读后消费（升级命令）
- ``state.json``：sidecar 写、本模块读（升级进度/终态）

是否处于 sidecar 模式由环境变量决定：
``DBCHECK_UPGRADE_MODE=sidecar`` 且 ``DBCHECK_UPGRADE_BRIDGE`` 目录存在。
非 Docker / 未部署 sidecar 时 ``enabled()`` 为 False，所有接口自动回退为
1.x 的「手动升级指引」模式，不影响本地安装用户。

安全约定：
- 命令只接受白名单字段，``target_tag`` 仅作展示/版本校验，不拼接进任何 shell；
- 写命令用原子替换，避免 sidecar 读到半截 JSON；
- 同一时刻只允许一个进行中升级（state 非终态时拒绝新命令）。
"""

import json
import os
import time
from pathlib import Path

# 与 docker-compose.yml 中 dbcheck 服务的挂载保持一致
BRIDGE_DIR = Path(os.environ.get('DBCHECK_UPGRADE_BRIDGE', '/bridge'))
COMMAND_FILE = BRIDGE_DIR / 'command.json'
STATE_FILE = BRIDGE_DIR / 'state.json'

TERMINAL_PHASES = ('success', 'failed')
STALE_AFTER_S = float(os.environ.get('DBCHECK_SIDECAR_STALE_MINUTES', '30')) * 60


def enabled():
    """是否处于「sidecar 自动升级」模式。"""
    if str(os.environ.get('DBCHECK_UPGRADE_MODE', '')).strip().lower() != 'sidecar':
        return False
    try:
        return BRIDGE_DIR.is_dir()
    except OSError:
        return False


def read_state():
    """读取 sidecar 状态；陈旧非终态收敛为 failed，避免永久「升级中」。"""
    if not enabled():
        return None
    try:
        if not STATE_FILE.exists():
            return None
        with open(STATE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        phase = str(data.get('phase') or '')
        if phase and phase not in TERMINAL_PHASES:
            try:
                age = time.time() - float(data.get('ts') or 0)
            except (TypeError, ValueError):
                age = float('inf')
            if age > STALE_AFTER_S:
                data = dict(data)
                data['phase'] = 'failed'
                data['ok'] = False
                data['message'] = '升级状态长时间未更新，已自动判定失败；请检查 sidecar 容器状态'
                data['finished_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        return data
    except Exception:  # noqa: BLE001
        return None


def active_upgrade():
    """有进行中的升级时返回可用于进度条的对象，否则 None。"""
    st = read_state()
    if not st or str(st.get('phase') or '') in TERMINAL_PHASES:
        return None
    return {
        'id': st.get('id') or '',
        'from_version': st.get('from_version') or '',
        'to_version': st.get('to_version') or '',
        'status': 'started',
        'source': 'sidecar',
    }


def has_pending_command():
    """命令文件是否仍未被 sidecar 消费（等待/执行中）。"""
    if not enabled():
        return False
    try:
        return COMMAND_FILE.exists()
    except OSError:
        return False


def submit_command(target_tag, image, from_version, operator):
    """原子写入升级命令。返回 (ok, message)。

    拒绝条件：未启用 sidecar / 已有进行中升级 / 命令文件未被消费。
    """
    if not enabled():
        return False, '当前未部署升级 sidecar，请使用手动升级指引'
    st = read_state()
    if st and str(st.get('phase') or '') not in TERMINAL_PHASES:
        return False, '已有升级在进行中（%s），请等待完成' % st.get('phase')
    if has_pending_command():
        return False, '上一条升级命令尚未被 sidecar 消费，请稍后重试'
    cmd = {
        'id': 'upg_%s_%s' % (time.strftime('%Y%m%d%H%M%S'),
                             os.urandom(3).hex()),
        'target_tag': str(target_tag or '').strip()[:64],
        'image': str(image or '').strip()[:200],
        'from_version': str(from_version or '').strip()[:64],
        'operator': str(operator or 'system').strip()[:64],
        'requested_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    }
    try:
        BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = str(COMMAND_FILE) + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(cmd, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(COMMAND_FILE))
    except Exception as e:  # noqa: BLE001
        return False, '写入升级命令失败: %s' % str(e)[:200]
    return True, cmd['id']
