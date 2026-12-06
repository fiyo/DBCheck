# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
认证服务 - 登录/登出/Token 管理

账号安全增强（登录安全与密码管理优化）：
- 登录失败计数与账号锁定（阈值/时长由 um_password_policy 控制）；
- IP 维度登录限流（utils.login_guard / um_login_guard 表）：防止「任意
  人用错误密码锁定他人账号」的 DoS——账号锁定只针对存在账号的失败计数，
  IP 限流额外覆盖用户不存在/禁用等场景，封锁期返回 error='ip_blocked'
  （路由层映射 429）；限流组件故障时降级放行，不阻断登录主流程；
- 锁定到期惰性解锁；成功登录清零计数并记录 last_login_at；
- 登录响应携带 ``security``（强制改密/过期/即将到期/剩余天数），
  供前端跳转强制改密页与到期横幅使用；
- 密码过期时持久化 ``must_change_password=1``；
- 审计日志不记录任何密码/令牌明文。

防用户枚举：用户名不存在与密码错误对外表现一致（均返回 None，
路由层给统一文案）；失败计数只对存在的账号累计。
"""

from datetime import datetime

from modules.user_management.models.user import UserModel
from modules.user_management.models.db_manager import DBManager
from modules.user_management.security_schema import now_str
from modules.user_management.utils.password import verify_password
from modules.user_management.utils.jwt_util import generate_token
from modules.user_management.utils import login_guard
from modules.user_management.utils.security_policy import (
    compute_security_info,
    get_policy,
    lock_expiry,
    parse_dt,
)


class AuthService:
    """认证服务"""

    def __init__(self):
        self.user_model = UserModel()
        self.db = DBManager()

    def login(self, username: str, password: str,
              client_ip: str = None) -> dict:
        """用户登录。

        ``client_ip`` 为调用方（路由层）传入的请求来源 IP，用于 IP 维度
        登录限流（P1 DoS 修复）。缺省时跳过 IP 限流（仅账号维度生效）。

        成功返回::
            {'token':..., 'user':{...}, 'security':{...}}
        IP 封锁期返回 ``{'error': 'ip_blocked', 'blocked_until':...,
        'retry_minutes':...}``（路由层映射 429）；
        账号锁定返回 ``{'error': 'locked', 'locked_until':..., 'retry_minutes':...}``；
        其他失败（用户不存在/禁用/密码错误）返回 ``None``（统一文案，防枚举）。
        """
        # ---- IP 维度限流：封锁期内直接拒绝（不触碰账号计数） ----
        blocked = login_guard.check_ip_blocked(self.db, client_ip)
        if blocked:
            self._audit_log(None, username, 'login_fail',
                            'ip_blocked', f'IP {client_ip} 处于封锁期')
            return {'error': 'ip_blocked', **blocked}

        user = self.user_model.get_by_username(username)
        if not user:
            # 用户不存在也累计 IP 失败：枚举探测同样受 IP 限流约束
            login_guard.record_ip_failure(self.db, client_ip)
            self._audit_log(None, username, 'login_fail',
                            'user_not_found', '用户不存在')
            return None

        policy = get_policy(self.db)

        # ---- 锁定检查（到期惰性解锁） ----
        locked_until = parse_dt(user.get('locked_until'))
        if locked_until:
            if locked_until > datetime.now():
                self._audit_log(user['id'], username, 'login_fail',
                                'account_locked', '账号锁定期内尝试登录')
                retry_minutes = max(
                    1, int((locked_until - datetime.now()).total_seconds() // 60) + 1)
                return {
                    'error': 'locked',
                    'locked_until': user.get('locked_until'),
                    'retry_minutes': retry_minutes,
                }
            # 锁定已过期：惰性清除
            try:
                self.user_model.update(user['id'], failed_login_count=0,
                                       locked_until=None)
                user['failed_login_count'] = 0
                user['locked_until'] = None
            except Exception:
                pass

        if user['status'] != 1:
            # 禁用账号的爆破尝试同样累计 IP 失败（不累计账号计数）
            login_guard.record_ip_failure(self.db, client_ip)
            self._audit_log(user['id'], username, 'login_fail',
                            'user_disabled', '用户已禁用')
            return None

        # ---- 密码校验 + 失败计数/锁定（账号维度 + IP 维度双重累计） ----
        if not verify_password(password, user['password']):
            self._record_login_failure(user, policy)
            login_guard.record_ip_failure(self.db, client_ip)
            self._audit_log(user['id'], username, 'login_fail',
                            'wrong_password', '密码错误')
            return None

        # ---- 成功路径：清零计数 / 解锁 / 清除 IP 限流记录 / 记录最近登录 ----
        login_guard.reset_ip(self.db, client_ip)
        try:
            self.user_model.update(user['id'], failed_login_count=0,
                                   locked_until=None, last_login_at=now_str())
        except Exception:
            pass
        user['failed_login_count'] = 0
        user['locked_until'] = None
        user['last_login_at'] = now_str()

        # 获取用户角色
        roles = self.user_model.get_roles(user['id'])
        role_codes = [r['role_code'] for r in roles]

        # 生成 token
        token = generate_token(user['id'], user['username'], role_codes)

        # ---- 安全状态（强制改密 / 有效期） ----
        security = compute_security_info(user, policy)
        if security['password_expired'] and not user.get('must_change_password'):
            # 过期即持久化强制改密标记，避免重复计算口径不一致
            try:
                self.user_model.update(user['id'], must_change_password=1)
                security['must_change_password'] = True
            except Exception:
                pass

        self._audit_log(user['id'], username, 'login_success',
                        'login', '登录成功')

        return {
            'token': token,
            'user': {
                'id': user['id'],
                'username': user['username'],
                'nickname': user['nickname'],
                'email': user['email'],
                'roles': role_codes
            },
            'security': security,
        }

    def _record_login_failure(self, user: dict, policy: dict):
        """累计失败次数；达到阈值则锁定账号并写审计。"""
        try:
            count = int(user.get('failed_login_count') or 0) + 1
            max_attempts = int(policy.get('max_failed_attempts', 5))
            updates = {'failed_login_count': count}
            if count >= max_attempts:
                updates['locked_until'] = lock_expiry(
                    minutes=int(policy.get('lockout_minutes', 15)))
                updates['failed_login_count'] = 0  # 锁定生效后重新计数
                self.user_model.update(user['id'], **updates)
                self._audit_log(user['id'], user['username'], 'account_locked',
                                'lockout',
                                f'连续 {count} 次失败，账号锁定 '
                                f'{policy.get("lockout_minutes", 15)} 分钟')
            else:
                self.user_model.update(user['id'], **updates)
        except Exception:
            pass  # 计数失败不阻断登录拒绝主流程

    def _audit_log(self, user_id: int, username: str,
                   action: str, target: str, detail: str):
        """记录审计日志（detail 严禁包含密码/令牌等敏感信息）"""
        try:
            self.db.execute(
                """INSERT INTO um_audit_log(user_id, username, action, target, detail)
                   VALUES(?,?,?,?,?)""",
                (user_id, username, action, target, detail)
            )
        except Exception:
            pass  # 审计日志不应阻塞主流程