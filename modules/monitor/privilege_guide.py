# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
监控账号最小权限授权指南（数据层）
=================================

为 MySQL / MariaDB / Oracle / PostgreSQL / SQL Server 五类数据库提供
「监控用户创建与授权」参考 SQL，供数据源新增/编辑页面的指南弹窗展示。

设计原则（与安全红线一致）：
- 本模块仅为**只读参考数据**，不连接数据库、不执行任何 SQL、不产生副作用。
- 密码一律使用占位符 ``<YOUR_MONITOR_PASSWORD>``，绝不内置真实凭据。
- 仅授予监控所需**最小权限**：不含写入/删除/DDL/启停/杀会话/用户管理/管理员权限。
- 不强制用户名：示例统一推荐 ``dbmon``，实际可由使用者自行替换。
- 版本差异以 ``variants`` 表达（如 MariaDB / SQL Server 的权限分界），
  由前端按标签展示，避免把某一版本的写法误当成通用写法。

权限依据（均经原厂官方文档核实）：
- MySQL 8.0  SHOW REPLICA STATUS 需要 REPLICATION CLIENT（或已弃用的 SUPER）。
- MariaDB    10.5 起 REPLICATION CLIENT 更名 BINLOG MONITOR；
             10.5.9 起 SHOW REPLICA STATUS 可用 REPLICA MONITOR。
- Oracle     SELECT_CATALOG_ROLE 覆盖 dba_* 数据字典与 v$ 固定视图；
             CDB/PDB 用公共用户（C## 前缀）或 PDB 本地用户；RAC 权限相同。
- PostgreSQL pg_monitor 是 pg_read_all_settings / pg_read_all_stats /
             pg_stat_scan_tables 的成员，仅允许读取监控视图与函数。
- SQL Server 2019 及更早需要 VIEW SERVER STATE；
             2022 及更高优先 VIEW SERVER PERFORMANCE STATE（子集角色）。

前端通过 ``/api/monitor/privilege-guide?db_type=<type>`` 获取结构化数据，
标题/说明/注意事项等文案经 ``title_key`` / ``note_keys`` 引用 i18n，
SQL 本体语言中立（关键字为英文），可一键复制。
"""

# 密码占位符（所有示例统一使用，禁止替换为真实密码后提交）
PASSWORD_PLACEHOLDER = '<YOUR_MONITOR_PASSWORD>'

# 推荐监控用户名（仅示例，使用者可自行替换；不强制）
SUGGESTED_USER = 'dbmon'


# ── 指南数据 ────────────────────────────────────────────────────────────────
# 每个指南 = label + sections 列表。
# section 字段：
#   title_key   : i18n 键（章节标题）
#   sql         : 参考 SQL 字符串（与 variants 二选一）
#   variants    : [{label_key, sql, note_keys}]（版本变体，与 sql 二选一）
#   note_keys   : [i18n 键]（该章节下方的安全/版本说明）
GUIDES = {

    # ── MySQL ────────────────────────────────────────────────────────────
    'mysql': {
        'label': 'MySQL',
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'SELECT VERSION();',
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': "SELECT user, host FROM mysql.user WHERE user = 'dbmon';",
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                # 注意：'dbmon'@'%' 中的字面 % 在 % 格式化字符串里须写成 %%
                'sql': ("CREATE USER IF NOT EXISTS 'dbmon'@'%%' "
                        "IDENTIFIED BY '%s';" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'sql': ("ALTER USER 'dbmon'@'%%' "
                        "IDENTIFIED BY '%s';" % PASSWORD_PLACEHOLDER),
            },
            {
                'title_key': 'webui.mg_sec_grant',
                'sql': ("GRANT PROCESS, REPLICATION CLIENT ON *.* TO 'dbmon'@'%';\n"
                        "GRANT SELECT ON performance_schema.* TO 'dbmon'@'%';"),
                'note_keys': ['webui.mg_note_mysql'],
            },
            {
                'title_key': 'webui.mg_sec_check',
                'sql': "SHOW GRANTS FOR 'dbmon'@'%';",
            },
        ],
    },

    # ── MariaDB ──────────────────────────────────────────────────────────
    'mariadb': {
        'label': 'MariaDB',
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'SELECT VERSION();',
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': "SELECT user, host FROM mysql.user WHERE user = 'dbmon';",
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                # 注意：'dbmon'@'%' 中的字面 % 在 % 格式化字符串里须写成 %%
                'sql': ("CREATE USER IF NOT EXISTS 'dbmon'@'%%' "
                        "IDENTIFIED BY '%s';" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'sql': ("ALTER USER 'dbmon'@'%%' "
                        "IDENTIFIED BY '%s';" % PASSWORD_PLACEHOLDER),
            },
            {
                'title_key': 'webui.mg_sec_grant',
                'variants': [
                    {
                        'label_key': 'webui.mg_var_mariadb_le',
                        'sql': ("GRANT PROCESS, REPLICATION CLIENT ON *.* TO 'dbmon'@'%';\n"
                                "GRANT SELECT ON performance_schema.* TO 'dbmon'@'%';"),
                    },
                    {
                        'label_key': 'webui.mg_var_mariadb_ge',
                        'sql': ("GRANT PROCESS, BINLOG MONITOR, REPLICA MONITOR ON *.* TO 'dbmon'@'%';\n"
                                "GRANT SELECT ON performance_schema.* TO 'dbmon'@'%';"),
                    },
                ],
                'note_keys': ['webui.mg_note_mariadb'],
            },
            {
                'title_key': 'webui.mg_sec_check',
                'sql': "SHOW GRANTS FOR 'dbmon'@'%';",
            },
        ],
    },

    # ── Oracle ───────────────────────────────────────────────────────────
    'oracle': {
        'label': 'Oracle',
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'SELECT banner FROM v$version;\nSHOW CON_NAME;',
                'note_keys': ['webui.mg_note_oracle_container'],
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': "SELECT username FROM dba_users WHERE username = 'DBMON';",
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                'sql': ("CREATE USER DBMON IDENTIFIED BY \"%s\";" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional', 'webui.mg_note_oracle_container'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'sql': 'ALTER USER DBMON IDENTIFIED BY "%s";' % PASSWORD_PLACEHOLDER,
            },
            {
                'title_key': 'webui.mg_sec_grant',
                'sql': ('GRANT CREATE SESSION TO DBMON;\n'
                        'GRANT SELECT_CATALOG_ROLE TO DBMON;'),
                'note_keys': ['webui.mg_note_oracle'],
            },
            {
                'title_key': 'webui.mg_sec_check',
                'sql': ("SELECT * FROM dba_sys_privs WHERE grantee = 'DBMON';\n"
                        "SELECT * FROM dba_role_privs WHERE grantee = 'DBMON';"),
            },
        ],
    },

    # ── PostgreSQL ───────────────────────────────────────────────────────
    'pg': {
        'label': 'PostgreSQL',
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'SELECT version();',
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': "SELECT rolname FROM pg_roles WHERE rolname = 'dbmon';",
            },
            {
                'title_key': 'webui.mg_sec_create',
                'sql': ("CREATE ROLE dbmon WITH LOGIN "
                        "PASSWORD '%s';" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'sql': "ALTER ROLE dbmon WITH PASSWORD '%s';" % PASSWORD_PLACEHOLDER,
            },
            {
                'title_key': 'webui.mg_sec_grant',
                'sql': 'GRANT pg_monitor TO dbmon;',
                'note_keys': ['webui.mg_note_pg'],
            },
            {
                'title_key': 'webui.mg_sec_check',
                'sql': ('SELECT r.rolname AS member_of\n'
                        'FROM pg_auth_members am\n'
                        'JOIN pg_roles r ON r.oid = am.roleid\n'
                        "JOIN pg_roles m ON m.oid = am.member\n"
                        "WHERE m.rolname = 'dbmon';"),
            },
        ],
    },

    # ── SQL Server ───────────────────────────────────────────────────────
    'sqlserver': {
        'label': 'SQL Server',
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'SELECT @@VERSION;',
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': "SELECT name FROM sys.server_principals WHERE name = 'dbmon';",
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                'sql': ("CREATE LOGIN [dbmon] WITH PASSWORD = '%s', "
                        "CHECK_POLICY = ON;" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'sql': "ALTER LOGIN [dbmon] WITH PASSWORD = '%s';" % PASSWORD_PLACEHOLDER,
            },
            {
                'title_key': 'webui.mg_sec_grant',
                'variants': [
                    {
                        'label_key': 'webui.mg_var_mssql_le',
                        'sql': 'GRANT VIEW SERVER STATE TO [dbmon];',
                    },
                    {
                        'label_key': 'webui.mg_var_mssql_ge',
                        'sql': 'GRANT VIEW SERVER PERFORMANCE STATE TO [dbmon];',
                    },
                ],
                'note_keys': ['webui.mg_note_sqlserver'],
            },
            {
                'title_key': 'webui.mg_sec_check',
                'sql': ('SELECT dp.name AS grantee, dp.class_desc, dp.permission_name\n'
                        'FROM sys.server_permissions dp\n'
                        'JOIN sys.server_principals p ON dp.grantee_principal_id = p.principal_id\n'
                        "WHERE p.name = 'dbmon';"),
            },
        ],
    },
}

# 指南章节统一追加的「安全注意事项」章节（所有数据库共用）
SECURITY_NOTE_KEYS = [
    'webui.mg_note_password',
    'webui.mg_note_minimal',
    'webui.mg_note_no_expand',
    'webui.mg_note_not_absolute',
    'webui.mg_note_degrade',
    'webui.mg_note_manual',
]

# db_type 归一化：JDBC / 兼容变体 → 基础指南键
_TYPE_ALIAS = {
    'oracle_jdbc': 'oracle',
    'sqlserver_jdbc': 'sqlserver',
}


def normalize_db_type(db_type):
    """把前端传入的 db_type 归一化为指南键（处理 _jdbc 等变体）。"""
    if not db_type:
        return ''
    key = str(db_type).strip().lower()
    return _TYPE_ALIAS.get(key, key)


def get_privilege_guide(db_type):
    """
    返回指定数据库类型的授权指南结构化数据。

    :param db_type: 前端下拉选中的数据库类型（如 mysql / oracle_jdbc / pg）
    :return: dict（含 label / sections）或 None（不支持的类型）
    """
    key = normalize_db_type(db_type)
    guide = GUIDES.get(key)
    if guide is None:
        return None
    # 统一在末尾附加安全注意事项章节（只存 i18n 键，文案由前端解析）
    sections = list(guide.get('sections', []))
    sections.append({
        'title_key': 'webui.mg_sec_notes',
        'note_keys': list(SECURITY_NOTE_KEYS),
    })
    return {
        'db_type': key,
        'label': guide.get('label', key),
        'suggested_user': SUGGESTED_USER,
        'password_placeholder': PASSWORD_PLACEHOLDER,
        'sections': sections,
    }


def supported_db_types():
    """返回受支持的指南键列表（归一化后的基础类型）。"""
    return sorted(GUIDES.keys())