# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""账号安全（登录安全与密码管理）的 DDL 与幂等迁移。

仿照 ``modules/access_schema.py`` 的设计：
1. 本模块**刻意零业务依赖**（只用 sqlite3 + core.paths + bcrypt 校验工具），
   可被 ``modules.user_management.models.db_manager`` 在初始化时直接导入，
   不会产生循环引用。
2. 所有 DDL 幂等：CREATE TABLE IF NOT EXISTS + ALTER TABLE 包 try/except，
   重复执行安全（Docker entrypoint 每次启动都会触发），老库升级不丢数据。
3. 迁移语义（与需求「兼容性」一节对齐）：
   - **不覆盖任何已有用户密码**；
   - 存量用户 ``password_changed_at`` 为空时，以迁移时刻作为密码有效期
     起算基线（合理的存量迁移策略：升级后所有账号获得完整的新周期）；
   - 若存量用户密码仍等于内置初始默认密码（admin123 / viewer123 /
     operator123），标记 ``must_change_password=1``，首次登录被强制改密
     ——内置默认密码从此只作为「初始凭证」，永远不会成为长期有效密码。

新增结构
--------
- ``um_user`` 扩展列：password_changed_at / must_change_password /
  failed_login_count / locked_until / last_login_at
- ``um_password_policy``      密码安全策略（单例行 id=1，管理员可改）
- ``um_password_reset_token`` 密码重置令牌（哈希存储、限时、一次性）
- ``um_password_history``     密码历史（防重复使用最近 N 次）
"""

import os
import sqlite3
import sys
from datetime import datetime

from modules.core import paths

RBAC_DB_PATH = str(paths.USER_DB_DIR / 'um_rbac.db')

# 内置初始默认密码（历史兼容清单）：仅用于迁移时「识别仍未改初始密码的账号」，
# 绝不用于写入任何新密码。新部署的初始密码来源见 seed.py / web/auth.py：
# 环境变量 DBCHECK_ADMIN_PASSWORD 优先，未设置时沿用内置初始默认密码并
# 强制首次登录修改。
LEGACY_INITIAL_PASSWORDS = ('admin123', 'viewer123', 'operator123')

# um_user 安全扩展列（列名, 列定义）
USER_SECURITY_COLUMNS = (
    ('password_changed_at', 'DATETIME'),
    ('must_change_password', 'INTEGER NOT NULL DEFAULT 0'),
    ('failed_login_count', 'INTEGER NOT NULL DEFAULT 0'),
    ('locked_until', 'DATETIME'),
    ('last_login_at', 'DATETIME'),
)

# 默认密码安全策略（与需求默认值一致）：
#   最少 12 位、需含大小写与数字（特殊字符可选）、禁弱密码、禁与用户名相同、
#   最近 5 次不可复用、有效期 180 天、提前 15 天提醒、
#   临时密码更短周期（7 天，经强制改密机制实际兜底）、
#   连续失败 5 次锁定 15 分钟。
DEFAULT_POLICY = {
    'min_length': 12,
    'require_upper': 1,
    'require_lower': 1,
    'require_digit': 1,
    'require_special': 0,
    'forbid_username': 1,
    'history_count': 5,
    'expire_days': 180,
    'remind_days': 15,
    'temp_expire_days': 7,
    'max_failed_attempts': 5,
    'lockout_minutes': 15,
}

DDL = """
CREATE TABLE IF NOT EXISTS um_password_policy (
    id                  INTEGER PRIMARY KEY CHECK (id = 1),  -- 单例行
    min_length          INTEGER NOT NULL DEFAULT 12,
    require_upper       INTEGER NOT NULL DEFAULT 1,
    require_lower       INTEGER NOT NULL DEFAULT 1,
    require_digit       INTEGER NOT NULL DEFAULT 1,
    require_special     INTEGER NOT NULL DEFAULT 0,
    forbid_username     INTEGER NOT NULL DEFAULT 1,
    history_count       INTEGER NOT NULL DEFAULT 5,
    expire_days         INTEGER NOT NULL DEFAULT 180,
    remind_days         INTEGER NOT NULL DEFAULT 15,
    temp_expire_days    INTEGER NOT NULL DEFAULT 7,
    max_failed_attempts INTEGER NOT NULL DEFAULT 5,
    lockout_minutes     INTEGER NOT NULL DEFAULT 15,
    updated_at          DATETIME     DEFAULT CURRENT_TIMESTAMP
);

-- 密码重置令牌：只存 SHA-256 哈希（库泄漏也无法反推令牌），一次性 + 限时。
CREATE TABLE IF NOT EXISTS um_password_reset_token (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER      NOT NULL,
    token_hash  VARCHAR(128) NOT NULL UNIQUE,
    kind        VARCHAR(32)  NOT NULL DEFAULT 'reset',  -- reset=邮件/自助重置
    expires_at  DATETIME     NOT NULL,
    used_at     DATETIME,
    created_at  DATETIME     DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES um_user(id) ON DELETE CASCADE
);

-- 密码历史：防止新密码复用最近 N 次旧密码（N 由策略 history_count 控制）。
CREATE TABLE IF NOT EXISTS um_password_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER      NOT NULL,
    password_hash VARCHAR(256) NOT NULL,
    created_at    DATETIME     DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES um_user(id) ON DELETE CASCADE
);
"""

INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_prt_user  ON um_password_reset_token(user_id);
CREATE INDEX IF NOT EXISTS idx_prt_hash  ON um_password_reset_token(token_hash);
CREATE INDEX IF NOT EXISTS idx_ph_user   ON um_password_history(user_id, created_at);
"""


def _db_path(custom: str = None) -> str:
    return custom or RBAC_DB_PATH


def _connect(db_path: str):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _add_column(conn, table: str, column: str, decl: str) -> bool:
    """幂等地为表增加一列。已存在返回 False（不报错）。"""
    try:
        cols = {r['name'] for r in conn.execute(f"PRAGMA table_info({table})")}
    except Exception:
        return False
    if column in cols:
        return False
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        return True
    except Exception:
        return False


def now_str() -> str:
    """统一的时间戳格式（本地时间，秒级，与 SQLite CURRENT_TIMESTAMP 的
    'YYYY-MM-DD HH:MM:SS' 形态兼容，便于 Python 侧 fromisoformat 解析）。"""
    return datetime.now().isoformat(sep=' ', timespec='seconds')


def ensure_schema(db_path: str = None) -> dict:
    """执行幂等 DDL + 策略播种 + 存量用户安全迁移。

    返回::
        {'created_tables': [...], 'added_columns': [...],
         'policy_seeded': bool, 'flagged_users': [...]}
    """
    path = _db_path(db_path)
    conn = _connect(path)
    added_columns = []
    try:
        before = {
            r['name']
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        conn.executescript(DDL)
        conn.executescript(INDEX_DDL)
        created_tables = sorted(
            {'um_password_policy', 'um_password_reset_token',
             'um_password_history'} - before
        )

        # um_user 安全扩展列
        has_um_user = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='um_user'"
        ).fetchone()
        if has_um_user:
            for col, decl in USER_SECURITY_COLUMNS:
                if _add_column(conn, 'um_user', col, decl):
                    added_columns.append(f'um_user.{col}')

        # 策略单例行播种（已存在则保留管理员修改值，绝不覆盖）
        policy_seeded = False
        row = conn.execute(
            "SELECT id FROM um_password_policy WHERE id=1"
        ).fetchone()
        if not row:
            conn.execute(
                """INSERT INTO um_password_policy(
                       id, min_length, require_upper, require_lower,
                       require_digit, require_special, forbid_username,
                       history_count, expire_days, remind_days,
                       temp_expire_days, max_failed_attempts, lockout_minutes)
                   VALUES(1,?,?,?,?,?,?,?,?,?,?,?,?)""",
                tuple([DEFAULT_POLICY[k] for k in (
                    'min_length', 'require_upper', 'require_lower',
                    'require_digit', 'require_special', 'forbid_username',
                    'history_count', 'expire_days', 'remind_days',
                    'temp_expire_days', 'max_failed_attempts',
                    'lockout_minutes')])
            )
            policy_seeded = True

        flagged = _migrate_legacy_users(conn) if has_um_user else []
        conn.commit()
        return {
            'created_tables': created_tables,
            'added_columns': added_columns,
            'policy_seeded': policy_seeded,
            'flagged_users': flagged,
        }
    finally:
        conn.close()


def _migrate_legacy_users(conn) -> list:
    """存量用户迁移（幂等）：

    1. ``password_changed_at`` 为空 → 以当前时刻为有效期起算基线；
    2. 密码仍等于内置初始默认密码 → 标记 ``must_change_password=1``。

    绝不修改密码本身。返回被标记强制改密的用户名列表。
    """
    flagged = []
    try:
        from modules.user_management.utils.password import verify_password
    except Exception:
        # bcrypt 不可用时跳过标记（不阻断启动），列迁移仍已完成
        print("[security_schema][WARN] bcrypt 不可用，跳过默认密码账号标记",
              file=sys.stderr)
        return flagged

    rows = conn.execute(
        "SELECT id, username, password FROM um_user "
        "WHERE password_changed_at IS NULL"
    ).fetchall()
    if not rows:
        return flagged

    ts = now_str()
    for r in rows:
        is_default = False
        stored = r['password'] or ''
        for cand in LEGACY_INITIAL_PASSWORDS:
            try:
                if verify_password(cand, stored):
                    is_default = True
                    break
            except Exception:
                continue
        if is_default:
            conn.execute(
                "UPDATE um_user SET must_change_password=1 WHERE id=?",
                (r['id'],)
            )
            flagged.append(r['username'])
        # 有效期起算基线（无论是否标记，都补齐基线，保证幂等）
        conn.execute(
            "UPDATE um_user SET password_changed_at=? WHERE id=?",
            (ts, r['id'])
        )
    if flagged:
        print(f"[security_schema] 以下账号仍使用内置初始默认密码，已标记首次登录强制改密: "
              f"{', '.join(flagged)}", file=sys.stderr)
    return flagged