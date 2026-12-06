# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
DBCheck 用户管理模块 - 数据库管理器
提供统一的 SQLite 数据库访问接口，专用于 RBAC 相关表
"""

import os
import sys
import sqlite3
from threading import Lock

from modules.core import paths


class DBManager:
    """RBAC 数据库管理器（单例模式）"""

    _instance = None
    _lock = Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        # DB 统一收口到 data/user_db（与 core.paths.USER_DB_DIR 对齐）
        self._db_dir = str(paths.USER_DB_DIR)
        os.makedirs(self._db_dir, exist_ok=True)
        self._db_path = os.path.join(self._db_dir, 'um_rbac.db')
        self._init_schema()

    def _init_schema(self):
        """初始化数据库表结构"""
        schema_path = str(paths.PROJECT_ROOT / 'db' / 'user_management_schema.sql')
        if os.path.exists(schema_path):
            self.execute_sql_file(schema_path)
        # 老库升级：schema.sql 用的是 CREATE TABLE IF NOT EXISTS，已存在的表
        # 不会被补列。多租户（阶段 0）的租户/部门/归属表与 um_user 归属列
        # 必须由幂等迁移补齐，否则升级后 access 层会因缺列直接失效。
        try:
            from modules.access_schema import ensure_schema
            ensure_schema(self._db_path)
        except Exception as e:  # 迁移失败不阻断启动，但必须显式告警
            print(f"[DBManager][WARN] 多租户 schema 迁移失败: {e}",
                  file=sys.stderr)
        # 账号安全（登录安全与密码管理优化）：um_user 安全列、密码策略/
        # 重置令牌/密码历史/登录限流表，以及存量账号的强制改密标记迁移。
        # 幂等可重复执行；迁移在单一事务内原子进行（失败自动 ROLLBACK，不留
        # 半迁移状态），且迁移前对老库做快照备份。若仍失败则进入「降级模式」：
        # 不阻断启动，模型层靠 get_columns/PRAGMA 列探测优雅跳过安全列，
        # 保证登录与用户列表在老库/迁移失败时仍可正常使用（不再 500）。
        try:
            from modules.user_management.security_schema import ensure_schema as ensure_security_schema
            ensure_security_schema(self._db_path)
        except Exception as e:
            print(f"[DBManager][WARN] 账号安全 schema 迁移失败，进入降级模式"
                  f"（安全列暂不可用，登录/用户列表将走列探测兼容路径）: {e}",
                  file=sys.stderr)

    def _get_conn(self) -> sqlite3.Connection:
        """获取数据库连接"""
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def execute_sql_file(self, filepath: str):
        """执行 SQL 文件"""
        with open(filepath, 'r', encoding='utf-8') as f:
            sql = f.read()
        conn = self._get_conn()
        try:
            conn.executescript(sql)
            conn.commit()
        finally:
            conn.close()

    def execute(self, sql: str, params=None):
        """执行写操作（INSERT/UPDATE/DELETE）"""
        conn = self._get_conn()
        try:
            if params:
                conn.execute(sql, params)
            else:
                conn.execute(sql)
            conn.commit()
        finally:
            conn.close()

    def execute_dml(self, sql: str, params=None) -> int:
        """执行写操作并返回受影响行数（rowcount）。

        与 ``execute``（返回 None）不同，本方法用于需要「检测写入是否真正
        生效」的场景——典型如密码重置令牌的原子消费：
        ``UPDATE ... WHERE token=? AND used_at IS NULL AND expires_at > ?``
        的 rowcount==1 即代表「本次调用成功抢占该令牌」，rowcount==0 代表
        令牌已被并发请求消费或已过期，从而避免 SELECT-then-UPDATE 竞态。
        """
        conn = self._get_conn()
        try:
            cursor = conn.execute(sql, params) if params else conn.execute(sql)
            conn.commit()
            return cursor.rowcount
        finally:
            conn.close()

    def get_columns(self, table: str) -> set:
        """返回指定表的列名集合（基于 PRAGMA table_info）。

        表不存在或查询异常时返回空集合。模型层用它探测账号安全新增列是否
        存在，从而在「老库 / 迁移失败降级」时优雅跳过这些列，避免无条件
        SELECT/UPDATE 新列导致 500（与 modules/web/auth.py 的列探测模式一致）。
        """
        try:
            conn = self._get_conn()
            try:
                rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
                return {r['name'] for r in rows}
            finally:
                conn.close()
        except Exception:
            return set()

    def query_one(self, sql: str, params=None) -> dict:
        """查询单行，返回 dict 或 None"""
        conn = self._get_conn()
        try:
            cursor = conn.execute(sql, params) if params else conn.execute(sql)
            row = cursor.fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def query_all(self, sql: str, params=None) -> list:
        """查询多行，返回 list[dict]"""
        conn = self._get_conn()
        try:
            cursor = conn.execute(sql, params) if params else conn.execute(sql)
            return [dict(row) for row in cursor.fetchall()]
        finally:
            conn.close()

    def execute_many(self, sql: str, params_list: list):
        """批量执行写操作"""
        conn = self._get_conn()
        try:
            conn.executemany(sql, params_list)
            conn.commit()
        finally:
            conn.close()

    def get_db_path(self) -> str:
        return self._db_path
