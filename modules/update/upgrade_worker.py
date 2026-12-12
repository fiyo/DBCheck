# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""独立升级工作进程（``web_ui.py --upgrade-worker`` 分发入口）。

为什么需要独立进程（需求「升级执行流程」）：升级要**替换正在运行的程序
文件**（Windows 下运行中的 exe/dll 被占用无法覆盖），主进程必须先退出；
但主进程退出后就没人执行「解压新版本 → 重启 → 健康检查 → 失败回滚」了。
因此由本 worker 子进程接管：它不加载 Web 应用（导入极轻），主进程退出后
才开始替换文件。

执行序列
--------
1. **等主进程退出**：轮询 ``psutil.pid_exists(--parent-pid)``（最多 180s；
   psutil 缺失时退化为固定等待 15s）；
2. **写 MONITOR 心跳**（用户确认的口径）：对全部实例写
   ``sla_history.db`` 的 MONITOR 状态——升级窗口内采集停摆，SLA 按
   「监控异常/未知」处理，不判宕机也不虚构正常；
3. **备份程序文件**：``<DATA_DIR>/update_staging/program_backup_<ts>/``
   （排除 DATA_DIR、.git、__pycache__ 等；数据目录本身不动）；
4. **解压新版本**到 PROJECT_ROOT（zip / tar.gz 自动识别）。DATA_DIR 与
   程序文件分离（#update 任务2），解压只覆盖程序、不触碰数据；
5. **重启新版本**：派生 detached 进程（frozen=exe，开发态=python web_ui.py），
   轮询 ``http://127.0.0.1:<port>/`` 做健康检查（默认 90s）；
6. **失败回滚**：把程序备份拷回 PROJECT_ROOT 并重启旧版本，历史记
   ``rolled_back``；成功记 ``success``；
7. **释放并发锁**（``update.lock`` 由主进程创建、移交给本 worker）。

数据无损保证：本 worker 全程**只写程序文件区与 DATA_DIR 下的升级运行期
文件**，绝不删除/重置 ``DATA_DIR``（instances.db、sla_history.db、
inspection.db、um_rbac.db、.db_key 等全部原位保留）；新版本首次启动时
由自身的迁移逻辑（paths.ensure_migrated 等）完成结构兼容升级。
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
import zipfile

from modules.core import paths
from modules.update import store, upgrader

LOG_FILE = paths.DATA_DIR / 'logs' / 'upgrade.log'
HEALTH_TIMEOUT_S = 90
PARENT_EXIT_TIMEOUT_S = 180


def _log(msg):
    line = '[upgrade-worker %s] %s' % (time.strftime('%H:%M:%S'), msg)
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(str(LOG_FILE), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError:
        pass


def _wait_parent_exit(parent_pid, timeout_s=PARENT_EXIT_TIMEOUT_S):
    """等主进程退出。返回 True=已退出，False=超时（继续执行并告警）。"""
    if not parent_pid:
        return True
    try:
        import psutil
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if not psutil.pid_exists(int(parent_pid)):
                _log(f'主进程 PID {parent_pid} 已退出，开始升级')
                return True
            time.sleep(2)
        _log(f'等待主进程退出超时（{timeout_s}s），继续升级（可能端口冲突）')
        return False
    except ImportError:
        _log('psutil 不可用，退化为固定等待 15s')
        time.sleep(15)
        return True
    except (TypeError, ValueError):
        return True


def _write_monitor_heartbeats():
    """升级窗口开始前：为全部实例写 MONITOR 心跳（用户确认口径）。

    语义：升级期间监控采集暂停属于「监控侧原因」，SLA 不应判为数据库
    宕机（DOWN），也不虚构为正常（OK）。写 MONITOR 后，窗口内的分钟桶
    按 MONITOR 计（不计入分母），窗口外历史数据原样保留。
    """
    iids = []
    try:
        from modules.pro.instance_manager import get_instance_manager
        for inst in get_instance_manager().get_all_instances():
            iid = inst.get('id') or inst.get('instance_id')
            if iid:
                iids.append(str(iid))
    except Exception as e:  # noqa: BLE001
        _log(f'实例列表获取失败，尝试直接读 instances.db: {e}')
    if not iids:
        # 兜底：直接 sqlite 查 instances.db（表 instances 主键 id）
        try:
            import sqlite3
            db = str(paths.PRO_DATA_DIR / 'instances.db')
            if os.path.exists(db):
                with sqlite3.connect(db) as conn:
                    iids = [str(r[0]) for r in conn.execute(
                        'SELECT id FROM instances') if r[0] is not None]
        except Exception as e:  # noqa: BLE001
            _log(f'instances.db 兜底读取失败（跳过 MONITOR 心跳）: {e}')
    if not iids:
        _log('未发现任何实例，跳过 MONITOR 心跳写入')
        return 0
    written = 0
    try:
        from modules.monitor.sla_store import get_sla_store
        sla = get_sla_store()
        for iid in iids:
            try:
                sla.record(iid, 'MONITOR', 'upgrade_in_progress', 'upgrade_worker')
                written += 1
            except Exception:  # noqa: BLE001
                pass
    except Exception as e:  # noqa: BLE001
        _log(f'SLA 存储初始化失败（跳过 MONITOR 心跳）: {e}')
    _log(f'已为 {written}/{len(iids)} 个实例写入升级窗口 MONITOR 心跳')
    return written


def _backup_program_files(tag):
    """把当前程序文件备份到 DATA_DIR/update_staging/（数据目录除外）。"""
    dest = str(upgrader.STAGING_DIR / f'program_backup_{tag}')
    os.makedirs(dest, exist_ok=True)
    data_root = str(paths.DATA_ROOT.resolve())

    def _ignore(directory, names):
        skip = set()
        for n in names:
            if n in ('.git', '__pycache__', 'node_modules', '.pytest_cache'):
                skip.add(n)
        # DATA_DIR/DATA_ROOT 若嵌套在 PROJECT_ROOT 内（开发态），不备份自身
        for sub in ('data',):
            cand = os.path.join(directory, sub)
            try:
                if os.path.abspath(cand) == data_root or \
                   os.path.abspath(cand).startswith(data_root + os.sep):
                    skip.add(sub)
            except OSError:
                pass
        return skip

    shutil.copytree(str(paths.PROJECT_ROOT), dest, ignore=_ignore,
                    dirs_exist_ok=True)
    _log(f'程序文件已备份到 {dest}')
    return dest


def _extract_package(package_path):
    """解压发行包到 PROJECT_ROOT（只覆盖程序文件，不动 DATA_DIR）。"""
    root = str(paths.PROJECT_ROOT)
    name = os.path.basename(package_path).lower()
    if name.endswith('.zip'):
        with zipfile.ZipFile(package_path) as zf:
            # 防 zip-slip：拒绝绝对路径与 .. 逃逸
            for member in zf.namelist():
                if member.startswith(('/', '\\')) or '..' in member.split('/'):
                    raise ValueError(f'发行包内含非法路径：{member}')
            zf.extractall(root)
    elif name.endswith('.tar.gz') or name.endswith('.tgz'):
        import tarfile
        try:
            with tarfile.open(package_path) as tf:
                try:
                    tf.extractall(root, filter='data')  # Python 3.12+
                except TypeError:
                    tf.extractall(root)
        except ValueError as e:
            raise ValueError(f'发行包解压失败：{e}') from e
    else:
        raise ValueError(f'不支持的发行包格式：{name}（需 .zip / .tar.gz / .tgz）')
    _log(f'新版本程序文件已解压到 {root}')


def _app_command():
    """新版本启动命令（与 upgrader.worker_command 同规则，不带 worker 参数）。"""
    if getattr(sys, 'frozen', False):
        return [sys.executable]
    return [sys.executable, str(paths.PROJECT_ROOT / 'web_ui.py')]


def _spawn_app():
    kwargs = {'cwd': str(paths.PROJECT_ROOT)}
    if os.name == 'nt':
        kwargs['creationflags'] = (subprocess.DETACHED_PROCESS |
                                   subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs['start_new_session'] = True
    return subprocess.Popen(_app_command(), **kwargs)


def _health_check(port, timeout_s=HEALTH_TIMEOUT_S):
    """轮询本机端口直到 HTTP 有响应（非 5xx）。返回 True/False。"""
    import urllib.error
    import urllib.request
    url = f'http://127.0.0.1:{port}/'
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'RaccoonX-Healthcheck'})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status < 500:
                    return True
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3)
    return False


def _restore_program_files(backup_dir):
    """回滚：把备份的程序文件拷回 PROJECT_ROOT。"""
    shutil.copytree(backup_dir, str(paths.PROJECT_ROOT), dirs_exist_ok=True)
    _log(f'已回滚程序文件到升级前状态（来源 {backup_dir}）')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='--upgrade-worker')
    parser.add_argument('--package', required=True, help='发行包路径（zip/tar.gz）')
    parser.add_argument('--from-version', default='')
    parser.add_argument('--to-version', default='')
    parser.add_argument('--history-id', default='')
    parser.add_argument('--operator', default='system')
    parser.add_argument('--parent-pid', type=int, default=0)
    parser.add_argument('--backup-name', default='')
    # 健康检查端口默认跟随 DBCHECK_PORT 环境变量（与 app.main() 的端口
    # 解析保持一致），未显式传 --port 时 worker 检查的正是新实例实际
    # 绑定的端口；缺省回落 5003。
    parser.add_argument('--port', type=int,
                        default=int(os.environ.get('DBCHECK_PORT', '5003')),
                        help='健康检查端口')
    args = parser.parse_args(argv)

    _log(f'升级开始：{args.from_version} → {args.to_version}'
         f'（操作人 {args.operator}，包 {os.path.basename(args.package)}）')

    # 0. 包存在性（worker 早期失败也要留痕）
    if not os.path.exists(args.package):
        store.record_result(args.history_id, store.STATUS_FAILED,
                            f'发行包不存在：{args.package}')
        upgrader.release_lock()
        _log('发行包不存在，升级失败')
        return 1

    # 1. 等主进程退出（停服务）
    _wait_parent_exit(args.parent_pid)

    # 2. SLA 连续性：升级窗口写 MONITOR 心跳（不判宕机、不虚构正常）
    _write_monitor_heartbeats()

    # 3. 备份程序文件（数据目录不动）
    tag = args.history_id or time.strftime('%Y%m%d%H%M%S')
    backup_dir = None
    try:
        backup_dir = _backup_program_files(tag)
    except Exception as e:  # noqa: BLE001
        store.record_result(args.history_id, store.STATUS_FAILED,
                            f'程序文件备份失败：{e}')
        upgrader.release_lock()
        _log(f'程序文件备份失败，升级中止：{e}')
        return 1

    # 4~6. 解压 → 重启 → 健康检查；失败回滚
    app_proc = None
    try:
        _extract_package(args.package)
        _log('新版本文件就绪，启动新版本服务...')
        app_proc = _spawn_app()
        if _health_check(args.port):
            store.record_result(args.history_id, store.STATUS_SUCCESS,
                                f'升级成功：{args.from_version} → {args.to_version}')
            upgrader.release_lock()
            _log(f'升级成功，新版本已在 {args.port} 端口提供服务')
            return 0
        raise RuntimeError(
            f'新版本健康检查失败（{HEALTH_TIMEOUT_S}s 内 {args.port} 端口无正常响应）')
    except Exception as e:  # noqa: BLE001
        _log(f'升级失败：{e}，开始回滚...')
        try:
            if app_proc is not None:
                try:
                    app_proc.terminate()
                except OSError:
                    pass
            if backup_dir:
                _restore_program_files(backup_dir)
            # 回滚后重启旧版本，保证服务不中断太久
            _spawn_app()
            status = store.STATUS_ROLLED_BACK
            msg = f'已回滚到 {args.from_version}：{e}'
        except Exception as e2:  # noqa: BLE001
            status = store.STATUS_FAILED
            msg = f'回滚亦失败（需人工恢复，备份在 {backup_dir}）：{e2}'
        store.record_result(args.history_id, status, msg)
        upgrader.release_lock()
        _log(msg)
        return 1
    finally:
        # 双保险：任何路径退出都确保锁释放（worker 持有主进程移交的锁）
        upgrader.release_lock()


if __name__ == '__main__':
    sys.exit(main())