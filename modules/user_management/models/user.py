# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
用户模型 - 用户 CRUD 操作
"""

from modules.user_management.models.db_manager import DBManager

# 账号安全扩展列（与 security_schema.USER_SECURITY_COLUMNS 对齐）及其「列缺失
# 降级」时的字面默认值表达式。P0 修复：老库 / 迁移失败时这些列可能不存在，
# 模型层用 PRAGMA 探测列存在性——SELECT 时缺列补默认值（保证返回结构完整、
# 前端不拿到 undefined），UPDATE 时缺列跳过写入（避免对不存在的列 UPDATE 报错）。
_SECURITY_COLUMNS_DEFAULTS = (
    ('password_changed_at', 'NULL'),
    ('must_change_password', '0'),
    ('failed_login_count', '0'),
    ('locked_until', 'NULL'),
    ('last_login_at', 'NULL'),
)
_SECURITY_COLUMN_NAMES = frozenset(c for c, _ in _SECURITY_COLUMNS_DEFAULTS)


class UserModel:
    """用户数据访问层"""

    def __init__(self):
        self.db = DBManager()

    def create(self, username: str, password_hash: str,
               nickname: str = '', email: str = '') -> int:
        """创建用户，返回 user_id"""
        sql = """INSERT INTO um_user(username, password, nickname, email)
                 VALUES(?, ?, ?, ?)"""
        self.db.execute(sql, (username, password_hash, nickname, email))
        row = self.db.query_one(
            "SELECT id FROM um_user WHERE username=?", (username,)
        )
        return row['id'] if row else 0

    def get_by_id(self, user_id: int) -> dict:
        """根据 ID 获取用户"""
        return self.db.query_one(
            "SELECT * FROM um_user WHERE id=?", (user_id,)
        )

    def get_by_username(self, username: str) -> dict:
        """根据用户名获取用户"""
        return self.db.query_one(
            "SELECT * FROM um_user WHERE username=?", (username,)
        )

    def list_users(self, page: int = 1, size: int = 20,
                   status: int = None) -> dict:
        """分页获取用户列表"""
        where = ""
        params = []
        if status is not None:
            where = "WHERE status = ?"
            params.append(status)

        count_sql = f"SELECT COUNT(*) as total FROM um_user {where}"
        total = self.db.query_one(count_sql, params)['total']

        offset = (page - 1) * size
        # 安全状态字段（账号安全功能）：密码修改时间/强制改密/失败计数/
        # 锁定截止/最近登录。P0 修复：用 PRAGMA 探测列存在性——正常库直接
        # SELECT 真实列；老库/迁移失败降级时缺列补字面默认值，保证返回结构
        # 完整（前端不拿到 undefined），且绝不因 SELECT 不存在的列而 500。
        cols = self.db.get_columns('um_user')
        sec_selects = [
            col if (col in cols or not cols)
            else f"{default_sql} AS {col}"
            for col, default_sql in _SECURITY_COLUMNS_DEFAULTS
        ]
        sec_sql = ', '.join(sec_selects)
        data_sql = f"""SELECT id, username, nickname, email, status,
                              created_at, updated_at,
                              {sec_sql}
                       FROM um_user {where}
                       ORDER BY id DESC LIMIT ? OFFSET ?"""
        rows = self.db.query_all(data_sql, params + [size, offset])

        return {
            'total': total,
            'page': page,
            'size': size,
            'items': rows
        }

    def update(self, user_id: int, **kwargs) -> bool:
        """更新用户信息"""
        allowed = ['nickname', 'email', 'status', 'password',
                   # 账号安全字段（服务层控制写入时机，模型层只负责放行）
                   'password_changed_at', 'must_change_password',
                   'failed_login_count', 'locked_until', 'last_login_at']
        # P0 修复：探测安全列存在性。降级模式（老库/迁移失败缺列）下过滤掉
        # 对缺失列的写入，避免 UPDATE 不存在的列报错；基础字段
        # （nickname/email/status/password）不受影响。cols 为空（探测失败/
        # 表不存在）时不过滤，保持尽力写入。
        cols = self.db.get_columns('um_user')
        updates = {}
        for k in allowed:
            if k not in kwargs:
                continue
            if k in _SECURITY_COLUMN_NAMES and cols and k not in cols:
                continue
            updates[k] = kwargs[k]

        if not updates:
            return False

        set_clause = ', '.join(
            [f"{k}=?" for k in updates.keys()]
        )
        set_clause += ", updated_at=CURRENT_TIMESTAMP"
        values = list(updates.values()) + [user_id]

        self.db.execute(
            f"UPDATE um_user SET {set_clause} WHERE id=?",
            values
        )
        return True

    def delete(self, user_id: int) -> bool:
        """删除用户"""
        self.db.execute("DELETE FROM um_user WHERE id=?", (user_id,))
        return True

    def get_roles(self, user_id: int) -> list:
        """获取用户的角色列表"""
        return self.db.query_all("""
            SELECT r.id, r.role_code, r.role_name, r.description
            FROM um_user_role ur
            JOIN um_role r ON ur.role_id = r.id
            WHERE ur.user_id = ? AND r.status = 1
        """, (user_id,))

    def assign_roles(self, user_id: int, role_ids: list):
        """为用户分配角色（先删后增）"""
        self.db.execute(
            "DELETE FROM um_user_role WHERE user_id=?", (user_id,)
        )
        if role_ids:
            self.db.execute_many(
                "INSERT OR IGNORE INTO um_user_role(user_id, role_id) VALUES(?,?)",
                [(user_id, rid) for rid in role_ids]
            )

    def bind_assets(self, user_id: int, asset_ids: list):
        """为用户绑定数据库资产（先删后增）"""
        self.db.execute(
            "DELETE FROM um_user_asset_bind WHERE user_id=?", (user_id,)
        )
        if asset_ids:
            self.db.execute_many(
                "INSERT OR IGNORE INTO um_user_asset_bind(user_id, asset_id) VALUES(?,?)",
                [(user_id, aid) for aid in asset_ids]
            )

    def bind_modules(self, user_id: int, modules: list):
        """为用户绑定模块权限（先删后增）
        modules: [{"menu_id": 1, "perm_id": 2}, ...]
        """
        self.db.execute(
            "DELETE FROM um_user_module_bind WHERE user_id=?", (user_id,)
        )
        if modules:
            self.db.execute_many(
                "INSERT OR IGNORE INTO um_user_module_bind(user_id, menu_id, perm_id) VALUES(?,?,?)",
                [(user_id, m['menu_id'], m['perm_id']) for m in modules]
            )
