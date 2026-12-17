#!/usr/bin/env python3
# -*- coding:utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
SQL Server 数据库巡检模块 - 基于 BaseInspectionEngine 重构版本

使用方式：
    from modules.entrypoints.main_sqlserver import SQLServerInspector
    inspector = SQLServerInspector(host, port, user, password, database, ssh_info)
    ok, ver = inspector.connect()
    if ok:
        inspector.collect_data()
        inspector.generate_report(output_file, inspector_name)
"""

import os
from modules.inspection.engine import BaseInspectionEngine
from modules.core import entry


class SQLServerInspector(BaseInspectionEngine):
    """
    SQL Server 数据库巡检器 - 继承 BaseInspectionEngine
    
    只需实现 connect() 方法，其他逻辑全部在基类中！
    """
    
    def __init__(self, host, port, user, password, database=None, ssh_info=None, template_id=None):
        """
        初始化 SQL Server 巡检器

        :param host: SQL Server 服务器 IP 地址或主机名
        :param port: SQL Server 服务端口（默认 1433）
        :param user: SQL Server 登录用户名
        :param password: SQL Server 登录密码
        :param database: 要连接的数据库名（可选）
        :param ssh_info: SSH 连接信息字典（可选）
        :param template_id: 巡检模板 ID（可选，指定后使用对应模板的 SQL）
        """
        super().__init__(host, port, user, password, database, ssh_info, template_id)
        self.db_type = 'sqlserver'
    
    def connect(self):
        """
        连接 SQL Server 数据库

        返回:
            (ok, version) - ok 为 True 时 version 是版本号，否则是错误信息
        """
        import pyodbc
        # 模块级缓存驱动列表，避免每次连接都调用 pyodbc.drivers()
        if not hasattr(SQLServerInspector, '_cached_drivers'):
            installed = [d for d in pyodbc.drivers() if d.strip()]
            SQLServerInspector._cached_drivers = installed
        installed_drivers = SQLServerInspector._cached_drivers
        # 优先匹配包含 "SQL Server" 的驱动名（不区分大小写）
        sqlserver_drivers = [d for d in installed_drivers if 'sql server' in d.lower()]
        if not sqlserver_drivers:
            # 兜底：尝试常见预设名
            fallback = ['ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server',
                        'ODBC Driver 13 for SQL Server', 'SQL Server']
            sqlserver_drivers = [d for d in fallback if d in installed_drivers] or fallback
        last_err = ''
        for driver_name in sqlserver_drivers:
            try:
                conn_str = (
                    f"DRIVER={{{driver_name}}};"
                    f"SERVER={self.host},{self.port};"
                    f"UID={self.user};"
                    f"PWD={self.password};"
                    f"TrustServerCertificate=yes;"
                    f"Connection Timeout=5;"
                )
                if self.database:
                    conn_str += f"Database={self.database};"
                self.conn = pyodbc.connect(conn_str)
                # NTEXT 类型(-16) pyodbc 默认不支持，注册 converter
                self.conn.add_output_converter(-16, lambda data: data.decode('utf-16-le') if data else '')
                self.cursor = self.conn.cursor()
                self.cursor.execute("SELECT @@VERSION")
                ver = self.cursor.fetchone()[0]
                return True, ver
            except Exception as e:
                last_err = str(e)
                # #104：本轮驱动可能已建连，只是 @@VERSION 查询失败；重试前
                # 必须关闭，否则旧连接被 self.conn 覆盖后成为库端空挂会话。
                try:
                    if self.conn is not None:
                        self.conn.close()
                except Exception:
                    pass
                self.conn = None
                self.cursor = None
                continue
        return False, f"无法连接 SQL Server：已尝试的驱动均失败。系统已安装 ODBC 驱动：{', '.join(installed_drivers) if installed_drivers else '无'}。最后错误：{last_err}。请确认驱动已正确安装（下载：https://learn.microsoft.com/zh-cn/sql/connect/odbc/download-odbc-driver-for-sql-server）"


# ── 保留原有 API 兼容性（供 web_ui.py 旧代码调用）────────────────────
def getData(ip, port, user, password, database=None, ssh_info=None, label=None, template_id=None):
    """
    原有 API - 创建 SQLServerInspector 实例
    
    注意：这个函数在重构过程中保留，用于兼容 web_ui.py 中的旧代码。
    新代码应该直接使用 SQLServerInspector 类。
    """
    inspector = SQLServerInspector(ip, port, user, password, database, ssh_info, template_id)
    ok, ver = inspector.connect()
    if not ok:
        return None
    # 为了兼容旧代码，返回一个对象，其中包含 conn_db2 属性
    class CompatWrapper:
        def __init__(self, inspector):
            self.inspector = inspector
            self.conn_db2 = inspector.conn
        def checkdb(self, sqlfile=''):
            self.inspector.collect_data()
            return self.inspector.context
        def generate_report(self, output_file, inspector_name="Jack"):
            return self.inspector.generate_report(output_file, inspector_name)
    return CompatWrapper(inspector)

def main():
    """SQL Server 巡检 CLI 入口"""
    entry.ensure_bootstrapped('sqlserver')
    import getpass

    print(u"SQL Server 数据库巡检")
    print(u"=" * 50)

    host = input(u"主机地址 [localhost]: ") or "localhost"
    port = int(input(u"端口 [1433]: ") or 1433)
    user = input(u"用户名: ")
    if not user:
        print(u"用户名不能为空"); return
    password = getpass.getpass(u"密码: ")
    database = input(u"数据库名 [master]: ") or "master"

    inspector = SQLServerInspector(host, port, user, password, database)
    ok, ver = inspector.connect()
    if not ok:
        print(u"连接失败: {}".format(ver)); return
    print(u"连接成功: {}".format(ver))

    inspector.collect_data()
    name = "{}_{}".format(host, port)
    output = "SQLServer_Inspection_Report_{}.docx".format(name)
    inspector.generate_report(output, name)
    print(u"报告已生成: {}".format(output))


if __name__ == '__main__':
    main()
