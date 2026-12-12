# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""密码安全策略服务 - 策略读写、强度校验、有效期计算、强密码生成。

所有校验都在**后端**完成（前端提示仅为体验优化），错误以机器码返回，
由路由层映射为多语言文案。参照 OWASP 密码存储指南：
- 长度优先于复杂度符号堆砌（默认 ≥12 位）；
- 维护常见弱密码黑名单（比对时忽略大小写）；
- 禁止与用户名相同；
- 限制最近 N 次历史密码复用。
"""

import re
import secrets
import string
from datetime import datetime, timedelta

from modules.user_management.models.db_manager import DBManager
from modules.user_management.security_schema import DEFAULT_POLICY

# 常见弱密码黑名单（全小写比对）。覆盖-top-weak-passwords 常见项与
# 本项目历史内置初始密码，防止「换皮弱密码」绕过。
WEAK_PASSWORD_BLACKLIST = frozenset({
    'password', 'password1', 'password123', 'passw0rd', 'p@ssw0rd',
    'p@ssword', 'letmein', 'welcome', 'welcome1', 'admin', 'admin123',
    'admin888', 'admin1234', 'root', 'root123', 'toor', 'qwerty',
    'qwerty123', 'abc123', 'abcd1234', '123456', '1234567', '12345678',
    '123456789', '1234567890', '111111', '000000', '666666', '888888',
    'iloveyou', 'monkey', 'dragon', 'sunshine', 'princess', 'football',
    'baseball', 'trustno1', 'starwars', 'shadow', 'master', 'hello123',
    'changme', 'changeme', 'default', 'guest', 'test1234', 'user',
    'viewer123', 'operator123', 'dbcheck', 'raccoonx', 'mysql',
    'postgres', 'oracle', 'sqlserver', 'redis',
})

# 生成强密码时排除易混淆字符（0/O/1/l/I），降低抄写/识别错误
_AMBIGUOUS = set('0O1lI')

_POLICY_FIELDS = (
    'min_length', 'require_upper', 'require_lower', 'require_digit',
    'require_special', 'forbid_username', 'history_count', 'expire_days',
    'remind_days', 'temp_expire_days', 'max_failed_attempts',
    'lockout_minutes',
)

# 字段取值范围（防止管理员把策略配成 0/负数导致锁死或失效）
_POLICY_RANGES = {
    'min_length': (6, 64),
    'history_count': (0, 24),
    'expire_days': (1, 3650),
    'remind_days': (0, 365),
    'temp_expire_days': (1, 90),
    'max_failed_attempts': (3, 100),
    'lockout_minutes': (1, 1440),
}


def get_policy(db=None) -> dict:
    """读取密码安全策略（单例行）。缺行/缺列时回退默认值，绝不抛异常。"""
    db = db or DBManager()
    policy = dict(DEFAULT_POLICY)
    try:
        row = db.query_one("SELECT * FROM um_password_policy WHERE id=1")
        if row:
            for k in _POLICY_FIELDS:
                if row.get(k) is not None:
                    policy[k] = int(row[k])
    except Exception:
        pass
    return policy


def update_policy(db, **fields) -> dict:
    """更新策略（仅接受已知字段并做范围校验）。返回更新后的策略。"""
    updates = {}
    for k, v in fields.items():
        if k not in _POLICY_FIELDS or v is None:
            continue
        if k in ('require_upper', 'require_lower', 'require_digit',
                 'require_special', 'forbid_username'):
            updates[k] = 1 if int(v) else 0
            continue
        v = int(v)
        lo, hi = _POLICY_RANGES.get(k, (0, 10 ** 9))
        if not (lo <= v <= hi):
            raise ValueError(f"策略字段 {k} 超出允许范围 [{lo}, {hi}]")
        updates[k] = v
    if updates:
        set_clause = ', '.join(f"{k}=?" for k in updates)
        db.execute(
            f"UPDATE um_password_policy SET {set_clause}, "
            f"updated_at=CURRENT_TIMESTAMP WHERE id=1",
            list(updates.values())
        )
    return get_policy(db)


def check_strength(password: str, username: str, policy: dict,
                   history_hashes=()) -> list:
    """校验新密码强度。返回错误码列表（空列表 = 通过）。

    错误码：TOO_SHORT / NEED_UPPER / NEED_LOWER / NEED_DIGIT /
    NEED_SPECIAL / WEAK_PASSWORD / SAME_AS_USERNAME / RECENT_HISTORY
    """
    errors = []
    pwd = password or ''
    min_len = int(policy.get('min_length', 12))
    if len(pwd) < min_len:
        errors.append('TOO_SHORT')
    if policy.get('require_upper') and not re.search(r'[A-Z]', pwd):
        errors.append('NEED_UPPER')
    if policy.get('require_lower') and not re.search(r'[a-z]', pwd):
        errors.append('NEED_LOWER')
    if policy.get('require_digit') and not re.search(r'[0-9]', pwd):
        errors.append('NEED_DIGIT')
    if policy.get('require_special') and not re.search(r'[^A-Za-z0-9]', pwd):
        errors.append('NEED_SPECIAL')
    if pwd and pwd.lower() in WEAK_PASSWORD_BLACKLIST:
        errors.append('WEAK_PASSWORD')
    if policy.get('forbid_username') and username:
        # 忽略大小写比对；用户名本身短于最小长度时跳过（避免误伤）
        if len(username) >= 3 and pwd.lower() == username.lower():
            errors.append('SAME_AS_USERNAME')
    for h in history_hashes or ():
        try:
            from modules.user_management.utils.password import verify_password
            if verify_password(pwd, h):
                errors.append('RECENT_HISTORY')
                break
        except Exception:
            continue
    return errors


def get_history_hashes(db, user_id: int, limit: int = 5) -> list:
    """取用户最近 N 条密码哈希（用于历史复用校验）。"""
    try:
        rows = db.query_all(
            "SELECT password_hash FROM um_password_history "
            "WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, max(int(limit), 1))
        )
        return [r['password_hash'] for r in rows]
    except Exception:
        return []


def record_password_history(db, user_id: int, password_hash: str,
                            keep: int = 5):
    """记录新密码哈希进历史表，并裁剪超出 keep 的旧记录。"""
    try:
        db.execute(
            "INSERT INTO um_password_history(user_id, password_hash) "
            "VALUES(?,?)",
            (user_id, password_hash)
        )
        keep = max(int(keep), 0)
        if keep == 0:
            db.execute(
                "DELETE FROM um_password_history WHERE user_id=?",
                (user_id,)
            )
        else:
            db.execute(
                "DELETE FROM um_password_history WHERE user_id=? "
                "AND id NOT IN (SELECT id FROM um_password_history "
                "WHERE user_id=? ORDER BY id DESC LIMIT ?)",
                (user_id, user_id, keep)
            )
    except Exception:
        pass  # 历史记录失败不阻断改密主流程


def parse_dt(value):
    """宽容解析 DATETIME 字符串（兼容 'YYYY-MM-DD HH:MM:SS' 与 ISO 变体）。"""
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    s = str(value).strip().replace('T', ' ')
    for fmt in ('%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S',
                '%Y-%m-%d %H:%M', '%Y-%m-%d'):
        try:
            return datetime.strptime(s[:26], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def compute_security_info(user: dict, policy: dict) -> dict:
    """计算账号密码安全状态（供登录响应 / status / 管理端展示）。

    返回::
        {'must_change_password': bool, 'password_expired': bool,
         'expiring_soon': bool, 'days_remaining': int|None,
         'password_changed_at': str|None, 'last_login_at': str|None,
         'locked': bool, 'failed_login_count': int}
    """
    pca = parse_dt(user.get('password_changed_at'))
    expire_days = int(policy.get('expire_days', 180))
    remind_days = int(policy.get('remind_days', 15))
    days_remaining = None
    expired = False
    expiring_soon = False
    if pca:
        elapsed = (datetime.now() - pca).total_seconds() / 86400.0
        days_remaining = int(expire_days - elapsed)
        expired = days_remaining <= 0
        expiring_soon = 0 < days_remaining <= remind_days

    locked = False
    lu = parse_dt(user.get('locked_until'))
    if lu and lu > datetime.now():
        locked = True

    must_change = bool(user.get('must_change_password')) or expired
    return {
        'must_change_password': must_change,
        'password_expired': expired,
        'expiring_soon': expiring_soon,
        'days_remaining': days_remaining,
        'password_changed_at': user.get('password_changed_at'),
        'last_login_at': user.get('last_login_at'),
        'locked': locked,
        'failed_login_count': int(user.get('failed_login_count') or 0),
    }


def generate_strong_password(length: int = 20) -> str:
    """生成随机强密码（secrets 模块，密码学安全）。

    保证包含大写/小写/数字/特殊字符各至少 1 个，排除易混淆字符。
    用于：部署时未指定初始密码的兜底、管理员重置临时密码、本地恢复 CLI。
    """
    length = max(int(length), 16)
    upper = [c for c in string.ascii_uppercase if c not in _AMBIGUOUS]
    lower = [c for c in string.ascii_lowercase if c not in _AMBIGUOUS]
    digit = [c for c in string.digits if c not in _AMBIGUOUS]
    special = [c for c in '!@#$%^&*-_=+?' if c not in _AMBIGUOUS]
    pools = upper + lower + digit + special
    while True:
        pwd = ''.join(secrets.choice(pools) for _ in range(length))
        if (any(c in upper for c in pwd) and any(c in lower for c in pwd)
                and any(c in digit for c in pwd)
                and any(c in special for c in pwd)):
            return pwd


def lock_expiry(now: datetime = None, minutes: int = 15) -> str:
    """计算锁定截止时间字符串。"""
    now = now or datetime.now()
    return (now + timedelta(minutes=int(minutes))).isoformat(
        sep=' ', timespec='seconds')