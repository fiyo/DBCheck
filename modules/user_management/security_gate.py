# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""账号安全闸门 - 集中式 ``before_request`` 拦截。

职责（全部在后端执行，前端提示仅为体验优化）：
1. **旧会话失效**：会话/JWT 的签发时间早于该账号最近一次密码修改时间
   （``um_user.password_changed_at``）→ 立即作废（清 session / 返回 401）。
   覆盖「用户主动改密后旧会话失效」与「管理员重置密码后踢出旧登录」。
2. **强制改密拦截**：``must_change_password=1`` 或密码已过有效期的账号，
   除白名单外一律拦截：页面请求 302 到 ``/um/force-change-password``，
   API 请求返回 403 ``PASSWORD_CHANGE_REQUIRED``。

设计约束：
- **fail-open**：闸门自身异常时放行并告警，绝不因安全组件故障拖垮主应用；
- 遗留 ``old_`` 前缀用户（旧 users.db 体系）与匿名请求直接跳过；
- 静态资源（endpoint=static）放行，避免强制改密页自身资源被拦；
- 环境开关 ``DBCHECK_ACCOUNT_SECURITY=0/false/no/off`` 可整体停用（应急）。
"""

import logging
import os
from datetime import datetime

from flask import request, session, jsonify, redirect, render_template, make_response

from modules.user_management.utils.security_policy import (
    compute_security_info,
    get_policy,
    parse_dt,
)

logger = logging.getLogger(__name__)

# 强制改密期间仍允许访问的路径（前缀匹配）：
# - 登录/登出/忘记密码/令牌重置等认证闭环
# - 自助改密（两个等价端点）
# - 当前用户自身状态查询（强制改密页渲染需要）
_ALLOWED_PREFIXES = (
    '/api/um/auth/',          # login/logout/status/change-password/security-status/forgot/reset
    '/api/um/user/password',  # user blueprint 下的自助改密
    '/api/i18n',              # 多语言文案下发
)

# 完全放行的精确路径（未登录也可达 / 闸门页面自身）
_ALLOWED_EXACT = frozenset({
    '/um/login',
    '/um/force-change-password',
    '/um/reset-password',
    '/api/um/auth/login',
    '/api/um/auth/logout',
    '/api/um/auth/forgot-password',
    '/api/um/auth/reset-password',
})

_DISABLED_VALUES = ('0', 'false', 'no', 'off')

_warned_once = set()  # 故障告警去重，避免刷屏


def _warn_once(key: str, msg: str):
    if key not in _warned_once:
        _warned_once.add(key)
        logger.warning(msg)


def _security_enabled() -> bool:
    val = os.environ.get('DBCHECK_ACCOUNT_SECURITY', '1').strip().lower()
    return val not in _DISABLED_VALUES


def _is_api_request() -> bool:
    """API 请求判定：/api/ 前缀，或显式 JSON Accept。"""
    if request.path.startswith('/api/'):
        return True
    accept = request.headers.get('Accept', '')
    return 'application/json' in accept and 'text/html' not in accept


def _identify_user():
    """识别当前请求的 RBAC 用户。

    返回 ``(user_id, via, issued_at)``：
    - via: 'session' | 'jwt'
    - issued_at: datetime|None（会话签发时间 / JWT iat）
    匿名或遗留 old_ 用户返回 ``(None, None, None)``。
    """
    # 1. Flask session（RBAC 登录写入；遗留 users.db 用户为 old_ 前缀，跳过）
    uid = session.get('user_id')
    if uid is not None and not str(uid).startswith('old_'):
        issued = parse_dt(session.get('auth_time'))
        # 升级前登录的旧会话没有 auth_time：无法证明签发晚于改密，跳过
        # 过期校验（仅靠 must_change 拦截兜底），避免误踢全部在线用户。
        return int(uid), 'session', issued

    # 2. Bearer JWT
    auth = request.headers.get('Authorization', '')
    if auth.startswith('Bearer '):
        try:
            from modules.user_management.utils.jwt_util import decode_token
            payload = decode_token(auth[7:].strip())
            issued = None
            if payload.get('iat'):
                issued = datetime.fromtimestamp(int(payload['iat']))
            return int(payload['user_id']), 'jwt', issued
        except Exception:
            pass  # 无效 JWT：交给后续 login_required 处理 401

    return None, None, None


def _load_user(user_id: int):
    """按 ID 读取用户行（含安全列）。失败返回 None（fail-open 由调用方处理）。"""
    from modules.user_management.models.db_manager import DBManager
    db = DBManager()
    try:
        return db.query_one("SELECT * FROM um_user WHERE id=?", (user_id,))
    except Exception:
        return None


def _invalidate_session(via: str):
    """作废当前会话：session 直接清空；JWT 无法服务端吊销，返回 401 由前端清除。"""
    if via == 'session':
        session.clear()


def _stale_response(via: str):
    """旧会话（签发早于改密）的统一响应。"""
    _invalidate_session(via)
    if _is_api_request():
        return jsonify({
            'code': 401,
            'reason': 'SESSION_REVOKED',
            'msg': '密码已修改，原会话已失效，请重新登录',
        }), 401
    return redirect('/um/login?reason=password_changed')


def _must_change_response(user):
    """强制改密拦截的统一响应。"""
    if _is_api_request():
        return jsonify({
            'code': 40301,
            'reason': 'PASSWORD_CHANGE_REQUIRED',
            'msg': '首次登录或密码已过期，必须先修改密码',
        }), 403
    return redirect('/um/force-change-password')


def _gate():
    """before_request 主体。返回 None 表示放行。

    **fail-open**：闸门自身任何异常都放行并告警——安全组件故障不得
    拖垮主应用；拦截逻辑本身是"收紧"，漏拦由下游认证兜底。
    """
    try:
        return _gate_inner()
    except Exception as e:
        _warn_once(f'gate:{type(e).__name__}',
                   f'账号安全闸门异常，已放行该请求: {e}')
        return None


def _gate_inner():
    if not _security_enabled():
        return None

    # 静态资源放行（强制改密页/登录页自身的 css/js/图片）
    if request.endpoint == 'static':
        return None

    path = request.path
    if path in _ALLOWED_EXACT or path.startswith(_ALLOWED_PREFIXES):
        return None

    user_id, via, issued_at = _identify_user()
    if user_id is None:
        return None  # 匿名请求（公开页面/未登录 API 由各自装饰器处理）

    user = _load_user(user_id)
    if user is None:
        return None  # 用户已不存在：交给下游 401，闸门不越权处置

    # ── 1. 旧会话失效：签发时间早于密码修改时间 ──────────────
    changed_at = parse_dt(user.get('password_changed_at'))
    if issued_at and changed_at and issued_at < changed_at:
        return _stale_response(via)

    # ── 2. 强制改密拦截（must_change 标记 或 密码已过期） ─────
    try:
        security = compute_security_info(user, get_policy())
    except Exception:
        security = {'must_change_password': bool(user.get('must_change_password'))}
    if security.get('must_change_password'):
        return _must_change_response(user)

    return None


def register_security_gate(app):
    """在 Flask app 上注册安全闸门（页面路由 + before_request）。

    由 ``modules/web/app.py`` 在 RBAC 模块注册之后调用；注册失败不阻断
    启动（调用方 try/except）。
    """

    @app.route('/um/force-change-password')
    def um_force_change_password_page():
        """强制修改密码页（首次登录 / 密码过期）。

        未登录时直接回登录页：本页属于认证闭环，匿名访问没有意义
        （渲染策略提示所依赖的 /api/um/auth/security-status 也要求登录）。
        闸门白名单仍需保留本路径，否则强制改密跳转会与之形成循环。
        """
        if not session.get('user_id'):
            try:
                from modules.web.app import ctx_url
                login_url = ctx_url('/um/login')
            except Exception:
                login_url = '/um/login'
            return redirect(login_url)
        resp = make_response(render_template(
            'user_management/force_change_password.html'))
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp

    @app.route('/um/reset-password')
    def um_reset_password_page():
        """邮件/管理员令牌重置密码页（?token=...）。"""
        resp = make_response(render_template(
            'user_management/reset_password.html'))
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp

    app.before_request(_gate)
    logger.info('账号安全闸门已启用（DBCHECK_ACCOUNT_SECURITY 可停用）')