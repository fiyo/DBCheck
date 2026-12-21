# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
统一 JDBC 连接层（jdbc_connector）

目标：所有走 JDBC 的数据库类型（8 类：6 个 JDBC 插件 + 核心内置 dm/gbase）
共用同一套连接方法 —— 每种库只差「连接串模板 + 驱动类」，其余全部统一：

  - 驱动解析：driver_registry.resolve_jdbc_driver_jars（驱动管理优先，目录兜底）
  - JVM 启动：addClassPath 必须在 startJVM 之前；JVM 已启动则补 classpath
  - 建连：jaydebeapi.connect(driver_class, jdbc_url, [user, password], jars)
  - 报错规范化：统一返回 (conn, meta) / (None, err)

注册表 JDBC_PROFILES 的 key 是「巡检/数据源分派令牌」（与前端下拉、plugin.json
db_type 一致）：oracle_jdbc / sqlserver_jdbc / db2 / hgdb / clickhouse / uxdb /
dm / gbase。新增 JDBC 类型只需在 driver_registry 登记驱动 + 本表加一行模板。
"""
from __future__ import annotations

import os
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from modules.driver_registry import JDBC_PLUGIN_TO_CATALOG, resolve_jdbc_driver_jars

# ═══════════════════════════════════════════════════════════════════════════
# 注册表：分派令牌 → 连接串模板
# 模板占位符：{host} {port} {db} {service} {server}；None/空 的段自动回退默认
# ═══════════════════════════════════════════════════════════════════════════
# MySQL 协议系 JDBC 类型：统一补 connectTimeout/socketTimeout（#104）。
# GBase 8a MPP 以 MySQL 协议（默认 5258）接入，通常登记为 mysql/tidb/oceanbase，
# 因此这些类型必须自带超时，否则巡检子进程挂住时库端会话一直不释放。
MYSQL_JDBC_TIMEOUT_TYPES = frozenset({
    'mysql', 'mariadb', 'tidb', 'oceanbase', 'tdsqlc', 'tdsqlc_mysql',
})
# DriverManager 全局登录超时（秒），覆盖 JPype / jaydebeapi 两种模式的全部驱动。
JDBC_LOGIN_TIMEOUT_S = 15

JDBC_PROFILES: Dict[str, Dict[str, Any]] = {
    'oracle_jdbc': {
        'driver_class': 'oracle.jdbc.driver.OracleDriver',
        # use_sid=True 时走 @host:port:SID 旧格式（见 build_jdbc_url 特判）
        'url': 'jdbc:oracle:thin:@//{host}:{port}/{service}',
        'port': 1521,
        # 默认服务名必须与「数据源测试连接」口径一致：
        # app.py::_ct_oracle_jdbc 用 data.get('service_name') or 'ORCL'，
        # 插件 OracleJdbcInspector 默认也是 ORCL。此前这里写死 ORCLCDB，
        # 服务名留空时测试连接用 ORCL 成功、监控大屏/首页采集用 ORCLCDB
        # 报 ORA-12514（listener 不认识该服务）→ 误判宕机。
        'service_default': 'ORCL',
    },
    'sqlserver_jdbc': {
        'driver_class': 'com.microsoft.sqlserver.jdbc.SQLServerDriver',
        # encrypt/trust/instance_name 逻辑在 build_jdbc_url 特判（SQL Server 细节多）
        'url': 'jdbc:sqlserver://{host}:{port};databaseName={db}',
        'port': 1433,
        'db_default': 'master',
    },
    'db2': {
        'driver_class': 'com.ibm.db2.jcc.DB2Driver',
        'url': 'jdbc:db2://{host}:{port}/{db}',
        'port': 50000,
    },
    'hgdb': {
        # HGDB 与 PostgreSQL 线协议兼容。项目未捆绑 HighGo 专属驱动
        # （com.highgo.jdbc.Driver，仅在 HgdbJdbc-*.jar 内），故统一走标准
        # PostgreSQL JDBC 驱动（org.postgresql.Driver + jdbc:postgresql://），
        # 对 HGDB 实例可直接连通（与 ivorysql 处理方式一致）。
        'driver_class': 'org.postgresql.Driver',
        'url': 'jdbc:postgresql://{host}:{port}/{db}',
        'port': 5866,
        'db_default': 'highgo',
    },
    'clickhouse': {
        'driver_class': 'com.clickhouse.jdbc.ClickHouseDriver',
        'url': 'jdbc:clickhouse://{host}:{port}/{db}',
        'port': 8123,
        'db_default': 'default',
    },
    'uxdb': {
        'driver_class': 'com.uxsino.uxdb.Driver',
        'url': 'jdbc:uxdb://{host}:{port}/{db}',
        'port': 33060,
    },
    'ivorysql': {
        # IvorySQL 兼容 PostgreSQL 协议：用标准 PG 驱动 + jdbc:postgresql://
        'driver_class': 'org.postgresql.Driver',
        'url': 'jdbc:postgresql://{host}:{port}/{db}',
        'port': 5432,
        'db_default': 'ivorysql',
    },
    'halodb': {
        # HaloDB（羲和）兼容 PostgreSQL 协议：用标准 PG 驱动 + jdbc:postgresql://
        'driver_class': 'org.postgresql.Driver',
        'url': 'jdbc:postgresql://{host}:{port}/{db}',
        'port': 5432,
        'db_default': 'halo',
    },
    'vastbase': {
        # Vastbase G100（海量数据库）基于 openGauss 内核，兼容 openGauss JDBC。
        # 驱动复用驱动管理中的 opengauss jar（org.opengauss.Driver + jdbc:opengauss://）。
        'driver_class': 'org.opengauss.Driver',
        'url': 'jdbc:opengauss://{host}:{port}/{db}',
        'port': 5432,
        'db_default': 'vastbase',
    },
    'pg': {
        'driver_class': 'org.postgresql.Driver',
        'url': 'jdbc:postgresql://{host}:{port}/{db}',
        'port': 5432,
        'db_default': 'postgres',
    },
    'kingbase': {
        # KingbaseES V8 官方驱动/URL（kingbase8 协议）。
        # 注意：jar 内真实驱动类为 com.kingbase8.Driver（非 com.kingbase8.jdbc.Driver，
        # 后者是文档常见笔误，实测不在 jar 中，2026-08-19 修正）。
        'driver_class': 'com.kingbase8.Driver',
        'url': 'jdbc:kingbase8://{host}:{port}/{db}',
        'port': 54321,
        'db_default': 'kingbase',
    },
    'yashandb': {
        'driver_class': 'com.yashandb.jdbc.Driver',
        'url': 'jdbc:yashandb://{host}:{port}/{db}',
        'port': 1688,
        'db_default': 'yashandb',
    },
    'mysql': {
        'driver_class': 'com.mysql.cj.jdbc.Driver',
        'url': 'jdbc:mysql://{host}:{port}/{db}',
        'port': 3306,
        'db_default': 'mysql',
    },
    'mariadb': {
        'driver_class': 'org.mariadb.jdbc.Driver',
        'url': 'jdbc:mariadb://{host}:{port}/{db}',
        'port': 3306,
        'db_default': 'mysql',
    },
    'tidb': {
        # TiDB 兼容 MySQL 协议：用 MySQL Connector/J + jdbc:mysql://
        'driver_class': 'com.mysql.cj.jdbc.Driver',
        'url': 'jdbc:mysql://{host}:{port}/{db}',
        'port': 4000,
        'db_default': 'mysql',
    },
    'oceanbase': {
        # OceanBase MySQL 租户：database 指向租户名；不指定时连到租户（无 db 段）
        'driver_class': 'com.oceanbase.jdbc.Driver',
        'url': 'jdbc:oceanbase://{host}:{port}/{db}',
        'port': 2881,
        'db_default': '',
    },
    'dm': {
        'driver_class': 'dm.jdbc.driver.DmDriver',
        'url': 'jdbc:dm://{host}:{port}',
        'port': 5236,
        'db_default': 'DAMENG',
    },
    'gbase': {
        'driver_class': 'com.gbasedbt.jdbc.Driver',
        'url': 'jdbc:gbasedbt-sqli://{host}:{port}/{db}:GBASEDBTSERVER={server};',
        'port': 9088,
        'db_default': 'gbase01',
        'server_default': 'gbase01',
    },
}

# 需要隔离到 JVM 子进程的 JDBC 类型全集（与 jdbc_inspection_cli.JVM_INSPECTION_DB_TYPES 对齐，
# 供调用方快速判定；单一事实来源在 driver_registry.JDBC_PLUGIN_TO_CATALOG）。
JDBC_DB_TYPES: Tuple[str, ...] = tuple(JDBC_PROFILES.keys())


# ═══════════════════════════════════════════════════════════════════════════
# JAVA_HOME 探测（与 main_gbase / 各插件的探测逻辑合并后的统一版本）
# ═══════════════════════════════════════════════════════════════════════════
def _is_java_home(path: str) -> bool:
    """判断目录是否为含可用 JVM 的 JDK/JRE 根。

    布局差异（平台相关，务必分别处理，否则会认不出合法 JVM）：
      - Windows：jvm.dll 在 ``bin/server/``（JDK）或 ``jre/bin/server/``（JRE 8）；
      - Linux：  libjvm.so 在 ``lib/server/``（JDK9+/JRE 通用），JDK8 另见于
                 ``jre/lib/<arch>/server`` / ``lib/<arch>/server``；
      - macOS：  libjvm.dylib 在 ``lib/server/``。
    历史坑：旧实现 Linux 分支误用 Windows 的 ``bin/server`` 相对路径查 libjvm.so，
    导致所有 Linux JVM（含 Docker 内 Debian ``default-jre``）均被判为非法 →
    Oracle 在 Linux/Docker 上永远找不到 JVM。本条为根治。
    """
    if not os.path.isdir(path):
        return False
    if sys.platform == 'win32':
        _cands = (
            os.path.join('bin', 'server', 'jvm.dll'),
            os.path.join('jre', 'bin', 'server', 'jvm.dll'),
        )
    else:
        _cands = (
            os.path.join('lib', 'server', 'libjvm.so'),
            os.path.join('jre', 'lib', 'server', 'libjvm.so'),
            os.path.join('jre', 'lib', 'amd64', 'server', 'libjvm.so'),
            os.path.join('lib', 'amd64', 'server', 'libjvm.so'),
        )
        if sys.platform == 'darwin':
            _cands = _cands + (os.path.join('lib', 'server', 'libjvm.dylib'),)
    for _rel in _cands:
        if os.path.isfile(os.path.join(path, _rel)):
            return True
    return False


def _java_home_sort_key(path: str):
    """候选排序：老驱动兼容优先——JDK 8（ojdbc6/Connector/J 5.x 只认 ≤8）
    > 11 > 17 > 其他，同级按目录名稳定排序。"""
    _n = os.path.basename(path.rstrip('\\/')).lower()
    if '1.8' in _n or '-8' in _n or 'jdk8' in _n:
        _pri = 0
    elif '-11' in _n or 'jdk-11' in _n or '_11' in _n:
        _pri = 1
    elif '-17' in _n or 'jdk-17' in _n or '_17' in _n:
        _pri = 2
    else:
        _pri = 3
    return (_pri, _n)


def detect_java_home() -> Optional[str]:
    """探测 JAVA_HOME：返回可用 JVM 的 JDK/JRE 根目录，None 表示未找到。

    探测顺序（前者命中即返回）：
      1) 环境变量 JAVA_HOME / JRE_HOME（显式配置，目录存在即尊重）；
      2) 常见固定路径（含 jdk-17/11/1.8、Microsoft/Adoptium/Zulu）；
      3) ProgramFiles 系目录通配扫描——覆盖 Oracle JDK 8 默认命名
         ``jdk1.8.0_xxx``、32 位 ``(x86)`` 目录及 Adoptium/Zulu/Corretto/
         BellSoft/Microsoft 下的嵌套版本目录（历史盲区：装了 JDK 8 但
         未配 JAVA_HOME 也扫不到，导致用户误判"没装 JDK"）；
      4) PATH 里的 java 可执行文件反推（javapath 等 shim 会因校验不过
         被自然淘汰）。
    """
    _env = os.environ.get('JAVA_HOME') or os.environ.get('JRE_HOME')
    if _env and os.path.isdir(_env):
        return _env

    # 2) 常见固定路径
    if sys.platform == 'win32':
        _candidates = [
            r'C:\Program Files\Java\jdk-17',
            r'C:\Program Files\Java\jdk-11',
            r'C:\Program Files\Java\jdk-1.8',
            r'C:\Program Files\Java\jre-1.8',
            r'C:\Program Files\Microsoft\jdk-17.0.12.7-hotspot',
            r'C:\Program Files\Eclipse Adoptium',
            r'C:\Program Files\Zulu',
        ]
        for _base in _candidates:
            if os.path.isdir(_base):
                if _is_java_home(_base):
                    return _base
                # Adoptium/Zulu 下有多版本子目录，取第一个可用
                try:
                    for _sub in sorted(os.listdir(_base)):
                        _p = os.path.join(_base, _sub)
                        if _is_java_home(_p):
                            return _p
                except OSError:
                    pass
    else:
        for _cand in ('/usr/lib/jvm/java-17-openjdk', '/usr/lib/jvm/java-11-openjdk',
                      '/usr/lib/jvm/java-8-openjdk', '/usr/lib/jvm/default-java'):
            if os.path.isdir(_cand):
                return _cand
        # Linux：常见非标准安装路径通配扫描（openjdk 之外的场景——
        # 国产 JDK 如 Tencent Kona / Alibaba Dragonwell / Huawei Bisheng、
        # Oracle JDK，以及 /opt、/usr/java 等自定义安装根；这些在服务器
        # 部署场景下非常普遍，只查固定 4 路径会漏掉，导致 libjvm.so 找不到）
        _hit = _glob_scan_java([
            '/usr/lib/jvm', '/opt', '/usr/java', '/usr/local', '/usr/local/java',
            '/srv', '/root',
        ])
        if _hit:
            return _hit

    if sys.platform != 'win32':
        # Linux 上 PATH 反推兜底
        return _detect_from_path()

    # 3) Windows：ProgramFiles 系目录通配扫描（两级：发行商目录/版本目录）
    _pf = os.environ.get('ProgramFiles', r'C:\Program Files')
    _pf86 = os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
    _hit = _glob_scan_java([
        os.path.join(_pf, 'Java'), os.path.join(_pf86, 'Java'),
        os.path.join(_pf, 'Eclipse Adoptium'), os.path.join(_pf, 'Eclipse Foundation'),
        os.path.join(_pf, 'Zulu'), os.path.join(_pf, 'Amazon Corretto'),
        os.path.join(_pf, 'BellSoft'), os.path.join(_pf, 'Microsoft'),
    ])
    if _hit:
        return _hit

    # 4) PATH 里的 java 反推
    return _detect_from_path()


def _glob_scan_java(bases: List[str]) -> Optional[str]:
    """在给定发行商/安装器根目录列表下通配扫描可用 JDK/JRE（两级深）。

    命中多个时按 _java_home_sort_key 择优（JDK 8 优先，兼容老驱动）。
    """
    _hits = []
    for _base in bases:
        try:
            if not os.path.isdir(_base):
                continue
            for _sub in sorted(os.listdir(_base)):
                _p = os.path.join(_base, _sub)
                if not os.path.isdir(_p):
                    continue
                if _is_java_home(_p):
                    _hits.append(_p)
                    continue
                # 发行商下再嵌一层版本目录（Zulu zulu-17/…、Corretto 等）
                try:
                    for _s2 in sorted(os.listdir(_p)):
                        _p2 = os.path.join(_p, _s2)
                        if _is_java_home(_p2):
                            _hits.append(_p2)
                except OSError:
                    pass
        except OSError:
            pass
    if _hits:
        _hits.sort(key=_java_home_sort_key)
        return _hits[0]
    return None


def _detect_from_path() -> Optional[str]:
    """从 PATH 中的 java 可执行文件反推 JAVA_HOME（最后兜底）。"""
    try:
        import shutil
        _exe = shutil.which('java')
        if _exe:
            # <home>\bin\java.exe → 上推两级；javapath 等 shim 因
            # _is_java_home 校验不过被自然淘汰
            _home = os.path.dirname(os.path.dirname(os.path.abspath(_exe)))
            if _is_java_home(_home):
                return _home
    except Exception:  # noqa: BLE001
        pass
    return None


def setup_jvm_env() -> None:
    """设置 JAVA_HOME / PATH，供 startJVM 使用（幂等）。"""
    _java_home = detect_java_home()
    if _java_home:
        os.environ['JAVA_HOME'] = _java_home
        # 把 jvm.dll 所在目录加入 PATH（Windows 需要）：
        # JDK 9+ 在 bin/server，JDK 8 在 jre/bin/server
        for _rel in (os.path.join('bin', 'server'), os.path.join('jre', 'bin', 'server')):
            _jvm_dir = os.path.join(_java_home, _rel)
            if os.path.isfile(os.path.join(_jvm_dir, 'jvm.dll')):
                os.environ['PATH'] = _jvm_dir + os.pathsep + os.environ.get('PATH', '')
                break


# ═══════════════════════════════════════════════════════════════════════════
# 连接串构造：每种库只差这里
# ═══════════════════════════════════════════════════════════════════════════
def build_jdbc_url(
    db_type: str,
    host: str,
    port: Optional[int] = None,
    database: Optional[str] = None,
    service_name: Optional[str] = None,
    sid: Optional[str] = None,
    use_sid: bool = False,
    gbase_server_name: Optional[str] = None,
    encrypt: Optional[bool] = None,
    trust_server_certificate: Optional[bool] = None,
    jdbc_url: Optional[str] = None,
    **extra: Any,
) -> str:
    """按分派令牌构造 JDBC URL。

    - jdbc_url 非空 → 原样透传（支持用户自定义/多主机/故障转移，调用方自行保证格式）
    - 否则按 JDBC_PROFILES[db_type].url 模板填充；未知类型回退
      ``jdbc:<db_type>://host:port`` 最简格式（仍可连，报错信息友好）。
    - sid：Oracle 旧格式 SID 的独立字段（use_sid=True 时优先于 service_name）。
    """
    if jdbc_url and str(jdbc_url).strip():
        _u = str(jdbc_url).strip()
        # HGDB 现统一走标准 PostgreSQL 驱动（org.postgresql.Driver），其
        # acceptsURL 只认 jdbc:postgresql: 前缀；用户若填 jdbc:highgo: 则改写，
        # 避免 PG 驱动报 No suitable driver。
        if db_type == 'hgdb' and _u.lower().startswith('jdbc:highgo:'):
            _u = 'jdbc:postgresql:' + _u[len('jdbc:highgo:'):]
        return _u

    _prof = JDBC_PROFILES.get(db_type) or {}
    _tpl = _prof.get('url') or f'jdbc:{db_type}://{{host}}:{{port}}'
    _port = int(port or _prof.get('port') or 0)
    _db = database or _prof.get('db_default') or ''
    # 空库名：去掉 /{db} 段（clickhouse/db2/hgdb 统一行为：不产生尾部斜杠）
    if not _db:
        _tpl = _tpl.replace('/{db}', '')

    # Oracle：use_sid 走 @host:port:SID 旧格式（11g 常见）。
    # SID 取值优先级：独立 sid 字段 → service_name（插件路径把 SID 放在这里）
    # → database → 注册表默认。历史实现只认 service_name，实例若只填了
    # sid/service_name 为空，会静默连到默认 ORCLCDB → ORA-12505/12514，
    # 与数据源/巡检（能连）表现不一致。
    if db_type == 'oracle_jdbc' and use_sid:
        _sid = (sid or service_name or _db
                or _prof.get('service_default') or 'ORCL')
        return f'jdbc:oracle:thin:@{host}:{_port}:{_sid}'

    # SQL Server：encrypt=false 时省略 trustServerCertificate（部分驱动/服务器在
    # 强制加密场景下带 false 会走异常 SSL 分支报 unexpected_message）；命名实例
    # 不带端口，由 SQL Browser 解析（instance_name 经 extra 传入）。
    if db_type == 'sqlserver_jdbc':
        _instance = extra.get('instance_name') or ''
        _host_part = f'{host};instanceName={_instance}' if _instance else f'{host}:{_port}'
        _url = f'jdbc:sqlserver://{_host_part};databaseName={_db or "master"}'
        if encrypt:
            _trust = 'true' if trust_server_certificate else 'false'
            # sslProtocol 固定用 "TLS"（微软驱动默认值，含义=由 JVM 协商版本），
            # 而非硬编码 TLSv1.2：老 SQL Server 仅支持 TLS 1.0 时，硬编码 1.2
            # 会让握手直接失败（SSL 回退重试也救不回来）。协商范围由 JVM 启动
            # 参数 _jvm_tls_args() 控制（TLS1.3→TLS1.0，优先高版本）。
            _url += f';encrypt=true;trustServerCertificate={_trust};sslProtocol=TLS'
        else:
            _url += ';encrypt=false'
        # 专属扩展段（loginTimeout/applicationName/认证方式）由统一层拼接，
        # 与插件 MssqlJdbcConnectionConfig 原行为逐字节一致。
        _lt = int(extra.get('login_timeout_s') or 0)
        _lt = _lt if _lt > 0 else 10
        _url += (
            f';loginTimeout={_lt}'
            f";applicationName={extra.get('application_name') or 'DBCheck'}"
            ';authentication=NotSpecified'
        )
        return _url

    # Oracle：service_name 缺失时优先回落到 database（监控子进程把真实服务名
    # 经 database 字段带入），再回落 sid（数据源测试连接把 sid 当服务名用，
    # 见 app.py 的 service_name/sid 回落），最后才回落硬编码默认 ORCLCDB。
    # 大屏此前不认 sid，只填 SID 的实例会静默连到默认服务 → ORA-12514，
    # 而同一实例的数据源测试却能连上。历史顺序是 service_name or 默认 or _db，
    # 曾导致真实服务名被默认覆盖 → 连错服务，已修。
    _svc = service_name or _db or sid or _prof.get('service_default')
    _server = gbase_server_name or _prof.get('server_default') or 'gbase01'

    # HGDB：追加 PG 系超时参数段（connectTimeout/loginTimeout/socketTimeout），
    # 与插件 HgdbConnectionConfig 原行为逐字节一致（extra 透传超时秒数）。
    if db_type == 'hgdb':
        _ct = max(1, int(extra.get('connect_timeout_s') or 15))
        _st = max(1, int(extra.get('socket_timeout_s') or 30))
        _base = _tpl.format(
            host=host, port=_port, db=_db, service=_svc, server=_server,
            encrypt='true' if encrypt else 'false',
            trust='true' if trust_server_certificate else 'false',
        )
        return _base + f'?connectTimeout={_ct}&loginTimeout={_ct}&socketTimeout={_st}'

    _url = _tpl.format(
        host=host,
        port=_port,
        db=_db,
        service=_svc,
        server=_server,
        encrypt='true' if encrypt else 'false',
        trust='true' if trust_server_certificate else 'false',
    )

    # #104：MySQL 协议系（含 GBase 8a 以 MySQL 协议接入时登记的 mysql/tidb/
    # oceanbase）默认没有 JDBC 超时参数，网络半通或库端会话卡住时 JDBC 调用
    # 可无限挂起，连接既不会报错也不会被关闭，库端会话一直空挂到 wait_timeout。
    # 统一补 connectTimeout/socketTimeout（毫秒），只作用于程序自动生成的 URL；
    # 用户在数据源里手填的 jdbc_url 走上面的原样透传分支，不被改写。
    if db_type in MYSQL_JDBC_TIMEOUT_TYPES:
        _ct_ms = max(1000, int(extra.get('connect_timeout_s') or 10) * 1000)
        _st_ms = max(1000, int(extra.get('socket_timeout_s') or 60) * 1000)
        _sep = '&' if '?' in _url else '?'
        if 'connectTimeout=' not in _url:
            _url += f'{_sep}connectTimeout={_ct_ms}'
            _sep = '&'
        if 'socketTimeout=' not in _url:
            _url += f'{_sep}socketTimeout={_st_ms}'
    return _url


# ═══════════════════════════════════════════════════════════════════════════
# 驱动解析：驱动管理优先，目录自动发现兜底
# ═══════════════════════════════════════════════════════════════════════════
def _sort_jars_by_version(jars: List[str]) -> List[str]:
    """按文件名中的数字版本降序排序（DmJdbcDriver18 > 11 > 8 > 7 > 6），
    避免字符串序把 DmJdbcDriver6 排到 18 前面。"""
    import re

    def _ver(p: str):
        _m = re.search(r'(\d+)', os.path.basename(p))
        return int(_m.group(1)) if _m else 0
    return sorted(jars, key=_ver, reverse=True)


# ═══════════════════════════════════════════════════════════════════════════
# 驱动 jar × JVM 版本兼容（UnsupportedClassVersionError 根治）
# ═══════════════════════════════════════════════════════════════════════════
# 背景：detect_java_home 策略性「JDK 8 优先」（ojdbc6/Connector/J 5.x 等老驱动
# 只认 ≤8），而 mssql-jdbc 13.x 只发布 jre11+ 变体（class file 55）——Java 8 JVM
# 加载即抛 UnsupportedClassVersionError。根治：解析 jar 所需 Java 版本，与生效
# JVM 配对——兼容变体优先；jre8 字节码可运行于一切 ≥8 的 JVM，向下完全安全。
def _jar_required_java_major(jar_path: str) -> int:
    """解析驱动 jar 所需的最低 Java 主版本（0 = 无标记，视为不设限）。

    识别两类命名：``mssql-jdbc-13.4.0.jre11.jar``（jreN）与
    ``ojdbc8/ojdbc11``（JDK N 代号）；ojdbc14 属 JDK 1.4 时代老驱动，
    实际可运行于任何现代 JVM，视为不设限。
    """
    import re
    _n = os.path.basename(jar_path)
    _m = re.search(r'jre(\d+)', _n, re.I)
    if _m:
        return int(_m.group(1))
    _m = re.search(r'ojdbc(\d+)', _n, re.I)
    if _m:
        _v = int(_m.group(1))
        if _v <= 8 or _v == 14:
            return 0  # ojdbc6/8 只需 JDK8；ojdbc14 是 JDK 1.4 时代代号 → 均不设限
        return _v  # ojdbc10 → 10、ojdbc11 → 11、ojdbc17 → 17
    return 0


def _jvm_major(java_home: Optional[str] = None) -> int:
    """探测生效 JVM 的 Java 主版本（0 = 未知，调用方应跳过兼容过滤）。

    ① ``<home>/release`` 文件的 JAVA_VERSION（"1.8.0_391" → 8，"17.0.10" → 17），
    JDK 8u65+ 与 9+ 均带该文件；② 目录名启发式兜底
    （jdk1.8.0_xxx / jre-1.8 → 8，jdk-17 → 17）。
    """
    _home = java_home or detect_java_home()
    if not _home or not os.path.isdir(_home):
        return 0
    try:
        _rel = os.path.join(_home, 'release')
        if os.path.isfile(_rel):
            with open(_rel, encoding='utf-8', errors='ignore') as _f:
                for _line in _f:
                    if _line.strip().startswith('JAVA_VERSION'):
                        _v = _line.split('=', 1)[1].strip().strip('"')
                        _parts = _v.split('.')
                        _major = int(_parts[0])
                        if _major == 1 and len(_parts) > 1:
                            _major = int(_parts[1].split('_')[0])
                        return _major
    except Exception:  # noqa: BLE001 - 解析失败走目录名启发式
        pass
    import re
    _n = os.path.basename(_home.rstrip('\\/')).lower()
    _m = re.search(r'(?:jdk|jre)[-\s]?1\.(\d+)', _n)
    if _m:
        return int(_m.group(1))
    _m = re.search(r'(?:jdk|jre)[-\s]?(\d+)', _n)
    if _m:
        return int(_m.group(1))
    return 0


def _order_jars_for_jvm(jars: List[str]) -> List[str]:
    """把当前 JVM 可加载的 jar 排到前面（classpath 首个命中者生效）。

    JVM 版本未知（0）时保持原序——不过滤、不重排，行为与历史一致。
    """
    _jv = _jvm_major()
    if not _jv:
        return jars
    _ok = [j for j in jars if _jar_required_java_major(j) <= _jv]
    _bad = [j for j in jars if _jar_required_java_major(j) > _jv]
    return _ok + _bad


def _prefer_jvm_compatible(db_type: str, jars: List[str]) -> List[str]:
    """登记驱动不兼容当前 JVM 时，从已登记/磁盘驱动里找兼容变体顶上。

    场景：激活驱动 mssql-jdbc-13.4.0.jre11 + JVM 8 → 自动换用已登记或
    drivers/ 目录下的 jre8 变体（12.8.1.jre8 字节码 52，≥8 全兼容）。
    找不到兼容变体时原样返回，让错误带修复指引浮出（见 _jdbc_error_result）。
    """
    if not jars:
        return jars
    _jv = _jvm_major()
    if not _jv or _jar_required_java_major(jars[0]) <= _jv:
        return jars
    # ① 已登记的同类型驱动里找兼容变体（激活的排前）
    try:
        from modules.driver_registry import list_driver_jars
        for _p in (list_driver_jars(db_type) or []):
            if _jar_required_java_major(_p) <= _jv:
                print('[jdbc] JVM %d 不兼容 %s，自动改用已登记兼容驱动 %s'
                      % (_jv, os.path.basename(jars[0]), os.path.basename(_p)))
                return [_p]
    except Exception:  # noqa: BLE001 - 登记层失败继续磁盘兜底
        pass
    # ② 磁盘 drivers/<catalog>/ 兜底（含未登记的随包 jar）
    try:
        from modules.core.paths import PROJECT_ROOT
        import glob as _glob
        _catalog = JDBC_PLUGIN_TO_CATALOG.get(db_type, db_type)
        _disk = _order_jars_for_jvm(_sort_jars_by_version(
            _glob.glob(os.path.join(str(PROJECT_ROOT), 'drivers', _catalog, '**', '*.jar'),
                       recursive=True)))
        if _disk and _jar_required_java_major(_disk[0]) <= _jv:
            print('[jdbc] JVM %d 不兼容 %s，自动改用磁盘兼容驱动 %s'
                  % (_jv, os.path.basename(jars[0]), os.path.basename(_disk[0])))
            return [_disk[0]]
    except Exception:  # noqa: BLE001
        pass
    return jars


def _append_driver_deps(db_type: str, jars: List[str]) -> List[str]:
    """附加驱动运行时依赖 jar（驱动 jar 未内置但 classpath 必需的依赖）。

    现状：ClickHouse JDBC 驱动（clickhouse-jdbc all 版）不打包 slf4j-api，
    驱动类加载时引用 org/slf4j/LoggerFactory → NoClassDefFoundError。
    将 drivers/clickhouse/slf4j-api-*.jar 附加进 classpath 解决；其它类型
    无附加依赖时原样返回。
    """
    if db_type == 'clickhouse':
        import glob as _glob
        try:
            from modules.core.paths import PROJECT_ROOT
            _dir = os.path.join(str(PROJECT_ROOT), 'drivers', 'clickhouse')
            _deps = sorted(_glob.glob(os.path.join(_dir, 'slf4j-api-*.jar')))
            for _dep in _deps:
                if _dep not in jars:
                    jars = list(jars) + [_dep]
        except Exception:  # noqa: BLE001 - 依赖附加失败不影响主驱动
            pass
    return jars


def resolve_driver_jars(db_type: str, driver_version: str = '', *,
                        fallback_dirs: Optional[List[str]] = None,
                        recursive: bool = False) -> Optional[List[str]]:
    """解析驱动 jar 列表。

    1) 驱动管理（登记/激活/指定版本）：resolve_jdbc_driver_jars
    2) fallback_dirs 提供的目录 glob（如 drivers/dm8/、drivers/gbase/）；
       recursive=True 时含子目录（drivers/dm/ 下按版本分子目录），
       结果按文件名数字版本降序（高版本优先）。
    返回值统一经过 _append_driver_deps 附加运行时依赖 jar。
    """
    try:
        _resolved = resolve_jdbc_driver_jars(db_type, driver_version or None)
        if _resolved:
            return _append_driver_deps(db_type, _prefer_jvm_compatible(db_type, _resolved))
    except Exception:  # noqa: BLE001
        pass
    for _d in (fallback_dirs or []):
        if not _d or not os.path.isdir(_d):
            continue
        import glob
        _pat = os.path.join(_d, '**', '*.jar') if recursive else os.path.join(_d, '*.jar')
        _jars = _order_jars_for_jvm(
            _sort_jars_by_version(glob.glob(_pat, recursive=recursive)))
        if _jars:
            return _append_driver_deps(db_type, _jars)
    return None


# 最近一次 JVM 启动失败原因（_start_jvm 记录，供建连层透传给用户；
# JPype 默认的 "Attempt to create Java package java without jvm" 会完全
# 掩盖根因——如找不到 libjvm / JDK 版本不兼容 / 内存不足等）。
_JVM_LAST_ERROR: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════
# 旧版 TLS 兼容（老 SQL Server 只支持 TLSv1 / TLSv1.1）
# ═══════════════════════════════════════════════════════════════════════════
# 背景：JDK 8u291+ / JDK 11+ 出于安全默认做了两件事——
#   ① jdk.tls.disabledAlgorithms 直接禁用 TLSv1 / TLSv1.1；
#   ② Java 11 起 jdk.tls.client.protocols 默认为 "TLSv1.3,TLSv1.2"。
# 于是连接「只支持 TLS 1.0」的老 SQL Server（2008R2 / 2012 等）时，即使
# encrypt=false，TDS 登录阶段的 TLS 协商也会失败并报：
#   com.microsoft.sqlserver.jdbc.SQLServerException: "encrypt" property is set to
#   "false" ... Error: "protocol_version" The server selected protocol version
#   TLS10 is not accepted by client preferences [TLS13, TLS12]
# 注意：这是 **JVM 层安全策略**，只在连接串里写 sslProtocol=TLSv1 会被 JVM
# 直接拦掉，必须在 JVM 启动参数层面放开。
#
# 这里把 TLSv1 / TLSv1.1 重新放回**可协商集合**，且顺序把 TLSv1.3 / TLSv1.2
# 放在最前——即「不主动降级，只在服务器仅支持低版本时才协商到低版本」，
# 对使用 TLS1.2/1.3 的现代 SQL Server 行为完全不变。
# 如需严格只用 TLS1.2+（关闭该兼容）：设环境变量 DBCHECK_LEGACY_TLS=0。
_LEGACY_TLS_PROTOCOLS = 'TLSv1.3,TLSv1.2,TLSv1.1,TLSv1'
# 相比 JDK 默认值，仅移除 TLSv1 / TLSv1.1，其余弱算法/弱套件继续保持禁用
_LEGACY_TLS_DISABLED_ALGOS = (
    'SSLv3, DTLSv1.0, RC4, DES, MD5withRSA, '
    'DH keySize < 1024, EC keySize < 224, 3DES_EDE_CBC, anon, NULL'
)
_legacy_tls_props_path: Optional[str] = None


def _legacy_tls_enabled() -> bool:
    """旧版 TLS 兼容开关（默认开启；DBCHECK_LEGACY_TLS=0 关闭）。"""
    _v = str(os.environ.get('DBCHECK_LEGACY_TLS', '1')).strip().lower()
    return _v not in ('0', 'false', 'no', 'off')


def _legacy_tls_props_file() -> Optional[str]:
    """生成 java.security 覆盖文件（解除 TLSv1/TLSv1.1 禁用），失败返回 None。

    用 ``-Djava.security.properties=<file>``（单等号）注入：文件内属性覆盖
    JDK 默认 java.security 的同名项，其余保持默认——不修改 JDK 安装目录。
    """
    global _legacy_tls_props_path
    if _legacy_tls_props_path and os.path.exists(_legacy_tls_props_path):
        return _legacy_tls_props_path
    try:
        import tempfile
        _path = os.path.join(tempfile.gettempdir(), 'dbcheck_jvm_security.properties')
        with open(_path, 'w', encoding='utf-8') as _f:
            _f.write('# DBCheck: 兼容仅支持 TLSv1/TLSv1.1 的老旧 SQL Server\n')
            _f.write(f'jdk.tls.disabledAlgorithms={_LEGACY_TLS_DISABLED_ALGOS}\n')
        _legacy_tls_props_path = _path
        return _path
    except Exception:  # noqa: BLE001 - 生成失败则退回 JDK 默认策略，不阻断启动
        return None


def _jvm_tls_args() -> List[str]:
    """JVM 启动参数：把 TLSv1/TLSv1.1 放回可协商集合（老 SQL Server 兼容）。

    JPype 的 ``startJVM(*jvmargs, classpath=...)`` 中，首个参数以 '-' 开头即
    视为 JVM 参数（不以 '-' 开头才会被当作 jvmpath），故直接位置传参。
    """
    if not _legacy_tls_enabled():
        return []
    _args = [f'-Djdk.tls.client.protocols={_LEGACY_TLS_PROTOCOLS}']
    _props = _legacy_tls_props_file()
    if _props:
        _args.append(f'-Djava.security.properties={_props}')
    return _args


def _is_jvm_started() -> bool:
    """当前进程 JVM 是否已启动（幂等、无副作用）。"""
    try:
        import jpype
        return bool(jpype.isJVMStarted())
    except Exception:
        return False


def _start_jvm(jars: List[str]) -> None:
    """启动 JVM：classpath 直接作为 startJVM 参数（标准做法）；已启动则补 classpath。

    JVM 启动失败**不再静默吞掉**：真实原因记录到 _JVM_LAST_ERROR，
    由 _open_jpype_connection / jaydebeapi 分支在 JVM 未就绪时透传给用户，
    便于定位（如 JAVA_HOME 缺失、libjvm 找不到、JDK 与驱动版本不兼容）。
    """
    global _JVM_LAST_ERROR
    import jpype
    setup_jvm_env()
    if not jpype.isJVMStarted():
        try:
            # 先注入旧版 TLS 兼容参数（老 SQL Server 仅支持 TLSv1/1.1），
            # 再启动 JVM——JVM 起来后无法再追加系统属性。
            jpype.startJVM(*_jvm_tls_args(), classpath=list(jars))
            _JVM_LAST_ERROR = None
        except Exception as e:  # noqa: BLE001 - 记录真实原因，不吞
            _reason = f'{type(e).__name__}: {e}'
            # jpype 1.6+ 放弃 Java 8（requirements 已锁 <1.6，双保险）：
            # 若运行环境混入新 jpype + JDK 8，给出可定位的修复指引而非天书
            if 'Java version too old' in str(e) or 'Java 9 or later' in str(e):
                _reason = (f'{_reason}。当前安装的 JPype1 版本要求 JDK 9+，'
                           f'而运行环境为 JDK 8。请二选一：'
                           f'① 降级 JPype1 到 1.5.x（pip install "JPype1>=1.5,<1.6"）；'
                           f'② 改用 JDK 11/17 并确保 JAVA_HOME 指向它。')
            _JVM_LAST_ERROR = _reason
    else:
        try:
            for _jar in jars:
                jpype.addClassPath(_jar)
        except Exception as e:  # noqa: BLE001
            _JVM_LAST_ERROR = f'{type(e).__name__}: {e}'


# ═══════════════════════════════════════════════════════════════════════════
# 统一建连入口
# ═══════════════════════════════════════════════════════════════════════════
def open_jdbc_connection(
    db_type: str,
    host: str,
    port: Optional[int] = None,
    user: str = '',
    password: str = '',
    driver_version: str = '',
    jdbc_url: Optional[str] = None,
    database: Optional[str] = None,
    service_name: Optional[str] = None,
    sid: Optional[str] = None,
    use_sid: bool = False,
    gbase_server_name: Optional[str] = None,
    encrypt: Optional[bool] = None,
    trust_server_certificate: Optional[bool] = None,
    fallback_dirs: Optional[List[str]] = None,
    mode: str = 'jaydebeapi',
    driver_class: Optional[str] = None,
    properties: Optional[Dict[str, str]] = None,
    on_error: Optional[Callable[[Exception, Dict[str, Any]],
                                Optional[Tuple[str, Dict[str, str]]]]] = None,
    **extra: Any,
) -> Tuple[Any, Dict[str, Any]]:
    """统一 JDBC 建连（双模式）。

    mode='jaydebeapi'（默认）：经 jaydebeapi.connect 建连（内置 dm/gbase 等）。
    mode='jpype'：JPype 直连（DriverManager.getConnection），6 个 JDBC 插件
    （oracle_jdbc/sqlserver_jdbc/db2/hgdb/clickhouse/uxdb）的 connect() 均走
    此分支；专属容错通过 properties / on_error / **extra 注入，不在统一层特判
    具体数据库。

    Args:
        mode: 'jaydebeapi' | 'jpype'。
        driver_class: 覆盖注册表默认驱动类（一般不需要，注册表已对齐 jar 内真实类）。
        properties: JPype 模式附加 JDBC 属性 dict（user/password 自动注入，显式键覆盖）。
                    jaydebeapi 模式同样生效：改为 Properties 形态的 driver_args
                    （user/password 自动补齐），否则 Oracle SYSDBA 的
                    internal_logon 会被丢弃导致 ORA-28009。
        sid: Oracle use_sid=True 时的 SID（优先于 service_name）。
        on_error: JPype 模式建连失败回调，签名 on_error(e, ctx) -> (new_url,
            new_props) | None；返回非 None 则用新参数重试一次（如 SQL Server
            SSL 回退）。
        **extra: 透传给 build_jdbc_url（如 sqlserver 的 instance_name /
            login_timeout_s / application_name、hgdb 的 connect_timeout_s /
            socket_timeout_s）。

    Returns:
        (conn, meta) 或 (None, {'error': ...})。
        meta 含 driver / url / driver_class / mode，供日志与错误提示。
    """
    _prof = JDBC_PROFILES.get(db_type) or {}
    _url = build_jdbc_url(
        db_type, host, port,
        database=database, service_name=service_name, sid=sid, use_sid=use_sid,
        gbase_server_name=gbase_server_name, encrypt=encrypt,
        trust_server_certificate=trust_server_certificate, jdbc_url=jdbc_url,
        **extra,
    )

    _jars = resolve_driver_jars(db_type, driver_version, fallback_dirs=fallback_dirs)
    # HGDB 兜底：HighGo 专属驱动 jar（com.highgo.jdbc.Driver）未捆绑时，
    # 回退到标准 PostgreSQL 驱动（org.postgresql.Driver + jdbc:postgresql://），
    # HGDB 线协议兼容 PostgreSQL，可直接连通，避免缺 jar 报 Class not found。
    if not _jars and db_type == 'hgdb':
        _prof = JDBC_PROFILES['pg']
        _url = build_jdbc_url(
            'pg', host, port,
            database=database, service_name=service_name, sid=sid, use_sid=use_sid,
            gbase_server_name=gbase_server_name, encrypt=encrypt,
            trust_server_certificate=trust_server_certificate, jdbc_url=jdbc_url,
            **extra,
        )
        _jars = resolve_driver_jars('pg', driver_version, fallback_dirs=fallback_dirs)
    if not _jars:
        _catalog = JDBC_PLUGIN_TO_CATALOG.get(db_type, db_type)
        return None, {
            'error': f'{db_type} JDBC 驱动未找到：请到「数据库驱动管理」上传 {_catalog} 驱动，'
                     f'或放入 drivers/{_catalog}/ 目录',
            'driver': None, 'url': _url, 'driver_class': _prof.get('driver_class'),
            'mode': mode,
        }

    _start_jvm(_jars)

    _driver_class = driver_class or _prof.get('driver_class')
    _basename = os.path.basename(_jars[0]) if _jars else ''

    if mode == 'jpype':
        return _open_jpype_connection(
            db_type, _url, user, password, _jars,
            driver_class=_driver_class, properties=properties, on_error=on_error,
        )

    try:
        import jaydebeapi
    except Exception as e:  # noqa: BLE001
        return None, {'error': f'未安装 jaydebeapi：{e}', 'driver': None,
                      'url': _url, 'driver_class': _driver_class, 'mode': mode}

    # JVM 未就绪 → 直接返回真实原因（jaydebeapi 底层同样依赖 jpype）
    if not _is_jvm_started():
        _reason = _JVM_LAST_ERROR or '未知原因（JVM 未启动）'
        return None, {
            'error': f'JVM 启动失败：{_reason}。请检查运行环境 Java/JDK 安装（JAVA_HOME）'
                     f'与 jpype/JDK 版本兼容性',
            'driver': _basename, 'url': _url, 'driver_class': _driver_class, 'mode': mode,
        }

    # 与 jpype 分支对齐：显式把驱动类注册进 DriverManager。jaydebeapi 内部
    # 只做 JClass(...) 依赖静态自注册块，对不带静态注册的驱动会偶发
    # "No suitable driver"；registerDriver 幂等，失败也不阻断（真实错误仍由
    # jaydebeapi 抛出）。
    try:
        import jpype
        _dm = jpype.JClass('java.sql.DriverManager')
        _set_jdbc_login_timeout(_dm)
        _dm.registerDriver(jpype.JClass(_driver_class)())
    except Exception:  # noqa: BLE001
        pass

    # driver_args 默认保持历史的 [user, password] 序列；有附加 JDBC 属性时
    # 改用 dict —— jaydebeapi 把 dict 转成 java.util.Properties 再调
    # DriverManager.getConnection(url, props)，是唯一能承载
    # internal_logon=sysdba 等非位置属性的形态。此前本分支无条件写死序列、
    # 丢弃 properties，导致「数据源/巡检/首页实时监控都走 jpype 正常，
    # 只有大屏（jaydebeapi）以 SYS 连 Oracle 11g 报 ORA-28009」。
    _driver_args: Any = [user, password]
    if properties:
        _driver_args = {'user': str(user), 'password': str(password)}
        _driver_args.update({str(k): str(v) for k, v in properties.items()})

    try:
        conn = jaydebeapi.connect(
            _driver_class, _url, _driver_args, _jars,
        )
        return conn, {'driver': _basename, 'url': _url,
                      'driver_class': _driver_class, 'mode': mode,
                      'properties': dict(properties or {})}
    except Exception as e:  # noqa: BLE001
        return _jdbc_error_result(db_type, e, _url, _basename, _driver_class, mode)


def _jdbc_error_result(
    db_type: str,
    e: Exception,
    url: str,
    basename: str,
    driver_class: Optional[str],
    mode: str = 'jaydebeapi',
) -> Tuple[None, Dict[str, Any]]:
    """错误归一化：统一错误文案 + 达梦 -70089 修复指引（两模式共用）。"""
    _err = f'{db_type} JDBC 连接失败: {e}\nJDBC URL: {url}\n驱动: {basename}'
    # 达梦 -70089：服务端开启通信加密（COMM_ENCRYPT）时，驱动
    # （DmCipherEncryptDLL.loadLibrary('zbCrypto')）需 JNI 加载本机达梦
    # 客户端原生加密库；未安装客户端即报 -70089。与驱动版本新旧无关。
    if db_type == 'dm' and ('-70089' in str(e) or 'Encryption module' in str(e)):
        _err += (
            '\n\n[达梦 -70089 修复指引] 当前达梦服务端开启了通信加密（COMM_ENCRYPT），'
            'JDBC 驱动的加密模块（zbCrypto）依赖本机达梦客户端原生库。请任选其一：\n'
            '  ① 服务端 dm.ini 将 COMM_ENCRYPT 设为 0（不加密）后重启实例；\n'
            '  ② 本机安装达梦数据库客户端（含加密库，安装后其 bin 目录自动生效）；\n'
            '  ③ 若服务端是 DM7/DM6，请改用对应版本的 JDBC 驱动。'
        )
    if 'UnsupportedClassVersionError' in str(e) or \
            'compiled by a more recent version' in str(e):
        _err += (
            '\n\n[驱动 / Java 版本不匹配指引] 驱动 jar 比当前 JVM 新'
            '（例如 mssql-jdbc 的 jre11 变体跑在 Java 8 上）。请任选其一：\n'
            '  ① 到「数据库驱动管理」上传并激活 jre8 变体驱动'
            '（如 mssql-jdbc-12.8.1.jre8.jar，可运行于一切 Java 8+ 环境）；\n'
            '  ② 本机安装 JDK 11+，并让 JAVA_HOME 指向它。\n'
            '  DBCheck 已自动优先选择兼容变体；若仍报错，说明本机没有已登记的兼容版本。'
        )
    return None, {'error': _err, 'driver': basename, 'url': url,
                  'driver_class': driver_class, 'mode': mode}


def _set_jdbc_login_timeout(driver_manager: Any) -> None:
    """给 DriverManager 设置全局登录超时（#104）。

    多数 JDBC 驱动会读取 DriverManager.getLoginTimeout() 作为 connect 阶段上限；
    不设置时，对端不响应会让 getConnection 无限挂起，连接既建不成也关不掉，
    最终变成库端空挂会话。设置失败（个别驱动/JVM 限制）不影响正常建连。
    """
    try:
        driver_manager.setLoginTimeout(JDBC_LOGIN_TIMEOUT_S)
    except Exception:
        pass


def _open_jpype_connection(
    db_type: str,
    url: str,
    user: str,
    password: str,
    jars: List[str],
    *,
    driver_class: Optional[str] = None,
    properties: Optional[Dict[str, str]] = None,
    on_error: Optional[Callable[[Exception, Dict[str, Any]],
                                Optional[Tuple[str, Dict[str, str]]]]] = None,
) -> Tuple[Any, Dict[str, Any]]:
    """JPype 直连建连：统一 JVM + 驱动注册 + Properties 装配 + DriverManager。

    6 个 JDBC 插件的 connect() 均走此分支；专属容错（oracle sysdba props /
    sqlserver SSL 回退 / db2 -4461 规避 / clickhouse HTTP 头）通过
    properties / on_error 注入，不在此处特判具体数据库。
    """
    import jpype
    import jpype.imports  # noqa: F401 - 注册 java 包导入钩子（幂等）

    _driver_class = driver_class or JDBC_PROFILES.get(db_type, {}).get('driver_class')
    _basename = os.path.basename(jars[0]) if jars else ''

    # JVM 未就绪 → 直接返回真实原因（否则 JPype 只报误导性的
    # "Attempt to create Java package java without jvm"）。
    if not jpype.isJVMStarted():
        _reason = _JVM_LAST_ERROR or '未知原因（JVM 未启动）'
        return None, {
            'error': f'JVM 启动失败：{_reason}。'
                     f'请检查运行环境 Java/JDK 安装（JAVA_HOME）、jpype 与 JDK 版本兼容性；'
                     f'Oracle 驱动 ojdbc6.jar 仅支持 JDK 6-8，JDK 9+ 请改用 ojdbc8/19c 驱动',
            'driver': _basename, 'url': url, 'driver_class': _driver_class, 'mode': 'jpype',
        }

    try:
        # 1. 驱动类显式加载并注册到 DriverManager。
        #    不能只靠 JClass 实例化触发静态块：国产驱动（实测 HighGo
        #    com.highgo.jdbc.Driver）不带静态自注册，JDBC 4 的
        #    META-INF/services 自动发现又只在 DriverManager 首次初始化时
        #    扫描 classpath，晚加载的 jar 不会被发现 → No suitable driver。
        #    registerDriver 显式注册（DriverManager 内部 addIfAbsent 幂等），
        #    对自带静态注册的官方驱动（Oracle/SQLServer/Db2/CH）无副作用。
        from java.sql import DriverManager
        _set_jdbc_login_timeout(DriverManager)
        _driver = jpype.JClass(_driver_class)()
        DriverManager.registerDriver(_driver)
        from java.util import Properties as _JProps

        # 2. Properties 装配：user/password 自动注入，显式键覆盖
        _props = _JProps()
        _props.setProperty('user', str(user))
        _props.setProperty('password', str(password))
        for _k, _v in (properties or {}).items():
            _props.setProperty(str(_k), str(_v))

        # 3. 建连；失败时 on_error 回调返回 (new_url, new_props) 则重试一次
        try:
            conn = DriverManager.getConnection(url, _props)
        except Exception as first_e:  # noqa: BLE001
            if on_error is not None:
                _retry = on_error(first_e, {
                    'db_type': db_type, 'url': url,
                    'properties': dict(properties or {}), 'user': user,
                })
                if _retry:
                    _new_url, _new_props = _retry
                    _p2 = _JProps()
                    for _k, _v in (_new_props or {}).items():
                        _p2.setProperty(str(_k), str(_v))
                    try:
                        conn = DriverManager.getConnection(_new_url, _p2)
                    except Exception as second_e:  # noqa: BLE001
                        raise RuntimeError(
                            f'{first_e}（已尝试回退重试，但仍失败: {second_e}）'
                        ) from second_e
                else:
                    raise
            else:
                raise
        return conn, {'driver': _basename, 'url': url,
                      'driver_class': _driver_class, 'mode': 'jpype'}
    except Exception as e:  # noqa: BLE001
        return _jdbc_error_result(db_type, e, url, _basename, _driver_class, 'jpype')
