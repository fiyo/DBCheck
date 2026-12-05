# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
用户管理路由 - 用户 CRUD API
"""

from flask import Blueprint, request, jsonify, g, session
from modules.user_management.security_schema import now_str
from modules.user_management.utils.auth_decorator import (
    login_required, require_permission, require_admin
)
from modules.user_management.services.user_service import UserService
from modules.user_management.services.perm_service import PermService
from modules.user_management.routes.auth_routes import (
    SECURITY_ERROR_MESSAGES, password_error_response,
)
from modules.user_management.utils.security_policy import get_policy, update_policy

user_bp = Blueprint('um_user', __name__, url_prefix='/api/um/user')
user_service = UserService()
perm_service = PermService()


@user_bp.route('/list', methods=['GET'])
@require_permission('system_manage')
def list_users():
    """获取用户列表"""
    page = request.args.get('page', 1, type=int)
    size = request.args.get('size', 20, type=int)
    status = request.args.get('status', type=int)
    result = user_service.list_users(page, size, status)
    return jsonify({'code': 0, 'data': result})


@user_bp.route('', methods=['POST'])
@require_permission('system_manage')
def create_user():
    """新建用户"""
    data = request.get_json(silent=True) or {}
    required = ['username', 'password']
    for field in required:
        if field not in data:
            return jsonify({
                'code': 400,
                'msg': f'缺少必填字段: {field}'
            }), 400

    try:
        user_id = user_service.create_user(
            username=data['username'],
            password=data['password'],
            nickname=data.get('nickname', ''),
            email=data.get('email', '')
        )
        return jsonify({
            'code': 0,
            'data': {'id': user_id},
            'msg': '用户创建成功'
        })
    except ValueError as e:
        msg = str(e)
        # 策略错误码（逗号拼接）→ 映射文案；其余（如用户名已存在）原样返回
        if any(c.strip() in SECURITY_ERROR_MESSAGES for c in msg.split(',')):
            return password_error_response(e)
        return jsonify({'code': 400, 'msg': msg}), 400


@user_bp.route('/<int:uid>', methods=['GET'])
@require_permission('system_manage')
def get_user(uid):
    """获取用户详情"""
    user = user_service.get_user(uid)
    if not user:
        return jsonify({'code': 404, 'msg': '用户不存在'}), 404

    # 不返回密码
    user.pop('password', None)
    return jsonify({'code': 0, 'data': user})


@user_bp.route('/<int:uid>', methods=['PUT'])
@require_permission('system_manage')
def update_user(uid):
    """修改用户信息"""
    data = request.get_json(silent=True) or {}
    allowed = ['nickname', 'email', 'status', 'password']
    updates = {k: v for k, v in data.items()
               if k in allowed and v is not None}
    if not updates:
        return jsonify({
            'code': 400,
            'msg': '没有可更新的字段'
        }), 400

    try:
        user_service.update_user(uid, **updates)
    except ValueError as e:
        # 携带 password 时走管理员改密通道：策略校验失败返回机器码映射文案
        return password_error_response(e)
    return jsonify({'code': 0, 'msg': '用户更新成功'})


@user_bp.route('/<int:uid>', methods=['DELETE'])
@require_admin
def delete_user(uid):
    """删除用户"""
    # 1. 不能删除自己
    if uid == g.current_user['user_id']:
        return jsonify({'code': 400, 'msg': '不能删除当前登录用户'}), 400

    # 2. 检查是否要删除的是管理员，且是最后一个
    user = user_service.get_user(uid)
    if user and 'admin' in [r.get('role_code') for r in user.get('roles', [])]:
        admin_count = user_service.count_users_by_role('admin')
        if admin_count <= 1:
            return jsonify({'code': 400, 'msg': '不能删除最后一个管理员用户'}), 400

    user_service.delete_user(uid)
    return jsonify({'code': 0, 'msg': '用户已删除'})


@user_bp.route('/<int:uid>/roles', methods=['GET'])
@require_permission('system_manage')
def get_user_roles(uid):
    """获取用户角色"""
    roles = user_service.get_user_roles(uid)
    return jsonify({'code': 0, 'data': roles})


@user_bp.route('/<int:uid>/roles', methods=['PUT'])
@require_permission('system_manage')
def assign_roles(uid):
    """为用户分配角色"""
    data = request.get_json(silent=True) or {}
    new_role_ids = data.get('role_ids', [])

    # 如果目标用户是管理员，检查是否是最后一个
    user = user_service.get_user(uid)
    if user and 'admin' in [r.get('role_code') for r in user.get('roles', [])]:
        admin_count = user_service.count_users_by_role('admin')
        # 检查新角色列表里是否还包含 admin 角色
        admin_role = user_service.db.query_one(
            "SELECT id FROM um_role WHERE role_code='admin'", ()
        )
        if admin_role and admin_role['id'] not in new_role_ids:
            if admin_count <= 1:
                return jsonify({
                    'code': 400,
                    'msg': '不能移除最后一个管理员用户的管理员角色'
                }), 400

    user_service.assign_roles(uid, new_role_ids)
    return jsonify({'code': 0, 'msg': '角色分配成功'})


@user_bp.route('/<int:uid>/assets', methods=['GET'])
@require_permission('system_manage')
def get_user_assets(uid):
    """获取用户绑定的资产"""
    allowed_ids = perm_service.get_allowed_asset_ids(uid)
    return jsonify({'code': 0, 'data': allowed_ids})


@user_bp.route('/<int:uid>/assets', methods=['PUT'])
@require_permission('system_manage')
def bind_assets(uid):
    """为用户绑定可见数据库资产"""
    data = request.get_json(silent=True) or {}
    asset_ids = data.get('asset_ids', [])
    user_service.bind_assets(uid, asset_ids)
    return jsonify({'code': 0, 'msg': '资产绑定成功'})


@user_bp.route('/<int:uid>/modules', methods=['PUT'])
@require_permission('system_manage')
def bind_modules(uid):
    """为用户配置模块可见性和权限级别"""
    data = request.get_json(silent=True) or {}
    modules = data.get('modules', [])
    # modules 格式: [{"menu_id": 1, "perm_id": 2}, ...]
    user_service.bind_modules(uid, modules)
    return jsonify({'code': 0, 'msg': '模块配置成功'})


@user_bp.route('/menus', methods=['GET'])
@login_required
def get_my_menus():
    """获取当前用户可见菜单及权限"""
    user_id = g.current_user['user_id']
    menus = perm_service.get_user_visible_menus(user_id)
    return jsonify({'code': 0, 'data': menus})


@user_bp.route('/profile', methods=['PUT'])
@login_required
def update_profile():
    """修改当前用户个人信息（昵称、邮箱）"""
    user_id = g.current_user['user_id']
    data = request.get_json(silent=True) or {}
    allowed = ['nickname', 'email']
    updates = {k: v for k, v in data.items() if k in allowed and v is not None}
    if not updates:
        return jsonify({'code': 400, 'msg': '没有可更新的字段'}), 400
    user_service.update_user(user_id, **updates)
    return jsonify({'code': 0, 'msg': '保存成功'})


@user_bp.route('/password', methods=['PUT'])
@login_required
def change_password():
    """修改当前用户密码（自助）。

    校验收敛到 ``UserService.change_own_password``：验证旧密码、新旧不同、
    后端策略+历史校验，成功后清除强制改密/失败计数/锁定。
    注意：传明文即可，服务层统一做一次 bcrypt 哈希，切勿预 hash。
    """
    user_id = g.current_user['user_id']
    data = request.get_json(silent=True) or {}
    old_password = data.get('old_password', '')
    new_password = data.get('new_password', '')
    if not old_password or not new_password:
        return jsonify({'code': 400, 'msg': '请填写旧密码和新密码'}), 400
    try:
        user_service.change_own_password(user_id, old_password, new_password)
    except ValueError as e:
        return password_error_response(e)
    # 改密成功后刷新当前会话签发时间，避免本会话被安全闸门立即作废
    session['auth_time'] = now_str()
    return jsonify({'code': 0, 'msg': '密码修改成功'})


# ----------------------------------------------------------------------
# 账号安全：管理员重置 / 解锁 / 密码安全策略
# ----------------------------------------------------------------------

def _audit_admin_action(action: str, target: str, detail: str):
    """管理员安全操作审计（不记录任何密码/令牌明文）。"""
    try:
        user_service.db.execute(
            "INSERT INTO um_audit_log(user_id, username, action, target, detail) "
            "VALUES(?,?,?,?,?)",
            (g.current_user.get('user_id'), g.current_user.get('username'),
             action, target, detail),
        )
    except Exception:
        pass


@user_bp.route('/<int:uid>/reset-password', methods=['POST'])
@require_permission('system_manage')
def admin_reset_password(uid):
    """管理员重置指定用户密码。

    body::
        {"password": "自定义新密码"}   或
        {"generate": true}              生成随机强密码（响应一次性返回）
    重置后目标账号 ``must_change_password=1``（首次登录强制修改）并解锁。
    """
    data = request.get_json(silent=True) or {}
    generate = bool(data.get('generate'))
    new_password = data.get('password') or ''
    try:
        result = user_service.admin_reset_password(
            uid, new_password=new_password, generate=generate)
    except ValueError as e:
        return password_error_response(e)
    _audit_admin_action('admin_reset_password', f'user:{uid}',
                        '管理员重置密码（一次性令牌/临时密码不入库明文）')
    resp = {'code': 0, 'msg': '密码重置成功，目标账号首次登录须修改密码',
            'must_change_password': True}
    if result.get('temp_password'):
        # 生成的临时密码仅此一次返回，不落日志、不入库明文
        resp['temp_password'] = result['temp_password']
    return jsonify(resp)


@user_bp.route('/<int:uid>/unlock', methods=['POST'])
@require_permission('system_manage')
def unlock_user(uid):
    """管理员解锁账号（清失败计数与锁定截止）。"""
    try:
        user_service.unlock_user(uid)
    except ValueError as e:
        return jsonify({'code': 404, 'msg': str(e)}), 404
    _audit_admin_action('unlock_user', f'user:{uid}', '管理员解锁账号')
    return jsonify({'code': 0, 'msg': '账号已解锁'})


@user_bp.route('/security-policy', methods=['GET'])
@require_permission('system_manage')
def get_security_policy():
    """读取密码安全策略（当前生效值）。"""
    return jsonify({'code': 0, 'data': get_policy()})


@user_bp.route('/security-policy', methods=['PUT'])
@require_permission('system_manage')
def put_security_policy():
    """更新密码安全策略（白名单字段 + 范围校验）。"""
    data = request.get_json(silent=True) or {}
    try:
        policy = update_policy(user_service.db, **data)
    except ValueError as e:
        return jsonify({'code': 400, 'msg': str(e)}), 400
    _audit_admin_action('update_security_policy', 'um_password_policy',
                        '更新密码安全策略')
    return jsonify({'code': 0, 'data': policy, 'msg': '策略已保存'})
