# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""节点身份（node_id / node_secret）持久化与恢复 —— 手机端订阅 P0 本地侧。

设计要点（详见 docs/design 技术方案，该目录按约定不进版本库）
--------------------------------------------------------------
- ``node_id`` 只是云中继的**通道地址**，不是许可证、不做任何本地授权校验；
  后端保持开源免费、离线全功能。付费闸门只在中继服务侧。
- 唯一性：``node_secret`` 取自 ``secrets.token_bytes(16)``（128-bit 熵），
  ``node_id`` 由 secret 经 SHA-256 派生为 UUID v4。不绑 MAC / 机器码 / CPU 序列号
  （虚拟机克隆会漂移，且阻碍合法的节点迁移）。由 secret 派生是为了让 26 字符
  Base32 恢复码**可逆**：重装系统后可凭恢复码完整重建同一身份。
- 两层本地存储（L1 主 / L2 同机冗余）：
  L1 = DATA_DIR/node_identity.json（#66/#67 已保证 frozen 下 exe 同级、Docker 卷内）；
  L2 = 用户级目录（Windows %APPDATA%、macOS Application Support、Linux XDG），
  防卸载重装 / 换安装目录 / 误删 data/。启动时自动双向同步并做冲突消解。
- 原子写 + 文件锁 + checksum + epoch 冲突裁决；升级快照自检见
  :func:`verify_upgrade_snapshot`。
- 测试隔离：``RACCOONX_IDENTITY_PRIMARY`` 覆盖 L1 路径、``RACCOONX_IDENTITY_DIR``
  覆盖 L2 目录；快照与订阅状态文件跟随 L1 所在目录。生产不使用这两个变量。

本模块只依赖标准库，可被回归脚本在子进程中独立导入（不触发 Flask 应用副作用）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from modules.core import paths
from modules.config import relay as relay_config

SCHEMA = 1
SECRET_BYTES = 16                     # 16B -> Base32 无填充恰好 26 字符
NODE_ID_NAMESPACE = b"RaccoonX/node-id/v1\x00"
ENV_PRIMARY = "RACCOONX_IDENTITY_PRIMARY"
ENV_USER_DIR = "RACCOONX_IDENTITY_DIR"


# ── 路径 ──────────────────────────────────────────────────────

def user_identity_dir() -> Path:
    """L2 用户级冗余目录（与安装目录解耦，重装软件不丢）。"""
    override = os.environ.get(ENV_USER_DIR)
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return Path(base) / "RaccoonX" / "identity" if base \
            else Path.home() / "AppData" / "Roaming" / "RaccoonX" / "identity"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "RaccoonX" / "identity"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "raccoonx" / "identity"


def primary_path() -> Path:
    override = os.environ.get(ENV_PRIMARY)
    return Path(override) if override else paths.NODE_IDENTITY_PATH


def replica_path() -> Path:
    return user_identity_dir() / "node_identity.json"


def lock_path() -> Path:
    return user_identity_dir() / ".identity.lock"


def snapshot_path() -> Path:
    return primary_path().parent / ".upgrade_snapshot.json"


def state_path() -> Path:
    return primary_path().parent / "subscription_state.json"


# ── 底层读写（原子 / 加锁 / 校验）──────────────────────────────

def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _chmod600(path: Path) -> None:
    if os.name == "posix":
        try:
            os.chmod(str(path), 0o600)
        except OSError:
            pass


@contextmanager
def _identity_lock():
    """跨进程互斥，防止 Web 进程与升级进程同时各生成一个身份。"""
    lp = lock_path()
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lp), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.stat(str(lp)).st_size == 0:
            os.ftruncate(fd, 1)
        os.lseek(fd, 0, os.SEEK_SET)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        os.close(fd)


def _secret_bytes(rec: dict) -> bytes:
    return base64.b64decode(rec["node_secret"], validate=True)


def _derive_node_id(secret: bytes) -> str:
    digest = hashlib.sha256(NODE_ID_NAMESPACE + secret).digest()[:16]
    return str(uuid.UUID(bytes=digest, version=4))


def _checksum(rec: dict) -> str:
    payload = "|".join([
        str(rec.get("schema")), str(rec.get("node_id")), str(rec.get("node_secret")),
        str(rec.get("created_at")), str(rec.get("epoch")),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _finalize(rec: dict) -> dict:
    rec["checksum"] = _checksum(rec)
    return rec


def _new_identity(epoch: int = 1, created_at: str | None = None) -> dict:
    secret = secrets.token_bytes(SECRET_BYTES)
    return _finalize({
        "schema": SCHEMA,
        "node_id": _derive_node_id(secret),
        "node_secret": base64.b64encode(secret).decode("ascii"),
        "created_at": created_at or _now(),
        "epoch": int(epoch),
        # origin 用于「重装后自动生成的新身份」与「用户显式恢复/导入的身份」裁决：
        # auto < restored/imported < bound。该字段不参与 checksum（非安全字段）。
        "origin": "auto",
    })


def _validate(rec) -> tuple[bool, str]:
    if not isinstance(rec, dict):
        return False, "not a dict"
    if rec.get("schema") != SCHEMA:
        return False, "schema mismatch"
    try:
        secret = _secret_bytes(rec)
        if len(secret) != SECRET_BYTES:
            return False, "bad secret length"
        if str(uuid.UUID(str(rec.get("node_id")))) != str(rec.get("node_id")):
            return False, "bad node_id"
        if _derive_node_id(secret) != rec.get("node_id"):
            return False, "node_id does not match secret"
        if not isinstance(rec.get("epoch"), int) or rec["epoch"] < 1:
            return False, "bad epoch"
        if not isinstance(rec.get("created_at"), str) or not rec["created_at"]:
            return False, "bad created_at"
        if rec.get("checksum") != _checksum(rec):
            return False, "checksum mismatch"
    except Exception as e:
        return False, f"invalid: {e}"
    return True, ""


def _read(path: Path) -> tuple[dict | None, str | None]:
    try:
        if not path.exists():
            return None, None
        with open(path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        ok, why = _validate(rec)
        return (rec, None) if ok else (None, why)
    except Exception as e:
        return None, f"read error: {e}"


def _write(path: Path, rec: dict) -> None:
    """原子写：同目录 tmp + os.replace，绝不直接覆盖现有身份文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    _chmod600(tmp)
    os.replace(str(tmp), str(path))
    _chmod600(path)


def _write_both(rec: dict) -> None:
    _write(primary_path(), rec)
    _write(replica_path(), rec)


def _origin_rank(rec: dict) -> int:
    return {"auto": 0, "restored": 1, "imported": 1, "bound": 2}.get(rec.get("origin", "auto"), 0)


def _choose(a: dict, b: dict) -> tuple[dict, str]:
    """冲突裁决：epoch 大者优先；epoch 相同时「显式恢复/已绑定」优先于自动生成；
    其余取 created_at 更早者。

    关键场景：重装系统后首次启动会自动生成一个 auto 身份，此时用户输入恢复码
    或导入备份必须能覆盖它，否则订阅永远恢复不回来。
    """
    if a["epoch"] != b["epoch"]:
        return (a, "epoch") if a["epoch"] > b["epoch"] else (b, "epoch")
    ra, rb = _origin_rank(a), _origin_rank(b)
    if ra != rb:
        return (a, "origin") if ra > rb else (b, "origin")
    return (a, "created_at") if a["created_at"] <= b["created_at"] else (b, "created_at")


# ── 主入口 ────────────────────────────────────────────────────

def load_or_create() -> dict:
    """读取/生成身份并返回带来源说明的结果（含完整 identity，调用方自行过滤）。

    ``source`` ∈ created / primary / restored_from_replica / synced_to_replica /
    conflict_resolved；``conflict`` 表示两侧曾不一致且已按规则裁决。
    """
    with _identity_lock():
        p, r = primary_path(), replica_path()
        rec_p, err_p = _read(p)
        rec_r, err_r = _read(r)
        warnings = []
        if err_p:
            warnings.append(f"L1: {err_p}")
        if err_r:
            warnings.append(f"L2: {err_r}")

        if rec_p and rec_r:
            if rec_p["node_id"] == rec_r["node_id"] and rec_p["node_secret"] == rec_r["node_secret"]:
                return {"identity": rec_p, "source": "primary", "conflict": False,
                        "primary_ok": True, "replica_ok": True, "warnings": warnings}
            winner, rule = _choose(rec_p, rec_r)
            _write_both(winner)
            return {"identity": winner, "source": "conflict_resolved", "conflict": True,
                    "conflict_rule": rule, "primary_ok": True, "replica_ok": True,
                    "warnings": warnings + ["两侧身份不一致，已按 %s 裁决并回写" % rule]}
        if rec_p:
            _write(r, rec_p)
            return {"identity": rec_p, "source": "synced_to_replica", "conflict": False,
                    "primary_ok": True, "replica_ok": True, "warnings": warnings}
        if rec_r:
            _write(p, rec_r)
            return {"identity": rec_r, "source": "restored_from_replica", "conflict": False,
                    "primary_ok": True, "replica_ok": True, "warnings": warnings}
        rec = _new_identity()
        _write_both(rec)
        return {"identity": rec, "source": "created", "conflict": False,
                "primary_ok": True, "replica_ok": True, "warnings": warnings}


def adopt(rec: dict, force: bool = False) -> tuple[dict, str]:
    """接纳外部身份（恢复码 / 导入备份）：默认仍走冲突裁决，force 才强制替换。"""
    ok, why = _validate(rec)
    if not ok:
        raise ValueError(why)
    with _identity_lock():
        cur, _ = _read(primary_path())
        if force or cur is None:
            _write_both(rec)
            return rec, "adopted_force" if force else "adopted"
        winner, rule = _choose(cur, rec)
        _write_both(winner)
        return winner, "existing_wins_by_" + rule if winner is cur else "imported_wins_by_" + rule


def rotate() -> dict:
    """疑似泄露时轮换 secret：epoch + 1，node_id 随之变化，旧凭据全部失效。"""
    with _identity_lock():
        cur = load_or_create_unlocked()["identity"]
        rec = _new_identity(epoch=cur["epoch"] + 1)
        _write_both(rec)
        return rec


def load_or_create_unlocked() -> dict:
    """供已持锁的内部调用（rotate），避免 Windows msvcrt 重入死锁。"""
    p, r = primary_path(), replica_path()
    rec_p, _ = _read(p)
    rec_r, _ = _read(r)
    if rec_p and rec_r and rec_p["node_id"] != rec_r["node_id"]:
        return {"identity": _choose(rec_p, rec_r)[0]}
    return {"identity": rec_p or rec_r or _new_identity()}


def public_view(res: dict | None = None) -> dict:
    """前端可见字段：绝不返回 node_secret 或恢复码。"""
    res = res or load_or_create()
    rec = res["identity"]
    return {
        "node_id": rec["node_id"],
        "created_at": rec["created_at"],
        "epoch": rec["epoch"],
        "schema": rec["schema"],
        "source": res.get("source"),
        "conflict": bool(res.get("conflict")),
        "primary_path": str(primary_path()),
        "replica_path": str(replica_path()),
        "primary_ok": bool(res.get("primary_ok")),
        "replica_ok": bool(res.get("replica_ok")),
        "warnings": res.get("warnings", []),
    }


# ── 26 字符恢复码 ─────────────────────────────────────────────

def recovery_code(rec: dict | None = None) -> str:
    """由 node_secret 派生的可逆恢复码：5-5-5-5-6 分组，共 26 字符。"""
    rec = rec or load_or_create()["identity"]
    raw = base64.b32encode(_secret_bytes(rec)).decode("ascii").rstrip("=")
    return "-".join([raw[0:5], raw[5:10], raw[10:15], raw[15:20], raw[20:26]])


def parse_recovery_code(code: str) -> bytes:
    raw = "".join(c for c in str(code).upper() if c.isalnum())
    if len(raw) != 26:
        raise ValueError("恢复码必须为 26 个字符")
    padded = raw + "=" * ((8 - len(raw) % 8) % 8)
    secret = base64.b32decode(padded, casefold=True)
    if len(secret) != SECRET_BYTES:
        raise ValueError("恢复码长度无效")
    return secret


def restore_from_code(code: str) -> tuple[dict, str]:
    """凭恢复码重建同一身份。epoch 需在中继接入后与其同步（P0 中继阶段）。"""
    secret = parse_recovery_code(code)
    rec = _finalize({
        "schema": SCHEMA,
        "node_id": _derive_node_id(secret),
        "node_secret": base64.b64encode(secret).decode("ascii"),
        "created_at": _now(),
        "epoch": 1,
        "origin": "restored",
    })
    return adopt(rec)


# ── 备份导出 / 导入 ───────────────────────────────────────────

def export_backup() -> dict:
    rec = load_or_create()["identity"]
    return {"kind": "raccoonx-node-identity", "schema": SCHEMA, "exported_at": _now(),
            "identity": dict(rec)}


def import_backup(obj: dict, force: bool = False) -> tuple[dict, str]:
    if not isinstance(obj, dict) or obj.get("kind") != "raccoonx-node-identity":
        raise ValueError("不是有效的身份备份文件")
    rec = obj.get("identity")
    ok, why = _validate(rec)
    if not ok:
        raise ValueError("身份备份校验失败: " + why)
    rec = dict(rec)
    rec.setdefault("origin", "imported")
    return adopt(rec, force=force)


# ── 订阅开关状态（默认关）─────────────────────────────────────

# 官方中继地址的唯一出口是 modules/config/relay.py 配置文件（备案期后改那一行即可）。
# 订阅页不再下发也不展示该地址；relay_agent 与配对码生成统一走 effective_relay_url()，
# 不要在别处硬编码。
DEFAULT_RELAY_URL = (relay_config.OFFICIAL_RELAY_URL or "").strip().rstrip("/")

RELAY_MODE_OFFICIAL = "official"
RELAY_MODE_SELF = "self"
RELAY_MODES = (RELAY_MODE_OFFICIAL, RELAY_MODE_SELF)


def _normalize_state(st: dict) -> dict:
    """补齐 relay_mode，兼容旧版 subscription_state.json（无该字段）。

    旧文件里若存了非官方地址，推断为自建模式，避免升级后行为突变；
    空值或与官方配置一致则推断为官方模式。
    """
    mode = str(st.get("relay_mode") or "").strip().lower()
    if mode not in RELAY_MODES:
        saved = str(st.get("relay_url") or "").strip().rstrip("/")
        mode = RELAY_MODE_SELF if saved and saved != DEFAULT_RELAY_URL else RELAY_MODE_OFFICIAL
    st["relay_mode"] = mode
    return st


def effective_relay_url() -> str:
    """返回生效的中继地址：官方模式恒取配置文件地址，自建模式取用户输入。"""
    st = load_state()
    if st.get("relay_mode") == RELAY_MODE_SELF:
        saved = str(st.get("relay_url") or "").strip().rstrip("/")
        if saved:
            return saved
    return DEFAULT_RELAY_URL


def load_state() -> dict:
    try:
        with open(state_path(), "r", encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict) and isinstance(st.get("enabled"), bool):
            return _normalize_state(st)
    except Exception:
        pass
    return {"enabled": False, "relay_mode": RELAY_MODE_OFFICIAL,
            "relay_url": "", "updated_at": ""}


def set_state(enabled: bool, relay_url: str = "", relay_mode=None) -> dict:
    """持久化订阅状态。relay_mode 省略时按地址推断，兼容既有调用与回归脚本。"""
    if enabled:
        # 已开启订阅的身份标记为 bound：此后凭旧恢复码/备份不能意外覆盖真身。
        try:
            with _identity_lock():
                cur, _ = _read(primary_path())
                if cur and cur.get("origin", "auto") == "auto":
                    cur["origin"] = "bound"
                    _write_both(_finalize(cur))
        except Exception:
            pass
    url = str(relay_url or "")[:200].strip().rstrip("/")
    mode = str(relay_mode or "").strip().lower()
    if mode not in RELAY_MODES:
        mode = RELAY_MODE_SELF if url and url != DEFAULT_RELAY_URL else RELAY_MODE_OFFICIAL
    if mode == RELAY_MODE_OFFICIAL:
        url = DEFAULT_RELAY_URL
    st = {"enabled": bool(enabled), "relay_mode": mode,
          "relay_url": url, "updated_at": _now()}
    _write(state_path(), st)
    return st


# ── 升级快照自检（自动升级功能完成后不得覆盖 UUID）──────────────

def verify_upgrade_snapshot(version: str) -> dict:
    """升级后首次启动比对 node_id/epoch；不一致只报告，绝不静默生成新身份。

    升级程序须在替换程序文件前调用本函数（或直接写快照），并把 data/ 与 L2
    目录列入保护白名单。快照与身份文件同域，跟随测试隔离环境变量。
    """
    res = load_or_create()
    rec = res["identity"]
    sp = snapshot_path()
    try:
        with open(sp, "r", encoding="utf-8") as f:
            snap = json.load(f)
        if not isinstance(snap, dict):
            snap = None
    except Exception:
        snap = None

    out = {"ok": True, "node_id": rec["node_id"], "epoch": rec["epoch"],
           "version": str(version), "changed": False, "snapshot": "unchanged",
           "source": res.get("source"), "msg": ""}
    if snap is None:
        snap = {"version_from": str(version), "version_to": str(version),
                "node_id": rec["node_id"], "epoch": rec["epoch"],
                "identity_checksum": rec["checksum"], "ts": _now()}
        _write(sp, snap)
        out["snapshot"] = "created"
        return out
    if snap.get("node_id") != rec["node_id"] or snap.get("epoch") != rec["epoch"]:
        out.update({"ok": False, "changed": True, "snapshot": "mismatch",
                    "expected_node_id": snap.get("node_id"), "expected_epoch": snap.get("epoch"),
                    "msg": "升级前后身份不一致，请检查升级程序是否覆盖了 data/ 或用户级身份目录"})
        return out
    if snap.get("version_to") != str(version):
        snap["version_from"] = snap.get("version_to", "")
        snap["version_to"] = str(version)
        snap["identity_checksum"] = rec["checksum"]
        snap["ts"] = _now()
        _write(sp, snap)
        out["snapshot"] = "updated"
    return out
