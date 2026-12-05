# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
认证路由 - 登录/登出/状态/改密/忘记密码/令牌重置

账号安全增强（登录安全与密码管理优化）：
- 登录：账号锁定返回 423；成功会话写入 ``auth_time``（安全闸门据此
  作废签发早于改密时间的旧会话）；响应携带 security 状态。
- 改密：收敛到 ``UserService.change_own_password``（后端策略校验）。
- 忘记密码：防用户枚举（一律返回统一文案）；SMTP 配置齐全时尽力
  发送一次性重置链接（令牌 SHA-256 入库、30 分钟有效、单次使用）。
- 新增 ``/security-status``、``/forgot-password``、``/reset-password``。
"""

import logging

from flask import Blueprint, request, jsonify, g, session

from modules.user_management.security_schema import now_str
from modules.user_management.services.auth_service import AuthService
from modules.user_management.utils.auth_decorator import login_required
from modules.user_management.services.user_service import UserService
from modules.user_management.services.perm_service import PermService
from modules.user_management.utils.security_policy import (
    compute_security_info,
    get_policy,
)
from modules.user_management.utils.password_reset import (
    KIND_SELF_REQUEST,
    consume_reset_token,
    create_reset_token,
)

logger = logging.getLogger(__name__)

auth_bp = Blueprint('um_auth', __name__, url_prefix='/api/um/auth')
auth_service = AuthService()
user_service = UserService()
perm_service = PermService()

# 密码策略错误码 → 默认文案（前端可按 errors 数组映射 i18n key）
SECURITY_ERROR_MESSAGES = {
    'TOO_SHORT': '新密码长度不足',
    'NEED_UPPER': '新密码需包含大写字母',
    'NEED_LOWER': '新密码需包含小写字母',
    'NEED_DIGIT': '新密码需包含数字',
    'NEED_SPECIAL': '新密码需包含特殊字符',
    'WEAK_PASSWORD': '新密码属于常见弱密码，请更换',
    'SAME_AS_USERNAME': '新密码不能与用户名相同',
    'RECENT_HISTORY': '新密码不能使用最近使用过的密码',
    'OLD_PASSWORD_INCORRECT': '当前密码错误',
    'NEW_SAME_AS_OLD': '新密码不能与原密码相同',
    'SAME_AS_CURRENT': '新密码不能与当前密码相同',
    'EMPTY_PASSWORD': '请输入新密码',
    'USER_NOT_FOUND': '用户不存在',
    'GENERATE_CONFLICT': '生成临时密码失败，请重试',
}


def password_error_response(exc) -> tuple:
    """将服务层 ValueError(机器码[,机器码...]) 映射为统一 JSON 响应。

    供 auth_routes / user_routes 共用（公开命名，跨模块复用）。
    """
    codes = [c.strip() for c in str(exc).split(',') if c.strip()]
    policy = get_policy()
    msgs = []
    for c in codes:
        if c == 'TOO_SHORT':
            msgs.append(f"新密码长度至少 {policy.get('min_length', 12)} 位")
        else:
            msgs.append(SECURITY_ERROR_MESSAGES.get(c, '新密码不符合安全策略'))
    return jsonify({'code': 400, 'msg': '；'.join(msgs) or '新密码不符合安全策略',
                    'errors': codes}), 400


@auth_bp.route('/login', methods=['POST'])
def login():
    """用户登录"""
    data = request.get_json(silent=True) or {}
    username = data.get('username', '').strip()
    password = data.get('password', '')

    if not username or not password:
        return jsonify({
            'code': 400,
            'msg': '请输入用户名和密码'
        }), 400

    result = auth_service.login(username, password)

    # 账号锁定（423 Locked）：明确告知剩余等待分钟数
    if result and result.get('error') == 'locked':
        return jsonify({
            'code': 423,
            'msg': f"账号已锁定，请约 {result.get('retry_minutes', 15)} 分钟后重试，或联系管理员解锁",
            'data': result,
        }), 423

    if result:
        # 设置Flask session
        session['user_id'] = result['user']['id']
        session['username'] = result['user']['username']
        # 存角色（用于首页菜单权限判断，roles 已是字符串列表如 ['admin']）
        roles = result['user'].get('roles', [])
        session['user_roles'] = roles
        session['is_admin'] = 'admin' in roles
        # 会话签发时间：安全闸门据此作废「签发早于密码修改时间」的旧会话
        session['auth_time'] = now_str()
        print(f'[DEBUG] login(): session set - user_id={session["user_id"]}, is_admin={session["is_admin"]}, roles={roles}', flush=True)
        return jsonify({'code': 0, 'data': result, 'msg': '登录成功'})
    return jsonify({
        'code': 401,
        'msg': '用户名或密码错误'
    }), 401


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    """用户登出"""
    session.clear()
    return jsonify({'code': 0, 'msg': '已登出'})


@auth_bp.route('/status', methods=['GET'])
@login_required
def status():
    """获取当前用户状态"""
    user_id = g.current_user['user_id']
    user = user_service.get_user(user_id)
    if not user:
        return jsonify({'code': 401, 'msg': '用户不存在'}), 401

    menus = perm_service.get_user_visible_menus(user_id)
    security = compute_security_info(user, get_policy())

    return jsonify({
        'code': 0,
        'data': {
            # 该接口受 @login_required 保护，能进入函数体即表示已登录，
            # 因此 logged_in 恒为 True，供前端 checkLogin() 判定使用。
            'logged_in': True,
            'user': {
                'id': user['id'],
                'username': user['username'],
                'nickname': user['nickname'],
                'email': user['email'],
                'roles': [r['role_code'] for r in user.get('roles', [])]
            },
            'security': security,
            'menus': menus
        }
    })


@auth_bp.route('/security-status', methods=['GET'])
@login_required
def security_status():
    """当前账号的密码安全状态（有效期/到期提醒/锁定/强制改密）。

    附带 ``policy`` 摘要（仅非敏感规则字段），供强制改密页/个人设置页
    渲染密码要求提示；该接口在强制改密期间允许访问。
    """
    user_id = g.current_user['user_id']
    user = user_service.get_user(user_id)
    if not user:
        return jsonify({'code': 401, 'msg': '用户不存在'}), 401
    policy = get_policy()
    security = compute_security_info(user, policy)
    data = dict(security)
    data['policy'] = {
        k: policy.get(k) for k in (
            'min_length', 'require_upper', 'require_lower', 'require_digit',
            'require_special', 'history_count', 'expire_days', 'remind_days')
    }
    return jsonify({'code': 0, 'data': data})


@auth_bp.route('/change-password', methods=['POST'])
@login_required
def change_password():
    """修改密码（自助，验证当前密码；后端策略校验）。"""
    data = request.get_json(silent=True) or {}
    old_pw = data.get('old_password', '')
    new_pw = data.get('new_password', '')

    if not old_pw or not new_pw:
        return jsonify({
            'code': 400,
            'msg': '请输入旧密码和新密码'
        }), 400

    try:
        user_service.change_own_password(g.current_user['user_id'], old_pw, new_pw)
    except ValueError as e:
        return password_error_response(e)

    # 改密成功后刷新当前会话签发时间，避免本会话被安全闸门立即作废
    session['auth_time'] = now_str()
    return jsonify({'code': 0, 'msg': '密码修改成功'})


@auth_bp.route('/forgot-password', methods=['POST'])
def forgot_password():
    """忘记密码：提交用户名（或邮箱）申请重置。

    防用户枚举：无论账号是否存在/是否绑定邮箱，一律返回相同的通用文案。
    SMTP 未配置或发送失败时静默降级（仅服务端日志），不向前端泄露。
    """
    data = request.get_json(silent=True) or {}
    identifier = (data.get('username') or data.get('email') or '').strip()
    generic_msg = '若该账号存在且已绑定邮箱，重置链接已发送至绑定邮箱；否则请联系管理员重置'

    if not identifier:
        return jsonify({'code': 400, 'msg': '请输入用户名或邮箱'}), 400

    try:
        if '@' in identifier:
            user = user_service.db.query_one(
                "SELECT * FROM um_user WHERE email=? AND status=1",
                (identifier,))
        else:
            user = user_service.get_user_by_username(identifier)
            if user and user.get('status') != 1:
                user = None
        if user and user.get('email'):
            _send_reset_email(user)
    except Exception:
        # 任何内部错误都不暴露给调用方（防枚举/防探测）
        logger.exception('forgot-password processing failed')

    return jsonify({'code': 0, 'msg': generic_msg})


def _send_reset_email(user: dict) -> bool:
    """生成一次性重置令牌并尽力发送重置邮件。返回是否实际发出。"""
    try:
        db = user_service.db
        token = create_reset_token(db, user['id'], KIND_SELF_REQUEST)
        base_url = request.host_url.rstrip('/')
        link = f"{base_url}/um/reset-password?token={token}"
        from modules.notify import EmailNotifier
        notifier = EmailNotifier()
        if not notifier.host:
            logger.info('SMTP 未配置，跳过重置邮件发送（令牌已生成但未投递）')
            return False
        body = (
            '<p>您（或他人）请求重置 DBCheck 账号 '
            f'<b>{user.get("username")}</b> 的密码。</p>'
            f'<p><a href="{link}">点击此处重置密码</a>'
            '（链接 30 分钟内有效，仅可使用一次）。</p>'
            '<p>若非本人操作，请忽略本邮件。</p>'
        )
        ok, err = notifier.send_alert_mail(
            '[DBCheck] 密码重置', body, recipients=[user['email']])
        if not ok:
            logger.warning('重置邮件发送失败: %s', err)
        return bool(ok)
    except Exception:
        logger.exception('send reset email failed')
        return False


@auth_bp.route('/reset-password', methods=['POST'])
def reset_password():
    """使用邮件/管理员分发的一次性令牌重置密码。"""
    data = request.get_json(silent=True) or {}
    token = (data.get('token') or '').strip()
    new_pw = data.get('new_password', '')

    if not token or not new_pw:
        return jsonify({'code': 400, 'msg': '请输入令牌和新密码'}), 400

    info = consume_reset_token(user_service.db, token)
    if not info:
        return jsonify({'code': 400, 'msg': '重置链接无效、已使用或已过期'}), 400

    try:
        # 令牌即所有权证明：无需旧密码；用户自助重置信任场景，
        # 不强制再次改密（密码由本人刚设置）。
        user_service.reset_password_without_old(
            info['user_id'], new_pw, must_change=False)
    except ValueError as e:
        return password_error_response(e)

    return jsonify({'code': 0, 'msg': '密码重置成功，请使用新密码登录'})