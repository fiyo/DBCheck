# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""手机端订阅绑定 —— P0 本地侧 API。

职责边界（重要）
----------------
- 后端保持开源免费、离线全功能；本模块**不做任何订阅授权校验**，付费闸门在云中继。
- P0 本地侧实现「身份 + 订阅开关 + 一次性配对码 + 恢复/备份」；长连接由
  `modules/user_management/relay_agent.py` 承担，本模块只读取其连接状态。
- 配对码一次性、TTL 300s、进程内保存（重启即失效），仅含中继域名与 token，
  **绝不含 node_secret**；中继接入后由 relay agent 先把 token_hash 注册到中继。
- 敏感操作（开关 / 恢复码 / 备份 / 导入 / 轮换）一律 admin_required，
  身份与订阅状态永不加锁限制本地巡检功能。
"""

import json
import secrets
import threading
import time
from urllib.parse import urlparse

from flask import Blueprint, Response, jsonify, request

from modules.config.version import __version__
from modules.config import relay as relay_config
from modules.web.auth import admin_required, login_required
from modules.user_management import identity as ident

subscription_bp = Blueprint('subscription', __name__)

_PAIR_TTL = 300                 # 5 分钟，与技术方案一致
_pair_lock = threading.Lock()
_pair = {"code": "", "token": "", "expires_at": 0.0, "node_id": ""}


# ── 一次性配对码 ─────────────────────────────────────────────

def _new_pairing() -> dict:
    """生成 6 位数字验证码 + 二维码 token（同一配对请求的两种呈现）。"""
    res = ident.load_or_create()
    code = "%06d" % secrets.randbelow(1000000)
    token = secrets.token_urlsafe(16)
    with _pair_lock:
        _pair.update({"code": code, "token": token,
                      "expires_at": time.time() + _PAIR_TTL,
                      "node_id": res["identity"]["node_id"]})
    # 中继地址必填（空值回落官方默认）；二维码永远是可扫码的真实中继 URL
    relay = ident.effective_relay_url()
    qr_payload = relay + "/p/" + token
    return {"code": code, "qr_payload": qr_payload, "expires_at": _pair["expires_at"],
            "relay_configured": True}


def _clear_pairing() -> None:
    with _pair_lock:
        _pair.update({"code": "", "token": "", "expires_at": 0.0, "node_id": ""})


def get_pairing_material() -> dict:
    """供 relay agent 读取当前配对码明文（仅同进程内存，绝不落盘/外泄日志）。"""
    with _pair_lock:
        return dict(_pair)


def relay_status() -> dict:
    """读取出站长连接状态（agent 未启动时返回全 False，不阻断页面）。"""
    try:
        from modules.user_management import relay_agent
        return relay_agent.status()
    except Exception:
        return {"connected": False, "registered": False, "last_error": ""}


def _pairing_view() -> dict:
    st = ident.load_state()
    with _pair_lock:
        code, token, exp = _pair["code"], _pair["token"], _pair["expires_at"]
    left = int(exp - time.time())
    active = bool(st.get("enabled")) and bool(token) and left > 0
    relay = ident.effective_relay_url()
    return {
        "active": active,
        "code": code if active else "",
        "qr_payload": (relay + "/p/" + token) if active else "",
        "expires_in": max(0, left),
        "relay_configured": True,
        "relay_connected": bool(relay_status().get("connected")),
    }


def _valid_relay_url(url: str) -> bool:
    """自建中继地址格式校验（官方模式不走这里，地址来自配置文件）。"""
    if not url or len(url) > 200 or any(c.isspace() for c in url):
        return False
    try:
        u = urlparse(url)
    except Exception:
        return False
    return u.scheme in ("https", "http") and bool(u.netloc) and not u.query and not u.fragment


def _status_payload() -> dict:
    """状态载荷刻意不含官方中继地址：官方模式由后端配置读取，界面不展示。"""
    st = dict(ident.load_state())
    if st.get("relay_mode") != ident.RELAY_MODE_SELF:
        st["relay_url"] = ""          # 官方地址不出现在浏览器可见的接口响应里
    return {
        "ok": True,
        "identity": ident.public_view(),
        "subscription": st,
        "pairing": _pairing_view(),
        "upgrade": ident.verify_upgrade_snapshot(__version__),
        "relay": relay_status(),
        "self_relay_enabled": bool(relay_config.SELF_RELAY_ENABLED),
    }


# ── 状态与开关 ───────────────────────────────────────────────

@subscription_bp.route('/api/subscription/status', methods=['GET'])
@login_required
def subscription_status():
    """身份/订阅/配对/升级自检状态（不含 node_secret 与恢复码）。"""
    return jsonify(_status_payload())


@subscription_bp.route('/api/subscription/toggle', methods=['POST'])
@admin_required
def subscription_toggle():
    """开启/关闭订阅开关，并按「官方中继 / 自建中继」模式确定中继地址。

    - official：忽略前端传来的任何地址，直接使用 modules/config/relay.py 的配置值，
      因此浏览器与接口响应里都不出现官方地址（界面也不展示）。
    - self：当前未开放（SELF_RELAY_ENABLED=False），返回明确错误码；
      开放后校验用户填写的 URL 并持久化，relay_agent 会自动按新地址出站。
    """
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get("enabled", False))
    mode = str(data.get("relay_mode") or "").strip().lower() or ident.RELAY_MODE_OFFICIAL
    if mode not in ident.RELAY_MODES:
        return jsonify({"ok": False, "code": "INVALID_RELAY_MODE", "msg": "未知的中继模式"}), 400
    if mode == ident.RELAY_MODE_SELF and not relay_config.SELF_RELAY_ENABLED:
        return jsonify({"ok": False, "code": "SELF_RELAY_UNAVAILABLE",
                        "msg": "自建中继暂未开放，当前仅支持官方中继"}), 403
    if mode == ident.RELAY_MODE_OFFICIAL:
        relay_url = ident.DEFAULT_RELAY_URL
    else:
        relay_url = str(data.get("relay_url") or "").strip().rstrip("/")
        if enabled and not _valid_relay_url(relay_url):
            return jsonify({"ok": False, "code": "INVALID_RELAY_URL",
                            "msg": "请输入合法的 http(s) 中继服务地址"}), 400
    ident.set_state(enabled, relay_url, mode)
    if enabled:
        _new_pairing()
    else:
        _clear_pairing()
    return jsonify(_status_payload())


@subscription_bp.route('/api/subscription/pairing', methods=['GET'])
@login_required
def subscription_pairing():
    return jsonify({"ok": True, "pairing": _pairing_view()})


@subscription_bp.route('/api/subscription/pairing/refresh', methods=['POST'])
@admin_required
def subscription_pairing_refresh():
    if not ident.load_state().get("enabled"):
        return jsonify({"ok": False, "code": "SUBSCRIPTION_DISABLED", "msg": "订阅未开启"}), 409
    _new_pairing()
    return jsonify({"ok": True, "pairing": _pairing_view()})


# ── 恢复码 / 恢复 / 备份 / 轮换 ───────────────────────────────

@subscription_bp.route('/api/subscription/recovery-code', methods=['POST'])
@admin_required
def subscription_recovery_code():
    """一次性展示 26 字符恢复码；等同于身份，前端需提示用户抄存且勿外泄。"""
    return jsonify({"ok": True, "recovery_code": ident.recovery_code(),
                    "msg": "恢复码等同于本节点身份，请抄存到密码管理器；轮换后旧码失效"})


@subscription_bp.route('/api/subscription/restore', methods=['POST'])
@admin_required
def subscription_restore():
    """凭恢复码重建身份（恢复码丢失时可走手机端节点迁移，属中继阶段）。"""
    data = request.get_json(silent=True) or {}
    try:
        rec, source = ident.restore_from_code(str(data.get("code") or ""))
    except Exception as e:
        return jsonify({"ok": False, "code": "INVALID_RECOVERY_CODE", "msg": str(e)}), 400
    _clear_pairing()
    payload = _status_payload()
    payload.update({"source": source, "epoch_pending_sync": True,
                    "msg": "身份已恢复；epoch 将在中继服务接入后与其同步"})
    return jsonify(payload)


@subscription_bp.route('/api/subscription/backup', methods=['GET'])
@admin_required
def subscription_backup():
    """导出加密前原文身份备份（含 node_secret），由用户自行存网盘/U 盘。"""
    body = json.dumps(ident.export_backup(), ensure_ascii=False, indent=2)
    return Response(body, mimetype='application/json', headers={
        'Content-Disposition': 'attachment; filename="raccoonx-identity-backup.json"',
        'Cache-Control': 'no-store',
    })


@subscription_bp.route('/api/subscription/backup/import', methods=['POST'])
@admin_required
def subscription_backup_import():
    data = request.get_json(silent=True) or {}
    obj = data.get("backup") if isinstance(data.get("backup"), dict) else data
    try:
        rec, source = ident.import_backup(obj, force=bool(data.get("force")))
    except Exception as e:
        return jsonify({"ok": False, "code": "INVALID_BACKUP", "msg": str(e)}), 400
    _clear_pairing()
    payload = _status_payload()
    payload.update({"source": source})
    return jsonify(payload)


@subscription_bp.route('/api/subscription/rotate', methods=['POST'])
@admin_required
def subscription_rotate():
    """疑似泄露时轮换 secret：epoch+1、node_id 变化、旧恢复码与旧绑定全部失效。"""
    ident.rotate()
    _clear_pairing()
    payload = _status_payload()
    payload.update({"msg": "身份已轮换，请重新保存恢复码并在手机端重新绑定节点"})
    return jsonify(payload)


@subscription_bp.route('/api/subscription/upgrade-check', methods=['POST'])
@admin_required
def subscription_upgrade_check():
    """手动触发升级快照自检（自动升级接入后由升级程序调用）。"""
    return jsonify({"ok": True, "upgrade": ident.verify_upgrade_snapshot(__version__)})
