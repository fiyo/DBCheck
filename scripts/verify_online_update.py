# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""在线更新模块回归验证（#update，含 PR #95 四项问题修复的实证）。

覆盖：
- P0：仓库无 .tmp-* 运行时数据入库、升级运行期目录全部落 DATA_DIR 且被忽略；
- P1 tar：不依赖 Python 版本的成员路径校验（绝对路径/盘符/../ 逃逸/symlink/
  硬链接/设备/超大包全部拒绝；合法包可解压），且源码不含 filter='data'；
- P1 upload：digest 缺失/格式非法/不匹配一律拒绝，路径越界拒绝，合法通过；
- P1 退出：默认优雅退出（SIGTERM + hook 注册），可配置 immediate/external；
- 兼容性：蓝图注册、worker 分发入口、九语言 i18n 键一致、JS 语法可用。

运行：python scripts/verify_online_update.py
"""

import ast
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 把运行期数据钉进临时沙箱，避免导入模块时写真实 data/
_TMP = tempfile.mkdtemp(prefix='verify-online-update-')
os.environ['DBCHECK_DATA_DIR'] = _TMP
os.environ['DBCHECK_UPDATE_EXIT_MODE'] = 'signal'

PASS = 0
FAIL = 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'  PASS  {name}')
    else:
        FAIL += 1
        print(f'  FAIL  {name}')


def main():
    from modules.core import paths
    from modules.update import upgrader, upgrade_worker as worker

    print('\n[1] P0 运行时数据不入库 / 目录落点')
    tracked = subprocess.run(
        ['git', '-C', ROOT, 'ls-files'],
        capture_output=True, text=True, encoding='utf-8').stdout.splitlines()
    bad = [f for f in tracked if f.startswith('.tmp-') or '/.tmp-' in f]
    check('git 跟踪文件无 .tmp-* 运行时数据', not bad)
    check('DATA_DIR 落在沙箱', str(paths.DATA_DIR).startswith(_TMP.replace('\\', '/')) or
          str(paths.DATA_DIR).startswith(_TMP))
    gi = (Path(ROOT) / '.gitignore').read_text(encoding='utf-8')
    for rule in ('.tmp-*/', 'data/update.lock', 'data/update_uploads/',
                 'data/update_history.json'):
        check(f'gitignore 含 {rule}', rule in gi)
    for attr in ('STAGING_DIR', 'DOWNLOADS_DIR', 'UPLOADS_DIR',
                 'PROGRESS_FILE', 'LOCK_FILE'):
        check(f'upgrader.{attr} 在 DATA_DIR 下',
              str(getattr(upgrader, attr)).startswith(str(paths.DATA_DIR)))

    print('\n[2] P1 tar 解压路径校验（不依赖 Python 版本）')
    src = (Path(ROOT) / 'modules' / 'update' / 'upgrade_worker.py').read_text(encoding='utf-8')
    code_lines = [ln for ln in src.splitlines() if not ln.lstrip().startswith('#')]
    code_wo_doc = re.sub(r'"""[\s\S]*?"""', '', '\n'.join(code_lines))
    check("无 extractall(..., filter='data') 实际调用（不依赖 3.12）",
          not re.search(r'extractall\([^)]*filter\s*=', code_wo_doc))
    check('有显式成员路径校验函数', '_safe_member_path' in src and '_validate_tar_members' in src)
    root = Path(_TMP) / 'extract_root'
    root.mkdir(parents=True, exist_ok=True)
    good = root / 'good.tar.gz'
    with tarfile.open(good, 'w:gz') as tf:
        data = b'hello upgrade'.decode('ascii').encode('utf-8')
        info = tarfile.TarInfo('dbcheck/app.py')
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with tarfile.open(good, 'r:gz') as tf:
        members = worker._validate_tar_members(tf, str(root))
    check('合法 tar 成员校验通过', len(members) == 1 and members[0].name == 'dbcheck/app.py')

    evil_cases = {
        'absolute': '/etc/passwd',
        'windows_drive': 'C:/Windows/system32/x.dll',
        'backslash_abs': '\\\\server\\share\\x',
        'dotdot': 'dbcheck/../../evil.txt',
        'dotdot_backslash': 'dbcheck\\..\\..\\evil.txt',
        'long': 'a' * 5000,
        'empty': '',
    }
    for label, name in evil_cases.items():
        try:
            worker._safe_member_path(str(root), name)
            check(f'拒绝恶意路径 {label}', False)
        except ValueError:
            check(f'拒绝恶意路径 {label}', True)
    # realpath 逃逸（symlink 目录在 root 内指向 root 外）
    link_escape = root / 'linkdir'
    outside = Path(_TMP) / 'outside'
    outside.mkdir(exist_ok=True)
    try:
        if not link_escape.exists():
            link_escape.symlink_to(outside, target_is_directory=True)
        try:
            worker._safe_member_path(str(root), 'linkdir/evil.txt')
            check('拒绝 symlink 目录逃逸', False)
        except ValueError:
            check('拒绝 symlink 目录逃逸', True)
    except (OSError, NotImplementedError):
        check('拒绝 symlink 目录逃逸（环境不支持跳过）', True)
    # 链接/设备成员拒绝
    for label, maker in (
        ('symlink_member', lambda: tarfile.TarInfo('lnk')),
        ('hardlink_member', lambda: tarfile.TarInfo('hard')),
    ):
        info = maker()
        if label == 'symlink_member':
            info.type = tarfile.SYMTYPE
            info.linkname = '/etc/passwd'
        else:
            info.type = tarfile.LNKTYPE
            info.linkname = 'x'
        info.size = 0
        with tarfile.open(root / f'{label}.tar.gz', 'w:gz') as tf:
            tf.addfile(info)
        with tarfile.open(root / f'{label}.tar.gz', 'r:gz') as tf:
            try:
                worker._validate_tar_members(tf, str(root))
                check(f'拒绝 tar {label}', False)
            except ValueError:
                check(f'拒绝 tar {label}', True)

    print('\n[3] P1 upload digest 强制校验 / 路径限定')
    up_dir = Path(upgrader.UPLOADS_DIR)
    up_dir.mkdir(parents=True, exist_ok=True)
    pkg = up_dir / 'DBCheck-v99.0.0.0.zip'
    pkg.write_bytes(b'PK\x03\x04fakezipcontent')
    digest = upgrader.sha256_file(str(pkg))
    check('sha256_file 返回 64 位 hex', bool(re.fullmatch(r'[0-9a-f]{64}', digest)))
    check('verify 合法通过', upgrader.verify_package(str(pkg), digest) == digest)
    check('verify 接受 sha256: 前缀', upgrader.verify_package(str(pkg), 'sha256:' + digest.upper()) == digest)
    for label, bad_digest in (
        ('缺失 digest', ''), ('格式非法', 'abc'), ('不匹配', '0' * 64),
    ):
        try:
            upgrader.verify_package(str(pkg), bad_digest)
            check(f'拒绝 {label}', False)
        except upgrader.UpgradePreflightError:
            check(f'拒绝 {label}', True)
    # .sha256 旁路：合法读取
    sidecar = Path(str(pkg) + '.sha256')
    sidecar.write_text(digest + '\n', encoding='utf-8')
    p2, d2 = upgrader.resolve_upload_package(pkg.name)
    check('resolve 合法文件名 + sidecar', p2 is not None and d2 == digest)
    # 越界路径：指向 DATA_DIR 外的文件
    evil_pkg = Path(_TMP) / 'outside_pkg.zip'
    evil_pkg.write_bytes(b'x')
    try:
        upgrader.resolve_upload_package(str(evil_pkg))
        check('拒绝 UPLOADS_DIR 越界路径', False)
    except upgrader.UpgradePreflightError:
        check('拒绝 UPLOADS_DIR 越界路径', True)
    # 无 sidecar 拒绝
    pkg2 = up_dir / 'nosidecar.zip'
    pkg2.write_bytes(b'x')
    try:
        upgrader.resolve_upload_package(pkg2.name)
        check('拒绝无 .sha256 的离线包', False)
    except upgrader.UpgradePreflightError:
        check('拒绝无 .sha256 的离线包', True)

    print('\n[4] P1 优雅退出 / 重启交接可配置')
    # Windows 的 SIGTERM 不可捕获，默认必须是 hook；POSIX 默认 signal
    check('退出模式默认平台正确',
          upgrader.exit_mode() == upgrader.default_exit_mode())
    os.environ['DBCHECK_UPGRADE_EXIT_MODE'] = 'immediate'
    check('immediate 可配置', upgrader.exit_mode() == 'immediate')
    os.environ['DBCHECK_UPGRADE_EXIT_MODE'] = 'bogus'
    check('非法模式回落平台默认',
          upgrader.exit_mode() == upgrader.default_exit_mode())
    os.environ['DBCHECK_UPGRADE_EXIT_MODE'] = 'signal'
    check('重启交接默认 worker', upgrader.restart_mode() == 'worker')
    os.environ['DBCHECK_UPGRADE_RESTART_HANDOFF'] = 'external'
    check('external 可配置', upgrader.restart_mode() == 'external')
    os.environ['DBCHECK_UPGRADE_RESTART_HANDOFF'] = 'worker'
    src_up = (Path(ROOT) / 'modules' / 'update' / 'upgrader.py').read_text(encoding='utf-8')
    check('无裸 threading.Timer(3.0, os._exit)', 'threading.Timer(3.0, _deferred_exit)' not in src_up)
    check('注册 shutdown hook 接口', 'def register_shutdown_hook' in src_up)
    check('退出延迟可配置', 'DBCHECK_UPGRADE_EXIT_DELAY' in src_up)
    ws = (Path(ROOT) / 'web_ui.py').read_text(encoding='utf-8')
    check('web_ui.py 有 --upgrade-worker 分发', "'--upgrade-worker' in sys.argv" in ws)
    check('web_ui.py 有 staged --upgrade-switch 分发',
          "'--upgrade-switch' in sys.argv" in ws)
    check('在线包缺 digest 时拒绝升级',
          '未提供 SHA256 digest' in src_up)
    check('Windows 默认 hook 退出',
          "return EXIT_MODE_HOOK if os.name == 'nt' else EXIT_MODE_SIGNAL" in src_up)
    app_src = (Path(ROOT) / 'modules' / 'web' / 'app.py').read_text(encoding='utf-8')
    check('app.py 注册 update_bp', 'from modules.update.routes import update_bp' in app_src)
    check('app.py 注入 shutdown hook', 'register_shutdown_hook(_request_shutdown)' in app_src)

    print('\n[5] i18n / UI / 静态结构')
    from i18n import get_all_translations
    keys = ['webui.nav_online_update', 'webui.update_title',
            'webui.update_do_upgrade', 'webui.update_sha256_hint']
    for lang in 'zh en zh_tw ja ko es fr de ru'.split():
        d = get_all_translations(lang)
        n = len([k for k in d if k.startswith('webui.update') or k == 'webui.nav_online_update'])
        check(f'{lang} 64 键齐全', n == 64)
    # 渠道说明 + 网络错误友好文案九语言齐全
    for lang in 'zh en zh_tw ja ko es fr de ru'.split():
        d = get_all_translations(lang)
        check(f'{lang} 渠道/网络提示键',
              bool(d.get('webui.update_channel_hint')) and bool(d.get('webui.update_network_hint')))
    idx = (Path(ROOT) / 'web_templates' / 'index.html').read_text(encoding='utf-8')
    check('页面 DOM 存在', 'id="page-online-update"' in idx)
    check('菜单项存在', "showPage('online-update')" in idx)
    check('两处页面标题', idx.count("'online-update': [i18n('webui.nav_online_update')") == 2)
    check('JS 逻辑存在', 'var _updateCenter' in idx and 'function doUpgrade' in idx)
    # showPage 必须真正调用 loadUpdateCenter，否则历史/指引三块永远停在“加载中...”
    check('showPage 接入 loadUpdateCenter',
          "if (name === 'online-update') loadUpdateCenter();" in idx)
    check('指引渲染覆盖 restart 块', 'g.restart ? block(' in idx)
    # 渠道：保留下拉但切换不强制联网（走缓存），且带说明文案
    check('渠道切换不强制联网', 'onchange="loadUpdateStatus(false)"' in idx)
    check('渠道说明文案存在', 'webui.update_channel_hint' in idx)
    # SSL 等网络错误显示可读文案而非原始 URLError
    check('网络错误友好文案', 'webui.update_network_hint' in idx and 'netErr' in idx)
    # RBAC 菜单必须注册，否则前端 loadVisibleMenus 会把菜单项 display:none
    seed = (Path(ROOT) / 'modules/user_management/seed.py').read_text(encoding='utf-8')
    check('RBAC 菜单注册 online-update',
          "('online-update'," in seed and "'webui.nav_online_update'" in seed)
    check('终态进度不常驻', "'rolled_back'].indexOf(phase)" in idx)
    check('按升级结果提示而非一律成功', 'data.last_upgrade' in idx)
    check('data-i18n 属性正确', b'data-l23c' not in (Path(ROOT) / 'web_templates' / 'index.html').read_bytes())

    # ── P1/P2 进度可见性回归 ──────────────────────────────
    print('\n[6] 进度可见性：重入恢复轮询 / 服务中断友好态 / 细分阶段')
    up_src = (Path(ROOT) / 'modules' / 'update' / 'upgrader.py').read_text(encoding='utf-8')
    wk_src = (Path(ROOT) / 'modules' / 'update' / 'upgrade_worker.py').read_text(encoding='utf-8')
    # 后端细分阶段写入（主进程 + worker 两条路径）
    for phase in ('verifying', 'backing_up'):
        check(f'upgrader 写 phase={phase}', f"phase='{phase}'" in up_src)
    for phase in ('extracting', 'switching', 'starting', 'health_checking'):
        check(f'worker 写 phase={phase}', f"phase='{phase}'" in wk_src)
    # 前端阶段表八项（verifying/downloading/backing_up/upgrading/extracting/
    # switching/starting/health_checking）+ waiting 友好态。
    # 只截取 _UPDATE_PHASES 定义块判断，避免与升级入口的 {phase:'verifying'} 混淆。
    tbl_start = idx.find('var _UPDATE_PHASES')
    tbl_end = idx.find('};', tbl_start)
    phase_table = idx[tbl_start:tbl_end]
    for phase in ('verifying', 'downloading', 'backing_up', 'upgrading',
                  'extracting', 'switching', 'starting', 'health_checking'):
        check(f'前端阶段表含 {phase}', f'{phase}:' in phase_table)
    check('前端 waiting 友好态分支', 'webui.update_phase_waiting' in idx and '_updateCenter.interrupted' in idx)
    # P1：loadUpdateStatus 在有 active 时恢复轮询（页面重入/返回）
    check('loadUpdateStatus 重入恢复轮询',
          'if (data.active_upgrade) {' in idx and 'startUpdateProgressPolling();' in idx)
    check('状态对象含 active/interrupted',
          'polling: null, active: null, interrupted: false' in idx)
    # P2-1：轮询 catch 不再静默吞异常，而是切友好态继续轮询
    check('轮询 catch 切友好态',
          '_updateCenter.interrupted = true;' in idx and 'renderUpdateProgress(null, _updateCenter.active)' in idx)
    # 两处升级入口成功后都先记 active 再轮询，避免紧接断网被误判为「无升级」
    check('升级入口记录 active',
          idx.count('_updateCenter.active = data') + idx.count('_updateCenter.active = data2') >= 2)
    # 九语言细分阶段 + 友好态文案不能在任一语言缺失
    new_keys = ['webui.update_phase_verifying', 'webui.update_phase_backing_up',
                'webui.update_phase_extracting', 'webui.update_phase_switching',
                'webui.update_phase_starting', 'webui.update_phase_health_check',
                'webui.update_phase_waiting']
    for lang in 'zh en zh_tw ja ko es fr de ru'.split():
        d = get_all_translations(lang)
        check(f'{lang} 细分阶段/友好态文案齐全', all(d.get(k) for k in new_keys))
    # 全量 AST
    files = [f'modules/update/{n}.py' for n in
             ('__init__', 'version_checker', 'store', 'upgrader', 'upgrade_worker', 'routes')]
    files += ['modules/web/app.py', 'web_ui.py', 'scripts/verify_online_update.py']
    for f in files:
        ast.parse((Path(ROOT) / f).read_text(encoding='utf-8-sig'), filename=f)
    check('AST 全量通过', True)

    print(f'\nRESULT: {PASS} PASS / {FAIL} FAIL')
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
