# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""本地管理员密码恢复 CLI（需求⑥：管理员被锁在系统外时的可信恢复路径）。

用法（在 DBCheck 部署服务器上运行；Docker 示例）::

    docker exec -it <container> python scripts/reset_admin_password.py --generate
    docker exec -it <container> python scripts/reset_admin_password.py --username admin

参数：
    --username NAME   要重置的用户名（默认 admin）
    --generate        生成随机强临时密码并打印一次（无需交互输入）
    --yes             跳过交互确认（脚本化恢复时使用）

行为：
    - 直连 data/user_db/um_rbac.db，不经过 Web 层；
    - 重置后一律置 must_change_password=1（下次登录强制修改），并清除
      失败计数与锁定状态（连续失败被锁定同样可用本命令恢复）；
    - 新密码仍执行完整密码策略与历史复用校验（不绕过安全策略）；
    - 不提供万能密码/后门：本 CLI 依赖服务器 OS 级权限，属于受信的
      本地恢复路径，能提供 OS 权限者本身已具备完全控制权。

注意：--generate 生成的临时密码仅打印一次，请立即记录并转交。
"""

import argparse
import getpass
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main():
    parser = argparse.ArgumentParser(
        description='DBCheck 本地管理员密码恢复（OS 权限可信路径）')
    parser.add_argument('--username', default='admin',
                        help='要重置的用户名（默认 admin）')
    parser.add_argument('--generate', action='store_true',
                        help='生成随机强临时密码并打印一次')
    parser.add_argument('--yes', action='store_true',
                        help='跳过交互确认（脚本化恢复）')
    args = parser.parse_args()

    from modules.core import paths
    db_path = str(paths.USER_DB_DIR / 'um_rbac.db')
    if not os.path.exists(db_path):
        print(f'[ERROR] RBAC 数据库不存在: {db_path}')
        print('        请确认 DBCheck 已初始化过（data/user_db/um_rbac.db）。')
        return 1

    from modules.user_management.services.user_service import UserService
    us = UserService()
    user = us.get_user_by_username(args.username)
    if not user:
        print(f'[ERROR] 用户不存在: {args.username}')
        return 1

    # 1. 确定新密码
    generated = False
    if args.generate:
        from modules.user_management.utils.security_policy import generate_strong_password
        new_password = generate_strong_password()
        generated = True
    else:
        try:
            pw1 = getpass.getpass('输入新密码（输入不回显）: ')
            pw2 = getpass.getpass('再次输入新密码: ')
        except EOFError:
            print('[ERROR] 无法从终端读取密码输入。')
            print('        请使用 --generate，或以交互方式运行（docker exec -it ...）。')
            return 1
        if pw1 != pw2:
            print('[ERROR] 两次输入不一致。')
            return 1
        new_password = pw1

    # 2. 交互确认（--yes 跳过）
    if not args.yes:
        try:
            ans = input(
                f'即将重置用户 "{args.username}" 的密码，且下次登录将强制修改。'
                f'确认继续? [y/N] ').strip().lower()
        except EOFError:
            ans = ''
        if ans not in ('y', 'yes'):
            print('已取消，未做任何修改。')
            return 1

    # 3. 执行重置（免旧密码 + 完整策略/历史校验 + 清锁定 + 强制下次改密）
    from modules.user_management.routes.auth_routes import SECURITY_ERROR_MESSAGES
    try:
        us.reset_password_without_old(user['id'], new_password, must_change=True)
    except ValueError as exc:
        codes = [c.strip() for c in str(exc).split(',') if c.strip()]
        msgs = [SECURITY_ERROR_MESSAGES.get(c, c) for c in codes]
        print('[ERROR] 新密码不符合安全策略:', '；'.join(msgs))
        return 1
    except Exception as exc:
        print(f'[ERROR] 重置失败: {exc}')
        return 1

    print(f'[OK] 用户 "{args.username}" 密码已重置。')
    print('     - 失败计数与锁定状态已清除')
    print('     - must_change_password=1：用新密码登录后将被强制再次修改')
    if generated:
        print()
        print('  临时密码（仅显示这一次，请立即记录）:')
        print(f'    {new_password}')
        print()
    return 0


if __name__ == '__main__':
    sys.exit(main())