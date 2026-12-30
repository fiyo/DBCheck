# -*- mode: python ; coding: utf-8 -*-
# RaccoonX Windows 打包配置

import os

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

# Build script cd's to project root before calling pyinstaller.
# So CWD == project root directory.
PROJECT_DIR = os.getcwd()

# Directories to include as data
# NOTE: 'data' is a runtime directory (SQLite DBs), not packaged.
data_dirs = [
    'web_templates', 'i18n',
    'assets',           # 静态资源(web/品牌logo/db_logos)随包复制，static_folder 依赖
    'modules/rag', 'modules/pro', 'data/pro_data',
    'modules/monitor',  # builtin_logic_rules.json / monitor_thresholds.json 等规则元数据需随包复制

    'drivers',
    'plugins',          # oracle_jdbc 等插件由 plugin_loader 动态加载，需随包复制
    'modules/user_management',  # RBAC 蓝图模板(html)与初始化库(schema)需随包复制
    'modules/config',   # builtin_registry/builtin_types/version 等 JSON 配置需随包复制
    'db',               # user_management_schema.sql 建表脚本需随包复制
]

# JSON config files
data_files = [
    'dbc_config.json',
    ('modules/config/version.json', 'version.json'),  # 重定向到 exe 同目录（frozen 模式 /version.json 路由读 base/version.json）
    # builtin_registry.json / dbcheck-quotes.json 位于 modules/config/ 下，
    # 已随上面的 data_dirs 整体打包，此处无需重复列出（根目录原本就没有这两个文件）。
]

# Build datas list with absolute paths
# 注意：data/pro_data 这类运行时目录是空目录，git 不跟踪，CI 全新 checkout 下不存在。
# 这里对 data/ 开头的目录自动创建，其余缺失目录降级为 WARN 跳过，
# 避免 PyInstaller 报 "ERROR: Unable to find '<dir>' when adding binary and data files"。
datas = []
for d in data_dirs:
    src = os.path.join(PROJECT_DIR, d)
    if not os.path.exists(src):
        if d.replace('\\', '/').startswith('data/'):
            os.makedirs(src, exist_ok=True)
            print(f"[spec] created runtime dir: {d}")
        else:
            print(f"[WARN] data dir not found, skipped: {src}")
            continue
    datas.append((src, d))
for item in data_files:
    if isinstance(item, tuple):
        f, dst = item
    else:
        f, dst = item, item
    src = os.path.join(PROJECT_DIR, f)
    if os.path.exists(src):
        datas.append((src, dst))
    else:
        print(f"[WARN] data file not found, skipped: {src}")

a = Analysis(
    [os.path.join(PROJECT_DIR, 'web_ui.py')],
    pathex=[PROJECT_DIR],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'flask',
        'pymysql', 'pymysql.constants', 'pymysql.constants.CLIENT',
        'psycopg2', 'psycopg2._psycopg',
        'oracledb',
        'pyodbc',
        'jaydebeapi',       # DM8 / GBase 8s JDBC 连接（DM8 巡检与测试连接现已走 jaydebeapi）
        # PyPI 包名是 JPype1，Python 导入名是 jpype。写成包名会让 PyInstaller 报
        # "Hidden import 'JPype1' not found"，该 hiddenimport 完全失效；JPype 自带的
        # hook 随之可能不触发，org.jpype.jar 与 _jpype 扩展漏收，冻结版 JDBC 后端缺件。
        'jpype', 'jpype.imports',  # jaydebeapi 的 JVM 后端；SQL Server/DB2/HGDB/DM8 JDBC 驱动均依赖
        'redis',  # Redis / Redis Cluster 插件动态 import，需显式 hiddenimport 才能打进冻结版
        'paramiko', 'paramiko.transport', 'paramiko.auth_handler',
        'jinja2', 'jinja2.ext',
        'docx',
        'openpyxl',
        'psutil', 'psutil._psutil_windows', 'psutil._pswindows',
        'charset_normalizer', 'charset_normalizer.md__mypyc',
        'certifi',
        'cryptography',
        'cryptography.fernet',
        'cryptography.utils',
        'cryptography.__about__',
        # fix(#57): oracledb thin 模式运行时动态导入 cryptography.hazmat.primitives.kdf.*，
        # 手工罗列曾漏掉 kdf/hashes/serialization 等（DPY-3016），改为全量收集。
        *collect_submodules('cryptography.hazmat'),
        'bcrypt',
        'markupsafe', 'markupsafe._speedups',
        'werkzeug', 'werkzeug._internal', 'werkzeug.utils', 'werkzeug.wrappers',
        'itsdangerous',
        'click', 'click._compat',
        'blinker',
        'cffi', 'cffi.api', 'cffi.backend_ctypes',
        'six',
        'idna',
        'urllib3', 'urllib3.util', 'urllib3.util.ssl_',
        'et_xmlfile', 'et_xmlfile.xmlfile',
        'yaml', 'yaml.composer', 'yaml.constructor', 'yaml.cyaml',
        'dotenv',
        'asyncio',
        'gevent', 'gevent.monkey', 'gevent.socket', 'gevent.pywsgi',
        'gevent.local', 'gevent.hub',
        'gevent.server', 'gevent._greenlet_primitives',
        'greenlet',
        'engineio.async_drivers.gevent',
        'socketio.async_server.gevent',
        # App modules（已统一迁入 modules/ 命名空间；列举各子包，PyInstaller 递归收集全部子模块）
        # modules/skill 是对外分发的 SkillHub 技能包（非运行时 import，含 2.9MB JDBC jar），
        # 故意不列入 hiddenimports，避免把整包打进安装包。
        'modules.entrypoints', 'modules.inspection', 'modules.web',
        'modules.pro', 'modules.rag', 'modules.user_management',
        'modules.desensitize', 'modules.notify', 'modules.monitor',
        'modules.server', 'modules.ssh', 'modules.ingest',
        'modules.intelligence', 'modules.core', 'modules.config',
        'modules.db_types', 'modules.disaster_recovery', 'modules.pluginkit',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='dbcheck',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name='RaccoonX-Windows',
    upx=True,
    upx_exclude=[],
    bootloader_ignore_signals=False,
    target_arch=None,
    strip=False,
    debug=False,
)
