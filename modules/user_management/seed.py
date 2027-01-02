# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
种子数据初始化脚本（幂等：重复运行结果一致）

运行方式:
  python -m user_management.seed
"""

import sys
import os

# 确保项目根目录在 sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.user_management.models.db_manager import DBManager
from modules.user_management.models.menu import MenuModel
from modules.user_management.utils.password import hash_password
from modules.user_management.security_schema import now_str


def _resolve_admin_password():
    """解析 admin 的初始密码来源（需求①：部署时自定义密码优先）。

    返回 ``(password, source_label)``：
    - 环境变量 ``DBCHECK_ADMIN_PASSWORD`` 非空时优先采用（部署时自定义）；
    - 未设置时回落内置初始默认密码 ``admin123``。

    无论来源如何，返回值都只作为「初始凭证」：seed 新建 admin 时一律置
    ``must_change_password=1``，首次登录强制修改（需求②）。
    """
    env_pw = os.environ.get('DBCHECK_ADMIN_PASSWORD', '').strip()
    if env_pw:
        return env_pw, 'DBCHECK_ADMIN_PASSWORD 环境变量'
    return 'admin123', '内置初始默认密码'


def _um_user_has_security_cols(db) -> bool:
    """um_user 是否已具备账号安全扩展列（由 security_schema 迁移补齐）。

    DBManager 初始化通常会跑迁移使其为真；为防御迁移被跳过（如 bcrypt 缺失）
    导致 INSERT 带安全列而失败、admin 完全建不出来的最坏情况，此处显式探测，
    缺列时退化为不含安全列的 INSERT。
    """
    try:
        cols = {r['name'] for r in db.query_all('PRAGMA table_info(um_user)')}
    except Exception:
        return False
    return 'must_change_password' in cols and 'password_changed_at' in cols

# 菜单清单（单一数据源）：menu_code 必须与前端 index.html 中 nav-item 的 id 对应（去掉 "nav-" 前缀）
# init_seed_data() 与 sync_menus() 共用；新增菜单只需在此追加一行。
menus_data = [
    ('home',             'menu.home',            0, 10),
    ('wizard',           'menu.wizard',          0, 21),
    ('server-inspect',   'menu.server-inspect',  0, 22),
    ('scheduler',        'menu.scheduler',       0, 23),
    ('awr',              'menu.awr',             0, 24),
    ('reports',          'menu.reports',         0, 25),
    ('server-history',   'menu.server-history',  0, 26),
    ('trend',            'menu.trend',           0, 27),
    ('dm8-offline',      'menu.dm8-offline',     0, 28),
    ('datasources',     'menu.datasources',      0, 31),
    ('inspection-config','menu.inspection-config',0, 32),
    ('baseline-config',  'menu.baseline-config', 0, 33),
    ('server-thresholds','menu.server-thresholds',0, 34),
    ('rules',            'menu.rules',           0, 35),
    ('rag',              'menu.rag',             0, 36),
    ('doc-kb',           'menu.doc-kb',          0, 37),
    ('plugin-market',    'menu.plugin-market',   0, 41),
    ('sql-editor',       'menu.sql-editor',      0, 42),
    ('remote-shell',     'menu.remote-shell',    0, 43),
    ('monitor-slow',     'menu.monitor-slow',    0, 51),
    ('monitor-rules',    'menu.monitor-rules',   0, 52),
    ('monitor-conn',     'menu.monitor-conn',    0, 52),
    ('monitor-screen',   'menu.monitor-screen',  0, 53),
    ('sla',              'menu.sla',             0, 54),
    ('ai',               'menu.ai',              0, 53),
    ('oracle-client',    'menu.oracle-client',   0, 54),
    ('notifier',         'menu.notifier',        0, 55),
    ('apikey',           'menu.apikey',          0, 56),
    ('shares',           'menu.shares',          0, 57),
    ('intelligence',      'menu.intelligence',     0, 58),
    ('bicqa',             'menu.bicqa',            0, 582),
    ('report-template',   'menu.report-template',  0, 583),
    ('workflow',          'menu.workflow',         0, 585),
    ('workflow-task',     'menu.workflow_task',    0, 586),
    ('schema-dict',       'menu.schema-dict',      0, 581),
    ('diag-history',      'menu.diag-history',     0, 59),
    ('sql-audit',         'menu.sql-audit',        0, 60),
    ('vulnerability',     'menu.vulnerability',    0, 584),
    ('autonomy',         'menu.autonomy',          0, 61),
    ('fleet',            'menu.fleet',             0, 62),
    ('xinchuang',        'menu.xinchuang',         0, 63),
    ('run-log',          'menu.run-log',           0, 64),
    ('twin',             'menu.twin',              0, 625),
    ('data-management',  'menu.data-management', 0, 66),
    ('about',            'menu.about',           0, 67),
    ('donate',           'menu.donate',          0, 68),
    ('disaster-recovery','menu.disaster-recovery',0, 65),
    ('user-management',  'menu.user-management', 0, 69),
    # 订阅与绑定菜单入口暂不开放（页面与 API 保留；新库不再注册该菜单项）
    # ('subscription',   'menu.subscription',     0, 70),
    # 在线更新：admin 走 ALL 自动可见；operator/viewer 不在 role_menu_map 中，
    # 保持升级入口仅管理员可见（升级会覆盖程序文件，属高危操作）。
    ('online-update',    'webui.nav_online_update', 0, 71),
]

def init_seed_data():
    """初始化种子数据（幂等：重复运行结果一致，绝不破坏既有用户与授权）

    关键约束：本函数在 Docker 容器每次启动（deploy/docker-entrypoint.sh）
    都会执行。因此必须幂等——绝对不能 DELETE 既有数据，否则每次容器重启都会
    清空用户表、覆盖用户已修改的管理员密码、删除自建账户。

    幂等实现依赖各表的 UNIQUE 约束，全部改用 INSERT OR IGNORE：
      - um_user.username                -> admin / 演示用户存在则保留，不覆盖密码
      - um_role.role_code               -> 角色存在则跳过
      - um_permission.perm_code         -> 权限存在则跳过
      - um_menu.menu_code               -> 菜单存在则跳过
      - um_user_role(user_id, role_id)  -> 绑定已存在则跳过
      - um_role_menu_perm(role_id, menu_id) -> 授权已存在则跳过
    """
    db = DBManager()
    print("开始初始化 RBAC 种子数据（幂等模式，保留既有用户与授权）...")

    # 0. 不再清空旧数据！幂等核心：保留用户已修改的密码与自定义账户。
    #    历史版本此处 DELETE 全表 -> 容器重启即重置 admin 密码、删除自建用户。

    # 1. 初始化权限定义（perm_code 唯一，INSERT OR IGNORE 幂等）
    db.execute(
        "INSERT OR IGNORE INTO um_permission(perm_code, perm_name, perm_level) "
        "VALUES('access', '有权限', 1)"
    )
    access_perm = db.query_one("SELECT id FROM um_permission WHERE perm_level=1")
    print("  ✅ 权限定义已就绪: 有权限(1)")

    # 2. 初始化菜单数据（menus_data 为模块级单一数据源，定义见文件顶部）
    #    直接用 INSERT OR IGNORE 写，避免 menu_model.create 的裸 INSERT 在二次运行时
    #    因 menu_code 唯一约束抛 IntegrityError。menu_name 由 app.py 启动时的
    #    sync_menus() 幂等覆盖为 i18n key，此处不重复处理。
    for code, name, pid, order in menus_data:
        db.execute(
            "INSERT OR IGNORE INTO um_menu(menu_code, menu_name, parent_id, sort_order, menu_type) "
            "VALUES(?,?,?,?,1)",
            (code, name, pid, order)
        )
    print(f"  ✅ 菜单数据已就绪: {len(menus_data)} 个菜单")

    # 3. 创建默认角色
    roles_data = [
        ('admin',    '系统管理员', '拥有所有权限'),
        ('viewer',   '只读用户',   '只能查看，不可修改'),
        ('operator', '运维人员',   '可读写大部分功能'),
    ]
    for code, name, desc in roles_data:
        db.execute(
            "INSERT OR IGNORE INTO um_role(role_code, role_name, description) VALUES(?,?,?)",
            (code, name, desc)
        )
    print("  ✅ 默认角色已创建: admin, viewer, operator")

    # 4. 给 admin 角色分配所有菜单权限（UNIQUE(role_id,menu_id) 幂等）
    menus = db.query_all("SELECT id, menu_code FROM um_menu")
    admin_role = db.query_one("SELECT id FROM um_role WHERE role_code='admin'")
    if admin_role and access_perm:
        for menu in menus:
            db.execute(
                "INSERT OR IGNORE INTO um_role_menu_perm(role_id, menu_id, perm_id) VALUES(?,?,?)",
                (admin_role['id'], menu['id'], access_perm['id'])
            )
    print(f"  ✅ admin 角色已分配 {len(menus)} 个菜单权限")

    # 5. 给 viewer 角色分配只读菜单（首页、报告、慢查询监控、AI助手）
    viewer_role = db.query_one("SELECT id FROM um_role WHERE role_code='viewer'")
    if viewer_role and access_perm:
        viewer_menus = ['home', 'reports', 'monitor-slow', 'monitor-rules', 'ai']
        cnt = 0
        for menu in menus:
            if menu['menu_code'] in viewer_menus:
                db.execute(
                    "INSERT OR IGNORE INTO um_role_menu_perm(role_id, menu_id, perm_id) VALUES(?,?,?)",
                    (viewer_role['id'], menu['id'], access_perm['id'])
                )
                cnt += 1
        print(f"  ✅ viewer 角色已分配 {cnt} 个菜单权限: {viewer_menus}")

    # 6. 给 operator 角色分配运维菜单
    operator_role = db.query_one("SELECT id FROM um_role WHERE role_code='operator'")
    if operator_role and access_perm:
        operator_menus = ['home', 'wizard', 'monitor-slow', 'monitor-rules', 'awr', 'reports', 'sql-editor', 'datasources', 'disaster-recovery', 'vulnerability']
        cnt = 0
        for menu in menus:
            if menu['menu_code'] in operator_menus:
                db.execute(
                    "INSERT OR IGNORE INTO um_role_menu_perm(role_id, menu_id, perm_id) VALUES(?,?,?)",
                    (operator_role['id'], menu['id'], access_perm['id'])
                )
                cnt += 1
        print(f"  ✅ operator 角色已分配 {cnt} 个菜单权限: {operator_menus}")

    # 7. 默认管理员账户 admin（username 唯一，INSERT OR IGNORE 幂等：
    #    已存在则不覆盖 -> 用户改过的密码在容器重启后保留，不再被重置）
    #    初始密码来源：DBCHECK_ADMIN_PASSWORD 环境变量优先，未设置回落内置
    #    初始默认密码；新建时一律置 must_change_password=1（首次登录强制改密），
    #    密码明文不打印到启动日志。
    init_pw, pw_source = _resolve_admin_password()
    pw_hash = hash_password(init_pw)
    if _um_user_has_security_cols(db):
        db.execute(
            "INSERT OR IGNORE INTO um_user(username, password, nickname, "
            "must_change_password, password_changed_at) "
            "VALUES('admin', ?, '系统管理员', 1, ?)",
            (pw_hash, now_str())
        )
    else:
        db.execute(
            "INSERT OR IGNORE INTO um_user(username, password, nickname) "
            "VALUES('admin', ?, '系统管理员')",
            (pw_hash,)
        )
    print(f"  ✅ 默认管理员账户已就绪: admin（初始密码来源: {pw_source}；"
          f"新建账号首次登录强制改密；已存在则保留既有密码与状态）")

    # 8. 绑定 admin 用户 → admin 角色（UNIQUE(user_id,role_id) 幂等）
    admin_user = db.query_one("SELECT id FROM um_user WHERE username='admin'")
    if admin_user and admin_role:
        db.execute(
            "INSERT OR IGNORE INTO um_user_role(user_id, role_id) VALUES(?,?)",
            (admin_user['id'], admin_role['id'])
        )
    print("  ✅ admin 用户已绑定 admin 角色")

    # 9. 演示用户（username 唯一，INSERT OR IGNORE 幂等；已存在则保留其密码）
    #    由环境变量 DEMO_ACCOUNTS 开关控制（决策：默认不创建，避免生产环境
    #    残留弱密码演示账号）。开启方式：DEMO_ACCOUNTS=1。
    #    新建演示账号同样置 must_change_password=1（初始凭证须首登修改）。
    demo_enabled = os.environ.get('DEMO_ACCOUNTS', '').strip().lower() in (
        '1', 'true', 'yes', 'on')
    if demo_enabled:
        demo_users = [
            ('viewer',   'viewer123',   '只读用户', 'viewer'),
            ('operator', 'operator123', '运维人员', 'operator'),
        ]
        sec_cols = _um_user_has_security_cols(db)
        for uname, upass, nick, role_code in demo_users:
            pw_hash = hash_password(upass)
            if sec_cols:
                db.execute(
                    "INSERT OR IGNORE INTO um_user(username, password, nickname, "
                    "must_change_password, password_changed_at) VALUES(?,?,?,1,?)",
                    (uname, pw_hash, nick, now_str())
                )
            else:
                db.execute(
                    "INSERT OR IGNORE INTO um_user(username, password, nickname) "
                    "VALUES(?,?,?)",
                    (uname, pw_hash, nick)
                )
            user = db.query_one("SELECT id FROM um_user WHERE username=?", (uname,))
            role = db.query_one("SELECT id FROM um_role WHERE role_code=?", (role_code,))
            if user and role:
                db.execute(
                    "INSERT OR IGNORE INTO um_user_role(user_id, role_id) VALUES(?,?)",
                    (user['id'], role['id'])
                )
        print("  ✅ 演示账号已就绪（DEMO_ACCOUNTS=1，首次登录强制改密）:")
        print("     - viewer / viewer123 (只读用户)")
        print("     - operator / operator123 (运维人员)")
    else:
        print("  ℹ️ 演示账号未启用（DEMO_ACCOUNTS 未开启）；"
              "如需 viewer/operator 演示账号请设置 DEMO_ACCOUNTS=1 后重启")

    print("\n🎉 RBAC 种子数据初始化完成（幂等：未清除既有用户与授权，admin 密码在重启后保留）!")


def sync_menus():
    """每次启动幂等同步菜单到 um_menu（upsert），并对菜单按 ROLE_MENU_MAP 补齐角色授权。

    对新增菜单 INSERT；对已在 um_menu 的现有行也 UPDATE menu_name 为 i18n key
    （按 menu_code 匹配），使旧的中文 menu_name 在每次启动时被幂等覆盖成 key。
    绝不删除任何既有授权；数据库不可达时仅告警不阻断启动。
    """
    try:
        db = DBManager()
        menu_model = MenuModel()
        existing = {m['menu_code']: m for m in db.query_all("SELECT id, menu_code, menu_name FROM um_menu")}
        for code, name, pid, order in menus_data:
            if code not in existing:
                menu_model.create(code, name, parent_id=pid, sort_order=order)
                print(f"  [sync] 新增菜单: {code}")
            else:
                # 幂等覆盖：旧的中文 menu_name 在每次启动时被覆盖成 i18n key
                if existing[code]['menu_name'] != name:
                    menu_model.update(
                        existing[code]['id'],
                        menu_name=name,
                        parent_id=pid,
                        sort_order=order,
                    )
                    print(f"  [sync] 更新菜单 menu_name: {code} -> {name}")

        role_menu_map = {
            'admin': 'ALL',
            'operator': ['home', 'wizard', 'monitor-slow', 'monitor-rules', 'awr', 'reports', 'sql-editor', 'datasources', 'disaster-recovery', 'vulnerability', 'donate'],
            'viewer': ['home', 'reports', 'monitor-slow', 'monitor-rules', 'ai', 'donate'],
        }
        access_perm = db.query_one("SELECT id FROM um_permission WHERE perm_level=1")
        if not access_perm:
            return
        for role_code, menus in role_menu_map.items():
            role = db.query_one("SELECT id FROM um_role WHERE role_code=?", (role_code,))
            if not role:
                continue
            if menus == 'ALL':
                menus = [m['menu_code'] for m in db.query_all("SELECT menu_code FROM um_menu")]
            for code in menus:
                menu = db.query_one("SELECT id FROM um_menu WHERE menu_code=?", (code,))
                if not menu:
                    continue
                cnt = db.query_one(
                    "SELECT COUNT(*) c FROM um_role_menu_perm WHERE role_id=? AND menu_id=? AND perm_id=?",
                    (role['id'], menu['id'], access_perm['id']),
                )
                if cnt['c'] == 0:
                    db.execute(
                        "INSERT INTO um_role_menu_perm(role_id, menu_id, perm_id) VALUES(?,?,?)",
                        (role['id'], menu['id'], access_perm['id']),
                    )
        print("  [OK] 菜单同步完成（含容灾备份 disaster-recovery）")
    except Exception as e:
        print(f"  [WARN] 菜单同步失败: {e}")


if __name__ == '__main__':
    init_seed_data()
