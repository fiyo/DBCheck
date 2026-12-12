# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
用户服务 - 用户管理业务逻辑

账号安全增强（登录安全与密码管理优化）：
- 所有改密路径（用户自助 / 管理员重置 / 本地恢复）统一经过
  ``security_policy.check_strength`` 后端校验；
- 改密成功后同步维护 ``password_changed_at`` / ``must_change_password`` /
  ``failed_login_count`` / ``locked_until``；
- 旧密码哈希入 ``um_password_history``，防止最近 N 次历史复用。

错误约定：安全类校验失败统一 ``raise ValueError(<机器码>)``，
由路由层映射为多语言文案；机器码包括：
USER_NOT_FOUND / OLD_PASSWORD_INCORRECT / NEW_SAME_AS_OLD /
SAME_AS_CURRENT / EMPTY_PASSWORD / GENERATE_CONFLICT /
以及 check_strength 的 TOO_SHORT / NEED_UPPER / NEED_LOWER /
NEED_DIGIT / NEED_SPECIAL / WEAK_PASSWORD / SAME_AS_USERNAME /
RECENT_HISTORY（多码以逗号拼接）。
"""

from modules.user_management.models.db_manager import DBManager
from modules.user_management.models.user import UserModel
from modules.user_management.security_schema import now_str
from modules.user_management.utils.password import hash_password, verify_password
from modules.user_management.utils.security_policy import (
    check_strength,
    generate_strong_password,
    get_history_hashes,
    get_policy,
    record_password_history,
)


class UserService:
    """用户管理服务"""

    def __init__(self):
        self.user_model = UserModel()
        # 修复：count_users_by_role / 路由层（user_routes.assign_roles）
        # 直接引用 service.db，此前未定义导致 AttributeError。
        self.db = DBManager()

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------

    def _check_new_password(self, user: dict, new_password: str,
                            history_limit: int = None):
        """后端强度校验。失败 raise ValueError(逗号拼接的错误码)。"""
        policy = get_policy(self.db)
        limit = history_limit or int(policy.get('history_count', 5))
        hashes = get_history_hashes(self.db, user['id'], limit)
        codes = check_strength(new_password, user.get('username', ''),
                               policy, hashes)
        if codes:
            raise ValueError(','.join(codes))

    def _set_password_fields(self, user_id: int, new_hash: str,
                             must_change: bool, old_hash: str = None):
        """改密落库 + 安全字段维护 + 历史哈希记录（旧哈希与新哈希都入历史）。"""
        updates = {
            'password': new_hash,
            'password_changed_at': now_str(),
            'must_change_password': 1 if must_change else 0,
            'failed_login_count': 0,
            'locked_until': None,
        }
        self.user_model.update(user_id, **updates)
        if old_hash:
            record_password_history(self.db, user_id, old_hash,
                                    int(get_policy(self.db).get('history_count', 5)))
        record_password_history(self.db, user_id, new_hash,
                                int(get_policy(self.db).get('history_count', 5)))

    # ------------------------------------------------------------------
    # 用户 CRUD
    # ------------------------------------------------------------------

    def list_users(self, page: int = 1, size: int = 20,
                   status: int = None) -> dict:
        return self.user_model.list_users(page, size, status)

    def create_user(self, username: str, password: str,
                    nickname: str = '', email: str = '') -> int:
        """创建新用户。

        管理员创建的账号同样携带「初始凭证」：新密码须过策略校验，
        且置 ``must_change_password=1``，首次登录强制修改。
        """
        # 检查用户名是否已存在
        existing = self.user_model.get_by_username(username)
        if existing:
            raise ValueError(f"用户名 '{username}' 已存在")

        # 后端策略校验（含弱密码黑名单/与用户名相同/长度）
        policy = get_policy(self.db)
        codes = check_strength(password, username, policy, [])
        if codes:
            raise ValueError(','.join(codes))

        password_hash = hash_password(password)
        user_id = self.user_model.create(
            username, password_hash, nickname, email
        )
        if user_id:
            self.user_model.update(
                user_id,
                password_changed_at=now_str(),
                must_change_password=1,
            )
        return user_id

    def get_user(self, user_id: int) -> dict:
        user = self.user_model.get_by_id(user_id)
        if user:
            user['roles'] = self.user_model.get_roles(user_id)
        return user

    def update_user(self, user_id: int, **kwargs) -> bool:
        """更新用户信息。

        携带 ``password`` 时走管理员改密通道：后端策略校验、旧密码入历史、
        刷新 password_changed_at、置 must_change_password=1（管理员重置
        的密码属于初始凭证，首次登录须修改）。
        """
        if 'password' in kwargs:
            user = self.user_model.get_by_id(user_id)
            if not user:
                raise ValueError('USER_NOT_FOUND')
            new_password = kwargs.pop('password')
            if not new_password:
                raise ValueError('EMPTY_PASSWORD')
            if verify_password(new_password, user.get('password') or ''):
                raise ValueError('SAME_AS_CURRENT')
            self._check_new_password(user, new_password)
            new_hash = hash_password(new_password)
            self._set_password_fields(user_id, new_hash, must_change=True,
                                      old_hash=user.get('password'))
            return True
        return self.user_model.update(user_id, **kwargs)

    def delete_user(self, user_id: int) -> bool:
        return self.user_model.delete(user_id)

    # ------------------------------------------------------------------
    # 账号安全：自助改密 / 管理员重置 / 解锁
    # ------------------------------------------------------------------

    def change_own_password(self, user_id: int, old_password: str,
                            new_password: str) -> bool:
        """用户自助修改密码（登录态内）。

        验证当前密码 → 新旧不同 → 策略+历史校验 → 落库并清除强制改密、
        失败计数与锁定状态。成功返回 True。
        """
        user = self.user_model.get_by_id(user_id)
        if not user:
            raise ValueError('USER_NOT_FOUND')
        if not verify_password(old_password or '', user.get('password') or ''):
            raise ValueError('OLD_PASSWORD_INCORRECT')
        if old_password == new_password:
            raise ValueError('NEW_SAME_AS_OLD')
        if not new_password:
            raise ValueError('EMPTY_PASSWORD')
        self._check_new_password(user, new_password)
        new_hash = hash_password(new_password)
        self._set_password_fields(user_id, new_hash, must_change=False,
                                  old_hash=user.get('password'))
        return True

    def admin_reset_password(self, user_id: int, new_password: str = None,
                             generate: bool = False) -> dict:
        """管理员重置指定用户密码。

        - ``generate=True``：生成随机强密码（一次性展示给管理员）；
        - 否则使用 ``new_password``（须过后端策略校验）。
        重置后一律 ``must_change_password=1`` 并解锁，返回::
            {'temp_password': str|None, 'must_change_password': True}
        """
        user = self.user_model.get_by_id(user_id)
        if not user:
            raise ValueError('USER_NOT_FOUND')
        temp_password = None
        if generate:
            new_password = generate_strong_password()
            temp_password = new_password
        else:
            if not new_password:
                raise ValueError('EMPTY_PASSWORD')
            if verify_password(new_password, user.get('password') or ''):
                raise ValueError('SAME_AS_CURRENT')
            self._check_new_password(user, new_password)
        new_hash = hash_password(new_password)
        self._set_password_fields(user_id, new_hash, must_change=True,
                                  old_hash=user.get('password'))
        return {'temp_password': temp_password, 'must_change_password': True}

    def reset_password_without_old(self, user_id: int, new_password: str,
                                   must_change: bool = False) -> bool:
        """免旧密码重置（邮件令牌自助重置 / 本地恢复 CLI 专用）。

        调用方须自行保证授权来源可信（有效一次性令牌 / OS 权限保护下的
        本地 CLI）。仍执行完整策略与历史校验。
        """
        user = self.user_model.get_by_id(user_id)
        if not user:
            raise ValueError('USER_NOT_FOUND')
        if not new_password:
            raise ValueError('EMPTY_PASSWORD')
        self._check_new_password(user, new_password)
        new_hash = hash_password(new_password)
        self._set_password_fields(user_id, new_hash, must_change=must_change,
                                  old_hash=user.get('password'))
        return True

    def check_new_password(self, user_id: int, new_password: str) -> None:
        """只做新密码策略校验，不落库、不消费任何资源。

        供「忘记密码」重置路由在原子消费令牌**之前**调用：弱密码在烧掉
        令牌前即被拒绝（P1 修复的校验顺序要求）。校验逻辑与
        ``reset_password_without_old`` 内部完全一致（复用 _check_new_password）。
        """
        user = self.user_model.get_by_id(user_id)
        if not user:
            raise ValueError('USER_NOT_FOUND')
        if not new_password:
            raise ValueError('EMPTY_PASSWORD')
        self._check_new_password(user, new_password)

    def unlock_user(self, user_id: int) -> bool:
        """管理员解锁账号：清失败计数与锁定截止。"""
        user = self.user_model.get_by_id(user_id)
        if not user:
            raise ValueError('USER_NOT_FOUND')
        self.user_model.update(user_id, failed_login_count=0, locked_until=None)
        return True

    # ------------------------------------------------------------------
    # 角色 / 资产 / 模块绑定
    # ------------------------------------------------------------------

    def assign_roles(self, user_id: int, role_ids: list):
        self.user_model.assign_roles(user_id, role_ids)

    def bind_assets(self, user_id: int, asset_ids: list):
        self.user_model.bind_assets(user_id, asset_ids)

    def bind_modules(self, user_id: int, modules: list):
        self.user_model.bind_modules(user_id, modules)

    def get_user_roles(self, user_id: int) -> list:
        return self.user_model.get_roles(user_id)

    def get_user_by_username(self, username: str) -> dict:
        return self.user_model.get_by_username(username)

    def count_users_by_role(self, role_code: str) -> int:
        """统计拥有指定角色的用户数量"""
        sql = """
            SELECT COUNT(DISTINCT ur.user_id) as cnt
            FROM um_user_role ur
            JOIN um_role r ON ur.role_id = r.id
            WHERE r.role_code = ?
        """
        row = self.db.query_one(sql, (role_code,))
        return row['cnt'] if row else 0