# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck
"""Task #4 冒烟测试（临时脚本，运行通过后立即删除，不入库）。

覆盖五组：
  1. seed.py：DBCHECK_ADMIN_PASSWORD 环境变量优先 / 重跑不覆盖 / 明文不打印 /
     DEMO_ACCOUNTS 开关（默认不建演示账号）
  2. init_default_user()：子进程隔离（UM_RBAC_DB_PATH import 期冻结），
     env 密码 + must_change=1 + 幂等不覆盖
  3. 遗留登录/改密路由：委托 AuthService/UserService，锁定 423、解锁、
     策略校验 400、改密后旧密码失效、审计脱敏
  4. scripts/reset_admin_password.py CLI：--generate --yes、临时密码可登录、
     清锁定、must_change=1、不存在用户返回 1
  5. security_gate：强制改密 302/403、旧会话失效 401/302、检查顺序、
     匿名/old_ 放行、白名单、DBCHECK_ACCOUNT_SECURITY=0 应急停用

运行：python _smoke_task4.py（全绿输出 ALL_TASK4_SMOKE_TESTS_PASSED）
"""

import contextlib
import importlib.util
import io
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

# ── 测试隔离：数据目录指向临时目录 ─────────────────────────────
# 注意：必须用 Path 对象（security_schema / paths 消费方执行
# `USER_DB_DIR / 'um_rbac.db'`，str 会 TypeError）；且必须在导入任何
# modules.* 之前完成补丁（auth.py 的 UM_RBAC_DB_PATH、security_schema 的
# RBAC_DB_PATH 均在 import 期冻结）。
_tmp = tempfile.mkdtemp(prefix='dbcheck_smoke4_a_')
_tmp2 = tempfile.mkdtemp(prefix='dbcheck_smoke4_b_')
DB_FILE = str(Path(_tmp) / 'um_rbac.db')

from flask import Flask, jsonify  # noqa: E402

from modules.core import paths  # noqa: E402
paths.USER_DB_DIR = Path(_tmp)

from modules.user_management.security_schema import ensure_schema, now_str  # noqa: E402
from modules.user_management.utils.password import hash_password, verify_password  # noqa: E402
from modules.user_management.utils.security_policy import get_policy  # noqa: E402
from modules.user_management.services.user_service import UserService  # noqa: E402
from modules.user_management.seed import init_seed_data  # noqa: E402
from modules.web.auth import register_auth_routes  # noqa: E402
from modules.user_management.security_gate import register_security_gate  # noqa: E402

_PASSED = []


def check(name, cond):
    if not cond:
        raise AssertionError(f'FAILED: {name}')
    _PASSED.append(name)
    print(f'  [PASS] {name}')


def fetch_user(username):
    """直连 sqlite 读用户行（断言用，避免依赖 service 返回列集合）。"""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        'SELECT * FROM um_user WHERE username=?', (username,)).fetchone()
    conn.close()
    return dict(row) if row else None


def quiet(fn, *args, **kwargs):
    """执行 fn 并捕获 stdout（同时用于「明文密码不打印」断言）。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*args, **kwargs)
    return buf.getvalue()


# =====================================================================
# 组 0：建基础表（schema.sql）+ 账号安全迁移（ensure_schema，幂等）
# =====================================================================
def group0_schema():
    print('Group 0: schema 初始化（schema.sql + ensure_schema）')
    schema_path = os.path.join(ROOT, 'db', 'user_management_schema.sql')
    conn = sqlite3.connect(DB_FILE)
    with open(schema_path, 'r', encoding='utf-8') as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()
    result = ensure_schema(DB_FILE)
    check('schema: ensure_schema 返回结果', isinstance(result, dict))
    # 幂等：二次执行不报错
    ensure_schema(DB_FILE)
    check('schema: ensure_schema 重复执行幂等', True)


# =====================================================================
# 组 1：seed.py — 初始凭证获取与 DEMO_ACCOUNTS 开关
# =====================================================================
def group1_seed():
    print('Group 1: seed.py（env 密码优先 / 不覆盖 / 不打印 / 演示账号开关）')
    us = UserService()

    os.environ['DBCHECK_ADMIN_PASSWORD'] = 'Deploy#Str2026x!'
    os.environ.pop('DEMO_ACCOUNTS', None)
    out = quiet(init_seed_data)

    admin = fetch_user('admin')
    check('seed: admin 已创建', admin is not None)
    check('seed: env 变量密码生效',
          verify_password('Deploy#Str2026x!', admin['password']))
    check('seed: must_change_password=1', admin['must_change_password'] == 1)
    check('seed: password_changed_at 已写入', bool(admin['password_changed_at']))
    check('seed: 明文密码未打印到启动输出', 'Deploy#Str2026x!' not in out)
    check('seed: 默认不创建演示账号',
          us.get_user_by_username('viewer') is None
          and us.get_user_by_username('operator') is None)
    check('seed: 未启用演示账号有提示输出', '演示账号未启用' in out)

    # 重跑（换了 env 密码）：INSERT OR IGNORE 不得覆盖既有 admin 密码
    os.environ['DBCHECK_ADMIN_PASSWORD'] = 'Other#Pass2026y!'
    quiet(init_seed_data)
    admin2 = fetch_user('admin')
    check('seed: 重跑不覆盖 admin 密码',
          verify_password('Deploy#Str2026x!', admin2['password'])
          and not verify_password('Other#Pass2026y!', admin2['password']))
    check('seed: 重跑保留 must_change=1', admin2['must_change_password'] == 1)

    # DEMO_ACCOUNTS=1：创建 viewer/operator（同样 must_change=1）
    os.environ['DEMO_ACCOUNTS'] = '1'
    out3 = quiet(init_seed_data)
    viewer = fetch_user('viewer')
    operator = fetch_user('operator')
    check('seed: DEMO_ACCOUNTS=1 创建 viewer（viewer123 + must_change=1）',
          viewer is not None and verify_password('viewer123', viewer['password'])
          and viewer['must_change_password'] == 1)
    check('seed: DEMO_ACCOUNTS=1 创建 operator（operator123 + must_change=1）',
          operator is not None and verify_password('operator123', operator['password'])
          and operator['must_change_password'] == 1)
    check('seed: 演示账号就绪提示输出', '演示账号已就绪' in out3)
    os.environ.pop('DEMO_ACCOUNTS', None)


# =====================================================================
# 组 2：init_default_user()（子进程：UM_RBAC_DB_PATH import 期冻结，
#        同进程无法换库，故用独立临时目录的子进程验证）
# =====================================================================
def group2_init_default_user():
    print('Group 2: init_default_user（子进程隔离验证）')
    sub_code = r'''
import os, sys, sqlite3
from pathlib import Path
tmp = Path(sys.argv[1])
root = sys.argv[2]
os.environ['DBCHECK_ADMIN_PASSWORD'] = 'SubProc#Pass2026z!'
sys.path.insert(0, root)
from modules.core import paths
paths.USER_DB_DIR = tmp
from modules.web import auth
auth.init_default_user()
from modules.user_management.utils.password import verify_password
conn = sqlite3.connect(str(tmp / 'um_rbac.db'))
conn.row_factory = sqlite3.Row
row = conn.execute("SELECT * FROM um_user WHERE username='admin'").fetchone()
assert row is not None, 'admin not created'
assert verify_password('SubProc#Pass2026z!', row['password']), 'env password not used'
assert row['must_change_password'] == 1, 'must_change not set'
assert row['password_changed_at'], 'password_changed_at empty'
# 幂等重跑（换 env 密码）：不建重复 admin、不覆盖密码
os.environ['DBCHECK_ADMIN_PASSWORD'] = 'Another#Pass2026w!'
auth.init_default_user()
n = conn.execute("SELECT COUNT(*) AS c FROM um_user WHERE username='admin'").fetchone()['c']
assert n == 1, f'duplicate admin created: {n}'
row2 = conn.execute("SELECT * FROM um_user WHERE username='admin'").fetchone()
assert verify_password('SubProc#Pass2026z!', row2['password']), 'password overwritten on rerun'
print('SUBPROC_OK')
'''
    proc = subprocess.run(
        [sys.executable, '-c', sub_code, _tmp2, ROOT],
        capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
    check('subproc: init_default_user 退出码 0', proc.returncode == 0)
    check('subproc: 子进程内全部断言通过', 'SUBPROC_OK' in proc.stdout)
    check('subproc: 明文密码未打印', 'SubProc#Pass2026z!' not in proc.stdout)


# =====================================================================
# 组 3：遗留登录/改密路由（委托 AuthService/UserService）
# =====================================================================
def group3_legacy_routes():
    print('Group 3: 遗留 /api/auth/* 路由（锁定/解锁/改密/审计）')
    app = Flask(__name__)
    app.secret_key = 'smoke-task4'
    register_auth_routes(app)
    c = app.test_client()

    policy = get_policy()
    max_att = int(policy.get('max_failed_attempts', 5))

    # 3.1 初始密码登录成功（must_change=1 → security 透出）
    r = c.post('/api/auth/login',
               json={'username': 'admin', 'password': 'Deploy#Str2026x!'})
    d = r.get_json()
    check('legacy: 初始密码登录成功', r.status_code == 200 and d.get('ok') is True)
    check('legacy: 响应含 JWT token', bool(d.get('token')))
    check('legacy: security.must_change_password=True',
          (d.get('security') or {}).get('must_change_password') is True)

    # 3.2 连续错密码 max_att 次（每次 401，第 max_att 次触发锁定）→ 正确密码 423
    for i in range(max_att):
        r = c.post('/api/auth/login',
                   json={'username': 'admin', 'password': 'Wrong#Pass2026x'})
        check(f'legacy: 错密码第{i + 1}次返回401', r.status_code == 401)
    r = c.post('/api/auth/login',
               json={'username': 'admin', 'password': 'Deploy#Str2026x!'})
    d = r.get_json()
    check('legacy: 锁定期间正确密码返回423', r.status_code == 423)
    check('legacy: error_code=ACCOUNT_LOCKED', d.get('error_code') == 'ACCOUNT_LOCKED')
    check('legacy: 锁定文案含重试分钟数',
          '分钟' in (d.get('error') or ''))

    # 3.3 管理员解锁 → 登录恢复
    admin = fetch_user('admin')
    check('legacy: 锁定状态已落库', bool(admin['locked_until']))
    UserService().unlock_user(admin['id'])
    r = c.post('/api/auth/login',
               json={'username': 'admin', 'password': 'Deploy#Str2026x!'})
    check('legacy: 解锁后登录恢复', r.status_code == 200 and r.get_json().get('ok') is True)

    # 3.4 改密校验（全部委托 UserService.change_own_password）
    r = c.post('/api/auth/change-password',
               json={'old_password': 'Wrong#Old2026x', 'new_password': 'NewDeploy#Pass2026'})
    check('改密: 旧密码错误返回400',
          r.status_code == 400 and r.get_json().get('ok') is False)

    r = c.post('/api/auth/change-password',
               json={'old_password': 'Deploy#Str2026x!', 'new_password': 'short'})
    d = r.get_json()
    check('改密: 弱密码返回400且提示最小长度',
          r.status_code == 400 and '12' in (d.get('error') or ''))

    r = c.post('/api/auth/change-password',
               json={'old_password': 'Deploy#Str2026x!', 'new_password': 'Deploy#Str2026x!'})
    check('改密: 新密码与旧密码相同返回400', r.status_code == 400)

    r = c.post('/api/auth/change-password',
               json={'old_password': 'Deploy#Str2026x!', 'new_password': 'NewDeploy#Pass2026'})
    d = r.get_json()
    check('改密: 合规新密码成功', r.status_code == 200 and d.get('ok') is True)

    # 3.5 旧密码失效 / 新密码登录 must_change=False
    r = c.post('/api/auth/login',
               json={'username': 'admin', 'password': 'Deploy#Str2026x!'})
    check('legacy: 改密后旧密码立即失效(401)', r.status_code == 401)
    r = c.post('/api/auth/login',
               json={'username': 'admin', 'password': 'NewDeploy#Pass2026'})
    d = r.get_json()
    check('legacy: 新密码登录成功且 must_change=False',
          r.status_code == 200
          and (d.get('security') or {}).get('must_change_password') is False)

    # 3.6 审计：关键 action 齐全且无明文密码
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT action, target, detail FROM um_audit_log WHERE username='admin'"
    ).fetchall()
    conn.close()
    actions = {r['action'] for r in rows}
    check('审计: login_fail/account_locked/login_success 均已记录',
          {'login_fail', 'account_locked', 'login_success'} <= actions)
    blob = ' '.join(f"{r['action']}|{r['target']}|{r['detail'] or ''}" for r in rows)
    check('审计: 不含任何明文密码',
          not any(p in blob for p in
                  ('Deploy#Str2026x!', 'NewDeploy#Pass2026',
                   'Wrong#Pass2026x', 'Wrong#Old2026x')))


# =====================================================================
# 组 4：reset_admin_password.py 本地恢复 CLI
# =====================================================================
def group4_reset_cli():
    print('Group 4: scripts/reset_admin_password.py（本地恢复 CLI）')
    app = Flask(__name__)
    app.secret_key = 'smoke-task4-cli'
    register_auth_routes(app)
    c = app.test_client()

    # 预置锁定 + 失败计数，验证 CLI 重置后清除
    future = (datetime.now() + timedelta(minutes=30)).strftime('%Y-%m-%d %H:%M:%S')
    conn = sqlite3.connect(DB_FILE)
    conn.execute(
        "UPDATE um_user SET locked_until=?, failed_login_count=3 "
        "WHERE username='admin'", (future,))
    conn.commit()
    conn.close()

    spec = importlib.util.spec_from_file_location(
        'reset_cli', os.path.join(ROOT, 'scripts', 'reset_admin_password.py'))
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)

    sys.argv = ['reset_admin_password.py', '--username', 'admin',
                '--generate', '--yes']
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main()
    out = buf.getvalue()

    check('CLI: --generate --yes 退出码 0', rc == 0)
    lines = out.splitlines()
    idx = next((i for i, l in enumerate(lines) if '仅显示这一次' in l), None)
    check('CLI: 输出含一次性临时密码提示', idx is not None)
    temp_pw = lines[idx + 1].strip() if idx is not None else ''
    check('CLI: 临时密码长度>=16', len(temp_pw) >= 16)

    admin = fetch_user('admin')
    check('CLI: 新密码已生效', verify_password(temp_pw, admin['password']))
    check('CLI: 重置后 must_change=1', admin['must_change_password'] == 1)
    check('CLI: 锁定与失败计数已清除',
          not admin['locked_until'] and not admin['failed_login_count'])

    r = c.post('/api/auth/login', json={'username': 'admin', 'password': temp_pw})
    d = r.get_json()
    check('CLI: 临时密码可登录且 must_change=True',
          r.status_code == 200
          and (d.get('security') or {}).get('must_change_password') is True)

    # 错误路径：用户不存在 → 退出码 1
    sys.argv = ['reset_admin_password.py', '--username', 'nosuchuser_xyz',
                '--generate', '--yes']
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc2 = cli.main()
    check('CLI: 用户不存在返回1并报错',
          rc2 == 1 and '[ERROR]' in buf.getvalue())


# =====================================================================
# 组 5：账号安全闸门（旧会话失效 / 强制改密 / 放行口径 / 应急开关）
# =====================================================================
def group5_security_gate():
    print('Group 5: security_gate（检查顺序 / 响应格式 / 放行 / 应急停用）')
    gapp = Flask(__name__)
    gapp.secret_key = 'smoke-task4-gate'

    @gapp.route('/dashboard')
    def _g_dashboard():
        return 'PAGE_OK'

    @gapp.route('/api/data')
    def _g_api():
        return jsonify({'ok': True})

    @gapp.route('/api/um/auth/login', methods=['POST'])
    def _g_fake_login():
        return jsonify({'ok': True})

    register_security_gate(gapp)
    gc = gapp.test_client()

    def mk_gate_user(username, must_change, changed_at):
        conn = sqlite3.connect(DB_FILE)
        now = now_str()
        conn.execute(
            "INSERT INTO um_user(username, password, nickname, status,"
            " created_at, updated_at, must_change_password, password_changed_at)"
            " VALUES(?,?,?,1,?,?,?,?)",
            (username, hash_password('Gate#Pass2026x!'), username,
             now, now, must_change, changed_at))
        conn.commit()
        uid = conn.execute(
            'SELECT id FROM um_user WHERE username=?', (username,)).fetchone()[0]
        conn.close()
        return uid

    def gate_session(uid, auth_time):
        with gc.session_transaction() as s:
            s['user_id'] = uid
            s['auth_time'] = auth_time

    now = now_str()
    past = (datetime.now() - timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')

    # 5.1 强制改密：页面 302 / API 403
    uid_mc = mk_gate_user('gate_mustchange', 1, past)
    gate_session(uid_mc, now)
    r = gc.get('/dashboard')
    check('gate: 强制改密页面请求 302 → /um/force-change-password',
          r.status_code == 302
          and r.headers.get('Location', '').endswith('/um/force-change-password'))
    gate_session(uid_mc, now)
    r = gc.get('/api/data')
    d = r.get_json()
    check('gate: 强制改密 API 请求 403 + code=40301 + PASSWORD_CHANGE_REQUIRED',
          r.status_code == 403 and d.get('code') == 40301
          and d.get('reason') == 'PASSWORD_CHANGE_REQUIRED')

    # 5.2 旧会话失效（签发早于改密）：API 401 / 页面 302 登录页
    uid_stale = mk_gate_user('gate_stale', 0, now)
    gate_session(uid_stale, '2020-01-01 00:00:00')
    r = gc.get('/api/data')
    d = r.get_json()
    check('gate: 旧会话 API 401 + SESSION_REVOKED',
          r.status_code == 401 and d.get('reason') == 'SESSION_REVOKED')
    gate_session(uid_stale, '2020-01-01 00:00:00')
    r = gc.get('/dashboard')
    check('gate: 旧会话页面 302 → /um/login?reason=password_changed',
          r.status_code == 302
          and 'reason=password_changed' in r.headers.get('Location', ''))

    # 5.3 检查顺序：旧会话失效 先于 强制改密
    uid_both = mk_gate_user('gate_both', 1, now)
    gate_session(uid_both, '2020-01-01 00:00:00')
    r = gc.get('/api/data')
    d = r.get_json()
    check('gate: 旧会话失效优先于强制改密（SESSION_REVOKED 而非 40301）',
          r.status_code == 401 and d.get('reason') == 'SESSION_REVOKED')

    # 5.4 匿名 / 遗留 old_ 用户放行
    r = gc.get('/dashboard')
    check('gate: 匿名请求放行', r.status_code == 200)
    with gc.session_transaction() as s:
        s['user_id'] = 'old_99'
    r = gc.get('/dashboard')
    check('gate: 遗留 old_ 用户放行（不纳入闸门体系）', r.status_code == 200)

    # 5.5 白名单：强制改密用户仍可访问 /api/um/auth/*
    uid_wl = mk_gate_user('gate_whitelist', 1, past)
    gate_session(uid_wl, now)
    r = gc.post('/api/um/auth/login', json={})
    check('gate: 白名单前缀 /api/um/auth/ 放行', r.status_code == 200)

    # 5.6 应急停用开关
    os.environ['DBCHECK_ACCOUNT_SECURITY'] = '0'
    gate_session(uid_wl, now)
    r = gc.get('/dashboard')
    check('gate: DBCHECK_ACCOUNT_SECURITY=0 应急停用（放行）',
          r.status_code == 200)
    os.environ.pop('DBCHECK_ACCOUNT_SECURITY', None)


def main():
    group0_schema()
    group1_seed()
    group2_init_default_user()
    group3_legacy_routes()
    group4_reset_cli()
    group5_security_gate()
    print(f'\nALL_TASK4_SMOKE_TESTS_PASSED ({len(_PASSED)} checks)')


if __name__ == '__main__':
    try:
        main()
    finally:
        shutil.rmtree(_tmp, ignore_errors=True)
        shutil.rmtree(_tmp2, ignore_errors=True)