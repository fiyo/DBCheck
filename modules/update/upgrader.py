# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""升级编排：预检 → 下载 → 完整性校验 → 一致性备份 → 派生升级工作进程。

流程（与需求「升级执行流程」对齐，重活交给 ``upgrade_worker`` 子进程）::

    1. 并发锁：同一时刻只允许一个升级（<DATA_DIR>/update.lock，psutil 判定
       持有者存活，残留锁自动接管——与 web_ui.py 单实例守卫同模式）；
    2. 预检：磁盘剩余空间、程序目录可写；
    3. 取得发行包：
       - source='github'：按平台选 asset → 下载到 <DATA_DIR>/update_downloads/
         → SHA256 校验（release 带 digest 时强制，否则降级跳过并记录）；
       - source='upload'：离线环境，使用管理员上传到 <DATA_DIR>/update_uploads/
         的官方发行包（需求「离线环境保留手动上传入口」）；
    4. 一致性备份：复用 ``modules.web.data_manager.backup_data()``（备份
       CRITICAL_FILES + CRITICAL_DIRS 到 <DATA_DIR>/backups/）；备份失败
       即中止升级（需求「强制备份」）；
    5. 记升级历史 started → 派生 ``--upgrade-worker`` 子进程（同一 exe/python，
       必须在主进程停止后替换程序文件，故 worker 会等主进程退出）；
    6. 主进程延迟 ~3s 后 ``os._exit(0)``（响应已返回，停服务让位给升级）。

平台识别（需求「Windows 安装包 / Linux 发行包 / Docker」）：
``platform_hint()`` 返回 windows/linux/generic；``select_asset`` 按名称
关键词匹配对应压缩包，匹配不到回落任意 .zip/.tar.gz。Docker 镜像更新
不走本模块（界面展示指引，见 routes.guidance）。
"""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

from modules.core import paths
from modules.update import store, version_checker

# 运行期目录（全部落 DATA_DIR，升级不丢失）
STAGING_DIR = paths.DATA_DIR / 'update_staging'
DOWNLOADS_DIR = paths.DATA_DIR / 'update_downloads'
UPLOADS_DIR = paths.DATA_DIR / 'update_uploads'
PROGRESS_FILE = paths.DATA_DIR / 'update_progress.json'
LOCK_FILE = paths.DATA_DIR / 'update.lock'

MIN_FREE_MB = 500          # 预检：磁盘最低剩余空间
DOWNLOAD_CHUNK = 1024 * 256  # 256KB 分块，进度可轮询


class UpgradeBusyError(Exception):
    """已有升级在进行（并发锁被存活进程持有）。"""


class UpgradePreflightError(Exception):
    """预检失败（磁盘不足/目录不可写等），升级未开始。"""


# ── 并发锁 ─────────────────────────────────────────────────


def acquire_lock():
    """获取升级并发锁；被存活进程持有则抛 UpgradeBusyError。"""
    try:
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        try:
            pid = int(open(str(LOCK_FILE), 'r', encoding='utf-8').read().strip() or '0')
            import psutil
            if psutil.pid_exists(pid):
                raise UpgradeBusyError(
                    f'已有升级在进行中（PID {pid}），请等待完成后再试')
        except (ValueError, OSError):
            pass
        except ImportError:
            # psutil 缺失：保守判定为忙，避免双升级损坏程序文件
            raise UpgradeBusyError('已有升级在进行中（无法判定持有者，保守拒绝）')
        # 残留锁（持有者已退出）：接管
        try:
            os.remove(str(LOCK_FILE))
        except OSError:
            pass
        return acquire_lock()


def release_lock():
    try:
        if LOCK_FILE.exists():
            os.remove(str(LOCK_FILE))
    except OSError:
        pass


# ── 预检 ───────────────────────────────────────────────────


def preflight():
    """磁盘空间 + 程序目录可写检查。失败抛 UpgradePreflightError。"""
    problems = []
    try:
        usage = shutil.disk_usage(str(paths.DATA_ROOT))
        free_mb = usage.free / (1024 * 1024)
        if free_mb < MIN_FREE_MB:
            problems.append(
                f'磁盘剩余空间不足：{free_mb:.0f}MB < 要求 {MIN_FREE_MB}MB')
    except OSError as e:
        problems.append(f'磁盘空间检查失败：{e}')
    try:
        probe = paths.PROJECT_ROOT / '.update_write_probe'
        probe.write_text('ok', encoding='utf-8')
        probe.unlink(missing_ok=True)
    except OSError as e:
        problems.append(f'程序目录不可写：{e}')
    if problems:
        raise UpgradePreflightError('；'.join(problems))
    return {'ok': True, 'min_free_mb': MIN_FREE_MB}


# ── 平台与 asset 选择 ──────────────────────────────────────


def platform_hint():
    """返回 'windows' / 'linux' / 'generic'。"""
    s = platform.system().lower()
    if 'windows' in s:
        return 'windows'
    if 'linux' in s:
        return 'linux'
    return 'generic'


def select_asset(release, hint=None):
    """从 release.assets 选匹配当前平台的发行包。

    规则（按优先级）：
    1. 名称含平台关键词（windows→win/windows/.zip；linux→linux/.tar.gz|.tgz）；
    2. 任意 .zip（Windows 通用兜底）；
    3. 任意 .tar.gz/.tgz；
    4. 第一个带 download_url 的 asset。
    无可用 asset 返回 None。
    """
    hint = hint or platform_hint()
    assets = [a for a in (release.get('assets') or []) if a.get('download_url')]
    if not assets:
        return None
    kw = {'windows': ('win', 'windows'),
          'linux': ('linux',)}.get(hint, ())
    for a in assets:
        name = a['name'].lower()
        if any(k in name for k in kw):
            return a
    for a in assets:
        if a['name'].lower().endswith('.zip'):
            return a
    for a in assets:
        n = a['name'].lower()
        if n.endswith('.tar.gz') or n.endswith('.tgz'):
            return a
    return assets[0]


# ── 下载与校验 ─────────────────────────────────────────────


def _write_progress(**kw):
    """把进度写 PROGRESS_FILE 供前端轮询（/api/update/status 读取）。"""
    try:
        PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(PROGRESS_FILE) + '.tmp'
        data = {'ts': time.time()}
        data.update(kw)
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, str(PROGRESS_FILE))
    except Exception:  # noqa: BLE001
        pass


def read_progress():
    try:
        if PROGRESS_FILE.exists():
            with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception:  # noqa: BLE001
        pass
    return None


def download_package(url, dest_path, expected_sha256=None):
    """分块下载 + 可选 SHA256 校验。返回 sha256 hex（未校验为 None）。"""
    import json
    req = urllib.request.Request(url, headers={'User-Agent': version_checker._USER_AGENT})
    dest_path = str(dest_path)
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    sha = hashlib.sha256()
    total = 0
    with urllib.request.urlopen(req, timeout=60) as resp:
        size_hdr = resp.headers.get('Content-Length')
        total_size = int(size_hdr) if size_hdr else 0
        _write_progress(phase='downloading', url=url, total_bytes=total_size,
                        downloaded_bytes=0)
        with open(dest_path + '.part', 'wb') as f:
            while True:
                chunk = resp.read(DOWNLOAD_CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                sha.update(chunk)
                total += len(chunk)
                _write_progress(phase='downloading', url=url,
                                total_bytes=total_size,
                                downloaded_bytes=total)
    os.replace(dest_path + '.part', dest_path)
    digest = sha.hexdigest()
    if expected_sha256:
        expected = expected_sha256.lower().replace('sha256:', '').strip()
        if digest != expected:
            try:
                os.remove(dest_path)
            except OSError:
                pass
            raise UpgradePreflightError(
                f'完整性校验失败：SHA256 不匹配（期望 {expected[:16]}…，'
                f'实际 {digest[:16]}…），升级已中止')
    return digest


def _latest_uploaded_package():
    """离线上传入口：取 update_uploads/ 下最新的官方包文件。"""
    try:
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        files = [os.path.join(str(UPLOADS_DIR), n)
                 for n in os.listdir(str(UPLOADS_DIR))
                 if n.lower().endswith(('.zip', '.tar.gz', '.tgz'))]
        if not files:
            return None
        return max(files, key=os.path.getmtime)
    except OSError:
        return None


# ── 主进程命令（worker 复用同一解释器/exe）─────────────────


def worker_command(extra_args):
    """构造升级工作进程命令行。

    frozen：``<exe> --upgrade-worker ...``（与 web_ui.py 分发分支对应）；
    开发态：``python web_ui.py --upgrade-worker ...``。
    """
    if getattr(sys, 'frozen', False):
        base = [sys.executable]
    else:
        base = [sys.executable, str(paths.PROJECT_ROOT / 'web_ui.py')]
    return base + list(extra_args)


def _spawn_worker(args):
    """派生独立升级工作进程（不与主进程共享生命周期）。"""
    cmd = worker_command(args)
    kwargs = {'cwd': str(paths.PROJECT_ROOT)}
    if os.name == 'nt':
        # Windows：DETACHED 避免主进程退出时 worker 被连带终止
        kwargs['creationflags'] = (subprocess.DETACHED_PROCESS |
                                   subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs['start_new_session'] = True
    return subprocess.Popen(cmd, **kwargs)


# ── 编排入口 ───────────────────────────────────────────────


def start_upgrade(target_tag=None, channel=version_checker.CHANNEL_RELEASE,
                  source='github', package_path=None, operator=None):
    """启动一次升级（同步完成预检/下载/备份，异步执行替换）。

    返回::

        {'upgrade_id', 'from_version', 'to_version', 'source', 'package',
         'worker_pid', 'backup_name'}

    异常：``UpgradeBusyError``（并发）、``UpgradePreflightError``（预检/
    下载/校验/备份失败）。调用方（routes）负责转 HTTP 状态码。
    """
    from modules.config.version import __version__ as current_version
    from modules.web.data_manager import backup_data

    if source not in ('github', 'upload'):
        source = 'github'

    # 1. 并发锁
    acquire_lock()
    spawned = False  # worker 派生成功后锁移交给 worker（由 worker 负责释放）
    try:
        # 2. 预检
        preflight()

        # 3. 取得发行包
        upgrade_id = store.new_upgrade_id()
        if source == 'upload':
            pkg = package_path or _latest_uploaded_package()
            if not pkg or not os.path.exists(pkg):
                raise UpgradePreflightError(
                    '未找到离线上传的发行包：请先 POST /api/update/upload 上传官方包')
            package_name = os.path.basename(pkg)
            to_version = target_tag or _guess_version_from_filename(package_name)
            digest = None
        else:
            status = version_checker.check_for_updates(channel=channel, force=True)
            latest = status.get('latest')
            if not latest:
                raise UpgradePreflightError(
                    '未找到可用的新版本（GitHub Releases 不可达或无发行版）：'
                    f"{status.get('error') or '无匹配 release'}")
            if target_tag:
                matched = [r for r in [latest] if r['tag_name'] == target_tag]
                if not matched:
                    raise UpgradePreflightError(
                        f'目标版本 {target_tag} 不在当前渠道（{channel}）的最新版中')
            asset = select_asset(latest)
            if not asset:
                raise UpgradePreflightError(
                    f'版本 {latest["tag_name"]} 没有可下载的发行包 asset')
            package_name = asset['name']
            to_version = latest['tag_name']
            dest = str(DOWNLOADS_DIR / package_name)
            DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
            try:
                digest = download_package(asset['download_url'], dest,
                                          expected_sha256=asset.get('digest'))
            except UpgradePreflightError:
                raise
            except Exception as e:  # noqa: BLE001
                raise UpgradePreflightError(f'下载发行包失败：{e}') from e
            pkg = dest

        # 4. 一致性备份（强制；失败即中止）
        backup_name = f'pre_upgrade_{upgrade_id}'
        try:
            backup_result = backup_data(backup_name=backup_name)
        except Exception as e:  # noqa: BLE001
            raise UpgradePreflightError(
                f'升级前一致性备份失败，升级中止：{e}') from e
        if not backup_result or not backup_result.get('ok', True):
            raise UpgradePreflightError(
                f'升级前一致性备份未成功：'
                f'{(backup_result or {}).get("error", "未知")}')

        # 5. 记历史 started → 派生 worker
        store.record_start(upgrade_id, current_version, to_version,
                           channel if source == 'github' else 'upload',
                           source, package_name, operator)
        _write_progress(phase='upgrading', upgrade_id=upgrade_id,
                        from_version=current_version, to_version=to_version)
        args = [
            '--upgrade-worker',
            '--package', pkg,
            '--from-version', current_version,
            '--to-version', to_version,
            '--history-id', upgrade_id,
            '--operator', operator or 'system',
            '--parent-pid', str(os.getpid()),
            '--backup-name', backup_name,
        ]
        proc = _spawn_worker(args)
        spawned = True

        # 6. 主进程延迟退出（响应已返回；worker 等本进程消失后才替换程序文件）
        threading.Timer(3.0, _deferred_exit).start()

        return {
            'upgrade_id': upgrade_id,
            'from_version': current_version,
            'to_version': to_version,
            'source': source,
            'package': package_name,
            'package_path': pkg,
            'sha256': digest,
            'worker_pid': proc.pid,
            'backup_name': backup_name,
        }
    except Exception:
        # worker 派生成功前的任何失败：释放锁，避免卡死后续升级
        if not spawned:
            release_lock()
        raise


def _deferred_exit():
    """主进程让位：立即退出（worker 检测到父进程消失后开始替换程序）。"""
    try:
        os._exit(0)
    except Exception:  # noqa: BLE001
        pass


def _guess_version_from_filename(name):
    """离线包文件名兜底猜版本：DBCheck-v26.12.13.0.zip → v26.12.13.0。"""
    m = re.search(r'v?\d+(?:\.\d+){1,3}', name or '')
    return ('v' + m.group(0).lstrip('v')) if m else 'unknown'