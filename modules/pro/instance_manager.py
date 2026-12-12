# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
DBCheck Pro Instance Manager
专业版多实例管理模块
支持实例分组、标签管理、批量巡检、汇总报告
"""

import json
import os
import platform
import re
import shutil
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict, fields as dc_fields
import hashlib
import base64

from modules.core import paths

paths.ensure_migrated()

# Fernet 密码加密
try:
    from cryptography.fernet import Fernet
    _FERNET_AVAILABLE = True
except ImportError:
    _FERNET_AVAILABLE = False
    Fernet = None

def _get_fernet():
    if not _FERNET_AVAILABLE:
        return None
    import sys
    # .db_key 一律以 modules.core.paths.DB_KEY_PATH 为准，禁止用 __file__ 上溯推算：
    # pro/ 迁入 modules/pro/ 后，__file__ 上溯两级会错指 D:/DBCheck/modules，
    # 导致读取到错误位置的密钥、历史加密密码全部解密失败。
    # 该常量现锚定 data/ 运行时持久目录（源码态 <项目根>/data/.db_key，
    # 打包态 <exe>/_internal/data/.db_key），与 instances.db 同目录，
    # 重装 / 重新打包覆盖 _internal 时不会连带丢失密钥。
    # 旧版本把密钥放在项目根，因此首次启动需从旧位置自动迁移（见下）。
    key_file = str(paths.DB_KEY_PATH)

    # ── 旧位置迁移（幂等）────────────────────────────────────────
    # 仅当新位置缺失、旧位置存在时才迁移；采用 copy2 保留旧文件（保守策略），
    # 避免与仍读取旧路径的历史组件/用户备份脚本冲突。密钥内容不变，
    # 因此 instances.db 中已加密的密码迁移后仍可正常解密。
    legacy_key_file = str(paths.DB_KEY_PATH_LEGACY)
    if not os.path.exists(key_file) and os.path.exists(legacy_key_file):
        try:
            os.makedirs(os.path.dirname(key_file), exist_ok=True)
            shutil.copy2(legacy_key_file, key_file)
            print(
                f"[InstanceManager] 已将密码加密密钥迁移到持久目录: "
                f"{legacy_key_file} → {key_file}（内容不变，旧文件保留）"
            )
        except Exception as e:  # 降级：迁移失败则回退到"生成新密钥"分支前先告警
            print(
                f"[InstanceManager][WARN] 密钥迁移失败（{legacy_key_file} → "
                f"{key_file}）: {e}",
                file=sys.stderr,
            )

    if not os.path.exists(key_file):
        # 密钥缺失时自动生成。若此时已存在实例库，说明密钥与数据"走散"了
        # （典型场景：打包产物携带了 data/pro_data/instances.db 却没有携带
        # .db_key，首次启动便生成全新密钥），历史密码将全部无法解密。
        # 这种情况必须显式告警，否则会静默丢失所有已保存的数据源密码。
        try:
            _store = paths.PRO_DATA_DIR / 'instances.db'
            if _store.exists() and _store.stat().st_size > 0:
                print(
                    f"[InstanceManager][WARN] 未找到密钥文件 {key_file}，"
                    f"但检测到已存在实例库 {_store}；将生成新密钥，"
                    f"历史数据源密码将无法解密，需要重新录入。",
                    file=sys.stderr,
                )
        except Exception:
            pass
        key = Fernet.generate_key()
        # data/ 为运行时目录，打包首启时可能尚未创建，写入前必须先建目录，
        # 否则 open() 会抛 FileNotFoundError 导致整个 Pro 模块不可用。
        os.makedirs(os.path.dirname(key_file), exist_ok=True)
        with open(key_file, 'wb') as f:
            f.write(key)
    else:
        with open(key_file, 'rb') as f:
            key = f.read()
    return Fernet(key)

def _encrypt_pwd(password: str) -> str:
    if not password:
        return password
    f = _get_fernet()
    if f is None:
        return password
    return base64.b64encode(f.encrypt(password.encode())).decode()


# ── 密文形态识别 ────────────────────────────────────────────────
# Fernet token 是 urlsafe-base64 文本，二进制布局为
#   version(1B, 固定 0x80) + timestamp(8B) + iv(16B) + ciphertext + hmac(32B)
# 因此 token 文本恒以 'gAAAA' 开头。
# DBCheck 的存储格式是 base64(Fernet token)（见 _encrypt_pwd），
# 外层再 base64 一次后恒以 'Z0FBQUF' 开头。
#
# 注意：不能用 "长度 > 50 且含 '=' 且含 '/'" 这类启发式判断——
# base64 结果是否含 '/' 完全取决于密文字节，含 '=' 也取决于长度是否对齐，
# 实测 IvorySQL 数据源密文（长度 136，含 '='、不含 '/'）会被误判为明文。
_FERNET_TOKEN_PREFIX = 'gAAAA'
_FERNET_B64_PREFIX = 'Z0FBQUF'
# Fernet token 最小原始长度：1 + 8 + 16 + 32 = 57 字节
_FERNET_MIN_RAW_LEN = 57


def _is_fernet_token(token: str) -> bool:
    """判断字符串是否为结构合法的 Fernet token（urlsafe base64 文本）。"""
    if not token or not token.startswith(_FERNET_TOKEN_PREFIX):
        return False
    try:
        raw = base64.urlsafe_b64decode(token.encode())
    except Exception:
        return False
    return len(raw) >= _FERNET_MIN_RAW_LEN and raw[0] == 0x80


def _looks_like_encrypted_pwd(value: str) -> bool:
    """判断字符串是否为 DBCheck 加密密文。

    识别两种形态：
      1. DBCheck 标准存储格式 ``base64(Fernet token)``（``_encrypt_pwd`` 产出）；
      2. 裸 Fernet token（兼容历史 / 外部写入的数据）。

    Args:
        value: 待判断的字符串（可为 None）。

    Returns:
        bool: True 表示该值是密文（尚未解密），False 表示是明文或非密文。
    """
    if not value or not isinstance(value, str):
        return False
    if len(value) < 40:
        return False
    # 形态 1：base64(Fernet token)
    if value.startswith(_FERNET_B64_PREFIX):
        try:
            inner = base64.b64decode(value.encode(), validate=True).decode('ascii')
        except Exception:
            return False
        return _is_fernet_token(inner)
    # 形态 2：裸 Fernet token
    return _is_fernet_token(value)


def _decrypt_pwd(encrypted: str) -> str:
    """解密数据源密码。

    语义约定（重要）：
      - 空值：原样返回；
      - cryptography 不可用：原样返回（无法解密，维持旧行为）；
      - 输入不是密文形态（例如历史明文密码）：原样返回；
      - 输入是密文但解密失败（``.db_key`` 变更 / 损坏）：返回 ``''``。

    最后一条是本函数与旧实现的关键差异。旧实现在解密失败时返回原密文，
    调用方无法区分"明文"与"密文"，导致密文被回填到表单并直接用于数据库
    认证（表现为 password authentication failed）。返回空字符串可以让上层
    明确感知"没有拿到明文"。

    Args:
        encrypted: 数据库中存储的密码字段值。

    Returns:
        str: 解密后的明文；解密失败时为 ``''``。
    """
    if not encrypted:
        return encrypted
    f = _get_fernet()
    if f is None:
        return encrypted
    if not _looks_like_encrypted_pwd(encrypted):
        # 明文（或非 DBCheck 密文格式）直接返回，兼容历史明文数据
        return encrypted
    try:
        if encrypted.startswith(_FERNET_B64_PREFIX):
            token = base64.b64decode(encrypted.encode())
        else:
            token = encrypted.encode()
        return f.decrypt(token).decode()
    except Exception:
        # 密钥不匹配 / 密文损坏：明确返回空串，绝不回吐密文
        return ''


@dataclass
class DatabaseInstance:
    """数据库实例"""
    id: str
    name: str
    db_type: str  # mysql, postgresql, oracle, sqlserver, dm, tidb
    host: str
    port: int
    user: str
    password: str = ""  # 加密存储
    database: str = ""  # PG/IvorySQL 数据库名
    service_name: str = ""  # Oracle 专用
    gbase_server_name: str = ""  # GBase 8s 服务器实例名
    tenant: str = ""  # OceanBase 租户（连接用户名构造为 user@tenant）
    sysdba: bool = False  # Oracle SYSDBA 连接
    jdbc_url: str = ""  # Oracle JDBC 专用连接串（EZConnect / TNS / TCPS），优先于 host/port/service_name
    ssh_host: str = ""     # SSH 跳板主机
    ssh_port: int = 22     # SSH 端口
    ssh_user: str = ""     # SSH 用户
    ssh_password: str = "" # SSH 密码（加密存储）
    ssh_key_file: str = "" # SSH 私钥路径
    ssh_key_password: str = "" # SSH 私钥密码
    ssh_enabled: bool = False  # 是否启用 SSH
    tags: List[str] = None  # 标签列表
    group: str = "development"  # 环境分组：production / test / development
    enabled: bool = True
    # 生命周期审计字段（启用/停用/恢复）：停用期间保留配置但停止实时监控、
    # 巡检与告警；恢复后从恢复时刻起重新参与统计。完整历史见 pro_history.db 的
    # instance_lifecycle 表（start_ts 停用时刻 / end_ts 恢复时刻）。
    disabled_reason: str = ""   # 最近一次停用原因
    disabled_at: str = ""       # 最近一次停用时间（isoformat；空=从未停用）
    enabled_at: str = ""        # 最近一次启用（含新建默认）时间（isoformat；空=从未记录）
    description: str = ""
    created_at: str = ""
    updated_at: str = ""
    # MongoDB 专用连接配置
    connect_mode: str = ""  # standard / srv
    auth_source: str = ""  # 认证源（默认 admin）
    auth_mechanism: str = ""  # 认证机制：'' / SCRAM-SHA-256 / SCRAM-SHA-1
    replica_set: str = ""  # 副本集名称
    tls: int = 0  # 是否启用 TLS（0/1）
    tls_ca_file: str = ""  # TLS CA 证书路径
    tls_cert_key_file: str = ""  # TLS 客户端证书路径
    tls_allow_invalid_certs: int = 0  # 是否允许无效证书（0/1）
    # Redis / Redis Cluster 专用
    seed_nodes: str = ""    # 集群种子节点（逗号分隔 host:port，或 JSON 数组）
    # SQL Server (JDBC) 专用
    connection_mode: str = "odbc"  # 'odbc' / 'jdbc' / 'auto'，控制 SQL Server JDBC 双轨路由，默认 odbc 向后兼容
    ssh_tunnel: int = 0     # 是否经 SSH 隧道连接数据库（0/1），与 ssh_enabled（服务器采集）解耦
    encrypt: bool = False  # JDBC 是否启用 TLS 加密（mssql-jdbc 13.x 默认 true，DBCheck 默认 false 兼容内网）
    trust_server_certificate: bool = True  # 是否信任服务器证书
    driver_version: str = ""  # JDBC 驱动版本（驱动管理登记；空=用激活驱动）
    use_sid: bool = False  # Oracle 连接串使用 SID 格式（jdbc:oracle:thin:@host:port:SID）而非服务名格式
    # 宿主采集通道（远端 Windows PowerShell 分流）。host_os 只影响「服务器信息采集」，
    # 与 ssh_tunnel（数据库流量是否经隧道）完全解耦。
    host_os: str = "auto"          # auto / linux / windows
    monitor_services: str = ""     # 关心的 Windows 服务名，逗号分隔，支持 * 通配；空=自动识别数据库服务
    # 维护模式：采集暂停开关（监控已停用）。True=暂停采集（不参与监控/大屏/SLA）。
    # 与 enabled 解耦：enabled=False 是「彻底停用该数据源」，collect_paused=True
    # 是「数据源仍在，但暂停采集」（计划内维护）。缺省 False 向后兼容。
    collect_paused: bool = False

    def __post_init__(self):
        if self.tags is None:
            self.tags = []
        if not self.created_at:
            self.created_at = datetime.now().isoformat()
        if not self.updated_at:
            self.updated_at = datetime.now().isoformat()
        # 归一化 db_type 为小写，避免 IvorySQL/PG 等大小写不匹配
        if self.db_type:
            self.db_type = self.db_type.lower().replace('oracle_full', 'oracle')

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DatabaseInstance":
        """从字典创建"""
        return cls(**data)


class InstanceGroup:
    """实例分组"""

    def __init__(self, name: str, description: str = "", color: str = "#378ADD"):
        self.name = name
        self.description = description
        self.color = color
        self.created_at = datetime.now().isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "color": self.color,
            "created_at": self.created_at
        }


# 数据源环境分组固定为三套（issue #73）：production / test / development。
# 内部值统一用英文 code（稳定、与语言无关），显示名由前端 i18n 键
# webui.group.<code> 翻译；后端不存中文，避免切换语言后要回写数据库。
# 兼容两代历史数据：
#   - #73 之前的 default / production / test
#   - #73 曾写入的中文 生产 / 测试 / 开发（本轮反向迁回英文）
# 未知分组统一收敛到 development，不再保留自由创建的分组。
STANDARD_GROUPS = (
    ("production", "生产环境", "#E24B4A"),
    ("test", "测试环境", "#639922"),
    ("development", "开发环境", "#3788DD"),
)
STANDARD_GROUP_NAMES = tuple(name for name, _desc, _color in STANDARD_GROUPS)
LEGACY_GROUP_MAP = {
    "production": "production",
    "test": "test",
    "default": "development",
    "生产": "production",
    "测试": "test",
    "开发": "development",
}
DEFAULT_GROUP = "development"


# instances 表的唯一 schema 出口：CREATE TABLE 与存量库自动补列共用这份 DDL。
# 新增字段只改这里即可，_load_data / _save_data 会按 PRAGMA 对比后自动补齐，
# 不再需要为新列逐条手写 ALTER。漏写 ALTER 会让 DELETE + 全字段 INSERT 整表抛
# "table instances has no column named ..."，导致数据源完全无法保存。
_INSTANCES_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS instances (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL, db_type TEXT NOT NULL, host TEXT NOT NULL,
        port INTEGER NOT NULL, "user" TEXT NOT NULL, password TEXT DEFAULT '',
        "database" TEXT DEFAULT '',
        service_name TEXT DEFAULT '', gbase_server_name TEXT DEFAULT '', tenant TEXT DEFAULT '', sysdba INTEGER DEFAULT 0,
        connect_mode TEXT DEFAULT '', auth_source TEXT DEFAULT '', auth_mechanism TEXT DEFAULT '', replica_set TEXT DEFAULT '',
        tls INTEGER DEFAULT 0, tls_ca_file TEXT DEFAULT '', tls_cert_key_file TEXT DEFAULT '', tls_allow_invalid_certs INTEGER DEFAULT 0,
        ssh_host TEXT DEFAULT '', ssh_port INTEGER DEFAULT 22,
        ssh_user TEXT DEFAULT '', ssh_password TEXT DEFAULT '',
        ssh_key_file TEXT DEFAULT '', ssh_key_password TEXT DEFAULT '', ssh_enabled INTEGER DEFAULT 0,
        ssh_tunnel INTEGER DEFAULT 0,
        tags TEXT DEFAULT '[]', "group" TEXT DEFAULT 'development',
        enabled INTEGER DEFAULT 1,
        disabled_reason TEXT DEFAULT '', disabled_at TEXT DEFAULT '', enabled_at TEXT DEFAULT '',
        description TEXT DEFAULT '',
        created_at TEXT DEFAULT '', updated_at TEXT DEFAULT '',
        connection_mode TEXT DEFAULT 'odbc',
        encrypt INTEGER DEFAULT 0,
        trust_server_certificate INTEGER DEFAULT 1,
        driver_version TEXT DEFAULT '', use_sid INTEGER DEFAULT 0,
        jdbc_url TEXT DEFAULT '',
        host_os TEXT DEFAULT 'auto', monitor_services TEXT DEFAULT '',
        collect_paused INTEGER DEFAULT 0
    )
"""


def _instance_column_defs():
    """解析建表 DDL，返回 [(列名, 类型, DEFAULT 字面量)]，供自动补列复用。"""
    body = _INSTANCES_TABLE_SQL.split('(', 1)[1].rsplit(')', 1)[0]
    defs = []
    for line in body.split(','):
        parts = line.split()
        if len(parts) < 2:
            continue
        name = parts[0].strip('"')
        coltype = parts[1].upper()
        match = re.search(r'DEFAULT\s+(.+?)\s*$', line, re.I)
        default = match.group(1).strip() if match else ("''" if coltype == 'TEXT' else '0')
        defs.append((name, coltype, default))
    return defs


def _ensure_instances_columns(conn):
    """补齐 instances 表所有缺失列；表不存在时直接建全列表。

    读写两条路径都要调用：读路径避免 `SELECT ... ORDER BY created_at` 因缺列
    报错被静默吞掉（整表数据源读不出来），写路径避免 DELETE + 全字段 INSERT
    整表失败。SQLite 的 ADD COLUMN 只改元数据，代价可忽略。
    """
    c = conn.cursor()
    existing = {row[1] for row in c.execute('PRAGMA table_info(instances)').fetchall()}
    if not existing:
        c.execute(_INSTANCES_TABLE_SQL)
        conn.commit()
        return
    if 'id' not in existing:
        raise RuntimeError('instances.db 表结构异常：缺少主键列 id，无法自动迁移')
    changed = False
    for name, coltype, default in _instance_column_defs():
        if name in existing:
            continue
        c.execute('ALTER TABLE instances ADD COLUMN "%s" %s DEFAULT %s'
                  % (name, coltype, default))
        changed = True
    if changed:
        conn.commit()


class InstanceManager:
    """实例管理器"""

    def __init__(self, data_dir: str = str(paths.PRO_DATA_DIR)):
        self.data_dir = data_dir
        self.instances_db = os.path.join(data_dir, "instances.db")
        self.groups_db = os.path.join(data_dir, "groups.db")
        # 兼容旧版 JSON 路径（迁移时回退用）
        self.instances_file = os.path.join(data_dir, "instances.json")
        self.groups_file = os.path.join(data_dir, "groups.json")
        self.db_file = os.path.join(data_dir, "pro_history.db")

        # 确保数据目录存在
        os.makedirs(data_dir, exist_ok=True)

        # 初始化存储
        self._instances: Dict[str, DatabaseInstance] = {}
        self._groups: Dict[str, InstanceGroup] = {}
        # 跨进程缓存失效依据：revision 戳文件（instances.db.rev / groups.db.rev）
        # 每次本进程或通过本类写库都会使 rev +1，读取时比对即可感知外部进程（Web 端）
        # 的数据源改动。相比 mtime / 内容哈希 / SQLite data_version，rev 戳不受同秒写入、
        # 文件大小不变、SQLite 页复用、跨连接版本同步等边界影响，最可靠。
        self._instances_rev = 0
        self._groups_rev = 0
        self._load_data()

        # 初始化数据库
        self._init_database()

    def _load_data(self):
        """加载数据（优先从 SQLite，回退到 JSON 兼容旧数据）"""
        # ── 加载实例 ──
        if os.path.exists(self.instances_db):
            try:
                conn = sqlite3.connect(self.instances_db)
                conn.row_factory = sqlite3.Row
                c = conn.cursor()
                # 先补齐存量库缺失列：否则 ORDER BY created_at 会因缺列报错被
                # 下方 except 静默吞掉，整表数据源一行都加载不出来。
                _ensure_instances_columns(conn)
                c.execute("SELECT * FROM instances ORDER BY created_at")
                loaded = {}
                for row in c.fetchall():
                    d = dict(row)
                    # 兼容旧数据：oracle_full → oracle
                    if d.get('db_type') == 'oracle_full':
                        d['db_type'] = 'oracle'
                    # tags 从 JSON 字符串还原为列表
                    if isinstance(d.get('tags'), str):
                        try:
                            d['tags'] = json.loads(d['tags'])
                        except Exception:
                            d['tags'] = []
                    # sysdba / ssh_enabled / enabled / encrypt / trust_server_certificate / use_sid / collect_paused 从 INTEGER 还原为 bool
                    for bool_field in ('sysdba', 'ssh_enabled', 'ssh_tunnel', 'enabled', 'encrypt', 'trust_server_certificate', 'use_sid', 'collect_paused'):
                        d[bool_field] = bool(d.get(bool_field, False))
                    # 存量行 connection_mode 可能为 NULL/''，按类型归一化：
                    # sqlserver_jdbc 语义即 JDBC，缺省必须归 'jdbc'，否则会被固化成
                    # 'odbc'，测试连接时错误走到 pyodbc 报 "ODBC Driver 17" 错误；
                    # 其余类型保持 'odbc'（向后兼容）。须与保存路径(下方 save)一致。
                    if not d.get('connection_mode'):
                        d['connection_mode'] = 'jdbc' if d.get('db_type') == 'sqlserver_jdbc' else 'odbc'
                    inst = DatabaseInstance.from_dict(d)
                    loaded[inst.id] = inst
                conn.close()
                # 整体替换（而非增量 merge）：反映 DB 中的「删除」——增量写法会让已删除
                # 实例永久残留在内存，导致跨进程缓存失效后仍返回旧快照。
                self._instances = loaded
            except Exception:
                pass

        # JSON 回退（兼容旧数据）
        # 注意：一旦从 instances.db 成功加载，立即把 instances.json 重命名为 .bak，
        # 防止 DB 损坏时旧数据回流，导致已删除实例"复活"。
        if not self._instances and os.path.exists(self.instances_file):
            try:
                with open(self.instances_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for inst_data in data.get("instances", []):
                        if inst_data.get('db_type') == 'oracle_full':
                            inst_data['db_type'] = 'oracle'
                        inst = DatabaseInstance.from_dict(inst_data)
                        self._instances[inst.id] = inst
            except Exception:
                pass
        elif self._instances and os.path.exists(self.instances_file):
            # 已从 instances.db 成功加载，把旧 JSON 文件重命名为 .bak，避免回流
            try:
                bak_file = self.instances_file + '.bak'
                if os.path.exists(bak_file):
                    os.remove(bak_file)
                os.rename(self.instances_file, bak_file)
            except Exception:
                pass

        # ── 加载分组 ──
        if os.path.exists(self.groups_db):
            try:
                conn = sqlite3.connect(self.groups_db)
                conn.row_factory = sqlite3.Row
                c = conn.cursor()
                c.execute("SELECT * FROM groups ORDER BY created_at")
                loaded_groups = {}
                for row in c.fetchall():
                    d = dict(row)
                    grp = InstanceGroup(**d)
                    loaded_groups[grp.name] = grp
                conn.close()
                # 整体替换，确保被删除的分组不残留
                self._groups = loaded_groups
            except Exception:
                pass

        # JSON 回退（兼容旧数据）
        if not self._groups and os.path.exists(self.groups_file):
            try:
                with open(self.groups_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for grp_data in data.get("groups", []):
                        grp = InstanceGroup(**grp_data)
                        self._groups[grp.name] = grp
            except Exception:
                pass

        # ── 环境分组标准化（issue #73）──
        # 老库的 default / production / test 与 #73 曾写入的中文 生产/测试/开发，
        # 统一在内存中收敛为英文 code 并持久化回库，避免下次启动或别的进程读到旧分组。
        if self._normalize_environment_groups():
            self._save_data()

        # ── 跨进程缓存失效依据：读取 rev 戳 ──
        self._instances_rev = self._read_rev(self.instances_db)
        self._groups_rev = self._read_rev(self.groups_db)

    # ── 跨进程缓存失效机制 ──────────────────────────────────
    @staticmethod
    def _rev_path(db_path):
        return db_path + ".rev"

    @staticmethod
    def _read_rev(db_path):
        """读取 revision 戳文件（instances.db.rev / groups.db.rev）。

        每次本类写库都会使该值 +1，用于跨进程（Web / MCP 独立进程）感知数据源变更。
        文件不存在或损坏返回 0。
        """
        try:
            p = InstanceManager._rev_path(db_path)
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as f:
                    return int((f.read() or "0").strip() or 0)
        except Exception:
            pass
        return 0

    def _bump_rev(self, db_path):
        """原子地使 revision 戳 +1（写临时文件后 os.replace）。"""
        try:
            p = self._rev_path(db_path)
            v = self._read_rev(db_path) + 1
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(str(v))
            os.replace(tmp, p)
        except Exception as e:
            print(f"[InstanceManager] 更新 revision 戳失败: {e}")

    def _ensure_instances_fresh(self):
        """惰性失效：若 instances.db 的 rev 戳被外部进程（Web 端改名 / 改类型 / 增删）
        推高，重新加载内存缓存。解决 Web 与 MCP 作为独立进程各自持有旧快照的问题。"""
        cur = self._read_rev(self.instances_db)
        if cur != self._instances_rev:
            self._load_data()

    def _ensure_groups_fresh(self):
        """同 _ensure_instances_fresh，针对 groups.db。"""
        cur = self._read_rev(self.groups_db)
        if cur != self._groups_rev:
            self._load_data()

    def _save_data(self):
        """保存数据到 SQLite（失败直接抛异常，不静默吞掉）"""
        # ── 保存实例到 instances.db ──
        conn = None
        try:
            conn = sqlite3.connect(self.instances_db)
            c = conn.cursor()
            # 迁移：为旧表添加 database 列
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "database" TEXT DEFAULT \'\'')
            except Exception:
                pass
            # 迁移：为旧表添加 gbase_server_name 列
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "gbase_server_name" TEXT DEFAULT \'\'')
            except Exception:
                pass
            # 迁移：为旧表添加 tenant 列（OceanBase 租户）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "tenant" TEXT DEFAULT \'\'')
            except Exception:
                pass
            # 迁移：为旧表添加 MongoDB 专用连接配置列
            for col, coltype in (
                ('connect_mode', 'TEXT'),
                ('auth_source', 'TEXT'),
                ('auth_mechanism', 'TEXT'),
                ('replica_set', 'TEXT'),
                ('tls', 'INTEGER'),
                ('tls_ca_file', 'TEXT'),
                ('tls_cert_key_file', 'TEXT'),
                ('tls_allow_invalid_certs', 'INTEGER'),
            ):
                try:
                    c.execute(f'ALTER TABLE instances ADD COLUMN "{col}" {coltype} DEFAULT \'\'')
                except Exception:
                    pass
            # 迁移：为旧表添加 connection_mode 列（SQL Server 双轨路由）
            # 默认 'odbc'，保证存量实例迁移后行为完全不变（向后兼容铁律）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "connection_mode" TEXT DEFAULT \'odbc\'')
            except Exception:
                pass
            # 迁移：为旧表添加 SQL Server JDBC TLS 参数列
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "encrypt" INTEGER DEFAULT 0')
            except Exception:
                pass
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "trust_server_certificate" INTEGER DEFAULT 1')
            except Exception:
                pass
            # 迁移：为旧表添加 driver_version 列（JDBC 驱动版本选择）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "driver_version" TEXT DEFAULT \'\'')
            except Exception:
                pass
            # 迁移：为旧表添加 use_sid 列（Oracle SID 格式连接开关）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "use_sid" INTEGER DEFAULT 0')
            except Exception:
                pass
            # 迁移：为旧表添加 ssh_key_password 列（SSH 私钥文件密码）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "ssh_key_password" TEXT DEFAULT \'\'')
            except Exception:
                pass
            # 迁移：为旧表添加 jdbc_url 列（JDBC 完整连接串，Oracle JDBC 等优先于
            # host/port/service_name；缺失会导致监控采集回退用车段字段重建 URL，
            # 触发 issue #58 —— 大屏误报 Oracle 宕机）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "jdbc_url" TEXT DEFAULT \'\'')
            except Exception:
                pass
            # 迁移：为旧表添加 ssh_tunnel 列（经 SSH 隧道连接数据库开关，issue #64）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "ssh_tunnel" INTEGER DEFAULT 0')
            except Exception:
                pass
            # 迁移：宿主采集 OS 分流 + Windows 服务名单（远端 PowerShell 通道）
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "host_os" TEXT DEFAULT \'auto\'')
            except Exception:
                pass
            try:
                c.execute('ALTER TABLE instances ADD COLUMN "monitor_services" TEXT DEFAULT \'\'')
            except Exception:
                pass
            # 确保表存在，并按统一 DDL 补齐所有仍缺失的列。
            # 上面的逐列迁移只覆盖历史上新增过的扩展列；这里兜住 CREATE TABLE
            # 里的基础列（password 等）以及未来新增但漏写 ALTER 的列，避免
            # DELETE + 全字段 INSERT 整表抛异常。
            _ensure_instances_columns(conn)
            c.execute("DELETE FROM instances")
            for inst in self._instances.values():
                d = inst.to_dict() if not isinstance(inst, dict) else inst
                c.execute("""
                    INSERT OR REPLACE INTO instances
                    (id, name, db_type, host, port, "user", password, "database", service_name, gbase_server_name, tenant, sysdba,
                     connect_mode, auth_source, auth_mechanism, replica_set, tls, tls_ca_file, tls_cert_key_file, tls_allow_invalid_certs,
                     ssh_host, ssh_port, ssh_user, ssh_password, ssh_key_file, ssh_key_password, ssh_enabled, ssh_tunnel,
                     tags, "group", enabled, disabled_reason, disabled_at, enabled_at, description, created_at, updated_at, connection_mode,
                     encrypt, trust_server_certificate, use_sid, driver_version, jdbc_url,
                     host_os, monitor_services, collect_paused)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    d.get("id", ""), d.get("name", ""), d.get("db_type", ""),
                    d.get("host", ""), d.get("port", 0), d.get("user", ""),
                    d.get("password", ""), d.get("database", ""), d.get("service_name", ""),
                    d.get("gbase_server_name", ""), d.get("tenant", ""),
                    1 if d.get("sysdba") else 0,
                    d.get("connect_mode", ""),
                    d.get("auth_source", ""),
                    d.get("auth_mechanism", ""),
                    d.get("replica_set", ""),
                    1 if d.get("tls") else 0,
                    d.get("tls_ca_file", ""),
                    d.get("tls_cert_key_file", ""),
                    1 if d.get("tls_allow_invalid_certs") else 0,
                    d.get("ssh_host", ""), d.get("ssh_port", 22),
                    d.get("ssh_user", ""), d.get("ssh_password", ""),
                    d.get("ssh_key_file", ""), d.get("ssh_key_password", ""), 1 if d.get("ssh_enabled") else 0,
                    1 if d.get("ssh_tunnel") else 0,
                    json.dumps(d.get("tags", []), ensure_ascii=False),
                    self._normalize_group_name(d.get("group")), 1 if d.get("enabled", True) else 0,
                    d.get("disabled_reason", ""), d.get("disabled_at", ""), d.get("enabled_at", ""),
                    d.get("description", ""), d.get("created_at", ""), d.get("updated_at", ""),
                    # 空值归一化，避免存量空字符串导致路由拿到无效模式。
                    # sqlserver_jdbc 类型语义即 JDBC，缺省必须归一为 'jdbc'，
                    # 否则会被固化成 'odbc'，测试连接时错误走到 pyodbc 报错。
                    (d.get("connection_mode")
                     or ("jdbc" if d.get("db_type") == "sqlserver_jdbc" else "odbc")),
                    1 if d.get("encrypt") else 0,
                    1 if d.get("trust_server_certificate") else 0,
                    1 if d.get("use_sid") else 0,
                    d.get("driver_version", ""),
                    d.get("jdbc_url", ""),
                    # 宿主采集 OS 分流；存量行/缺省一律 auto（Linux 优先，失败回退 Windows）
                    (d.get("host_os") or "auto"),
                    d.get("monitor_services", "") or "",
                    1 if d.get("collect_paused") else 0
                ))
            conn.commit()
        except Exception as e:
            print(f"[InstanceManager] 保存 instances.db 失败: {e}")
            raise
        finally:
            if conn:
                conn.close()

        # ── 保存分组到 groups.db ──
        conn = None
        try:
            conn = sqlite3.connect(self.groups_db)
            c = conn.cursor()
            c.execute("""
                CREATE TABLE IF NOT EXISTS groups (
                    name TEXT PRIMARY KEY,
                    description TEXT DEFAULT '',
                    color TEXT DEFAULT '#378ADD',
                    created_at TEXT DEFAULT ''
                )
            """)
            c.execute("DELETE FROM groups")
            for grp in self._groups.values():
                d = grp.to_dict() if not isinstance(grp, dict) else grp
                c.execute("""
                    INSERT OR REPLACE INTO groups (name, description, color, created_at)
                    VALUES (?, ?, ?, ?)
                """, (d.get("name", ""), d.get("description", ""),
                      d.get("color", "#378ADD"), d.get("created_at", "")))
            conn.commit()
        except Exception as e:
            print(f"[InstanceManager] 保存 groups.db 失败: {e}")
            raise
        finally:
            if conn:
                conn.close()

        # 本进程刚写库，原子推高 rev 戳并同步本进程记录，避免下次读取误判为外部变更而重复 reload
        self._bump_rev(self.instances_db)
        self._bump_rev(self.groups_db)
        self._instances_rev = self._read_rev(self.instances_db)
        self._groups_rev = self._read_rev(self.groups_db)

    def _init_database(self):
        """初始化数据库"""
        conn = sqlite3.connect(self.db_file)
        cursor = conn.cursor()

        # 巡检历史表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS inspection_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                instance_id TEXT NOT NULL,
                instance_name TEXT,
                db_type TEXT,
                inspect_time TEXT,
                health_score INTEGER,
                risk_count INTEGER,
                risk_level TEXT,
                report_path TEXT,
                duration REAL,
                auto_analyze TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 实例健康趋势表
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS instance_trend (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                instance_id TEXT NOT NULL,
                date TEXT NOT NULL,
                health_score INTEGER,
                risk_count INTEGER,
                connection_time REAL,
                query_count INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(instance_id, date)
            )
        """)

        # 首页巡检日历按近一年范围读取 inspection_history，数据量上来后靠此索引
        # 避免全表扫描；IF NOT EXISTS 保证老库启动即自动补齐，无需迁移。
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_insp_history_time
            ON inspection_history(inspect_time)
        """)

        # 数据源生命周期（启用/停用）审计表：每次状态变更追加一条记录，
        # 停用记录 start_ts 且 end_ts 为空；重新启用时闭合该行并追加一条启用记录。
        # SLA 统计据此按实际停用区间从有效监控时长中精确扣减（跨天/跨月/多次启停）。
        # 与巡检历史同库（pro_history.db），删除数据源时一并清理。
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS instance_lifecycle (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                instance_id TEXT NOT NULL,
                event TEXT NOT NULL,          -- disable / enable / create
                operator TEXT DEFAULT '',     -- 操作人（会话用户名；系统操作为 system）
                reason TEXT DEFAULT '',       -- 停用原因（启用事件可为空）
                start_ts TEXT NOT NULL,       -- 状态开始时间（isoformat；启用事件=恢复监控时间）
                end_ts TEXT,                  -- 状态结束时间（停用记录被重新启用时闭合；启用记录恒为空）
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_lifecycle_instance
            ON instance_lifecycle(instance_id, start_ts)
        """)

        conn.commit()
        conn.close()

    def _generate_id(self, name: str, db_type: str) -> str:
        """生成唯一ID"""
        raw = f"{name}-{db_type}-{datetime.now().isoformat()}".encode()
        return hashlib.md5(raw).hexdigest()[:12]

    def export_csv(self) -> str:
        """导出所有实例为 CSV 格式（密码为空）"""
        import csv
        import io
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=[
            'name', 'db_type', 'host', 'port', 'user', 'password',
            'service_name', 'sysdba', 'group', 'tags', 'description'
        ])
        writer.writeheader()
        for inst in self._instances.values():
            row = {
                'name': inst.name,
                'db_type': inst.db_type,
                'host': inst.host,
                'port': inst.port,
                'user': inst.user,
                'password': '',  # 不导出明文密码
                'service_name': inst.service_name,
                'gbase_server_name': inst.gbase_server_name,
                'sysdba': inst.sysdba,
                'group': inst.group,
                'tags': ','.join(inst.tags or []),
                'description': inst.description,
            }
            writer.writerow(row)
        return output.getvalue()

    # ── JSON 全量导出/导入（升级迁移用） ──────────────────────────

    EXPORT_SCHEMA = 'dbcheck.instances'
    # 密码类字段：导出时解密/剥离，导入时由 add/update 自动重新加密
    _SECRET_FIELDS = ('password', 'ssh_password', 'ssh_key_password')

    def export_json(self, include_password: bool = True,
                    ids: Optional[List[str]] = None) -> Dict[str, Any]:
        """导出全部实例为可迁移 JSON。

        升级/换机迁移场景：全保真导出所有连接参数（CSV 做不到——它不含密码、
        也不含 SSH/MongoDB/Redis/TLS 等扩展字段）。

        Args:
            include_password: True 时导出**明文密码**（调用方必须警示用户妥善
                保管文件）；False 时彻底剥离密码字段，导入后需重新录入。
            ids: 只导出这些实例 id（None=全部）。路由层用它传"当前身份可见集合"，
                避免越权带走他人数据源。

        Returns:
            dict: {schema, app, exported_at, with_password, groups, instances}
        """
        self._ensure_instances_fresh()
        out = []
        for iid, inst in self._instances.items():
            if ids is not None and iid not in ids:
                continue
            d = dict(inst) if isinstance(inst, dict) else inst.to_dict()
            if include_password:
                for k in self._SECRET_FIELDS:
                    if d.get(k):
                        try:
                            d[k] = _decrypt_pwd(d[k])
                        except Exception:
                            d[k] = ''  # 解密失败（db_key 变更）→ 留空由用户重录
            else:
                for k in self._SECRET_FIELDS:
                    d.pop(k, None)
            out.append(d)
        return {
            'schema': self.EXPORT_SCHEMA,
            'app': 'RaccoonX/DBCheck',
            'exported_at': datetime.now().isoformat(timespec='seconds'),
            'with_password': bool(include_password),
            'groups': [g.to_dict() for g in self.get_all_groups()],
            'instances': out,
        }

    def import_json(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """导入 export_json 产出的 JSON（merge 模式，同 id 覆盖更新、新数据源新增）。

        密码字段自动走 add_instance/update_instance 的加密链路重新加密，
        与本机 .db_key 绑定，无需关心导出方使用的密钥。
        未知字段自动忽略（向后/向前兼容），缺 name/db_type/host 的条目跳过。
        """
        if not isinstance(payload, dict):
            return {'ok': False, 'message': '导入内容格式错误（应为 JSON 对象）'}
        items = payload.get('instances')
        if not isinstance(items, list) or not items:
            return {'ok': False, 'message': '文件中没有 instances 数据（请确认是数据源导出文件）'}
        valid_fields = {f.name for f in dc_fields(DatabaseInstance)}
        added = updated = skipped = failed = 0
        errors: List[str] = []

        # 分组先落（导入数据源时组引用才不悬空）
        existing_groups = {g.name for g in self.get_all_groups()}
        for g in (payload.get('groups') or []):
            try:
                name = self._normalize_group_name((g or {}).get('name'))
                if name in STANDARD_GROUP_NAMES and name not in existing_groups:
                    self.add_group(InstanceGroup(
                        name=name, description=g.get('description', ''),
                        color=g.get('color', '#378ADD')))
                    existing_groups.add(name)
            except Exception as e:
                errors.append('分组 %s 导入失败: %s' % (g.get('name'), e))

        for idx, raw in enumerate(items):
            label = '#%d' % (idx + 1)
            try:
                if not isinstance(raw, dict):
                    skipped += 1
                    errors.append(label + ' 条目不是对象')
                    continue
                data = {k: v for k, v in raw.items() if k in valid_fields}
                data['db_type'] = str(data.get('db_type') or '').lower()
                # 导入文件里的历史分组名同样收敛到三套标准环境（issue #73）
                data['group'] = self._normalize_group_name(data.get('group'))
                if not (data.get('name') and data.get('db_type') and data.get('host')):
                    skipped += 1
                    errors.append(label + ' 缺少 name/db_type/host，已跳过')
                    continue
                label = data['name']
                iid = data.get('id') or ''
                if iid and iid in self._instances:
                    r = self.update_instance(iid, data)
                    if r.get('ok'):
                        updated += 1
                    else:
                        failed += 1
                        errors.append('%s 更新失败: %s' % (label, r.get('message')))
                    continue
                inst = DatabaseInstance(**data)
                r = self.add_instance(inst)
                if r.get('ok'):
                    added += 1
                    continue
                # id 冲突（跨机导入撞 id）：去掉 id 让引擎重新生成
                inst.id = ''
                r2 = self.add_instance(inst)
                if r2.get('ok'):
                    added += 1
                else:
                    failed += 1
                    errors.append('%s 导入失败: %s' % (label, r2.get('message')))
            except Exception as e:
                failed += 1
                errors.append('%s 异常: %s' % (label, e))

        msg = '新增 %d，更新 %d' % (added, updated)
        if skipped:
            msg += '，跳过 %d' % skipped
        if failed:
            msg += '，失败 %d' % failed
        return {'ok': failed == 0, 'added': added, 'updated': updated,
                'skipped': skipped, 'failed': failed,
                'errors': errors[:20], 'message': msg}

    def test_connection(self, instance_id: str) -> dict:
        """测试实例连接，返回 {'ok': bool, 'message': str}"""
        inst = self._instances.get(instance_id)
        if not inst:
            return {'ok': False, 'message': '实例不存在'}

        password = _decrypt_pwd(inst.password)
        db_type = inst.db_type.lower()

        try:
            if db_type == 'mysql':
                import pymysql
                conn = pymysql.connect(
                    host=inst.host, port=inst.port,
                    user=inst.user, password=password,
                    connect_timeout=10,
                )
                conn.close()
                return {'ok': True, 'message': '连接成功 (MySQL %s:%d)' % (inst.host, inst.port)}

            elif db_type == 'oceanbase':
                import pymysql
                # OceanBase MySQL 租户：默认端口 2881，database 即租户名（默认 sys）。
                conn = pymysql.connect(
                    host=inst.host, port=inst.port or 2881,
                    user=inst.user, password=password,
                    database=inst.database or 'sys',
                    connect_timeout=10,
                )
                conn.close()
                return {'ok': True, 'message': '连接成功 (OceanBase %s:%d)' % (inst.host, inst.port)}

            if db_type in ('postgresql', 'pg'):
                import psycopg2
                conn = psycopg2.connect(
                    host=inst.host, port=inst.port,
                    user=inst.user, password=password,
                    connect_timeout=10,
                )
                conn.close()
                return {'ok': True, 'message': '连接成功 (PostgreSQL %s:%d)' % (inst.host, inst.port)}

            elif db_type == 'ivorysql':
                import psycopg2
                conn = psycopg2.connect(
                    host=inst.host, port=inst.port,
                    user=inst.user, password=password,
                    dbname='postgres', connect_timeout=10,
                )
                conn.close()
                return {'ok': True, 'message': '连接成功 (IvorySQL %s:%d)' % (inst.host, inst.port)}

            elif db_type == 'oracle':
                import oracledb
                dsn = inst.service_name or '%s:%d/orcl' % (inst.host, inst.port)
                mode = oracledb.SYSDBA if inst.sysdba else oracledb.AUTH_MODE_DEFAULT
                try:
                    conn = oracledb.connect(user=inst.user, password=password, dsn=dsn, mode=mode)
                except Exception as e:
                    err_str = str(e)
                    if 'DPY-3010' in err_str or 'DPY-3015' in err_str:
                        print('[Oracle Thick Mode] DPY-3010/3015 detected, attempting thick mode fallback...', flush=True)
                        # thin mode 不支持 11g / 老密码验证器(0x939)，尝试 thick mode
                        _ok = False
                        try:
                            oracledb.init_oracle_client()
                            _ok = True
                            print('[Oracle Thick Mode] Auto-detect OK', flush=True)
                        except Exception as ae:
                            print(f'[Oracle Thick Mode] Auto-detect failed: {ae}', flush=True)
                        if not _ok:
                            _sys = platform.system().lower()
                            if _sys == 'windows':
                                _sub, _mk = 'windows_x64', 'oci.dll'
                            elif _sys == 'linux':
                                _sub, _mk = 'linux_x64', 'libclntsh.so'
                            elif _sys == 'darwin':
                                _sub, _mk = 'darwin_x64', 'libclntsh.dylib'
                            else:
                                _sub, _mk = None, None
                            if _sub:
                                # 随包 Instant Client 目录一律以 paths.PROJECT_ROOT 为准，
                                # 禁止用 __file__ 上溯推算：pro/ 迁入 modules/pro/ 后，
                                # 上溯两级只到 D:/DBCheck/modules，会去找不存在的
                                # modules/drivers/oracle_client/<平台>，导致厚模式回退失败。
                                _bd = str(paths.PROJECT_ROOT / 'drivers' / 'oracle_client' / _sub)
                                _dir_exists = os.path.isdir(_bd)
                                _marker_exists = os.path.isfile(os.path.join(_bd, _mk)) if _dir_exists else False
                                print(f'[Oracle Thick Mode] Bundled dir={_bd}, dir_exists={_dir_exists}, marker_exists={_marker_exists}', flush=True)
                                if _dir_exists and _marker_exists:
                                    try:
                                        oracledb.init_oracle_client(lib_dir=_bd)
                                        _ok = True
                                        print(f'[Oracle Thick Mode] Bundled init OK: {_bd}', flush=True)
                                    except Exception as be:
                                        print(f'[Oracle Thick Mode] Bundled init failed: {be}', flush=True)
                        if not _ok:
                            return {'ok': False, 'message': 'Oracle 11g 需要 Instant Client，请将包解压到 drivers/oracle_client/windows_x64 目录'}
                        print('[Oracle Thick Mode] Reconnecting with thick mode...', flush=True)
                        conn = oracledb.connect(user=inst.user, password=password, dsn=dsn, mode=mode)
                    else:
                        raise
                conn.close()
                sysdba_msg = " (SYSDBA)" if inst.sysdba else ""
                return {'ok': True, 'message': '连接成功 (Oracle%s %s)' % (sysdba_msg, dsn)}

            elif db_type == 'sqlserver':
                import pyodbc
                driver = '{ODBC Driver 17 for SQL Server}'
                dsn = 'DRIVER=%s;SERVER=%s,%d;DATABASE=master;UID=%s;PWD=%s' % (
                    driver, inst.host, inst.port, inst.user, password)
                conn = pyodbc.connect(dsn, timeout=10)
                conn.close()
                return {'ok': True, 'message': '连接成功 (SQL Server %s:%d)' % (inst.host, inst.port)}

            elif db_type == 'dm':
                try:
                    import dmPython
                    dsn = '%s:%d' % (inst.host, inst.port)
                    conn = dmPython.connect(user=inst.user, password=password, server=dsn)
                    conn.close()
                    return {'ok': True, 'message': '连接成功 (DM %s:%d)' % (inst.host, inst.port)}
                except ImportError:
                    return {'ok': False, 'message': 'dmPython 驱动未安装'}

            elif db_type == 'tidb':
                import pymysql
                conn = pymysql.connect(
                    host=inst.host, port=inst.port,
                    user=inst.user, password=password,
                    connect_timeout=10,
                )
                conn.close()
                return {'ok': True, 'message': '连接成功 (TiDB %s:%d)' % (inst.host, inst.port)}

            elif db_type == 'yashandb':
                try:
                    import yasdb
                    conn = yasdb.connect(host=inst.host, port=inst.port, user=inst.user, password=password)
                    conn.close()
                    return {'ok': True, 'message': '连接成功 (YashanDB %s:%d)' % (inst.host, inst.port)}
                except ImportError as e:
                    return {'ok': False, 'message': f'yasdb 驱动未安装: {str(e)}'}

            elif db_type == 'kingbase':
                import psycopg2
                conn = psycopg2.connect(
                    host=inst.host, port=inst.port,
                    user=inst.user, password=password,
                    dbname=inst.database or 'kingbase', connect_timeout=10,
                )
                conn.close()
                return {'ok': True, 'message': '连接成功 (KingbaseES %s:%d)' % (inst.host, inst.port)}

            elif db_type == 'gbase':
                try:
                    import pymysql
                    conn = pymysql.connect(
                        host=inst.host, port=inst.port,
                        user=inst.user, password=password,
                        database=inst.database or 'gbase01',
                        connect_timeout=10, charset='utf8mb4'
                    )
                    conn.close()
                    return {'ok': True, 'message': '连接成功 (GBase 8s %s:%d)' % (inst.host, inst.port)}
                except ImportError as e:
                    return {'ok': False, 'message': 'pymysql 驱动未安装: %s' % str(e)}
                except Exception as e:
                    err = str(e)
                    if 'Lost connection' in err or 'Can not get' in err:
                        return {'ok': False, 'message': '连接失败: %s\n提示：GBase 8s 需要开启 MySQL 协议支持' % err}
                    return {'ok': False, 'message': '连接失败: %s' % err}
            
            # 插件数据库类型：尝试委托给插件
            try:
                from modules.pluginkit.loader import discover_plugins
                plugins = discover_plugins()
                plugin_meta = None
                for p in plugins:
                    if p.get('enabled') and p.get('db_type') == db_type:
                        plugin_meta = p
                        break
                
                if plugin_meta:
                    # 加载插件并尝试测试连接
                    plugin_path = plugin_meta.get('path')
                    main_file = plugin_meta.get('main_file', 'main_plugin.py')
                    
                    import importlib.util
                    spec = importlib.util.spec_from_file_location(
                        f"plugin_{db_type}",
                        f"{plugin_path}/{main_file}"
                    )
                    if spec:
                        module = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(module)
                        
                        # 查找引擎类（名称包含 Engine 的类）
                        engine_class = None
                        for attr_name in dir(module):
                            attr = getattr(module, attr_name)
                            if isinstance(attr, type) and 'Engine' in attr_name:
                                engine_class = attr
                                break
                        
                        if engine_class:
                            engine = engine_class()
                            # 尝试调用连接测试方法
                            if hasattr(engine, 'test_connection'):
                                return engine.test_connection(inst)
                            elif hasattr(engine, 'connect'):
                                # 尝试连接，成功则关闭并返回成功
                                try:
                                    conn = engine.connect(inst)
                                    if conn:
                                        if hasattr(conn, 'close'):
                                            conn.close()
                                        return {'ok': True, 'message': '连接成功 (插件 %s)' % db_type}
                                    else:
                                        return {'ok': False, 'message': '连接失败: 插件返回空连接'}
                                except Exception as conn_e:
                                    return {'ok': False, 'message': '连接失败: %s' % str(conn_e)}
                            else:
                                return {'ok': False, 'message': '插件 %s 不支持连接测试' % db_type}
            except Exception as plugin_e:
                return {'ok': False, 'message': '插件连接测试失败: %s' % str(plugin_e)}
            
            else:
                return {'ok': False, 'message': '不支持的数据库类型: %s' % db_type}

        except ImportError as e:
            return {'ok': False, 'message': '驱动未安装: %s' % str(e)}
        except Exception as e:
            return {'ok': False, 'message': '连接失败: %s' % str(e)}

    def add_instance(self, instance: DatabaseInstance) -> Dict[str, Any]:
        """添加实例（密码自动加密）"""
        instance.group = self._normalize_group_name(instance.group)
        if not instance.id:
            instance.id = self._generate_id(instance.name, instance.db_type)
        if instance.id in self._instances:
            return {"ok": False, "message": "实例ID已存在"}
        # 加密密码
        instance.password = _encrypt_pwd(instance.password)
        if instance.ssh_password:
            instance.ssh_password = _encrypt_pwd(instance.ssh_password)
        if instance.ssh_key_password:
            instance.ssh_key_password = _encrypt_pwd(instance.ssh_key_password)
        self._instances[instance.id] = instance
        self._save_data()
        return {"ok": True, "message": "实例添加成功", "instance_id": instance.id}

    def update_instance(self, instance_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """更新实例（密码变更时自动加密）"""
        if instance_id not in self._instances:
            return {"ok": False, "message": "实例不存在"}
        instance = self._instances[instance_id]
        for key, value in updates.items():
            if hasattr(instance, key):
                # 空值跳过，保留原值（密码字段除外：空密码不保存）。
                # monitor_services 必须允许清空：清空即回到「自动识别数据库服务」。
                if value is None:
                    continue
                if isinstance(value, str) and value == '' and key not in (
                        'ssh_host', 'ssh_user', 'ssh_key_file', 'monitor_services'):
                    continue
                if key == 'group':
                    value = self._normalize_group_name(value)
                # 密码字段自动加密
                if key in ('password', 'ssh_password', 'ssh_key_password') and value:
                    value = _encrypt_pwd(value)
                setattr(instance, key, value)
        instance.updated_at = datetime.now().isoformat()
        self._save_data()
        return {"ok": True, "message": "实例更新成功"}

    def delete_instance(self, instance_id: str) -> Dict[str, Any]:
        """删除实例，同时清理巡检历史和趋势数据；失败回滚，不静默部分成功"""
        if instance_id not in self._instances:
            return {"ok": False, "message": "实例不存在"}

        # 先备份，便于回滚
        deleted_inst = self._instances[instance_id]

        # 删除关联的巡检历史和趋势数据
        hist_conn = None
        try:
            hist_conn = sqlite3.connect(self.db_file)
            cursor = hist_conn.cursor()
            cursor.execute("DELETE FROM inspection_history WHERE instance_id = ?", (instance_id,))
            cursor.execute("DELETE FROM instance_trend WHERE instance_id = ?", (instance_id,))
            cursor.execute("DELETE FROM instance_lifecycle WHERE instance_id = ?", (instance_id,))
            hist_conn.commit()
        except Exception as e:
            print(f"[InstanceManager] 删除历史数据失败: {e}")
            if hist_conn:
                try: hist_conn.close()
                except Exception: pass
            raise RuntimeError(f"删除历史数据失败: {e}")
        finally:
            if hist_conn:
                try: hist_conn.close()
                except Exception: pass

        # 从内存删除，并持久化到 DB
        del self._instances[instance_id]
        try:
            self._save_data()
        except Exception as e:
            # 回滚：把实例加回内存（DB 写入失败，内存必须与 DB 一致）
            self._instances[instance_id] = deleted_inst
            print(f"[InstanceManager] 删除实例持久化失败，已回滚: {e}")
            raise RuntimeError(f"删除实例持久化失败: {e}")

        return {"ok": True, "message": "实例及历史数据删除成功"}

    # ── 生命周期（启用/停用）管理 ─────────────────────────────
    def set_instance_state(self, instance_id: str, enabled: bool, reason: str = "",
                           operator: str = "system") -> Dict[str, Any]:
        """切换数据源启用/停用状态（后端业务联动入口，不只改前端）。

        - 停用：保留全部配置，停止实时监控采集 / 自动巡检 / 自动告警（采集循环按
          enabled 过滤），写入停用原因并闭合/追加 instance_lifecycle 审计记录。
        - 启用：无需重填配置，恢复原有监控巡检告警配置，从启用时刻起恢复 SLA 统计，
          停用时段不补计为宕机（由 get_disabled_intervals 供 SLA 扣减）。
        - 幂等：目标状态与当前一致时不产生新审计记录，直接返回成功。
        """
        self._ensure_instances_fresh()
        if instance_id not in self._instances:
            return {"ok": False, "message": "实例不存在"}
        inst = self._instances[instance_id]
        target = bool(enabled)
        if bool(inst.enabled) == target:
            return {"ok": True, "message": "状态未变化",
                    "instance_id": instance_id, "enabled": target, "changed": False}

        now = datetime.now().isoformat()
        conn = None
        try:
            # 1) 先写审计表（与状态同库不同文件；失败则整体不生效，保持原子性）
            conn = sqlite3.connect(self.db_file)
            cur = conn.cursor()
            if not target:  # 停用：闭合上一条未闭合的启用记录并追加停用记录
                cur.execute("""
                    UPDATE instance_lifecycle SET end_ts = ?
                    WHERE instance_id = ? AND event = 'enable' AND end_ts IS NULL
                """, (now, instance_id))
                cur.execute("""
                    INSERT INTO instance_lifecycle
                    (instance_id, event, operator, reason, start_ts, end_ts)
                    VALUES (?, 'disable', ?, ?, ?, NULL)
                """, (instance_id, operator, reason, now))
            else:           # 启用：闭合未闭合的停用记录并追加启用记录
                cur.execute("""
                    UPDATE instance_lifecycle SET end_ts = ?
                    WHERE instance_id = ? AND event = 'disable' AND end_ts IS NULL
                """, (now, instance_id))
                cur.execute("""
                    INSERT INTO instance_lifecycle
                    (instance_id, event, operator, reason, start_ts, end_ts)
                    VALUES (?, 'enable', ?, '', ?, NULL)
                """, (instance_id, operator, now))
            conn.commit()
        except Exception as e:
            print(f"[InstanceManager] 生命周期审计写入失败: {e}")
            if conn:
                try: conn.close()
                except Exception: pass
            raise RuntimeError(f"生命周期审计写入失败: {e}")
        finally:
            if conn:
                try: conn.close()
                except Exception: pass

        # 2) 更新内存状态（不依赖 update_instance 的空值跳过语义，显式赋值）
        if target:
            inst.enabled = True
            inst.enabled_at = now
            # 重新启用不清空停用原因（保留审计痕迹），仅记录新的启用时间
        else:
            inst.enabled = False
            inst.disabled_at = now
            if reason:
                inst.disabled_reason = reason
        inst.updated_at = now
        try:
            self._save_data()
        except Exception as e:
            print(f"[InstanceManager] 状态切换持久化失败: {e}")
            raise RuntimeError(f"状态切换持久化失败: {e}")
        return {"ok": True, "message": "已停用" if not target else "已启用",
                "instance_id": instance_id, "enabled": target, "changed": True}

    def get_lifecycle_history(self, instance_id: str = None, limit: int = 200) -> List[Dict]:
        """查询生命周期审计历史；instance_id 为空返回全部实例的记录。

        按时间倒序；每条含 instance_id / event / operator / reason /
        start_ts / end_ts（end_ts 为空 = 该状态持续中）。
        """
        conn = None
        try:
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            if instance_id:
                rows = cur.execute("""
                    SELECT instance_id, event, operator, reason, start_ts, end_ts, created_at
                    FROM instance_lifecycle WHERE instance_id = ?
                    ORDER BY start_ts DESC LIMIT ?
                """, (instance_id, int(limit))).fetchall()
            else:
                rows = cur.execute("""
                    SELECT instance_id, event, operator, reason, start_ts, end_ts, created_at
                    FROM instance_lifecycle
                    ORDER BY start_ts DESC LIMIT ?
                """, (int(limit),)).fetchall()
            return [dict(r) for r in rows]
        except Exception as e:
            print(f"[InstanceManager] 读取生命周期历史失败: {e}")
            return []
        finally:
            if conn:
                try: conn.close()
                except Exception: pass

    def get_disabled_intervals(self, from_ts: datetime, to_ts: datetime) -> Dict[str, List[tuple]]:
        """返回各数据源在 [from_ts, to_ts] 内的停用区间，供 SLA 有效时长扣减。

        区间为 (start_dt, end_dt) 秒级 datetime 元组：
        - 已闭合记录：停用开始 → 重新启用时刻；
        - 未闭合记录（仍在停用中）：停用开始 → 报表窗口末端（to_ts）；
        - 与窗口重叠部分自动 clamp，多次启停产生的多段区间原样保留（不合并，
          由调用方按需处理）；窗口外区间剔除；解析失败的记录跳过不抛错。
        """
        out: Dict[str, List[tuple]] = {}
        conn = None
        try:
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            rows = cur.execute("""
                SELECT instance_id, start_ts, end_ts FROM instance_lifecycle
                WHERE event = 'disable'
            """).fetchall()
            for r in rows:
                try:
                    start = datetime.fromisoformat(r['start_ts'])
                except Exception:
                    continue
                if r['end_ts']:
                    try:
                        end = datetime.fromisoformat(r['end_ts'])
                    except Exception:
                        end = None
                else:
                    end = None  # 仍在停用中
                if end is None:
                    # 未闭合：停用持续到报表窗口末端（取窗口末端，不取 now，
                    # 避免未来时间污染统计）
                    end = to_ts
                # clamp 到报表窗口，窗口外区间剔除
                s = max(start, from_ts)
                e = min(end, to_ts)
                if s >= e:
                    continue
                out.setdefault(r['instance_id'], []).append((s, e))
            return out
        except Exception as e:
            print(f"[InstanceManager] 读取停用区间失败: {e}")
            return {}
        finally:
            if conn:
                try: conn.close()
                except Exception: pass

    def get_all_instances(self, mask_password: bool = True) -> List[Dict]:
        """获取所有实例，密码脱敏"""
        self._ensure_instances_fresh()
        result = []
        for inst in self._instances.values():
            # 统一转为字典（兼容对象和字典两种存储格式）
            if isinstance(inst, dict):
                d = inst.copy()
            else:
                d = inst.to_dict()
            if mask_password and d.get('password'):
                d['password'] = '********'
            result.append(d)
        return result

    def get_instance(self, instance_id: str, mask_password: bool = True) -> Optional[Dict]:
        """获取单个实例，密码脱敏"""
        self._ensure_instances_fresh()
        inst = self._instances.get(instance_id)
        if not inst:
            return None
        if isinstance(inst, dict):
            d = inst.copy()
        else:
            d = inst.to_dict()
        if mask_password and d.get('password'):
            d['password'] = '********'
        return d

    def get_instance_decrypted(self, instance_id: str) -> Optional[Dict]:
        """获取单个实例，密码解密（供巡检使用）"""
        self._ensure_instances_fresh()
        inst = self._instances.get(instance_id)
        if not inst:
            return None
        if isinstance(inst, dict):
            d = inst.copy()
        else:
            d = inst.to_dict()
        if d.get('password'):
            d['password'] = _decrypt_pwd(d['password'])
        if d.get('ssh_password'):
            d['ssh_password'] = _decrypt_pwd(d['ssh_password'])
        if d.get('ssh_key_password'):
            d['ssh_key_password'] = _decrypt_pwd(d['ssh_key_password'])
        return d

    def get_all_instances_decrypted(self) -> List[Dict]:
        """获取所有实例，``password`` / ``ssh_password`` 已解密。

        专供**服务端后台连接**场景使用（实时监控采集器、监控引擎、调度器等），
        这些场景需要真实明文密码才能建立数据库 / SSH 连接。

        与 ``get_all_instances(mask_password=False)`` 的区别：后者只是"不脱敏"，
        返回的仍是加密密文；若直接把它交给驱动去认证，会表现为
        ``ORA-01005: null password given`` / ``password authentication failed``
        等认证错误（密文被当成密码提交）。

        解密失败（``.db_key`` 变更 / 密文损坏）的实例，其密码字段为 ``''``
        （见 ``_decrypt_pwd`` 的语义约定），调用方可据此判断需要用户重新录入。

        Returns:
            List[Dict]: 实例字典列表，密码字段为明文。
        """
        self._ensure_instances_fresh()
        result = []
        for inst in self._instances.values():
            # 统一转为字典（兼容对象和字典两种存储格式）
            if isinstance(inst, dict):
                d = inst.copy()
            else:
                d = inst.to_dict()
            if d.get('password'):
                d['password'] = _decrypt_pwd(d['password'])
            if d.get('ssh_password'):
                d['ssh_password'] = _decrypt_pwd(d['ssh_password'])
            result.append(d)
        return result




    def get_instances_by_group(self, group: str) -> List[DatabaseInstance]:
        """按分组获取实例"""
        self._ensure_instances_fresh()
        return [inst for inst in self._instances.values() if inst.group == group]

    def get_instances_by_tag(self, tag: str) -> List[DatabaseInstance]:
        """按标签获取实例"""
        self._ensure_instances_fresh()
        return [inst for inst in self._instances.values() if tag in inst.tags]

    def get_instances_by_type(self, db_type: str) -> List[DatabaseInstance]:
        """按数据库类型获取实例"""
        self._ensure_instances_fresh()
        return [inst for inst in self._instances.values() if inst.db_type == db_type]

    def get_enabled_instances(self) -> List[DatabaseInstance]:
        """获取启用的实例"""
        self._ensure_instances_fresh()
        return [inst for inst in self._instances.values() if inst.enabled]

    # 分组管理
    @staticmethod
    def _normalize_group_name(name) -> str:
        """把历史/外部传入的分组名收敛到三套标准环境的英文 code。"""
        value = str(name or '').strip()
        value = LEGACY_GROUP_MAP.get(value, value)
        return value if value in STANDARD_GROUP_NAMES else DEFAULT_GROUP

    def _normalize_environment_groups(self) -> bool:
        """把内存中的实例分组与分组表整体归一为英文 code，返回是否发生迁移。"""
        changed = False
        for inst in self._instances.values():
            old = getattr(inst, 'group', '')
            new = self._normalize_group_name(old)
            if old != new:
                inst.group = new
                changed = True
        if set(self._groups.keys()) != set(STANDARD_GROUP_NAMES):
            changed = True
        self._groups = {
            name: InstanceGroup(name, desc, color)
            for name, desc, color in STANDARD_GROUPS
        }
        return changed

    def add_group(self, group: InstanceGroup) -> Dict[str, Any]:
        """添加分组：仅允许三套标准环境，且固定存在、不可新建。"""
        name = self._normalize_group_name(group.name)
        if name not in STANDARD_GROUP_NAMES:
            return {"ok": False, "message": "仅支持 production / test / development 三个环境分组"}
        if name in self._groups:
            return {"ok": False, "message": "环境分组已存在"}

        self._groups[name] = group
        self._save_data()
        return {"ok": True, "message": "分组添加成功"}

    def delete_group(self, group_name: str) -> Dict[str, Any]:
        """删除分组：三套标准环境固定保留，不允许删除。"""
        if group_name in STANDARD_GROUP_NAMES:
            return {"ok": False, "message": "production / test / development 环境分组不能删除"}
        return {"ok": False, "message": "分组不存在"}

    def get_all_groups(self) -> List[InstanceGroup]:
        """获取所有分组"""
        self._ensure_groups_fresh()
        return list(self._groups.values())

    # 统计信息
    def get_statistics(self) -> Dict[str, Any]:
        """获取统计信息"""
        self._ensure_instances_fresh()
        total = len(self._instances)
        enabled = len([i for i in self._instances.values() if i.enabled])

        # 按类型统计
        by_type = {}
        for inst in self._instances.values():
            by_type[inst.db_type] = by_type.get(inst.db_type, 0) + 1

        # 按分组统计
        by_group = {}
        for inst in self._instances.values():
            by_group[inst.group] = by_group.get(inst.group, 0) + 1

        # 计算风险项总数
        total_risks = 0
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute("SELECT SUM(risk_count) FROM inspection_history")
            result = cursor.fetchone()
            if result and result[0]:
                total_risks = result[0]
            conn.close()
        except Exception:
            pass

        return {
            "total_instances": total,
            "enabled_instances": enabled,
            "by_type": by_type,
            "by_group": by_group,
            "total_groups": len(self._groups),
            "total_risks": total_risks,
        }

    # 巡检历史记录
    def record_inspection(
        self,
        instance_id: str,
        instance_name: str,
        db_type: str,
        health_score: int,
        risk_count: int,
        risk_level: str,
        report_path: str,
        duration: float,
        host: str = '',
        auto_analyze: Optional[List[Dict]] = None
    ) -> Dict[str, Any]:
        """记录巡检历史"""
        conn = sqlite3.connect(self.db_file)
        cursor = conn.cursor()

        # 确保 auto_analyze 字段存在
        try:
            cursor.execute("ALTER TABLE inspection_history ADD COLUMN auto_analyze TEXT")
        except Exception:
            pass

        # 确保 host 字段存在
        try:
            cursor.execute("ALTER TABLE inspection_history ADD COLUMN host TEXT")
        except Exception:
            pass

        try:
            auto_analyze_json = json.dumps(auto_analyze, ensure_ascii=False) if auto_analyze else None

            # 插入历史记录
            cursor.execute("""
                INSERT INTO inspection_history
                (instance_id, instance_name, db_type, inspect_time, health_score,
                 risk_count, risk_level, report_path, duration, auto_analyze, host)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                instance_id, instance_name, db_type, datetime.now().isoformat(),
                health_score, risk_count, risk_level, report_path, duration,
                auto_analyze_json, host
            ))

            # 更新趋势数据
            today = datetime.now().strftime("%Y-%m-%d")
            cursor.execute("""
                INSERT OR REPLACE INTO instance_trend
                (instance_id, date, health_score, risk_count)
                VALUES (?, ?, ?, ?)
            """, (instance_id, today, health_score, risk_count))

            conn.commit()
            return {"ok": True, "message": "巡检记录已保存"}

        except Exception as e:
            conn.rollback()
            return {"ok": False, "message": f"记录失败: {str(e)}"}
        finally:
            conn.close()

    def get_inspection_history(
        self,
        instance_id: Optional[str] = None,
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        """获取巡检历史"""
        conn = sqlite3.connect(self.db_file)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        if instance_id:
            cursor.execute("""
                SELECT * FROM inspection_history
                WHERE instance_id = ?
                ORDER BY inspect_time DESC
                LIMIT ?
            """, (instance_id, limit))
        else:
            cursor.execute("""
                SELECT * FROM inspection_history
                ORDER BY inspect_time DESC
                LIMIT ?
            """, (limit,))

        rows = cursor.fetchall()
        conn.close()

        return [dict(row) for row in rows]

    def get_instance_trend(self, instance_id: str, days: int = 30) -> List[Dict[str, Any]]:
        """获取实例健康趋势"""
        conn = sqlite3.connect(self.db_file)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM instance_trend
            WHERE instance_id = ?
            ORDER BY date DESC
            LIMIT ?
        """, (instance_id, days))

        rows = cursor.fetchall()
        conn.close()

        return [dict(row) for row in rows]

    def get_global_health_score(self) -> int:
        """计算全局健康评分"""
        conn = sqlite3.connect(self.db_file)
        cursor = conn.cursor()

        # 获取最近一次巡检的每个实例的健康分
        cursor.execute("""
            SELECT instance_id, MAX(inspect_time) as latest, health_score
            FROM inspection_history
            GROUP BY instance_id
        """)

        rows = cursor.fetchall()
        conn.close()

        if not rows:
            return 0

        total_score = sum(row[2] for row in rows if row[2] is not None)
        return int(total_score / len(rows))

    # 批量操作
    def batch_add_from_csv(self, csv_content: str) -> Dict[str, Any]:
        """从CSV批量导入实例"""
        import csv
        import io

        added = 0
        errors = []

        reader = csv.DictReader(io.StringIO(csv_content))
        for row in reader:
            try:
                instance = DatabaseInstance(
                    id=self._generate_id(row.get("name", ""), row.get("db_type", "mysql")),
                    name=row.get("name", ""),
                    db_type=row.get("db_type", "mysql"),
                    host=row.get("host", ""),
                    port=int(row.get("port", 3306)),
                    user=row.get("user", ""),
                    password=row.get("password", ""),
                    service_name=row.get("service_name", ""),
                    tags=row.get("tags", "").split(","),
                    group=row.get("group") or DEFAULT_GROUP,
                    description=row.get("description", "")
                )
                result = self.add_instance(instance)
                if result["ok"]:
                    added += 1
                else:
                    errors.append(f"{row.get('name', 'unknown')}: {result['message']}")
            except Exception as e:
                errors.append(f"{row.get('name', 'unknown')}: {str(e)}")

        return {
            "ok": True,
            "added": added,
            "errors": errors,
            "message": f"成功导入 {added} 个实例"
        }


# 全局单例
_instance_manager: Optional[InstanceManager] = None


def get_instance_manager() -> InstanceManager:
    """获取实例管理器单例"""
    global _instance_manager
    if _instance_manager is None:
        _instance_manager = InstanceManager()
    return _instance_manager
