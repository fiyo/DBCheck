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
- 不强制用户名：示例统一推荐 ``dbmon``（Oracle CDB 公共用户为 ``C##DBMON``），
  实际可由使用者自行替换。
- 版本/架构差异以 ``variants`` 表达（MariaDB / SQL Server 的权限分界，
  Oracle 的 CDB / PDB 双方案），由前端按标签展示，避免把某一版本的写法
  误当成通用写法。
- 「④ 修改密码」为**可选操作**：仅当确需重置时执行；已有监控用户默认不改密。

指南章节编号（全库统一）：
  ⓪ 指南信息（meta：适用版本/推荐用户名/默认连接库，非 SQL）
  ① 查询版本  ② 查询用户是否存在  ③ 创建用户  ④ 修改密码（可选）
  ⑤ 授予权限  ⑥ 核验权限  ⑦ 监控连接及采集验证  ⑧ 安全注意事项

权限依据（均经原厂官方文档核实）：
- MySQL 8.0/8.4  SHOW REPLICA STATUS / SHOW SLAVE STATUS 需要 REPLICATION CLIENT；
                 information_schema.processlist 查看他人线程需要 PROCESS；
                 performance_schema.events_statements_summary_by_digest 等摘要表
                 需要 performance_schema 上的 SELECT。
- MariaDB     10.5.2 起 REPLICATION CLIENT 更名 BINLOG MONITOR（旧语法仍兼容，
              MDEV-21743）；SHOW REPLICA STATUS 官方文档要求 REPLICA MONITOR；
              ≤ 10.4 沿用 REPLICATION CLIENT 写法。
- Oracle 19c SELECT_CATALOG_ROLE 覆盖 dba_* 数据字典与 v$ 固定视图，
             CREATE SESSION 用于基本连接；CDB 环境公共用户（C## 前缀）需
             CONTAINER=ALL 创建、GRANT ... CONTAINER=CURRENT 授权，
             如需跨 PDB 汇聚监控数据再执行 SET CONTAINER_DATA=ALL
             （要求当前容器为 CDB$ROOT 且 CONTAINER=CURRENT）；
             PDB 本地用户仅作用于所在 PDB。RAC 中 v$ 为实例本地、gv$ 跨实例，
             权限要求相同。
- PostgreSQL 10+ pg_monitor 是 pg_read_all_settings / pg_read_all_stats /
             pg_stat_scan_tables 的成员，仅允许读取监控视图与函数。
- SQL Server 2016-2019 的 DMV/状态采集需要 VIEW SERVER STATE；
             2022 (16.x)+ 官方文档对 sys.dm_exec_* 等状态视图改要求
             VIEW SERVER PERFORMANCE STATE（VIEW SERVER STATE 的子集权限），
             按版本二选一授予更窄的一个。
- 采集 SQL 与权限对应关系（源码核实）：MySQL/MariaDB 见
  modules/monitor/queries.py 与 screen_metrics.py（SHOW GLOBAL STATUS /
  information_schema.processlist / SHOW REPLICA|SLAVE STATUS /
  performance_schema 摘要表 / information_schema.tables）；PG 见
  pg_stat_database / pg_stat_activity / pg_stat_statements /
  pg_stat_replication / pg_locks / pg_database；Oracle 见 v$sysstat /
  dba_data_files / dba_free_space / v$dataguard_stats / v$session /
  v$database / v$instance / v$archive_dest / v$sql；SQL Server 见
  sys.dm_os_performance_counters / sys.dm_exec_requests /
  sys.dm_exec_sessions / sys.dm_exec_query_stats / sys.dm_exec_sql_text /
  sys.master_files。以上均被本指南所授权限覆盖，无需额外业务数据权限。

前端通过 ``/api/monitor/privilege-guide?db_type=<type>`` 获取结构化数据，
标题/说明/注意事项等文案经 ``title_key`` / ``note_keys`` 引用 i18n，
SQL 本体语言中立（关键字为英文），可一键复制。
"""

# 密码占位符（所有示例统一使用，禁止替换为真实密码后提交）
PASSWORD_PLACEHOLDER = '<YOUR_MONITOR_PASSWORD>'

# 推荐监控用户名（仅示例，使用者可自行替换；不强制）
SUGGESTED_USER = 'dbmon'

# Oracle CDB 公共用户推荐名（C## 前缀为 Oracle 多租户硬性要求）
SUGGESTED_USER_CDB = 'C##DBMON'


# ── 指南数据 ────────────────────────────────────────────────────────────────
# 每个指南 = label + meta + sections 列表。
# meta 字段（指南信息，⓪ 章节展示，值为 i18n 键）：
#   versions  : 适用版本
#   user      : 推荐用户名（CDB 公共用户场景用 SUGGESTED_USER_CDB）
#   default_db: 默认连接库/服务名
# section 字段：
#   title_key   : i18n 键（章节标题）
#   sql         : 参考 SQL 字符串（与 variants 二选一）
#   variants    : [{label_key, sql, note_keys}]（版本/架构变体，与 sql 二选一）
#   note_keys   : [i18n 键]（该章节下方的安全/版本说明）
GUIDES = {

    # ── MySQL ────────────────────────────────────────────────────────────
    'mysql': {
        'label': 'MySQL',
        'meta': {
            'versions_key': 'webui.mg_meta_mysql_versions',
            'user': SUGGESTED_USER,
            'default_db_key': 'webui.mg_meta_mysql_db',
        },
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'SELECT VERSION();',
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': ("SELECT user, host, account_locked\n"
                        "FROM mysql.user WHERE user = 'dbmon';"),
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                # 注意：'dbmon'@'%' 中的字面 % 在 % 格式化字符串里须写成 %%
                'sql': ("CREATE USER IF NOT EXISTS 'dbmon'@'%%' "
                        "IDENTIFIED BY '%s';" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional',
                              'webui.mg_note_host_scope'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'note_keys': ['webui.mg_note_password_optional'],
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
                'sql': ("SHOW GRANTS FOR 'dbmon'@'%';\n"
                        "SELECT privilege_type FROM information_schema.schema_privileges\n"
                        "WHERE grantee = 'dbmon' AND table_schema = 'performance_schema';"),
            },
            {
                'title_key': 'webui.mg_sec_verify',
                'sql': ("-- 以 dbmon 登录后逐条执行，应全部成功：\n"
                        "SHOW GLOBAL STATUS;\n"
                        "SELECT * FROM information_schema.processlist LIMIT 5;\n"
                        "SHOW REPLICA STATUS;   -- 8.0.22+；更旧版本用 SHOW SLAVE STATUS\n"
                        "SELECT * FROM performance_schema.events_statements_summary_by_digest\n"
                        "ORDER BY DIGEST_TEXT IS NULL LIMIT 1;"),
                'note_keys': ['webui.mg_note_verify_mysql'],
            },
        ],
    },

    # ── MariaDB ──────────────────────────────────────────────────────────
    'mariadb': {
        'label': 'MariaDB',
        'meta': {
            'versions_key': 'webui.mg_meta_mariadb_versions',
            'user': SUGGESTED_USER,
            'default_db_key': 'webui.mg_meta_mariadb_db',
        },
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': "SELECT VERSION();",
                'note_keys': ['webui.mg_note_mariadb_ps'],
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': ("SELECT user, host, password_locked\n"
                        "FROM mysql.user WHERE user = 'dbmon';"),
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                # 注意：'dbmon'@'%' 中的字面 % 在 % 格式化字符串里须写成 %%
                'sql': ("CREATE USER IF NOT EXISTS 'dbmon'@'%%' "
                        "IDENTIFIED BY '%s';" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional',
                              'webui.mg_note_host_scope'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'note_keys': ['webui.mg_note_password_optional'],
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
                'sql': ("SHOW GRANTS FOR 'dbmon'@'%';\n"
                        "SELECT privilege_type FROM information_schema.schema_privileges\n"
                        "WHERE grantee = 'dbmon' AND table_schema = 'performance_schema';"),
            },
            {
                'title_key': 'webui.mg_sec_verify',
                'sql': ("-- 以 dbmon 登录后逐条执行，应全部成功：\n"
                        "SHOW GLOBAL STATUS;\n"
                        "SELECT * FROM information_schema.processlist LIMIT 5;\n"
                        "SHOW REPLICA STATUS;   -- 10.5.2+ 推荐写法；更旧版本用 SHOW SLAVE STATUS\n"
                        "SELECT * FROM performance_schema.events_statements_summary_by_digest\n"
                        "ORDER BY DIGEST_TEXT IS NULL LIMIT 1;"),
                'note_keys': ['webui.mg_note_verify_mariadb'],
            },
        ],
    },

    # ── Oracle ───────────────────────────────────────────────────────────
    # CDB / PDB 双方案：公共用户（C##DBMON，CONTAINER=ALL）与
    # PDB 本地用户（DBMON）分列，按架构选择其一，不要重复创建。
    'oracle': {
        'label': 'Oracle',
        'meta': {
            'versions_key': 'webui.mg_meta_oracle_versions',
            'user': SUGGESTED_USER_CDB + ' / ' + SUGGESTED_USER,
            'default_db_key': 'webui.mg_meta_oracle_db',
        },
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': "SELECT banner FROM v$version;\nSHOW CON_NAME;",
                'note_keys': ['webui.mg_note_oracle_container'],
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'variants': [
                    {
                        'label_key': 'webui.mg_var_oracle_cdb',
                        'sql': ("-- 在 CDB$ROOT 执行（公共用户存于 CDB 级视图）\n"
                                "SELECT username FROM cdb_users WHERE username = 'C##DBMON';"),
                    },
                    {
                        'label_key': 'webui.mg_var_oracle_pdb',
                        'sql': ("-- 切换到目标 PDB 后执行（本地用户存于 PDB 级视图）\n"
                                "SELECT username FROM dba_users WHERE username = 'DBMON';"),
                    },
                ],
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                'variants': [
                    {
                        'label_key': 'webui.mg_var_oracle_cdb',
                        'sql': ("-- 在 CDB$ROOT 执行；C## 前缀为多租户硬性要求\n"
                                "CREATE USER C##DBMON IDENTIFIED BY \"%s\" CONTAINER=ALL;"
                                % PASSWORD_PLACEHOLDER),
                    },
                    {
                        'label_key': 'webui.mg_var_oracle_pdb',
                        'sql': ("-- 先切换容器：ALTER SESSION SET CONTAINER = <PDB名>;\n"
                                "CREATE USER DBMON IDENTIFIED BY \"%s\";" % PASSWORD_PLACEHOLDER),
                    },
                ],
                'note_keys': ['webui.mg_note_username_optional',
                              'webui.mg_note_oracle_container'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'note_keys': ['webui.mg_note_password_optional'],
                'variants': [
                    {
                        'label_key': 'webui.mg_var_oracle_cdb',
                        # CDB 公共用户改密须 CONTAINER=ALL（跨所有容器生效）
                        'sql': ('ALTER USER C##DBMON IDENTIFIED BY "%s" CONTAINER=ALL;'
                                % PASSWORD_PLACEHOLDER),
                    },
                    {
                        'label_key': 'webui.mg_var_oracle_pdb',
                        'sql': 'ALTER USER DBMON IDENTIFIED BY "%s";' % PASSWORD_PLACEHOLDER,
                    },
                ],
            },
            {
                'title_key': 'webui.mg_sec_grant',
                'variants': [
                    {
                        'label_key': 'webui.mg_var_oracle_cdb',
                        'sql': ("-- 在 CDB$ROOT 执行；GRANT 用 CONTAINER=CURRENT\n"
                                "GRANT CREATE SESSION TO C##DBMON CONTAINER=CURRENT;\n"
                                "GRANT SELECT_CATALOG_ROLE TO C##DBMON CONTAINER=CURRENT;\n"
                                "-- 可选：仅当确需公共用户跨 PDB 汇聚采集 v$/dba_ 数据时执行\n"
                                "-- （要求当前容器为 CDB$ROOT；ALL 含当前及未来 PDB）\n"
                                "ALTER USER C##DBMON SET CONTAINER_DATA=ALL CONTAINER=CURRENT;"),
                    },
                    {
                        'label_key': 'webui.mg_var_oracle_pdb',
                        'sql': ("-- 在目标 PDB 内执行\n"
                                "GRANT CREATE SESSION TO DBMON;\n"
                                "GRANT SELECT_CATALOG_ROLE TO DBMON;"),
                    },
                ],
                'note_keys': ['webui.mg_note_oracle'],
            },
            {
                'title_key': 'webui.mg_sec_check',
                'variants': [
                    {
                        'label_key': 'webui.mg_var_oracle_cdb',
                        'sql': ("-- 在 CDB$ROOT 执行\n"
                                "SELECT * FROM cdb_sys_privs WHERE grantee = 'C##DBMON';\n"
                                "SELECT * FROM cdb_role_privs WHERE grantee = 'C##DBMON';\n"
                                "SELECT * FROM dba_container_data WHERE grantee = 'C##DBMON';"),
                    },
                    {
                        'label_key': 'webui.mg_var_oracle_pdb',
                        'sql': ("-- 在目标 PDB 内执行\n"
                                "SELECT * FROM dba_sys_privs WHERE grantee = 'DBMON';\n"
                                "SELECT * FROM dba_role_privs WHERE grantee = 'DBMON';\n"
                                "SELECT * FROM dba_tab_privs WHERE grantee = 'DBMON';"),
                    },
                ],
                'note_keys': ['webui.mg_note_oracle_role_check'],
            },
            {
                'title_key': 'webui.mg_sec_verify',
                'sql': ("-- 查服务名（CDB$ROOT 执行；PDB 方案用其对应服务名连接）\n"
                        "SELECT name FROM v$active_services;\n"
                        "-- 以 DBMON/C##DBMON 登录后逐条执行，应全部成功：\n"
                        "SELECT * FROM v$sysstat WHERE ROWNUM <= 5;\n"
                        "SELECT * FROM v$database;\n"
                        "SELECT * FROM v$instance;\n"
                        "SELECT file_name FROM dba_data_files WHERE ROWNUM <= 5;\n"
                        "SELECT free_bytes FROM dba_free_space WHERE ROWNUM <= 5;\n"
                        "SELECT * FROM v$session WHERE ROWNUM <= 5;\n"
                        "SELECT sql_text FROM v$sql WHERE ROWNUM <= 5;"),
                'note_keys': ['webui.mg_note_verify_oracle'],
            },
        ],
    },

    # ── PostgreSQL ───────────────────────────────────────────────────────
    'pg': {
        'label': 'PostgreSQL',
        'meta': {
            'versions_key': 'webui.mg_meta_pg_versions',
            'user': SUGGESTED_USER,
            'default_db_key': 'webui.mg_meta_pg_db',
        },
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'SELECT version();',
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': ("SELECT rolname, rolsuper, rolcanlogin\n"
                        "FROM pg_roles WHERE rolname = 'dbmon';"),
            },
            {
                'title_key': 'webui.mg_sec_create',
                'sql': ("CREATE ROLE dbmon WITH LOGIN "
                        "PASSWORD '%s';" % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'note_keys': ['webui.mg_note_password_optional'],
                'sql': "ALTER ROLE dbmon WITH PASSWORD '%s';" % PASSWORD_PLACEHOLDER,
            },
            {
                'title_key': 'webui.mg_sec_grant',
                'sql': ("GRANT pg_monitor TO dbmon;\n"
                        "-- 加固：显式剥夺高级属性并强制只读会话（可选但推荐）\n"
                        "ALTER ROLE dbmon NOSUPERUSER NOCREATEDB NOCREATEROLE "
                        "NOREPLICATION NOBYPASSRLS;\n"
                        "ALTER ROLE dbmon SET default_transaction_read_only = on;"),
                'note_keys': ['webui.mg_note_pg'],
            },
            {
                'title_key': 'webui.mg_sec_check',
                'sql': ("SELECT r.rolname AS member_of\n"
                        "FROM pg_auth_members am\n"
                        "JOIN pg_roles r ON r.oid = am.roleid\n"
                        "JOIN pg_roles m ON m.oid = am.member\n"
                        "WHERE m.rolname = 'dbmon';\n"
                        "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, "
                        "rolreplication FROM pg_roles WHERE rolname = 'dbmon';"),
                'note_keys': ['webui.mg_note_pg_role_check'],
            },
            {
                'title_key': 'webui.mg_sec_verify',
                'sql': ("-- 查可连接的库名（默认连接 postgres，也可指向业务库）\n"
                        "SELECT datname FROM pg_database WHERE datistemplate = false;\n"
                        "-- 以 dbmon 登录后逐条执行，应全部成功：\n"
                        "SELECT * FROM pg_stat_database LIMIT 5;\n"
                        "SELECT * FROM pg_stat_activity;\n"
                        "SELECT * FROM pg_stat_statements LIMIT 5;  -- 需已安装扩展，未装则该项降级\n"
                        "SELECT * FROM pg_locks LIMIT 5;"),
                'note_keys': ['webui.mg_note_verify_pg'],
            },
        ],
    },

    # ── SQL Server ───────────────────────────────────────────────────────
    'sqlserver': {
        'label': 'SQL Server',
        'meta': {
            'versions_key': 'webui.mg_meta_mssql_versions',
            'user': SUGGESTED_USER,
            'default_db_key': 'webui.mg_meta_mssql_db',
        },
        'sections': [
            {
                'title_key': 'webui.mg_sec_version',
                'sql': 'USE master;\nSELECT @@VERSION;',
            },
            {
                'title_key': 'webui.mg_sec_exists',
                'sql': ("SELECT name, type_desc, is_disabled\n"
                        "FROM sys.sql_logins WHERE name = 'dbmon';"),
                'note_keys': ['webui.mg_note_exists_admin'],
            },
            {
                'title_key': 'webui.mg_sec_create',
                'sql': ("CREATE LOGIN [dbmon] WITH PASSWORD = '%s', "
                        "DEFAULT_DATABASE = [master], CHECK_POLICY = ON;"
                        % PASSWORD_PLACEHOLDER),
                'note_keys': ['webui.mg_note_username_optional'],
            },
            {
                'title_key': 'webui.mg_sec_password',
                'note_keys': ['webui.mg_note_password_optional'],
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
                        "WHERE p.name = 'dbmon';\n"
                        '-- 同时核对是否被意外加入服务器角色：\n'
                        'SELECT r.name AS role_name\n'
                        'FROM sys.server_role_members rm\n'
                        'JOIN sys.server_principals r ON rm.role_principal_id = r.principal_id\n'
                        'JOIN sys.server_principals m ON rm.member_principal_id = m.principal_id\n'
                        "WHERE m.name = 'dbmon';"),
                'note_keys': ['webui.mg_note_sqlserver_role_check'],
            },
            {
                'title_key': 'webui.mg_sec_verify',
                'sql': ("-- 查可连接的库名\n"
                        "SELECT name FROM sys.databases WHERE state = 0;\n"
                        "-- 以 dbmon 登录后逐条执行，应全部成功：\n"
                        "SELECT * FROM sys.dm_os_performance_counters;\n"
                        "SELECT * FROM sys.dm_exec_requests;\n"
                        "SELECT * FROM sys.dm_exec_sessions;\n"
                        "SELECT * FROM sys.dm_exec_query_stats;\n"
                        "SELECT name FROM sys.master_files;"),
                'note_keys': ['webui.mg_note_verify_sqlserver'],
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
    :return: dict（含 label / meta / sections）或 None（不支持的类型）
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
        'meta': dict(guide.get('meta', {})),
        'sections': sections,
    }


def supported_db_types():
    """返回受支持的指南键列表（归一化后的基础类型）。"""
    return sorted(GUIDES.keys())