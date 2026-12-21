# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""手机端订阅 —— 本地 relay agent（主动出站长连接到云中继）。

职责边界（重要）
----------------
- **纯标准库实现**（ssl/socket/urllib，零新增依赖），不影响 PyInstaller 三端出包。
- 只在订阅开关开启且配置了中继地址时联网；默认关闭、断网/中继故障对本地巡检、
  报告与历史数据**零影响**，只是手机通道不可用。
- 本地后端保持开源免费、离线全功能：本模块**不做任何订阅授权校验**，付费闸门在中继。
- 数据库凭据、node_secret、原始报告**绝不上传**；只上报脱敏摘要与状态。
- 写操作：中继鉴权 + WS 帧验签 + 本地 action 白名单 + scope 校验 + 审计，
  **手机端绝不直接下发 SQL**。

协议（与 RaccoonX-Relay 私有仓 P0 对齐）
---------------------------------------
1. POST /api/v1/node/register    身份注册，verifier 签名 + ts/nonce 防重放
2. POST /api/v1/node/pair-token  上报二维码 token / 6 位码明文（TLS 保护，中继只存哈希）
3. WSS /ws/node                  hello → hello_ack{challenge} → auth{proof} → auth_ack
4. 双方各自派生 session_key，此后每帧 HMAC 签名，msg_id 防重放
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import socket
import ssl
import struct
import threading
import time
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

from modules.user_management import identity as ident

# ── 运行态（进程内，不落盘）────────────────────────────────────
_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None
_status = {
    "connected": False, "registered": False, "pairing_published": False,
    "session_id": "", "relay_url": "", "last_error": "", "last_connected_at": "",
    "epoch": 1, "commands_handled": 0,
}
_started = False
_published_token = ""          # 已上报过的配对 token，避免重复上报
_seen_commands: set[str] = set()
_MAX_SEEN = 500

_HTTP_TIMEOUT = 12
_WS_TIMEOUT_TICK = 1.0
_HEARTBEAT_INTERVAL = 30
_PAIR_CHECK_INTERVAL = 10
# 监控摘要上报周期（秒）：手机端走 HTTPS 轮询中继快照，不维持 WS。
_SNAPSHOT_INTERVAL = 60


# 与巡检 / 监控同进程，日志必须走 loghub 分类，绝不能 print 到共享 stdout。
_RELAY_LOGGER = logging.getLogger('dbcheck.monitor.relay_agent')


def _log(msg: str, level: int = logging.INFO) -> None:
    """只写入中央日志中枢的 monitor 分类，绝不污染巡检日志 / 控制台。

    巡检任务与 relay-agent 是同一进程内的并发线程，后台线程里任何 ``print``
    都会与巡检输出交错。改用 ``dbcheck.monitor.*`` logger 后：

    - loghub 的 ``MonitorConsoleFilter`` 丢弃其共享控制台输出；
    - 仍进入 hub 环形缓冲与 ``monitor.log`` 专属文件，保留排障能力；
    - 订阅页可从 ``status()['last_error']`` 看到当前错误。
    """
    try:
        from modules.loghub import init_loghub
        init_loghub()  # 幂等：确保首次输出前 ConsoleFilter 已安装
        _RELAY_LOGGER.log(level, msg)
    except Exception:
        pass


def _set_status(**kw) -> None:
    with _lock:
        _status.update(kw)


def status() -> dict:
    """供订阅绑定页读取的连接状态（不含任何密钥）。"""
    with _lock:
        return dict(_status)


def _strict_tls() -> bool:
    """显式强制严格校验（关闭裸 IP 自动放宽）。"""
    return os.environ.get("RACCOONX_RELAY_STRICT_TLS", "0").strip().lower() in ("1", "true", "yes", "on")


def _insecure_tls() -> bool:
    """显式要求跳过证书校验（严格模式优先）。"""
    if _strict_tls():
        return False
    return os.environ.get("RACCOONX_RELAY_INSECURE_TLS", "0").strip().lower() in ("1", "true", "yes", "on")


def _is_ip_endpoint(target: str) -> bool:
    """目标是否为裸 IP 端点（备案期官方中继），域名一律返回 False。"""
    try:
        host = urlparse(target if '://' in target else 'https://' + target).hostname or ''
        ipaddress.ip_address(host.strip('[]'))
        return True
    except ValueError:
        return False


# ── 通用工具 ──────────────────────────────────────────────────
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canonical(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _hmac_hex(key: bytes | str, msg: str) -> str:
    if isinstance(key, str):
        key = bytes.fromhex(key)
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).hexdigest()


def _frame_sig(session_key: str, frame: dict) -> str:
    return _hmac_hex(session_key, _canonical({k: v for k, v in frame.items() if k != "sig"}))


def _verify_frame(session_key: str, frame: dict) -> bool:
    sig = frame.get("sig", "")
    return bool(sig) and hmac.compare_digest(_frame_sig(session_key, frame), str(sig))


def _signed_frame(session_key: str, type_: str, payload: dict | None = None) -> str:
    frame = {"type": type_, "msg_id": secrets.token_hex(16), "ts": _now(), "payload": payload or {}}
    frame["sig"] = _frame_sig(session_key, frame)
    return json.dumps(frame, ensure_ascii=False)


def _signed_body(payload: dict, secret_hash: str) -> dict:
    body = {"ts": _now(), "nonce": secrets.token_hex(16), **payload}
    body["sig"] = _hmac_hex(secret_hash, _canonical(body))
    return body


def _ssl_context(target: str = '') -> ssl.SSLContext:
    """仅裸 IP 中继端点放宽证书校验，域名端点保持默认严格校验。

    与 ``modules/config/official_json.py`` 的官网 JSON 拉取同一约定：
    备案期官方中继是 ``https://<IP>/relay`` + 自签证书，无匹配 SAN，
    urllib 默认严格校验必然抛 ``CERTIFICATE_VERIFY_FAILED`` 并反复重连。
    环境变量 ``RACCOONX_RELAY_STRICT_TLS=1`` 可强制恢复严格校验。
    """
    ctx = ssl.create_default_context()
    if _insecure_tls() or (not _strict_tls() and _is_ip_endpoint(target)):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _http_post(base: str, path: str, body: dict) -> dict:
    url = base.rstrip("/") + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT, context=_ssl_context(url)) as r:
        return json.loads(r.read().decode("utf-8"))


def _iso_from_epoch(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), timezone.utc).isoformat(timespec="seconds")


def _iso_expired(ts: str | None) -> bool:
    if not ts:
        return True
    try:
        return datetime.fromisoformat(ts) <= datetime.now(timezone.utc)
    except (ValueError, TypeError):
        return True


# ── 纯标准库 WebSocket 客户端（RFC6455，客户端帧强制掩码）──────
class _WSClient:
    def __init__(self, url: str):
        u = urlparse(url)
        self.secure = u.scheme in ("https", "wss")
        self.host = u.hostname or ""
        self.port = u.port or (443 if self.secure else 80)
        self.path = (u.path or "/") + (("?" + u.query) if u.query else "")
        self.sock: socket.socket | None = None
        self.buf = bytearray()

    def connect(self) -> None:
        raw = socket.create_connection((self.host, self.port), timeout=10)
        if self.secure:
            raw = _ssl_context(self.host).wrap_socket(raw, server_hostname=self.host)
        raw.settimeout(10)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_hdr = self.host + ((":%d" % self.port) if self.port not in (80, 443) else "")
        req = (
            "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ) % (self.path, host_hdr, key)
        raw.sendall(req.encode("ascii"))
        head = bytearray()
        while b"\r\n\r\n" not in head:
            chunk = raw.recv(4096)
            if not chunk:
                raise ConnectionError("WS 握手期间连接关闭")
            head += chunk
            if len(head) > 65536:
                raise ConnectionError("WS 握手响应过大")
        idx = head.find(b"\r\n\r\n")
        headers = head[:idx].decode("latin-1")
        if " 101 " not in headers.splitlines()[0] and not headers.startswith("HTTP/1.1 101"):
            raise ConnectionError("WS 握手失败: " + headers.splitlines()[0])
        self.buf = bytearray(head[idx + 4:])
        self.sock = raw

    def _read_exact(self, n: int) -> bytes:
        assert self.sock is not None
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("WS 连接已关闭")
            self.buf += chunk
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def _send_raw(self, opcode: int, payload: bytes = b"") -> None:
        assert self.sock is not None
        out = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            out.append(0x80 | n)
        elif n < 65536:
            out.append(0x80 | 126)
            out += struct.pack("!H", n)
        else:
            out.append(0x80 | 127)
            out += struct.pack("!Q", n)
        mask = os.urandom(4)
        out += mask
        out += bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(out))

    def send(self, text: str) -> None:
        self._send_raw(0x1, text.encode("utf-8"))

    def recv(self) -> str | None:
        """读一个完整文本帧；自动回 pong；返回 None 表示仅收到控制帧。"""
        h = self._read_exact(2)
        opcode, ln = h[0] & 0x0F, h[1] & 0x7F
        if ln == 126:
            ln = struct.unpack("!H", self._read_exact(2))[0]
        elif ln == 127:
            ln = struct.unpack("!Q", self._read_exact(8))[0]
        mask = self._read_exact(4) if h[1] & 0x80 else None
        payload = self._read_exact(ln)
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        if opcode == 0x9:               # ping → pong
            self._send_raw(0xA, payload)
            return None
        if opcode == 0xA:
            return None
        if opcode == 0x8:
            raise ConnectionError("对端关闭 WS")
        if opcode in (0x1, 0x0):
            return payload.decode("utf-8", "replace")
        return None

    def close(self) -> None:
        try:
            self._send_raw(0x8)
        except Exception:
            pass
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        self.sock = None


# ── 中继交互：注册 / 配对 / 握手 ───────────────────────────────
def _register(base: str, rec: dict, sh: str) -> dict:
    body = _signed_body({"node_id": rec["node_id"], "secret_hash": sh,
                         "epoch": int(rec.get("epoch", 1))}, sh)
    r = _http_post(base, "/api/v1/node/register", body)
    if not r.get("ok"):
        raise ConnectionError("注册失败: " + str(r.get("code") or r.get("msg")))
    _set_status(registered=True)
    return r.get("data") or {}


def _pairing_material() -> dict:
    """从订阅绑定页读取当前一次性配对码（同进程内存，重启即失效）。"""
    try:
        from modules.web import subscription_api as sub
        return sub.get_pairing_material()
    except Exception as e:
        _log("读取配对码失败（降级为空）: %s" % e)
        return {}


def _publish_pairing(base: str, rec: dict, sh: str, force: bool = False) -> None:
    global _published_token
    pair = _pairing_material()
    token, code, exp = pair.get("token", ""), pair.get("code", ""), pair.get("expires_at", 0)
    if not token or not code or float(exp or 0) <= time.time():
        return
    if not force and token == _published_token:
        return
    body = _signed_body({
        "node_id": rec["node_id"], "epoch": int(rec.get("epoch", 1)),
        "token": token, "code": code, "expires_at": _iso_from_epoch(exp),
    }, sh)
    r = _http_post(base, "/api/v1/node/pair-token", body)
    if not r.get("ok"):
        raise ConnectionError("配对码上报失败: " + str(r.get("code") or r.get("msg")))
    _published_token = token
    _set_status(pairing_published=True)
    _log("配对码已上报中继（6 位码 + 二维码 token）")


def _ws_url(base: str) -> str:
    u = urlparse(base)
    scheme = "wss" if u.scheme == "https" else "ws"
    return "%s://%s%s/ws/node" % (scheme, u.netloc, (u.path or "").rstrip("/"))


def _handshake(ws: _WSClient, rec: dict, sh: str) -> tuple[str, str]:
    ws.send(json.dumps({"type": "hello", "msg_id": secrets.token_hex(16),
                        "ts": _now(), "payload": {"node_id": rec["node_id"]}}))
    ack = json.loads(ws.recv() or "{}")
    if ack.get("type") != "hello_ack":
        raise ConnectionError("握手失败: " + str(ack.get("code") or ack.get("type")))
    challenge = ack["payload"]["challenge"]
    proof = _hmac_hex(sh, "auth|" + challenge)
    ws.send(json.dumps({"type": "auth", "msg_id": secrets.token_hex(16), "ts": _now(),
                        "payload": {"proof": proof, "epoch": int(rec.get("epoch", 1))}}))
    auth_ack = json.loads(ws.recv() or "{}")
    if auth_ack.get("type") != "auth_ack":
        raise ConnectionError("challenge 应答被拒: " + str(auth_ack.get("code") or auth_ack.get("type")))
    sid = auth_ack["payload"]["session_id"]
    sk = _hmac_hex(sh, "session|%s|%s" % (challenge, sid))
    if not _verify_frame(sk, auth_ack):
        raise ConnectionError("auth_ack 签名校验失败")
    return sid, sk


# ── 本地动作白名单与 scope 校验 ───────────────────────────────
_ALLOWED_ACTIONS = {"start_inspection", "fetch_report", "refresh_status"}
_ALLOWED_PAYLOAD_KEYS = {"datasource_id", "template_id", "chapter_ids", "report_id"}


def _scope_ok(payload: dict) -> tuple[bool, str]:
    """复用 modules/access.py 的可见性判定，防止手机越权操作其它租户数据源。"""
    extra = set(payload) - _ALLOWED_PAYLOAD_KEYS
    if extra:
        return False, "payload 含非白名单字段（禁止下发凭据/SQL）"
    did = payload.get("datasource_id")
    if not did:
        return True, ""
    try:
        from modules import access
        owner = access.get_owner("instance", str(did))
        principal = access._default_owner()
        if owner and not access.visible_to(principal, owner):
            return False, "数据源不在本地可见范围"
    except Exception as e:
        # 隔离模块不可用时选择拒绝而非放行，避免 fail-open
        return False, "scope 校验不可用: %s" % e
    return True, ""


def _audit(action: str, target: str, detail: dict) -> None:
    try:
        from modules import access
        access.audit("relay_agent", action, target, detail)
    except Exception:
        pass


def _collect_report_summaries(limit: int = 30) -> list[dict]:
    """只上报脱敏摘要字段，原文永不上传。"""
    try:
        from modules.web.app import get_reports
        files = (get_reports() or {}).get("files", [])[:limit]
    except Exception as e:
        _log("读取报告摘要失败（降级为空）: %s" % e)
        return []
    out = []
    for f in files:
        name = f.get("name", "")
        if not name:
            continue
        out.append({
            "report_id": name, "title": name,
            "score": f.get("health_score"), "level": f.get("risk_level") or "",
            "db_type": f.get("db_type") or "",
            "created_at": (f.get("date") or "") + "T00:00:00+00:00" if f.get("date") else _now(),
        })
    return out


def _collect_snapshot() -> dict:
    """采集监控摘要：只保留 KPI / 分组 / 实例状态 / 告警计数，不上传地址与 SQL。

    复用大屏 overview 的聚合口径，但不带 host/port/ssh/spark/表空间明细。
    """
    snap = {"captured_at": _now(), "kpis": {}, "groups": [], "instances": [], "alerts": []}
    try:
        from modules.monitor.screen_metrics import build_overview
        from modules.monitor.unified_collector import get_unified_collector
        ov = build_overview(get_unified_collector())
    except Exception as e:
        _log("采集监控快照失败（降级为空）: %s" % e)
        return snap
    for k in ("total", "online", "pending", "warn", "crit", "down",
              "total_conn", "total_qps", "total_tps"):
        if k in (ov.get("kpis") or {}):
            snap["kpis"][k] = ov["kpis"][k]
    for g in (ov.get("groups") or [])[:20]:
        if isinstance(g, dict):
            snap["groups"].append({k: g[k] for k in
                                   ("name", "total", "ok", "warn", "crit", "down") if k in g})
    for n in ((ov.get("nodes") or [])[:100]):
        if isinstance(n, dict):
            snap["instances"].append({k: n[k] for k in
                                      ("id", "name", "db_type", "status", "qps", "tps", "slowq")
                                      if k in n})
    for a in (ov.get("alerts") or [])[:20]:
        if isinstance(a, dict):
            snap["alerts"].append({k: a[k] for k in ("level", "name", "msg", "ts") if k in a})
    return snap


def _fetch_report_content(report_id: str) -> dict:
    """报告原文按需经 WS 转发（中继不落云）；严格防目录穿越 + 大小上限。"""
    from modules.core import paths
    name = os.path.basename(str(report_id))
    if name != report_id or not name.endswith(".docx") or name.startswith("~$"):
        return {"ok": False, "code": "PERMISSION_DENIED", "msg": "非法报告标识"}
    fp = paths.REPORTS_DIR / name
    try:
        if not fp.is_file():
            return {"ok": False, "code": "NOT_FOUND", "msg": "报告不存在"}
        if fp.stat().st_size > 512 * 1024:
            return {"ok": False, "code": "BAD_REQUEST", "msg": "报告过大，请从本地 WebUI 查看"}
        return {"ok": True, "report_id": name,
                "content_base64": base64.b64encode(fp.read_bytes()).decode("ascii")}
    except Exception as e:
        return {"ok": False, "code": "INTERNAL_ERROR", "msg": repr(e)}


def _dispatch_command(action: str, payload: dict) -> dict:
    """本地可信通道：已验签 + 白名单 + scope 之后，复用现有巡检入口。"""
    if action not in _ALLOWED_ACTIONS:
        return {"ok": False, "code": "PERMISSION_DENIED", "msg": "不支持的动作"}
    ok, why = _scope_ok(payload)
    if not ok:
        return {"ok": False, "code": "PERMISSION_DENIED", "msg": why}
    _audit("relay.command", action, payload)
    if action == "refresh_status":
        return {"ok": True, "status": status()}
    if action == "fetch_report":
        return _fetch_report_content(payload.get("report_id", ""))
    # start_inspection：只接受 datasource_id/template_id/chapter_ids，
    # 复用 /api/start_inspection 的完整参数解析与任务调度（不新增 SQL 通道）。
    try:
        from modules.web.app import api_start_inspection, app
        safe = {k: v for k, v in payload.items() if k in ("datasource_id", "template_id", "chapter_ids")}
        if "datasource_id" not in safe:
            return {"ok": False, "code": "BAD_REQUEST", "msg": "缺少 datasource_id"}
        with app.test_request_context(json=safe):
            resp = api_start_inspection()
            if isinstance(resp, tuple):
                resp = resp[0]
            data = resp.get_json() if hasattr(resp, "get_json") else {}
        return {"ok": bool(data.get("ok")), "task_id": data.get("task_id"),
                "msg": data.get("msg") or data.get("message") or ""}
    except Exception as e:
        return {"ok": False, "code": "INTERNAL_ERROR", "msg": repr(e)}


def _handle_command(ws: _WSClient, sk: str, frame: dict) -> None:
    p = frame.get("payload") or {}
    cid, action = p.get("command_id", ""), p.get("action", "")
    if not cid:
        return
    if cid in _seen_commands:
        return
    if len(_seen_commands) >= _MAX_SEEN:
        _seen_commands.clear()
    _seen_commands.add(cid)
    ws.send(_signed_frame(sk, "command_ack", {"command_id": cid}))
    if _iso_expired(p.get("expires_at")) and p.get("expires_at"):
        result = {"ok": False, "code": "COMMAND_EXPIRED"}
    else:
        result = _dispatch_command(action, p.get("payload") or {})
    ws.send(_signed_frame(sk, "command_result",
                          {"command_id": cid, "status": "ok" if result.get("ok") else "error",
                           "result": result}))
    with _lock:
        _status["commands_handled"] += 1
    _log("指令已处理: %s action=%s ok=%s" % (cid[:12], action, result.get("ok")))


def _run_ws(base: str, rec: dict, sh: str) -> None:
    ws = _WSClient(_ws_url(base))
    ws.connect()
    try:
        sid, sk = _handshake(ws, rec, sh)
        _set_status(connected=True, session_id=sid, last_connected_at=_now(),
                    last_error="", epoch=int(rec.get("epoch", 1)), relay_url=base)
        _log("已连接中继: %s (session %s)" % (base, sid[:12]))
        # 上线后上报脱敏摘要（中继不存原文）
        summaries = _collect_report_summaries()
        if summaries:
            ws.send(_signed_frame(sk, "report_summary", {"summaries": summaries}))
        # 上线即上报一次快照，手机绑定后无需等一个上报周期
        ws.send(_signed_frame(sk, "snapshot", {"snapshot": _collect_snapshot()}))
        last_hb = last_pair_check = last_snapshot = time.time()
        assert ws.sock is not None
        ws.sock.settimeout(_WS_TIMEOUT_TICK)
        while not _stop.is_set():
            try:
                raw = ws.recv()
            except socket.timeout:
                now = time.time()
                if now - last_hb >= _HEARTBEAT_INTERVAL:
                    ws.send(_signed_frame(sk, "heartbeat"))
                    last_hb = now
                if now - last_snapshot >= _SNAPSHOT_INTERVAL:
                    ws.send(_signed_frame(sk, "snapshot", {"snapshot": _collect_snapshot()}))
                    last_snapshot = now
                if now - last_pair_check >= _PAIR_CHECK_INTERVAL:
                    _publish_pairing(base, rec, sh)
                    last_pair_check = now
                continue
            if not raw:
                continue
            frame = json.loads(raw)
            if not _verify_frame(sk, frame):
                _log("忽略签名校验失败的帧: %s" % frame.get("type"))
                continue
            t = frame.get("type")
            if t == "command":
                _handle_command(ws, sk, frame)
            elif t == "shutdown":
                _log("中继要求断开: %s" % (frame.get("payload") or {}).get("reason"))
                break
            elif t == "rotate_notice":
                _set_status(last_error="身份已轮换，需重新绑定")
                break
            elif t == "pair_token_ack":
                _log("中继确认配对码")
    finally:
        ws.close()
        _set_status(connected=False, session_id="")


# ── 线程生命周期 ──────────────────────────────────────────────
def _loop() -> None:
    global _published_token
    backoff = 2
    while not _stop.is_set():
        st = ident.load_state()
        # 与订阅页共用同一出口：老库/新装未写地址时回落官方默认中继，
        # 避免订阅已开启但地址为空导致 agent 一直空转不出站。
        base = ident.effective_relay_url()
        if not st.get("enabled") or not base:
            _set_status(connected=False, registered=False, relay_url=base, last_error="")
            _stop.wait(5)
            continue
        try:
            rec = ident.load_or_create()["identity"]
            sh = hashlib.sha256(base64.b64decode(rec["node_secret"])).hexdigest()
            reg = _register(base, rec, sh)
            _publish_pairing(base, rec, sh)   # 进程内去重，重连不得重复上报
            # 真实流程：开启订阅 → 出二维码/6 位码 → 手机扫码认领 → 节点才允许建长连接。
            # 未绑定（pending）时只保持注册与配对码有效，绝不提前连 WS。
            if reg.get("status") == "pending":
                _set_status(connected=False, last_error="等待手机端扫码绑定")
                _stop.wait(5)
                backoff = 2
                continue
            _run_ws(base, rec, sh)
            backoff = 2
        except Exception as e:
            _set_status(connected=False, last_error=str(e)[:200])
            _log("连接中断: %s；%ss 后重连" % (str(e)[:160], backoff), logging.WARNING)
        _stop.wait(backoff)
        backoff = min(backoff * 2, 60)


def start_agent_thread() -> None:
    """幂等启动后台 daemon 线程；订阅关闭时线程仅休眠，不阻断退出。"""
    global _thread, _started
    if _started:
        return
    with _lock:
        if _started:
            return
        _started = True
        _thread = threading.Thread(target=_loop, name="relay-agent", daemon=True)
        _thread.start()
        _log("后台线程已启动（订阅默认关闭，开启后才出站）")


def stop_agent() -> None:
    _stop.set()
