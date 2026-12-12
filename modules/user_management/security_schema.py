# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""账号安全（登录安全与密码管理）的 DDL 与幂等迁移。

仿照 ``modules/access_schema.py`` 的设计：
1. 本模块**刻意零业务依赖**（只用 sqlite3 + core.paths + bcrypt 校验工具），
   可被 ``modules.user_management.models.db_manager`` 在初始化时直接导入，
   不会产生循环引用。
2. 所有 DDL 幂等（CREATE TABLE IF NOT EXISTS），重复执行安全（Docker
   entrypoint 每次启动都会触发），老库升级不丢数据。
3. **原子性（P0 修复）**：迁移在单一显式事务（BEGIN IMMEDIATE / COMMIT /
   ROLLBACK）内进行，DDL 逐条执行而非 ``executescript``（后者会隐式 COMMIT
   导致 DDL 与后续 ALTER 不在同一事务）。任一语句失败即整体 ROLLBACK，
   **绝不留下半迁移状态**。``_add_column`` 不再吞掉 ALTER 异常——失败向
   上抛出由事务回滚，调用方（db_manager）据此进入降级模式。
4. **备份（P0 修复）**：检测到需要结构变更（缺表/缺列）时，迁移前用
   ``sqlite3.Connection.backup()`` 对老库做一致性快照，作为事务回滚之外
   的额外保险；仅在确有变更时备份，避免每次启动累积备份文件。
5. 迁移语义（与需求「兼容性」一节对齐）：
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
- ``um_login_guard``          IP 维度登录失败限流（防「错误密码锁定他人
  账号」的 DoS；与 um_user 的账号维度 failed_login_count 构成双重维度）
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

-- 登录失败限流（IP 维度）：防止攻击者用任意用户的错误密码把其账号锁死
-- （账号锁定 DoS）。与 um_user.failed_login_count（账号维度）互补：
-- 同一 IP 在时间窗内失败次数超阈值 → 临时封锁该 IP 的后续登录尝试。
CREATE TABLE IF NOT EXISTS um_login_guard (
    ip            VARCHAR(64)  PRIMARY KEY,          -- 客户端 IP（或 X-Forwarded-For 首段）
    fail_count    INTEGER      NOT NULL DEFAULT 0,   -- 当前时间窗内累计失败次数
    window_start  DATETIME     NOT NULL,             -- 当前计数窗口起点
    blocked_until DATETIME,                          -- 封锁截止（NULL=未封锁）
    updated_at    DATETIME     DEFAULT CURRENT_TIMESTAMP
);
"""

INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_prt_user  ON um_password_reset_token(user_id);
CREATE INDEX IF NOT EXISTS idx_prt_hash  ON um_password_reset_token(token_hash);
CREATE INDEX IF NOT EXISTS idx_ph_user   ON um_password_history(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_lg_blocked ON um_login_guard(blocked_until);
"""


def _db_path(custom: str = None) -> str:
    return custom or RBAC_DB_PATH


def _connect(db_path: str, isolation_level: str = ""):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    # isolation_level=None → 自动提交模式（无隐式事务），配合 ensure_schema 内
    # 的显式 BEGIN IMMEDIATE / COMMIT / ROLLBACK 实现完全手动的事务控制；默认
    # "" 模式下 sqlite3 会在 DML 前自动发 BEGIN，与显式事务控制冲突并破坏原子性。
    conn = sqlite3.connect(db_path, isolation_level=isolation_level)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _split_on_semicolons(sql: str):
    """按「单引号外」的分号切分 SQL 脚本（处理 '' 转义）。

    仅用于本模块内部的 DDL/INDEX 脚本切分（无动态用户输入），但实现为引号
    感知以防未来字符串字面量里出现分号。
    """
    parts = []
    buf = []
    in_str = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            if in_str and i + 1 < n and sql[i + 1] == "'":
                buf.append("''")  # '' 转义 → 两个都保留
                i += 2
                continue
            in_str = not in_str
            buf.append(ch)
        elif ch == ';' and not in_str:
            parts.append(''.join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    parts.append(''.join(buf))
    return parts


def _iter_statements(sql: str):
    """从脚本中逐条产出可执行 SQL（跳过空片段与纯注释片段）。

    替代 ``executescript``：executescript 执行前会隐式 COMMIT 当前事务，导致
    「DDL 与后续 ALTER」不在同一事务，破坏迁移原子性（P0 修复要点之一）。
    """
    for chunk in _split_on_semicolons(sql):
        chunk = chunk.strip()
        if not chunk:
            continue
        # 跳过纯注释片段（片段内所有非空行都以 -- 开头）
        if all(
            line.strip().startswith('--')
            for line in chunk.splitlines() if line.strip()
        ):
            continue
        yield chunk


def _detect_structural_change(conn) -> bool:
    """探测本库是否需要结构迁移（缺表/缺列）。

    需要返回 True；用于决定迁移前是否做备份快照（避免每次启动都累积无谓
    的备份文件）。只读检查，不修改任何数据。
    """
    tables = {
        r['name'] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")
    }
    required_tables = {
        'um_password_policy', 'um_password_reset_token',
        'um_password_history', 'um_login_guard',
    }
    if not required_tables.issubset(tables):
        return True
    if 'um_user' not in tables:
        # um_user 尚未创建（由更早的 schema.sql 负责），安全列无从谈起
        return False
    um_cols = {r['name'] for r in conn.execute("PRAGMA table_info(um_user)")}
    required_cols = {c for c, _ in USER_SECURITY_COLUMNS}
    return not required_cols.issubset(um_cols)


def _backup_before_migrate(db_path: str) -> str:
    """迁移前对已有库做一致性快照备份（sqlite3 backup，WAL 安全）。

    返回备份文件路径；库不存在或备份失败时返回空串（备份失败不阻断迁移，
    仅告警——事务 ROLLBACK 才是原子性的主保证，备份是额外保险）。
    """
    if not os.path.exists(db_path):
        return ''
    try:
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_path = f"{db_path}.pre_security_migrate_{stamp}.bak"
        src = sqlite3.connect(db_path)
        try:
            dst = sqlite3.connect(backup_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        print(f"[security_schema] 迁移前备份已创建: {backup_path}",
              file=sys.stderr)
        return backup_path
    except Exception as e:
        print(f"[security_schema][WARN] 迁移前备份失败（继续迁移，依赖事务 "
              f"ROLLBACK 保证原子性）: {e}", file=sys.stderr)
        return ''


def _add_column(conn, table: str, column: str, decl: str) -> bool:
    """幂等地为表增加一列。已存在返回 False（不报错）。

    P0 修复：不再吞掉 ALTER 异常。失败时向上抛出，由 ensure_schema 的事务
    整体回滚（旧实现捕获异常返回 False，调用方继续放行，但下游无条件 SELECT
    新列会直接 500）。PRAGMA table_info 对不存在的表返回空结果而不报错，故
    此处也无需 try/except。
    """
    cols = {r['name'] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column in cols:
        return False
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    return True


def now_str() -> str:
    """统一的时间戳格式（本地时间，秒级，与 SQLite CURRENT_TIMESTAMP 的
    'YYYY-MM-DD HH:MM:SS' 形态兼容，便于 Python 侧 fromisoformat 解析）。"""
    return datetime.now().isoformat(sep=' ', timespec='seconds')


def ensure_schema(db_path: str = None) -> dict:
    """执行幂等 DDL + 策略播种 + 存量用户安全迁移（单一事务，原子）。

    P0 修复要点：
    - 迁移在单一 ``BEGIN IMMEDIATE`` / ``COMMIT`` / ``ROLLBACK`` 事务内进行，
      任一语句失败即整体回滚，**绝不留半迁移状态**；
    - DDL 逐条执行（``_iter_statements``）而非 ``executescript``（后者隐式
      COMMIT，会破坏原子性）；
    - 检测到结构变更时迁移前做快照备份（``_backup_before_migrate``）。

    返回::
        {'created_tables': [...], 'added_columns': [...],
         'policy_seeded': bool, 'flagged_users': [...], 'backup': str}
    """
    path = _db_path(db_path)
    # isolation_level=None → 手动事务控制（无隐式事务）
    conn = _connect(path, isolation_level=None)
    added_columns = []
    try:
        # 探测是否需要结构变更 → 决定是否备份（避免每次启动累积备份文件）
        backup_path = ''
        if _detect_structural_change(conn):
            backup_path = _backup_before_migrate(path)

        conn.execute("BEGIN IMMEDIATE")
        try:
            before = {
                r['name']
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            # 逐条执行 DDL / INDEX（替代 executescript，避免隐式 COMMIT）
            for stmt in _iter_statements(DDL):
                conn.execute(stmt)
            for stmt in _iter_statements(INDEX_DDL):
                conn.execute(stmt)
            created_tables = sorted(
                {'um_password_policy', 'um_password_reset_token',
                 'um_password_history', 'um_login_guard'} - before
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
            conn.execute("COMMIT")
            return {
                'created_tables': created_tables,
                'added_columns': added_columns,
                'policy_seeded': policy_seeded,
                'flagged_users': flagged,
                'backup': backup_path,
            }
        except Exception:
            # 任一失败 → 整体回滚，绝不留半迁移状态；再向上抛出，由调用方
            # （db_manager）进入降级模式（列探测兼容）。
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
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