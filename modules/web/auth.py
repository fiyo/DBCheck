# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
DBCheck 用户认证模块 (v2.6.3)

- 验证 RBAC 用户 (rbac.db / um_user 表)
- 密码使用 bcrypt 验证
- Flask session 管理 (保持原逻辑)
- 预留多租户扩展（role 字段）
"""

from modules.core.paths import PROJECT_ROOT
import os
import secrets
import sqlite3
from datetime import datetime
from functools import wraps
from flask import session, request, jsonify, redirect

# RBAC 数据库路径（统一收口到 data/user_db）
from modules.core import paths

UM_RBAC_DB_PATH = str(paths.USER_DB_DIR / 'um_rbac.db')
USERS_DB_PATH   = str(paths.USER_DB_DIR / 'users.db')
os.makedirs(os.path.dirname(UM_RBAC_DB_PATH), exist_ok=True)


def _get_um_rbac_db():
    """连接 RBAC 数据库 (um_rbac.db，与 DBManager 一致)"""
    conn = sqlite3.connect(UM_RBAC_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _get_users_db():
    """连接原用户数据库 (users.db) — 仅用于迁移检查"""
    conn = sqlite3.connect(USERS_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _verify_password(stored_hash, plain_password):
    """验证密码 (bcrypt)，兼容 bcrypt 4/5 与异常降级"""
    try:
        from modules.user_management.utils.password import verify_password
        return verify_password(plain_password, stored_hash)
    except Exception:
        return False


def _verify_password_old(stored_hash, plain_password):
    """验证原系统密码 (SHA-256 + salt)"""
    try:
        salt, h = stored_hash.split('$', 1)
        import hashlib
        check = hashlib.sha256((salt + plain_password).encode('utf-8')).hexdigest()
        return check == h
    except Exception:
        return False


def _generate_token(user_id, username, roles=None):
    """生成 JWT Token (兼容 RBAC 管理页)"""
    try:
        import jwt
        import time
        SECRET_KEY = os.environ.get(
            'JWT_SECRET',
            'dbcheck-rbac-dev-secret-change-in-production'
        )
        payload = {
            'user_id': user_id,
            'username': username,
            'roles': roles or [],
            'exp': int(time.time()) + 86400,  # 24小时
            'iat': int(time.time())
        }
        return jwt.encode(payload, SECRET_KEY, algorithm='HS256')
    except Exception:
        return ''
def init_default_user():
    """初始化默认管理员用户 (RBAC 兼容)
    - 如果 um_user 表不存在，先执行 schema.sql 初始化
    - 如果已有用户，跳过
    - 创建默认管理员 admin/admin123
    """
    # 确保数据库和表存在
    schema_path = os.path.join(
        str(PROJECT_ROOT),
        'db', 'user_management_schema.sql'
    )
    conn = _get_um_rbac_db()
    try:
        # 检查 um_user 表是否存在
        table_exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='um_user'"
        ).fetchone()
        if not table_exists and os.path.exists(schema_path):
            with open(schema_path, 'r', encoding='utf-8') as f:
                conn.executescript(f.read())
            conn.commit()
            print("  [OK] RBAC 数据表已初始化")

        # 账号安全：确保 um_user 安全扩展列与策略表就位（幂等，可重复执行）。
        # 本函数先于 RBAC 模块（DBManager）运行，此处显式迁移保证后续
        # 建管理员时安全列可用；失败仅告警不阻断（缺列时下方退化为普通 INSERT）。
        try:
            from modules.user_management.security_schema import ensure_schema, now_str
            ensure_schema(UM_RBAC_DB_PATH)
        except Exception as e:
            now_str = None
            print(f"  [WARN] 账号安全 schema 初始化失败: {e}")

        # 检查是否已有用户
        existing = conn.execute('SELECT id FROM um_user WHERE username=?', ('admin',)).fetchone()
        if not existing:
            # 创建默认管理员
            # 初始密码来源：DBCHECK_ADMIN_PASSWORD 环境变量优先（部署时自定义），
            # 未设置回落内置初始默认密码；两者都只作为「初始凭证」——新建时置
            # must_change_password=1，首次登录强制修改。密码明文不打印。
            from modules.user_management.utils.password import hash_password
            env_pw = os.environ.get('DBCHECK_ADMIN_PASSWORD', '').strip()
            init_pw = env_pw if env_pw else 'admin123'
            pw_source = 'DBCHECK_ADMIN_PASSWORD 环境变量' if env_pw else '内置初始默认密码'
            password_hash = hash_password(init_pw)
            now = datetime.now().isoformat()
            sec_cols = {r['name'] for r in conn.execute('PRAGMA table_info(um_user)')}
            if 'must_change_password' in sec_cols and 'password_changed_at' in sec_cols:
                changed_at = now_str() if now_str else now
                conn.execute(
                    """INSERT INTO um_user(username, password, nickname, email, status,
                                           created_at, updated_at, must_change_password, password_changed_at)
                       VALUES(?,?,?,?,?,?,?,1,?)""",
                    ('admin', password_hash, '管理员', '', 1, now, now, changed_at)
                )
            else:
                conn.execute(
                    """INSERT INTO um_user(username, password, nickname, email, status, created_at, updated_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    ('admin', password_hash, '管理员', '', 1, now, now)
                )
            admin_user_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
            print(f"  [OK] RBAC 默认管理员已创建: admin（初始密码来源: {pw_source}；首次登录强制改密）")
        else:
            admin_user_id = existing['id']
            print("  [OK] RBAC 用户已存在，检查角色分配...")

        # 确保 admin 角色存在并分配给 admin 用户
        conn.execute(
            "INSERT OR IGNORE INTO um_role(role_name, role_code, description) VALUES('管理员', 'admin', '系统管理员，拥有所有权限')"
        )
        admin_role = conn.execute("SELECT id FROM um_role WHERE role_code='admin'").fetchone()
        if admin_role:
            existing_role = conn.execute(
                'SELECT 1 FROM um_user_role WHERE user_id=? AND role_id=?',
                (admin_user_id, admin_role['id'])
            ).fetchone()
            if not existing_role:
                conn.execute(
                    "INSERT INTO um_user_role(user_id, role_id) VALUES(?,?)",
                    (admin_user_id, admin_role['id'])
                )
                print("  [OK] 已为 admin 用户分配 admin 角色")
        # 菜单数据统一由 user_management/seed.py 的 sync_menus() 管理，此处不再插入；此处仅提交用户/角色变更
        conn.commit()
    except Exception as e:
        print(f"  [WARN] RBAC 用户初始化失败: {e}")
    finally:
        conn.close()


# ── 认证装饰器 ───────────────────────────────────────────

def login_required(f):
    """强制登录"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get('user_id'):
            return jsonify({'ok': False, 'error': '未登录', 'error_code': 'NOT_LOGGED_IN'}), 401
        return f(*args, **kwargs)
    return wrapper


def _is_admin_session() -> bool:
    """判断当前会话是否为管理员（兼容项目历史上的两套会话口径）。

    - 旧登录页 ``/api/auth/login`` 只写 ``session['role']``（单个角色码）；
    - 现行登录页 ``/um/login`` → ``/api/um/auth/login`` 写的是
      ``session['user_roles']`` / ``session['is_admin']``，全站管理接口
      （app.py、utils/auth_decorator.py）以后者为口径。
    本装饰器此前只认 ``role``，导致用 admin 从现行登录页登录后仍被判为非管理员，
    订阅设定页所有写操作返回 403「需要管理员权限」。

    现在以 RBAC 库的实时角色为准（角色变更/回收即时生效），
    查库异常或旧 users.db 用户（user_id 形如 ``old_1``）时回退到会话快照，
    避免降级模式下把管理员锁死。
    """
    roles = session.get('user_roles') or []
    if isinstance(roles, str):
        roles = [roles]
    snapshot = (session.get('role') == 'admin'
                or bool(session.get('is_admin'))
                or 'admin' in roles)
    uid = session.get('user_id')
    if isinstance(uid, str) and not uid.isdigit():
        return snapshot
    try:
        from modules.user_management.models.db_manager import DBManager
        rows = DBManager().query_all(
            """SELECT r.role_code
                 FROM um_user_role ur
                 JOIN um_role r ON r.id = ur.role_id
                WHERE ur.user_id = ? AND r.status = 1""",
            (uid,))
        return any(r['role_code'] == 'admin' for r in rows)
    except Exception:
        return snapshot


def admin_required(f):
    """需要管理员权限"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get('user_id'):
            return jsonify({'ok': False, 'error': '未登录', 'error_code': 'NOT_LOGGED_IN'}), 401
        if not _is_admin_session():
            return jsonify({'ok': False, 'error': '需要管理员权限', 'error_code': 'FORBIDDEN'}), 403
        return f(*args, **kwargs)
    return wrapper


# ── API 接口 ───────────────────────────────────────────────

def register_auth_routes(app):
    """在 Flask app 上注册认证路由"""

    @app.route('/api/auth/login', methods=['POST'])
    def auth_login():
        data = request.get_json() or {}
        username = data.get('username', '').strip()
        password = data.get('password', '')

        if not username or not password:
            return jsonify({'ok': False, 'error': '请输入用户名和密码'}), 400

        # 优先验证 RBAC 用户 (rbac.db)
        conn = _get_um_rbac_db()
        try:
            user = conn.execute(
                'SELECT * FROM um_user WHERE username=? AND status=1',
                (username,)
            ).fetchone()

            # ── RBAC 用户：统一委托 AuthService.login ──
            # 锁定检查/失败计数/账号锁定/last_login_at/安全状态/审计日志全部
            # 集中在服务层（与 /api/um/auth/login 同一套逻辑），本路由只负责
            # session 建立与遗留响应格式（ok/token/user）。
            if user:
                from modules.user_management.services.auth_service import AuthService
                # client_ip 传入服务层做 IP 维度登录限流（P1 DoS 修复）
                result = AuthService().login(username, password,
                                             client_ip=request.remote_addr)

                if result and result.get('error') == 'ip_blocked':
                    retry = result.get('retry_minutes')
                    return jsonify({
                        'ok': False,
                        'error': f'当前网络登录失败次数过多，请 {retry} 分钟后重试',
                        'error_code': 'IP_BLOCKED',
                    }), 429

                if result and result.get('error') == 'locked':
                    retry = result.get('retry_minutes')
                    return jsonify({
                        'ok': False,
                        'error': f'登录失败次数过多，账号已锁定，请 {retry} 分钟后重试',
                        'error_code': 'ACCOUNT_LOCKED',
                    }), 423

                if result and 'token' in result:
                    # 登录成功：设置 Flask session（保持原逻辑）
                    # auth_time 供账号安全闸门判定「改密后旧会话失效」。
                    from modules.user_management.security_schema import now_str
                    roles = result['user'].get('roles') or []
                    session['user_id'] = user['id']
                    session['username'] = user['username']
                    session['display_name'] = user['nickname'] or user['username']
                    session['role'] = roles[0] if roles else 'user'
                    session['auth_time'] = now_str()
                    session.permanent = True

                    return jsonify({
                        'ok': True,
                        'token': result['token'],  # JWT token，前端可存到 localStorage
                        'user': {
                            'id': user['id'],
                            'username': user['username'],
                            'display_name': user['nickname'] or user['username'],
                            'email': user['email'] or '',
                            'role': roles[0] if roles else 'user',
                            'roles': roles,
                        },
                        # 安全状态：must_change_password 为真时前端应跳转强制改密页
                        'security': result.get('security') or {},
                    })

                # result is None：密码错误/用户禁用等。AuthService 已写失败
                # 审计并累计失败计数；统一文案防用户枚举。
                return jsonify({'ok': False, 'error': '用户名或密码错误'}), 401

            # RBAC 无此用户：尝试原用户系统 (users.db) — 兼容旧数据
            # （old_ 用户不纳入锁定/计数体系，与安全闸门对 old_ 用户跳过的
            #   口径保持一致）
            conn_old = _get_users_db()
            try:
                user_old = conn_old.execute(
                    'SELECT * FROM users WHERE username=? AND is_active=1',
                    (username,)
                ).fetchone()
                if user_old and _verify_password_old(user_old['password_hash'], password):
                    # 原系统用户，设置 session
                    session['user_id'] = f"old_{user_old['id']}"
                    session['username'] = user_old['username']
                    session['display_name'] = user_old['display_name'] or user_old['username']
                    session['role'] = user_old['role']
                    session.permanent = True
                    return jsonify({
                        'ok': True,
                        'user': {
                            'id': user_old['id'],
                            'username': user_old['username'],
                            'display_name': user_old['display_name'] or user_old['username'],
                            'role': user_old['role'],
                        }
                    })
            finally:
                conn_old.close()

            # 验证失败（RBAC 与 users.db 均未通过）
            # RBAC 用户的失败审计已由 AuthService 写入，此处仅覆盖
            # 「用户不存在」场景，避免重复审计。
            try:
                conn.execute(
                    """INSERT INTO um_audit_log(user_id, username, action, target, detail)
                       VALUES(?,?,?,?,?)""",
                    (None, username, 'login_fail', 'user_not_found', '用户不存在')
                )
                conn.commit()
            except Exception:
                pass

            return jsonify({'ok': False, 'error': '用户名或密码错误'}), 401

        finally:
            conn.close()


    @app.route('/api/auth/logout', methods=['POST'])
    def auth_logout():
        session.clear()
        return jsonify({'ok': True})


    @app.route('/api/auth/status', methods=['GET'])
    def auth_status():
        """检查登录状态（永远返回200，不触发401）"""
        if not session.get('user_id'):
            return jsonify({'ok': True, 'logged_in': False})
        return jsonify({
            'ok': True, 'logged_in': True,
            'user': {
                'id': session['user_id'],
                'username': session.get('username', ''),
                'display_name': session.get('display_name', ''),
                'role': session.get('role', ''),
            }
        })


    @app.route('/api/auth/me', methods=['GET'])
    def auth_me():
        if not session.get('user_id'):
            return jsonify({'ok': False, 'error': '未登录'}), 401

        # 如果是原系统用户 (id 带 old_ 前缀)
        uid = session['user_id']
        if isinstance(uid, str) and uid.startswith('old_'):
            conn = _get_users_db()
            try:
                user = conn.execute('SELECT * FROM users WHERE id=?', (int(uid[4:]),)).fetchone()
                if not user:
                    session.clear()
                    return jsonify({'ok': False, 'error': '用户不存在'}), 401
                return jsonify({
                    'ok': True,
                    'user': {
                        'id': user['id'],
                        'username': user['username'],
                        'display_name': user['display_name'],
                        'email': user['email'] or '',
                        'role': user['role'],
                        'created_at': user['created_at'],
                    }
                })
            finally:
                conn.close()

        # RBAC 用户
        conn = _get_um_rbac_db()
        try:
            user = conn.execute('SELECT * FROM um_user WHERE id=?', (uid,)).fetchone()
            if not user:
                session.clear()
                return jsonify({'ok': False, 'error': '用户不存在'}), 401

            # 获取角色
            roles = []
            try:
                role_rows = conn.execute(
                    """SELECT r.role_code FROM um_user_role ur
                       JOIN um_role r ON ur.role_id = r.id
                       WHERE ur.user_id=? AND r.status=1""",
                    (uid,)
                ).fetchall()
                roles = [r['role_code'] for r in role_rows]
            except Exception:
                pass

            return jsonify({
                'ok': True,
                'user': {
                    'id': user['id'],
                    'username': user['username'],
                    'display_name': user['nickname'] or user['username'],
                    'email': user['email'] or '',
                    'role': roles[0] if roles else 'user',
                    'roles': roles,
                    'created_at': user['created_at'],
                }
            })
        finally:
            conn.close()


    @app.route('/api/auth/change-password', methods=['POST'])
    def auth_change_password():
        if not session.get('user_id'):
            return jsonify({'ok': False, 'error': '未登录'}), 401

        data = request.get_json() or {}
        old_pw = data.get('old_password', '')
        new_pw = data.get('new_password', '')

        if not old_pw or not new_pw:
            return jsonify({'ok': False, 'error': '请输入旧密码和新密码'}), 400

        uid = session['user_id']
        if isinstance(uid, str) and uid.startswith('old_'):
            return jsonify({'ok': False, 'error': '原系统用户请通过原方式修改密码'}), 400

        # 统一委托 UserService.change_own_password：后端策略校验 + 历史复用
        # 拦截 + password_changed_at / must_change_password / 失败计数 /
        # 锁定状态维护 + 新旧哈希入历史（与 RBAC 端同一套逻辑，杜绝
        # 遗留端点绕过密码策略）。
        from modules.user_management.services.user_service import UserService
        from modules.user_management.routes.auth_routes import SECURITY_ERROR_MESSAGES
        from modules.user_management.utils.security_policy import get_policy
        try:
            UserService().change_own_password(uid, old_pw, new_pw)
        except ValueError as exc:
            codes = [c.strip() for c in str(exc).split(',') if c.strip()]
            policy = get_policy()
            msgs = []
            for c in codes:
                if c == 'TOO_SHORT':
                    msgs.append(f"新密码长度至少 {policy.get('min_length', 12)} 位")
                else:
                    msgs.append(SECURITY_ERROR_MESSAGES.get(c, '新密码不符合安全策略'))
            return jsonify({'ok': False,
                            'error': '；'.join(msgs) or '新密码不符合安全策略'}), 400

        # 改密成功后刷新当前会话签发时间，避免本会话被安全闸门立即作废
        # （与 RBAC 端 /api/um/auth/change-password 口径一致）
        from modules.user_management.security_schema import now_str
        session['auth_time'] = now_str()
        return jsonify({'ok': True, 'message': '密码修改成功'})


    @app.route('/api/auth/update-profile', methods=['POST'])
    def auth_update_profile():
        if not session.get('user_id'):
            return jsonify({'ok': False, 'error': '未登录'}), 401

        data = request.get_json() or {}
        display_name = data.get('display_name', '').strip()
        email = data.get('email', '').strip()

        uid = session['user_id']
        if isinstance(uid, str) and uid.startswith('old_'):
            return jsonify({'ok': False, 'error': '原系统用户请通过原方式更新资料'}), 400

        conn = _get_um_rbac_db()
        try:
            conn.execute(
                'UPDATE um_user SET nickname=?, email=?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
                (display_name, email, uid)
            )
            conn.commit()
            session['display_name'] = display_name or session['username']
            return jsonify({'ok': True, 'message': '更新成功'})
        finally:
            conn.close()
