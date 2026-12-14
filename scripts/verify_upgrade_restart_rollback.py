# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""升级 worker 重启/回滚链路专项验证（#update）。

覆盖常规 verify_online_update.py 没测到的运行期链路：
1. 端口单一来源（paths.service_port 被 app 与 worker 共用）；
2. release zip 单一顶层目录剥离 + 解压落点（修复嵌套 _internal 的 P0）；
3. frozen 安装根识别 + staged exe 交接（不覆盖运行中 DLL）；
4. 版本感知健康检查（旧进程/无版本标识不算新版本成功）；
5. external 边界（端口未释放拒绝交换、不自行 spawn）；
6. 精确回滚（删除新文件、恢复旧文件、data/ 不受影响）；
7. 进程 terminate→wait→kill、回滚后二次健康检查、终态进度落库。

运行：python scripts/verify_upgrade_restart_rollback.py
"""

import io
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = Path(tempfile.mkdtemp(prefix='verify-upgrade-rollback-'))
os.environ['DBCHECK_DATA_DIR'] = str(_TMP / 'data')
os.environ.pop('DBCHECK_PORT', None)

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


def write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding='utf-8')
    return p


class FakeProc:
    def __init__(self, wait_raises=False):
        self.terminate_count = 0
        self.kill_count = 0
        self.wait_count = 0
        self.wait_raises = wait_raises

    def terminate(self):
        self.terminate_count += 1

    def kill(self):
        self.kill_count += 1

    def wait(self, timeout=None):
        self.wait_count += 1
        if self.wait_raises and self.kill_count == 0:
            raise TimeoutError('simulated')
        return 0


class FakeResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.body.encode('utf-8')


def make_zip(path, entries):
    with zipfile.ZipFile(path, 'w') as zf:
        for name, content in entries:
            zf.writestr(name, content)
    return str(path)


def main():
    from modules.core import paths
    from modules.update import upgrader, upgrade_worker as worker, store

    print('\n[1] 端口单一来源')
    os.environ['DBCHECK_PORT'] = '5123'
    check('service_port 跟随环境变量', paths.service_port() == 5123)
    os.environ['DBCHECK_PORT'] = 'bad'
    check('service_port 非法值回落 5003', paths.service_port() == 5003)
    os.environ.pop('DBCHECK_PORT', None)
    check('service_port 缺省 5003', paths.service_port() == 5003)
    app_src = (Path(ROOT) / 'modules' / 'web' / 'app.py').read_text(encoding='utf-8')
    check('app.main 使用 paths.service_port()', 'paths.service_port()' in app_src)
    check('worker --port 默认同源', 'default=paths.service_port()' in
          (Path(ROOT) / 'modules' / 'update' / 'upgrade_worker.py').read_text(encoding='utf-8'))

    print('\n[2] 顶层目录剥离与解压落点')
    install = _TMP / 'install'
    install.mkdir(parents=True, exist_ok=True)
    prefixed = make_zip(_TMP / 'prefixed.zip', [
        ('RaccoonX-Test-v2/dbcheck.exe', 'EXE2'),
        ('RaccoonX-Test-v2/_internal/app.py', 'APP2'),
        ('RaccoonX-Test-v2/start.bat', 'START2'),
    ])
    with zipfile.ZipFile(prefixed) as zf:
        names = [i.filename for i in zf.infolist()]
    check('识别 release 统一顶层目录',
          worker._common_top_dir(names) == 'RaccoonX-Test-v2')
    worker._extract_package(prefixed, None, install)
    check('exe 落在安装根而非嵌套目录',
          (install / 'dbcheck.exe').read_text(encoding='utf-8') == 'EXE2'
          and not (install / 'RaccoonX-Test-v2').exists())
    check('_internal 资源落点正确',
          (install / '_internal' / 'app.py').read_text(encoding='utf-8') == 'APP2')
    flat = make_zip(_TMP / 'flat.zip', [('README.txt', 'R'), ('app.py', 'A')])
    flat_root = _TMP / 'flat_root'
    worker._extract_package(flat, None, flat_root)
    check('扁平包不被误剥离', (flat_root / 'README.txt').exists()
          and (flat_root / 'app.py').exists())

    print('\n[3] frozen 安装根与 staged 交接')
    with patch.object(worker.sys, 'frozen', True, create=True), \
         patch.object(worker.sys, 'executable', str(install / 'dbcheck.exe')):
        check('frozen 安装根 = exe 同级', worker._install_root() == install)
        stage = install / '.update_new_upg_test_stage'
        shutil.rmtree(stage, ignore_errors=True)
        write(stage / 'dbcheck.exe', 'NEwexe')
        write(stage / '_internal' / 'app.py', 'NEW')
        captured = {}

        def fake_spawn(cmd, env=None):
            captured['cmd'] = cmd
            captured['env'] = env
            return FakeProc()

        with patch.object(worker, '_spawn_detached', side_effect=fake_spawn), \
             patch.object(worker, '_write_monitor_heartbeats', return_value=0), \
             patch.object(worker, '_extract_package',
                          side_effect=lambda *a, **k: str(stage)), \
             patch.object(upgrader, 'release_lock') as release, \
             patch.object(store, 'record_result') as record:
            rc = worker.main([
                '--package', prefixed, '--from-version', 'v1.0.0',
                '--to-version', 'v2.0.0', '--history-id', 'upg_test_stage',
                '--parent-pid', '12345', '--port', '5003',
            ])
        check('frozen worker stage 后正常交接', rc == 0)
        check('切换命令带 --upgrade-switch',
              '--upgrade-switch' in (captured.get('cmd') or []))
        check('切换命令带 stage/install 根',
              '--stage-root' in (captured.get('cmd') or [])
              and '--install-root' in (captured.get('cmd') or []))
        check('staged 进程继承原 DATA_DIR',
              (captured.get('env') or {}).get('DBCHECK_DATA_DIR') == str(paths.DATA_DIR))
        check('stage 阶段不提前释放并发锁', release.call_count == 0)
        check('stage 阶段不写升级结果', record.call_count == 0)

    print('\n[4] 版本感知健康检查 / 端口边界')
    html_new = '<span id="version-badge" data-x="1">v2.0.0</span>'
    html_old = '<span class="version-badge" id="version-badge">v1.0.0 · 专业版</span>'
    with patch('urllib.request.urlopen', return_value=FakeResponse(html_new)):
        ok, reason = worker._health_check(5003, 'v2.0.0', 0.1, 0.01)
        check('版本号匹配判成功', ok and not reason)
    with patch('urllib.request.urlopen', return_value=FakeResponse(html_old)):
        ok, reason = worker._health_check(5003, 'v2.0.0', 0.1, 0.01)
        check('旧版本仍在监听不算成功', not ok and '版本不符' in reason)
    with patch('urllib.request.urlopen', return_value=FakeResponse('<html>no badge</html>')):
        ok, reason = worker._health_check(5003, 'v2.0.0', 0.1, 0.01)
        check('无版本标识不算成功', not ok and '未返回' in reason)
    with patch('urllib.request.urlopen', return_value=FakeResponse(html_new, status=503)):
        ok, _ = worker._health_check(5003, None, 0.1, 0.01)
        check('5xx 不算成功', not ok)
    with patch.object(worker, '_port_in_use', side_effect=[True, True, False]), \
         patch.object(worker.time, 'sleep', return_value=None):
        check('端口最终释放可通过', worker._wait_port_free(5003, 5))
    with patch.object(worker, '_port_in_use', return_value=True), \
         patch.object(worker.time, 'sleep', return_value=None):
        check('端口持续占用被拒绝', not worker._wait_port_free(5003, 1))

    print('\n[5] 精确回滚 / 进程等待')
    back = _TMP / 'backup'
    back.mkdir(parents=True, exist_ok=True)
    write(back / 'old.py', 'OLD')
    write(back / 'shared.cfg', 'OLD_CFG')
    write(back / 'program_manifest.json',
          '{"entries": ["old.py", "shared.cfg"]}')
    root = _TMP / 'rollback_root'
    write(root / 'old.py', 'NEW')
    write(root / 'shared.cfg', 'NEW_CFG')
    write(root / 'new_only.py', 'NEW_FILE')
    write(root / 'data' / 'user.db', 'USER_DATA')
    worker._restore_program_files(str(back), root)
    check('新版本新增文件被删除', not (root / 'new_only.py').exists())
    check('旧文件内容被还原', (root / 'old.py').read_text(encoding='utf-8') == 'OLD')
    check('data/ 用户数据未被触碰',
          (root / 'data' / 'user.db').read_text(encoding='utf-8') == 'USER_DATA')
    proc = FakeProc()
    worker._stop_process(proc)
    check('terminate + wait 路径', proc.terminate_count == 1 and proc.wait_count == 1
          and proc.kill_count == 0)
    proc2 = FakeProc(wait_raises=True)
    worker._stop_process(proc2)
    check('wait 超时后 kill 兜底', proc2.kill_count == 1)

    print('\n[6] 源码模式端到端：新版本不健康 → 回滚 + 二次健康检查')
    sr = _TMP / 'srcroot'
    sr.mkdir(parents=True, exist_ok=True)
    write(sr / 'web_ui.py', 'APP')
    write(sr / 'old.py', 'OLD')
    write(sr / 'data' / 'instances.db', 'USERDB')
    staging = _TMP / 'staging'
    results = {}

    def fake_extract(pkg, digest=None, dest_root=None):
        dest = Path(dest_root or sr)
        write(dest / 'old.py', 'NEW')
        write(dest / 'new_only.py', 'NEW')
        return str(dest)

    def fake_spawn(install_root=None):
        results['spawn_count'] = results.get('spawn_count', 0) + 1
        return FakeProc()

    with patch.object(worker, '_install_root', return_value=sr), \
         patch.object(worker, '_wait_parent_exit', return_value=True), \
         patch.object(worker, '_write_monitor_heartbeats', return_value=0), \
         patch.object(worker, '_wait_port_free', return_value=True), \
         patch.object(upgrader, 'STAGING_DIR', staging), \
         patch.object(worker, '_extract_package', side_effect=fake_extract), \
         patch.object(worker, '_spawn_app', side_effect=fake_spawn), \
         patch.object(worker, '_health_check',
                      side_effect=[(False, '版本不符'), (True, '')]), \
         patch.object(store, 'record_result',
                      side_effect=lambda hid, st, msg: results.update(status=st, msg=msg)), \
         patch.object(upgrader, 'release_lock') as release:
        rc = worker.main([
            '--package', prefixed, '--from-version', 'v1.0.0',
            '--to-version', 'v2.0.0', '--history-id', 'upg_test_rollback',
            '--parent-pid', '9999', '--port', '5003',
        ])
    check('端到端返回失败码', rc == 1)
    check('回滚状态为 rolled_back', results.get('status') == store.STATUS_ROLLED_BACK)
    check('新版本进程启动过、回滚后旧版本又启动',
          results.get('spawn_count') == 2)
    check('回滚后新文件已删除、旧文件已还原',
          not (sr / 'new_only.py').exists()
          and (sr / 'old.py').read_text(encoding='utf-8') == 'OLD')
    check('data/ 保留', (sr / 'data' / 'instances.db').exists())
    check('并发锁已释放', release.call_count == 1)
    progress = upgrader.read_progress() or {}
    check('终态进度写入', progress.get('phase') in ('failed', 'rolled_back'))

    print('\n[7] external 边界：端口未释放拒绝交换')
    ext_results = {}
    with patch.object(worker, '_install_root', return_value=sr), \
         patch.object(worker, '_wait_parent_exit', return_value=True), \
         patch.object(worker, '_write_monitor_heartbeats', return_value=0), \
         patch.object(worker, '_wait_port_free', return_value=False), \
         patch.object(worker, '_extract_package',
                      side_effect=AssertionError('不应解压')), \
         patch.object(store, 'record_result',
                      side_effect=lambda hid, st, msg: ext_results.update(status=st, msg=msg)), \
         patch.object(upgrader, 'release_lock'):
        rc = worker.main([
            '--package', prefixed, '--from-version', 'v1.0.0',
            '--to-version', 'v2.0.0', '--history-id', 'upg_test_external',
            '--parent-pid', '9999', '--port', '5003', '--external-restart',
        ])
    check('external 端口占用时中止', rc == 1)
    check('external 模式不自行启动进程', results.get('spawn_count') == 2)
    check('external 中止记 failed 并提示停服',
          ext_results.get('status') == store.STATUS_FAILED
          and '端口' in ext_results.get('msg', ''))

    print('\n[8] staged switch 成功路径 / 回滚路径')
    sw_install = _TMP / 'switch_install'
    sw_install.mkdir(parents=True, exist_ok=True)
    write(sw_install / 'dbcheck.exe', 'OLD_EXE')
    write(sw_install / 'old_only.py', 'OLD_ONLY')
    write(sw_install / 'data' / 'user.db', 'USERDATA')
    sw_stage = _TMP / 'switch_stage'
    write(sw_stage / 'dbcheck.exe', 'NEW_EXE')
    write(sw_stage / '_internal' / 'app.py', 'NEW_APP')
    sw_results = {}

    def fake_switch_spawn(install_root=None):
        sw_results['spawn_count'] = sw_results.get('spawn_count', 0) + 1
        return FakeProc()

    with patch.object(worker, '_wait_parent_exit', return_value=True), \
         patch.object(worker, '_wait_port_free', return_value=True), \
         patch.object(upgrader, 'STAGING_DIR', _TMP / 'switch_staging'), \
         patch.object(worker, '_spawn_app', side_effect=fake_switch_spawn), \
         patch.object(worker, '_health_check', return_value=(True, '')), \
         patch.object(store, 'record_result',
                      side_effect=lambda hid, st, msg: sw_results.update(status=st)), \
         patch.object(upgrader, 'release_lock'):
        rc = worker.switch_main([
            '--package', prefixed, '--from-version', 'v1.0.0',
            '--to-version', 'v2.0.0', '--history-id', 'upg_test_switch',
            '--stage-root', str(sw_stage), '--install-root', str(sw_install),
            '--parent-pid', '1', '--worker-pid', '2', '--port', '5003',
        ])
    check('switch 成功', rc == 0 and sw_results.get('status') == store.STATUS_SUCCESS)
    check('switch 后新文件在安装根',
          (sw_install / 'dbcheck.exe').read_text(encoding='utf-8') == 'NEW_EXE'
          and (sw_install / '_internal' / 'app.py').exists())
    check('switch 删除旧版独有文件',
          not (sw_install / 'old_only.py').exists())
    check('switch 不触碰 data/',
          (sw_install / 'data' / 'user.db').read_text(encoding='utf-8') == 'USERDATA')
    check('switch 拉起一次新版本', sw_results.get('spawn_count') == 1)

    # 回滚路径：新版本健康检查失败，旧版本回滚后健康检查成功
    sw2_results = {}
    with patch.object(worker, '_wait_parent_exit', return_value=True), \
         patch.object(worker, '_wait_port_free', return_value=True), \
         patch.object(upgrader, 'STAGING_DIR', _TMP / 'switch_staging2'), \
         patch.object(worker, '_spawn_app', side_effect=fake_switch_spawn), \
         patch.object(worker, '_health_check',
                      side_effect=[(False, '版本不符'), (True, '')]), \
         patch.object(store, 'record_result',
                      side_effect=lambda hid, st, msg: sw2_results.update(status=st)), \
         patch.object(upgrader, 'release_lock'):
        rc = worker.switch_main([
            '--package', prefixed, '--from-version', 'v1.0.0',
            '--to-version', 'v2.0.0', '--history-id', 'upg_test_switch_rb',
            '--stage-root', str(sw_stage), '--install-root', str(sw_install),
            '--parent-pid', '1', '--worker-pid', '2', '--port', '5003',
        ])
    check('switch 失败后回滚状态正确',
          rc == 1 and sw2_results.get('status') == store.STATUS_ROLLED_BACK)
    check('switch 回滚后程序文件完整、data/ 保留',
          (sw_install / 'dbcheck.exe').exists()
          and (sw_install / '_internal' / 'app.py').exists()
          and (sw_install / 'data' / 'user.db').exists())
    check('switch 回滚后旧版本被拉起', sw_results.get('spawn_count', 0) >= 2)

    print(f'\nRESULT: {PASS} PASS / {FAIL} FAIL')
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
