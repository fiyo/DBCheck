# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""DBCheck 中央路径配置与迁移引导模块。

集中管理项目内所有关键路径，供各模块统一引用，避免散落的硬编码相对路径。
阶段3 的数据路径迁移会在此处暴露常量；本模块同时提供幂等的 ``ensure_migrated()``
入口，供 ``data_manager.py`` / ``web_ui.py`` 在导入时触发一次性旧路径迁移。
"""

import os
import sys
import shutil
from pathlib import Path


def _project_root() -> Path:
    """返回项目根目录。

    - 打包（frozen）环境：PyInstaller 6.x 的 one-folder 构建会把随包资源
      （web_templates / db / i18n / assets / modules/config 等）统一收集到
      ``<exe 同级>/_internal/`` 目录下；one-file 模式则解压到 ``sys._MEIPASS``。
      以 web_templates / db 作为标记目录定位真实根，避免模板与建表脚本找不到。
    - 普通 Python 运行：使用本文件的上三级目录（core/ 的父目录）。
    """
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates = [exe_dir, exe_dir / "_internal"]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass))
        for c in candidates:
            if (c / "web_templates").is_dir() or (c / "db").is_dir():
                return c
        # 兜底：保留原行为（exe 同级），避免启动崩溃，并打印告警便于排查
        import sys as _sys
        print(
            f"[paths][WARN] 未在 {exe_dir} 或其 _internal 下找到 "
            f"web_templates/db，回退到 exe 同级；_MEIPASS={meipass}",
            file=_sys.stderr,
        )
        return exe_dir
    # core 现已迁入 modules/（modules/core/paths.py），
    # 需上溯三级才能到达项目根目录 D:/DBCheck
    return Path(__file__).resolve().parent.parent.parent


PROJECT_ROOT = _project_root()
ASSETS_DIR = PROJECT_ROOT / "assets"

# ── 数据根与资源根分离（#66）────────────────────────────────
# 背景（打包版踩坑）：PyInstaller one-folder 会把 web_templates / db / modules
# 收进 <exe>/_internal/，而 _project_root() 在 frozen 下选中的正是 _internal，
# 于是 DATA_DIR = <exe>/_internal/data —— **用户数据落在分发包内部**。
# 用户每次下载新版本 zip 解压到同一目录，_internal 被整体覆盖 →
# um_rbac.db（用户与密码）、instances.db（数据源）、.db_key（加密密钥）、
# inspection.db（巡检历史）、scheduler_jobs.json（定时任务）、reports/ 全部归零，
# 启动时 init_default_user 重建 admin → 表现为「重启后密码被重置为初始密码」。
#
# 现在明确区分：
#   PROJECT_ROOT —— 只读资源根（模板/建表脚本/前端资源），frozen 下 = _internal；
#   DATA_ROOT    —— 可写数据根，frozen 下 = **exe 同级**（与分发包分离，升级不覆盖）。
# 旧数据在首次启动时由 ensure_data_dir_migrated() 一次性迁到新位置（幂等）。
#
# 数据根优先级（手动升级场景的数据无损保障）：
#   1. 环境变量 ``DBCHECK_DATA_DIR`` —— 显式指定可写数据位置，跨部署形态统一
#      （Docker 卷、自定义安装盘、离线升级、测试沙箱都可用它把数据钉在固定位置）；
#   2. frozen 打包版 —— exe 同级 <exe>/data；
#   3. 开发/源码运行 —— 项目根 ./data。
#
# ``DBCHECK_DATA_DIR`` 兼容两种口径（避免 Docker 卷直接挂到 /app/data 时被
# 追加成 /app/data/data 的意外嵌套）：
#   - 指向**数据根**（如 /app、D:\\RaccoonX）→ 数据目录 = <根>/data；
#   - 直接指向**数据目录**（目录名为 data，或目录内已有运行时数据文件）
#     → 数据目录 = 该路径本身，数据根 = 其父目录。
# 未设置时与 #66 完全一致：frozen = exe 同级，源码 = 项目根，数据目录 = 根/data。
_DATA_DIR_MARKERS = (
    'instances.db', 'um_rbac.db', 'inspection.db', 'sla_history.db',
    'monitor_history.db', 'dbc_config.json', 'monitor_thresholds.json',
    'subscription_state.json', 'scheduler_jobs.json',
)


def _looks_like_data_dir(p: Path) -> bool:
    """环境变量指向的目录是否已经是数据目录（而非数据根）。"""
    if p.name.lower() == 'data':
        return True
    try:
        return p.is_dir() and any((p / n).is_file() for n in _DATA_DIR_MARKERS)
    except OSError:
        return False


def _resolve_data_root():
    """返回 (DATA_ROOT, DATA_DIR)，统一处理默认落点与环境变量两种口径。"""
    env = os.environ.get("DBCHECK_DATA_DIR", "").strip()
    if env:
        p = Path(env).resolve()
        if _looks_like_data_dir(p):
            return p.parent, p
        return p, p / "data"
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
    else:
        root = PROJECT_ROOT
    return root, root / "data"


DATA_ROOT, DATA_DIR = _resolve_data_root()


def service_port() -> int:
    """Web 服务监听端口的唯一来源（app 启动与升级健康检查共用）。

    历史上 app.main() 硬编码 5003、升级 worker 却读 DBCHECK_PORT，环境里设了
    其它端口会导致健康检查打错端口、把成功升级误判为失败并回滚。这里统一
    收口：未设置或非法时回落 5003。
    """
    raw = os.environ.get("DBCHECK_PORT", "").strip()
    try:
        port = int(raw) if raw else 5003
        return port if 1 <= port <= 65535 else 5003
    except (TypeError, ValueError):
        return 5003


PRO_DATA_DIR = DATA_DIR / "pro_data"
REPORTS_DIR = DATA_DIR / "reports"
BACKUPS_DIR = DATA_DIR / "backups"
USER_DB_DIR = DATA_DIR / "user_db"
LOG_DIR = DATA_DIR / "logs"
SCHEDULER_LOG = LOG_DIR / "scheduler.log"
RESTART_LOG = LOG_DIR / "web_service_restart.log"
PYTEST_LOG = LOG_DIR / "pytest_p0.log"
SCHEDULER_JOBS = DATA_DIR / "scheduler_jobs.json"
# 密码加密密钥：锚定 data/ 运行时持久目录（与 instances.db / inspection.db 同域）。
# 历史上曾放在项目根（frozen 下即 <exe>/_internal/.db_key），重装或重新打包会
# 覆盖 _internal，导致密钥丢失、历史加密的数据源密码全部无法解密。
# 旧位置见 DB_KEY_PATH_LEGACY，首次启动由 instance_manager._get_fernet() 自动迁移。
DB_KEY_PATH = DATA_DIR / ".db_key"
DB_KEY_PATH_LEGACY = PROJECT_ROOT / ".db_key"
INSPECTION_DB = DATA_DIR / "inspection.db"
# 官方数据库文档知识库（DocKB）结构化事实库，存 data/ 不进 git
DOC_KB_DB = DATA_DIR / "doc_kb.db"
LOGO_PATH = ASSETS_DIR / "brand" / "dbcheck_logo.png"
AWR_UPLOADS_DIR = DATA_DIR / "awr_uploads"
# ── 主配置文件 dbc_config.json（#67：移入持久化数据目录）──────────────────
# 背景：dbc_config.json 存放通知邮件/SMTP、AI、BIC-QA、插件市场等用户配置与
# 加密密钥，历史上位于 PROJECT_ROOT（程序根/镜像根），在以下场景被重置：
#   - Docker：PROJECT_ROOT=/app 不在挂载卷 /app/data 内，容器重建即丢
#     （用户反馈「重启后通知邮件没了」）；
#   - 打包版（与 #66 同类）：frozen 下 PROJECT_ROOT=_internal，升级被覆盖；
#   - 开发版：散落在仓库根，易随 git 操作/清理丢失。
# 现统一锚定到 DATA_DIR（与 instances.db / um_rbac.db 同域，Docker 下即卷内）；
# 旧位置见 DBC_CONFIG_PATH_LEGACY，首次启动由 ensure_migrated() 自动迁移。
DBC_CONFIG_PATH = DATA_DIR / "dbc_config.json"
DBC_CONFIG_PATH_LEGACY = PROJECT_ROOT / "dbc_config.json"

# ── 节点身份与手机端订阅（P0，见 docs/design 技术方案）────────────
# 背景：离线安装后端需一个全局唯一、且升级/重装后稳定的 node_id，作为云中继
# 的通道地址。L1 锚定 DATA_DIR（#66/#67 已保证 frozen 下 exe 同级、Docker 卷内，
# 覆盖式升级不覆盖）；L2 用户级冗余目录由 modules.user_management.identity 计算，
# 防「卸载重装 / 误删 data/」。这些文件含 node_secret，绝不进版本库。
NODE_IDENTITY_PATH = DATA_DIR / "node_identity.json"
NODE_IDENTITY_BAK_PATH = DATA_DIR / "node_identity.json.bak"
UPGRADE_SNAPSHOT_PATH = DATA_DIR / ".upgrade_snapshot.json"
SUBSCRIPTION_STATE_PATH = DATA_DIR / "subscription_state.json"

# ── MCP Server 专用配置 mcp_server_config.json（#67 同类持久化，但策略不同）──
# 与 dbc_config.json 的区别：本文件是**非敏感、随仓库分发的出厂默认**（git 跟踪），
# 不含任何密钥；用户可在其基础上自定义。因此**不做物理移动**（移动会破坏 dev 仓库的
# 跟踪文件、使新克隆丢失出厂默认），而是：规范读取路径锚定 DATA_DIR（Docker 下即挂载
# 卷 /app/data，用户自定义重建不丢），读取时优先 DATA_DIR 副本，缺失则回落仓库根出厂默认。
MCP_SERVER_CONFIG_PATH = DATA_DIR / "mcp_server_config.json"
MCP_SERVER_CONFIG_PATH_LEGACY = PROJECT_ROOT / "mcp_server_config.json"

# 旧路径（兼容解析用，供阶段3 迁移与兼容）
PRO_DATA_DIR_LEGACY = PROJECT_ROOT / "pro_data"
REPORTS_DIR_LEGACY = PROJECT_ROOT / "reports"
BACKUPS_DIR_LEGACY = PROJECT_ROOT / "data_backups"
USER_DB_DIR_LEGACY = PROJECT_ROOT / "user_management" / "db"


def resolve(new: Path, old: Path) -> Path:
    """优先返回新路径；若新路径不存在则回退到旧路径；都不存在时返回新路径。"""
    return new if new.exists() else (old if old.exists() else new)


_MANIFEST = DATA_DIR / ".migration_manifest.json"
_BACKUP_ROOT = DATA_DIR / ".migration_backup"


# ── 配置 / 数据资产目录（根目录文件梳理迁移，T1 新增）──────────────────
CONFIG_DIR = PROJECT_ROOT / "modules" / "config"
BUILTIN_REGISTRY_JSON = CONFIG_DIR / "builtin_registry.json"
BUILTIN_TYPES_JSON = CONFIG_DIR / "builtin_types.json"
QUOTES_JSON = CONFIG_DIR / "dbcheck-quotes.json"
VERSION_JSON = CONFIG_DIR / "version.json"
# 顶部公告条配置：内容源在官网（https://123.249.38.153/announcement.json），
# 后台线程定时拉取，成功才写入本地缓存 ANNOUNCEMENT_CACHE_JSON（data/，不进 git）；
# 断网/无缓存时公告条隐藏。ANNOUNCEMENT_JSON（data/，不进 git）为用户手动覆盖，
# 优先级高于缓存，enabled:false 可永久关闭公告条。
ANNOUNCEMENT_JSON = DATA_DIR / "announcement.json"
ANNOUNCEMENT_CACHE_JSON = DATA_DIR / "announcement_cache.json"
# 作者手记「也谢谢这些名字」：官网 https://123.249.38.153/donors.json 为唯一权威源，
# 后台线程定时拉取写入 DONORS_CACHE_JSON（data/，不进 git）；DONORS_JSON 为用户手动覆盖，
# enabled:false 可关闭名单。出厂兜底快照在 assets/web/donors.json（随包只读，绝不写入）。
DONORS_JSON = DATA_DIR / "donors.json"
DONORS_CACHE_JSON = DATA_DIR / "donors_cache.json"
BATCH_TEMPLATE_DIR = CONFIG_DIR / "batch_templates"


def _is_nonempty_dir(p: Path) -> bool:
    """目录存在且非空（用于迁移决策，忽略不存在/空目录）。"""
    try:
        return p.is_dir() and any(p.iterdir())
    except OSError:
        return False


def ensure_data_dir_migrated():
    """frozen 环境：把运行时数据从分发包内部迁到可写数据根（#66 / 手动升级无损）。

    候选旧位置（按「新→旧」探测，取第一个非空且目标为空的源）：
      1. ``<exe>/data``          —— #66 修复后的默认位置，数据较新（仅当用户用
         ``DBCHECK_DATA_DIR`` 显式改到别处、而这里仍有数据时才需要迁移）；
      2. ``<exe>/_internal/data`` —— 最早的可写数据落点（随 zip 分发包被覆盖，
         手动解压升级即丢 SLA/监控历史）。两个候选并存时优先较新的 exe 同级，
         避免把旧数据当成用户当前数据。
    新位置：``DATA_DIR``（由 ``DBCHECK_DATA_DIR`` 或默认数据根推导，见
    ``_resolve_data_root()``；exe 同级 data/ 是默认落点）。

    幂等：目标已存在且非空时不做任何事（不覆盖用户新数据）；
    仅打包版生效；开发版数据本来就在项目根，无需迁移。
    """
    if not getattr(sys, "frozen", False):
        return False
    try:
        new_dir = DATA_DIR.resolve()
        exe_sibling = (Path(sys.executable).resolve().parent / "data").resolve()
        legacy_internal = (PROJECT_ROOT / "data").resolve()
        # 顺序按数据新旧：#66 之后的 exe 同级优先于分发包内部的旧落点。
        candidates = []
        for old_dir in (exe_sibling, legacy_internal):
            if old_dir != new_dir and old_dir not in candidates:
                candidates.append(old_dir)
        for old_dir in candidates:
            if old_dir == new_dir or not _is_nonempty_dir(old_dir):
                continue
            if _is_nonempty_dir(new_dir):
                return False  # 目标已有数据 → 视为已迁移，不动它
            new_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_dir), str(new_dir))
            print("[paths] 运行时数据已从 %s 迁移到 %s（升级不再丢失用户数据）"
                  % (old_dir, new_dir))
            return True
        return False
    except Exception as e:
        print(f"[paths][WARN] 运行时数据目录迁移失败（不阻断启动）: {e}")
        return False


# ── 历史监控数据库（SLA / 大屏采样）：旧位置兼容迁移（手动升级无损）──────
# 背景：旧版 sla_store / history_store 以 ``__file__`` 上溯推算数据目录，
# frozen 打包下落在 ``<exe>/_internal/data``（分发包内部）。用户手动下载
# 新版 zip 覆盖解压后 _internal 被整体替换 → sla_history.db（SLA 在线率 /
# 累计有效监控时长 / 故障事件）与 monitor_history.db（大屏趋势采样）丢失，
# 统计从零开始。两库现已统一锚定 DATA_DIR；本函数把旧位置遗留的历史数据
# 一次性、幂等地搬迁/合并到新位置，保证升级前后历史完整、不重复统计。
MONITOR_HISTORY_DB_NAMES = ('sla_history.db', 'monitor_history.db')
# 迁移标记：文件名常量供 ensure_monitor_history_migrated 按任意 data_dir 拼装，
# Path 常量给出默认位置，便于管理/回归脚本引用（不再是未使用的死常量）。
MONITOR_MIGRATION_MARKER_NAME = '.monitor_legacy_migration.json'
MONITOR_MIGRATION_MARKER = DATA_DIR / MONITOR_MIGRATION_MARKER_NAME


def _merge_sqlite_db(src_path: str, dst_path: str) -> dict:
    """把 src 库的用户表合并进 dst 库（不覆盖不重复计数）。

    - 复合主键表（如 sla_heartbeat 按 iid+bucket）→ INSERT OR IGNORE，
      冲突时保留目标库已有行，重复运行结果不变（幂等）；
    - 单列整数主键表（如 sla_event 的自增 id）→ 不携带旧主键插入，
      按整行 NOT EXISTS 去重：旧库故障事件全部保留（新 id），且重复
      运行不产生重复行；
    - 无主键表（如 samples）→ 直插，幂等性由迁移标记文件保证；
    - src 独有而 dst 缺少的表：用 src 的 CREATE 语句重建（保留主键/约束
      语义，CREATE TABLE AS SELECT 会丢主键）再整表插入；
    - 两库同名表列取交集：src 因 schema 演进多出的列不会让 INSERT 报
      "no column named ..."，避免该库每轮启动迁移反复失败。
    返回 {表名: 合并策略} 供日志/测试断言。
    """
    import sqlite3
    result = {}
    conn = sqlite3.connect(dst_path)
    try:
        conn.execute("ATTACH DATABASE ? AS src", (src_path,))
        # 必须显式限定数据库：不加前缀的 sqlite_master 取的是 main(dst)，
        # 会让循环只遍历目标库的表、src 独有表永远不会被复制。
        dst_tables = {r[0] for r in conn.execute(
            "SELECT name FROM main.sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%'")}
        src_tables = [r[0] for r in conn.execute(
            "SELECT name FROM src.sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%'")]
        for name in src_tables:
            if name not in dst_tables:
                row = conn.execute(
                    "SELECT sql FROM src.sqlite_master WHERE type='table' "
                    "AND name=?", (name,)).fetchone()
                create_sql = row[0] if row and row[0] else None
                if not create_sql:
                    # 极少数无 CREATE 语句的表（如虚拟表）退化为结构复制
                    conn.execute('CREATE TABLE main.[%s] AS '
                                 'SELECT * FROM src.[%s]' % (name, name))
                    result[name] = 'create_table_as'
                    continue
                conn.execute(create_sql)
                conn.execute('INSERT INTO main.[%s] SELECT * FROM src.[%s]'
                             % (name, name))
                result[name] = 'create_table'
                continue
            src_info = conn.execute('PRAGMA src.table_info([%s])' % name).fetchall()
            main_info = conn.execute('PRAGMA main.table_info([%s])' % name).fetchall()
            main_cols = [r[1] for r in main_info]
            cols = [r[1] for r in src_info if r[1] in main_cols]
            if not cols:
                result[name] = 'skipped_no_columns'
                continue
            col_list = ', '.join('[%s]' % c for c in cols)
            pk_cols = [r[1] for r in main_info if r[5]]
            single_int_pk = (len(pk_cols) == 1 and any(
                r[2].upper() == 'INTEGER' for r in main_info if r[1] == pk_cols[0]))
            if single_int_pk:
                # 不携带旧主键：由目标库自增分配新 id，旧行全保留
                ins_cols = [c for c in cols if c != pk_cols[0]]
                if ins_cols:
                    ins_list = ', '.join('[%s]' % c for c in ins_cols)
                    sel_list = ', '.join('s.[%s]' % c for c in ins_cols)
                    cond = ' AND '.join('m.[%s] IS s.[%s]' % (c, c)
                                        for c in ins_cols)
                    stmt = ('INSERT INTO main.[%s] (%s) SELECT %s '
                            'FROM src.[%s] s WHERE NOT EXISTS (SELECT 1 '
                            'FROM main.[%s] m WHERE %s)'
                            % (name, ins_list, sel_list, name, name, cond))
                else:
                    stmt = ('INSERT INTO main.[%s] ([%s]) SELECT [%s] '
                            'FROM src.[%s]'
                            % (name, pk_cols[0], pk_cols[0], name))
                conn.execute(stmt)
                result[name] = 'insert_dedup'
            else:
                conn.execute('INSERT OR IGNORE INTO main.[%s] (%s) '
                             'SELECT %s FROM src.[%s]'
                             % (name, col_list, col_list, name))
                result[name] = 'insert_or_ignore'
        conn.commit()
    finally:
        conn.close()  # 关闭时自动 checkpoint WAL，确保主文件含全部已提交数据
    return result


def _monitor_db_move_pairs(old: Path, new: Path):
    """整库搬迁的文件对：主库 + WAL sidecar（-wal/-shm，存在才迁）。"""
    pairs = [(old, new)]
    for suffix in ('-wal', '-shm'):
        side = old.parent / (old.name + suffix)
        if side.exists():
            pairs.append((side, new.parent / (new.name + suffix)))
    return pairs


def ensure_monitor_history_migrated(data_dir=None, legacy_dir=None):
    """把旧位置遗留的历史监控数据库搬迁/合并到 data_dir（幂等）。

    规则（需求：不覆盖有效数据、不重复迁移、不重复统计）：
    - ``legacy_dir`` 缺省为 ``PROJECT_ROOT/data``（旧版 ``__file__`` 上溯落点，
      frozen 下即 ``<exe>/_internal/data``）；与 ``data_dir`` 相同（开发态）→ 空操作；
    - 目标库不存在 → 整库搬迁（连同 -wal/-shm sidecar）；
    - 目标库已存在（新旧都有数据）→ SQLite ATTACH 合并：有主键表按主键
      INSERT OR IGNORE 去重，无主键表直插；合并后旧库改名 ``*.migrated_bak``
      保留可回退，不删除；
    - 处理结果记入 ``data_dir/.monitor_legacy_migration.json`` 标记，已处理
      的库后续启动不再重复迁移；标记丢失时主键去重仍保证不重复统计。

    :return: dict {库文件名: 'moved'|'merged'|'skipped'}；异常降级不阻断启动。
    """
    data_dir = Path(data_dir) if data_dir else DATA_DIR
    legacy_dir = Path(legacy_dir) if legacy_dir else (PROJECT_ROOT / 'data')
    marker_path = data_dir / MONITOR_MIGRATION_MARKER_NAME
    result = {}
    if data_dir.resolve() == legacy_dir.resolve():
        return {n: 'skipped_same_dir' for n in MONITOR_HISTORY_DB_NAMES}
    # 读迁移标记（已处理过的库不再处理）
    done = {}
    try:
        import json
        if marker_path.exists():
            with open(str(marker_path), 'r', encoding='utf-8') as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                done = loaded
    except Exception:
        done = {}
    try:
        import json
        data_dir.mkdir(parents=True, exist_ok=True)
        changed = False
        for name in MONITOR_HISTORY_DB_NAMES:
            if name in done:
                result[name] = 'already_done'
                continue
            old = legacy_dir / name
            new = data_dir / name
            try:
                if not old.exists():
                    result[name] = 'skipped_no_legacy'
                    continue
                if not new.exists():
                    # 整库搬迁：主文件 + WAL sidecar 一起走，避免丢未
                    # checkpoint 数据；旧文件被其他进程占用（如双实例并存）
                    # 时降级为复制，源文件保留，不影响迁移结果语义。
                    new.parent.mkdir(parents=True, exist_ok=True)
                    for src, dst in _monitor_db_move_pairs(old, new):
                        try:
                            shutil.move(str(src), str(dst))
                        except OSError:
                            shutil.copy2(str(src), str(dst))
                    done[name] = 'moved'
                    result[name] = 'moved'
                    changed = True
                    print('[paths] 历史监控库 %s 已从 %s 迁移到 %s'
                          % (name, old, new))
                else:
                    # 新旧并存 → 合并（主键去重，不覆盖不重复计数）
                    _merge_sqlite_db(str(old), str(new))
                    bak = legacy_dir / (name + '.migrated_bak')
                    try:
                        old.rename(bak)
                        for suffix in ('-wal', '-shm'):
                            side = legacy_dir / (name + suffix)
                            if side.exists():
                                side.rename(legacy_dir / (name + suffix + '.migrated_bak'))
                    except OSError:
                        pass  # 改名失败不阻断（合并已完成，源库原样保留）
                    done[name] = 'merged'
                    result[name] = 'merged'
                    changed = True
                    print('[paths] 历史监控库 %s 新旧并存，已按键值合并到 %s'
                          % (name, new))
            except Exception as e:
                # 单库失败不阻断其余库迁移（降级记录，启动不中断）
                result[name] = 'failed: %s' % e
                print(f'[paths][WARN] 历史监控库 {name} 迁移失败: {e}')
        if changed:
            import json
            tmp = str(marker_path) + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(done, f, ensure_ascii=False, indent=1)
            os.replace(tmp, str(marker_path))
    except Exception as e:
        print(f'[paths][WARN] 历史监控库迁移失败（不阻断启动）: {e}')
        result.setdefault('error', str(e))
    return result


def _migrate_dbc_config():
    """把旧位置（程序根）的 dbc_config.json 迁到 DATA_DIR（#67）。

    仅当旧文件存在、新位置不存在时执行；幂等。目的：
    - Docker 下 PROJECT_ROOT=/app 不在挂载卷内，重建即丢通知/AI 等配置；
    - 开发版避免散落在仓库根；打包版（#66 同因）避免升级被覆盖。
    """
    legacy = DBC_CONFIG_PATH_LEGACY
    new = DBC_CONFIG_PATH
    if not legacy.exists() or new.exists():
        return False
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(legacy), str(new))
        print("[paths] dbc_config.json 已从 %s 迁移到 %s（配置不再随容器/升级丢失）"
              % (legacy, new))
        return True
    except Exception as e:
        print(f"[paths][WARN] dbc_config.json 迁移失败（不阻断启动）: {e}")
        return False


def ensure_migrated():
    """幂等地执行一次旧路径迁移（若检测到遗留旧路径）。

    降级策略：迁移过程出现异常时仅打印告警并继续执行，不阻断应用启动。
    """
    # 打包版：先把运行时数据从分发包内部挪到 exe 同级（#66），再走旧路径迁移
    ensure_data_dir_migrated()
    # dbc_config.json：从程序根迁移到持久化数据目录（#67）
    _migrate_dbc_config()
    # 历史监控库（SLA / 大屏采样）：旧位置遗留数据搬迁/合并到 DATA_DIR，
    # 保证手动覆盖解压升级后 SLA 统计与趋势历史完整、不从零开始（幂等）
    ensure_monitor_history_migrated()
    try:
        legacy_exists = any(
            p.exists()
            for p in (
                PRO_DATA_DIR_LEGACY,
                REPORTS_DIR_LEGACY,
                BACKUPS_DIR_LEGACY,
                USER_DB_DIR_LEGACY,
                PROJECT_ROOT / "scheduler.log",
                PROJECT_ROOT / "scheduler_jobs.json",
                PROJECT_ROOT / "awr_uploads",
            )
        )
        if legacy_exists:
            from scripts.migrate_legacy_paths import run

            run()
    except Exception as e:  # 降级：迁移失败不阻断启动
        print(f"[migration] 自动迁移跳过（降级旧路径）: {e}")
