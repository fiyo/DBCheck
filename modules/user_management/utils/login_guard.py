# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""IP 维度登录失败限流（um_login_guard 表）。

P1 修复背景：账号锁定（um_user.failed_login_count）可被滥用为 DoS——
任意人用错误密码即可锁定他人账号。本模块在账号维度之外增加 **IP 维度**
限流，构成双重防线：

- 计数窗口（默认 15 分钟）内同一 IP 失败次数达到阈值（默认 20，明显
  宽于账号维度，避免办公网 NAT 出口误伤）→ 封锁该 IP（默认 15 分钟）；
- 封锁到期惰性解除（check 时判断，无需定时任务）；
- 登录成功即清除该 IP 的计数与封锁（reset_ip）；
- 全部函数 try/except 降级：um_login_guard 表缺失（老库/迁移失败）时
  视同「未封锁、不计数」，绝不阻断登录主流程——与项目 fail-open 迁移
  口径一致。

阈值不新增策略列（避免再动 um_password_policy DDL），采用模块级默认值，
后续如有运营需要可再接入 um_password_policy。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from modules.user_management.models.db_manager import DBManager
from modules.user_management.security_schema import now_str
from modules.user_management.utils.security_policy import lock_expiry, parse_dt

logger = logging.getLogger(__name__)

# 计数窗口（分钟）：窗口内累计失败次数；窗口过期自动重新计数
IP_FAIL_WINDOW_MINUTES = 15
# IP 维度失败阈值：明显宽于账号维度（默认 5 次锁账号），防 NAT 出口误伤
IP_FAIL_MAX_ATTEMPTS = 20
# 达到阈值后的封锁时长（分钟）
IP_BLOCK_MINUTES = 15


def _get_db() -> DBManager:
    """惰性获取 DBManager 单例（与 security_policy.get_policy 同模式）。"""
    return DBManager()


def check_ip_blocked(db: DBManager, client_ip: str):
    """IP 处于封锁期则返回 ``{'blocked_until':..., 'retry_minutes':...}``。

    未封锁（含无记录 / 表缺失降级 / 封锁已到期惰性清除）返回 ``None``。
    """
    if not client_ip:
        return None
    try:
        row = db.query_one(
            "SELECT blocked_until FROM um_login_guard WHERE ip = ?",
            (client_ip,),
        )
        if not row or not row.get('blocked_until'):
            return None
        blocked_until = parse_dt(row.get('blocked_until'))
        if blocked_until is None:
            return None
        if blocked_until <= datetime.now():
            # 封锁已到期：惰性清除，恢复正常计数
            db.execute(
                "UPDATE um_login_guard SET blocked_until = NULL, "
                "fail_count = 0, window_start = ? WHERE ip = ?",
                (now_str(), client_ip),
            )
            return None
        retry_minutes = max(
            1, int((blocked_until - datetime.now()).total_seconds() // 60) + 1)
        return {'blocked_until': row.get('blocked_until'),
                'retry_minutes': retry_minutes}
    except Exception:  # 降级：限流组件故障绝不阻断登录
        logger.debug('check_ip_blocked failed', exc_info=True)
        return None


def record_ip_failure(db: DBManager, client_ip: str) -> bool:
    """记录一次 IP 维度登录失败。返回本次是否触发封锁。

    计数窗口过期则重新计数；窗口内累计达到 ``IP_FAIL_MAX_ATTEMPTS``
    即写入 ``blocked_until`` 封锁该 IP 并清零计数（封锁期重新起算）。
    """
    if not client_ip:
        return False
    try:
        now_dt = datetime.now()
        window_start = (now_dt - timedelta(minutes=IP_FAIL_WINDOW_MINUTES)
                        ).isoformat(sep=' ', timespec='seconds')
        now = now_str()
        row = db.query_one(
            "SELECT fail_count, window_start FROM um_login_guard WHERE ip = ?",
            (client_ip,),
        )
        if not row:
            db.execute(
                "INSERT INTO um_login_guard (ip, fail_count, window_start) "
                "VALUES (?, 1, ?)",
                (client_ip, now),
            )
            return False
        # 窗口过期 → 重新计数（保留仍未到期的封锁）。
        # 用严格小于：window_start 恰为「now-窗口长」时仍算窗口内，
        # 避免同秒内连续失败被误判为窗口过期而永远数不到阈值。
        ws = parse_dt(row.get('window_start'))
        if ws is None or ws < datetime.now() - timedelta(
                minutes=IP_FAIL_WINDOW_MINUTES):
            db.execute(
                "UPDATE um_login_guard SET fail_count = 1, window_start = ? "
                "WHERE ip = ?",
                (now, client_ip),
            )
            return False
        count = int(row.get('fail_count') or 0) + 1
        if count >= IP_FAIL_MAX_ATTEMPTS:
            db.execute(
                "UPDATE um_login_guard SET fail_count = 0, "
                "blocked_until = ?, window_start = ? WHERE ip = ?",
                (lock_expiry(minutes=IP_BLOCK_MINUTES), now, client_ip),
            )
            logger.warning('IP %s 登录失败 %d 次，封锁 %d 分钟',
                           client_ip, count, IP_BLOCK_MINUTES)
            return True
        db.execute(
            "UPDATE um_login_guard SET fail_count = ? WHERE ip = ?",
            (count, client_ip),
        )
        return False
    except Exception:  # 降级：计数失败不阻断登录拒绝主流程
        logger.debug('record_ip_failure failed', exc_info=True)
        return False


def reset_ip(db: DBManager, client_ip: str) -> None:
    """登录成功后清除该 IP 的失败计数与封锁。尽力而为，失败静默。"""
    if not client_ip:
        return
    try:
        db.execute("DELETE FROM um_login_guard WHERE ip = ?", (client_ip,))
    except Exception:
        logger.debug('reset_ip failed', exc_info=True)