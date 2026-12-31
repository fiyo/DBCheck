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
         → **强制** SHA256（asset 无 digest 时拒绝在线升级，引导离线上传）；
       - source='upload'：离线环境，使用管理员上传到 <DATA_DIR>/update_uploads/
         的官方发行包（需求「离线环境保留手动上传入口」）；**强制 SHA256**
         校验（上传接口落同名 .sha256 旁路文件），且路径必须落在 UPLOADS_DIR 内；
    4. 一致性备份：复用 ``modules.web.data_manager.backup_data()``（备份
       CRITICAL_FILES + CRITICAL_DIRS 到 <DATA_DIR>/backups/）；备份失败
       即中止升级（需求「强制备份」）；
    5. 记升级历史 started → 派生 ``--upgrade-worker`` 子进程（同一 exe/python，
       必须在主进程停止后替换程序文件，故 worker 会等主进程退出）；
    6. 主进程延迟退出（响应已返回，停服务让位给升级）——默认走**优雅退出**
       （发 SIGTERM 触发 app.py 的 _request_shutdown，先停采集器/杀子进程再退出），
       可由 DBCHECK_UPGRADE_EXIT_MODE 切换；不再裸用 threading.Timer + os._exit。

平台识别（需求「Windows 安装包 / Linux 发行包 / Docker」）：
``platform_hint()`` 返回 windows/linux/macos/generic；``select_asset`` 按
(操作系统, CPU 架构) 精确匹配（见 _norm_arch / _arch_from_name）
关键词匹配对应压缩包，匹配不到回落任意 .zip/.tar.gz。Docker 镜像更新
不走本模块（界面展示指引，见 routes.guidance）。

重启交接（P1 修复）
------------------
升级工作进程负责「替换程序文件 → 拉起新版本 → 健康检查 → 失败回滚」。
若部署在 systemd / Windows 服务 / supervisor 等**外部进程管理器**下，
服务停止后由外部策略自动拉起，worker 再 spawn 会造成双实例。因此：
- 默认 ``DBCHECK_UPGRADE_RESTART_HANDOFF=worker``：worker 自行拉起新版本；
- 外部托管设 ``DBCHECK_UPGRADE_RESTART_HANDOFF=external``：worker 只替换
  文件并等待外部管理器拉起（健康检查照常），不再自行 spawn；
- worker 参数 ``--external-restart`` 由 start_upgrade 按环境注入。
"""

import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from modules.core import paths
from modules.update import store, version_checker

# 运行期目录（全部落 DATA_DIR，升级不丢失；DATA_DIR 已被 .gitignore 覆盖）
STAGING_DIR = paths.DATA_DIR / 'update_staging'
DOWNLOADS_DIR = paths.DATA_DIR / 'update_downloads'
UPLOADS_DIR = paths.DATA_DIR / 'update_uploads'
PROGRESS_FILE = paths.DATA_DIR / 'update_progress.json'
LOCK_FILE = paths.DATA_DIR / 'update.lock'

MIN_FREE_MB = 500          # 预检：磁盘最低剩余空间
DOWNLOAD_CHUNK = 1024 * 256  # 256KB 分块，进度可轮询
DOWNLOAD_MAX_RETRIES = 3      # 连接异常最多重试 3 次（共 4 次尝试），配合 Range 续传
DOWNLOAD_RETRY_SLEEP = 2      # 首次重试等待秒，指数退避上限 10 秒

# 陈旧进度收敛：下载/备份在主进程同步执行，卡在网络 IO 时 phase 会停在
# verifying/downloading；Docker 用户删镜像重拉后，卷里这份旧进度仍被读回，
# 页面永久显示「升级中」。超过此时长未更新的非终态进度自动判 failed。
PROGRESS_STALE_MINUTES = float(os.environ.get('DBCHECK_UPGRADE_STALE_MINUTES', '30'))
PROGRESS_TERMINAL_PHASES = ('success', 'failed', 'rolled_back')

# 退出模式：signal（默认，优雅）/ hook（应用注册的回调）/ immediate（兼容旧行为）
EXIT_MODE_SIGNAL = 'signal'
EXIT_MODE_HOOK = 'hook'
EXIT_MODE_IMMEDIATE = 'immediate'
VALID_EXIT_MODES = (EXIT_MODE_SIGNAL, EXIT_MODE_HOOK, EXIT_MODE_IMMEDIATE)

# 重启交接方：worker（默认，worker 自行拉起）/ external（外部进程管理器拉起）
RESTART_WORKER = 'worker'
RESTART_EXTERNAL = 'external'
VALID_RESTART_MODES = (RESTART_WORKER, RESTART_EXTERNAL)

_shutdown_hook = None       # app.py 通过 register_shutdown_hook() 注入
_exit_timer = None          # 延迟退出定时器（可做取消）


class UpgradeBusyError(Exception):
    """已有升级在进行（并发锁被存活进程持有）。"""


class UpgradePreflightError(Exception):
    """预检失败（磁盘不足/目录不可写/校验失败等），升级未开始。"""


def write_progress(**kw):
    """公开进度写入口（worker 收尾写 success/failed/rolled_back 终态）。"""
    return _write_progress(**kw)


def register_shutdown_hook(fn):
    """由 app.py 注册优雅退出回调（如 _request_shutdown）。

    EXIT_MODE_HOOK 时调用；未注册则自动降级为 signal 模式。
    """
    global _shutdown_hook
    _shutdown_hook = fn


def default_exit_mode():
    """Windows 上 SIGTERM 等价于 TerminateProcess（不可捕获），必须默认 hook。"""
    return EXIT_MODE_HOOK if os.name == 'nt' else EXIT_MODE_SIGNAL


def exit_mode():
    mode = (os.environ.get('DBCHECK_UPGRADE_EXIT_MODE') or default_exit_mode()).strip().lower()
    return mode if mode in VALID_EXIT_MODES else default_exit_mode()


def restart_mode():
    mode = (os.environ.get('DBCHECK_UPGRADE_RESTART_HANDOFF') or RESTART_WORKER).strip().lower()
    return mode if mode in VALID_RESTART_MODES else RESTART_WORKER


def exit_delay():
    """主进程让位延迟秒数（默认 3s，可配置；0 表示立即发起退出）。"""
    try:
        return max(0.0, float(os.environ.get('DBCHECK_UPGRADE_EXIT_DELAY', '3')))
    except (TypeError, ValueError):
        return 3.0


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
            with open(str(LOCK_FILE), 'r', encoding='utf-8') as f:
                pid = int(f.read().strip() or '0')
            import psutil
            if psutil.pid_exists(pid):
                raise UpgradeBusyError(
                    f'已有升级在进行中（PID {pid}），请等待完成后再试')
        except UpgradeBusyError:
            raise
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


def is_docker():
    """是否运行在 Docker 容器（/.dockerenv 或 DBCHECK_IN_DOCKER=1）。

    优先显式环境变量（K8s / 嵌套容器里 /.dockerenv 可能缺失），
    再回退 Docker 默认创建的 /.dockerenv 文件。
    """
    flag = str(os.environ.get('DBCHECK_IN_DOCKER', '')).strip().lower()
    if flag in ('1', 'true', 'yes', 'on'):
        return True
    try:
        return os.path.exists('/.dockerenv')
    except OSError:
        return False


def platform_hint():
    """返回 'windows' / 'linux' / 'macos' / 'generic'。"""
    s = platform.system().lower()
    if 'windows' in s:
        return 'windows'
    if 'linux' in s:
        return 'linux'
    if 'darwin' in s or 'mac' in s:
        return 'macos'
    return 'generic'


def _norm_arch(value):
    """归一化架构名：x86_64/amd64/x64 → x86_64；aarch64/arm64 → arm64。"""
    s = str(value or '').strip().lower().replace('-', '_')
    if s in ('x86_64', 'amd64', 'x64', 'x8664'):
        return 'x86_64'
    if s in ('aarch64', 'arm64', 'armv8', 'armv8l', 'aarch64_be'):
        return 'arm64'
    return s or None


def _arch_from_name(name):
    """从包名里推断架构（兼容 GitHub Releases 无 arch 字段的老包）。"""
    n = str(name or '').lower()
    if 'aarch64' in n or 'arm64' in n:
        return 'arm64'
    if 'x86_64' in n or 'amd64' in n or 'x64' in n:
        return 'x86_64'
    return None


def _os_from_name(name):
    """从包名/平台字段推断 OS（macOS 的写法有 macos/mac/darwin/osx）。"""
    n = str(name or '').lower()
    if 'windows' in n or 'win_' in n or n.startswith('win') or '-win' in n:
        return 'windows'
    if 'linux' in n:
        return 'linux'
    if n in ('mac', 'macos') or 'macos' in n or 'darwin' in n or 'osx' in n or 'mac_' in n:
        return 'macos'
    return None


def select_asset(release, hint=None, arch=None):
    """从 release.assets 选匹配当前 (OS, CPU 架构) 的发行包。

    优先级：manifest 显式 platform/arch → 文件名推断 → 仅 OS 匹配 →
    旧版兜底（zip / tar.gz / 第一个）。老 GitHub asset 没有架构字段时
    仍能靠文件名挑对，不会退化成「macOS 随便抓 zip」。
    """
    hint = hint or platform_hint()
    want_arch = _norm_arch(arch or platform.machine())
    assets = [a for a in (release.get('assets') or []) if a.get('download_url')]
    if not assets:
        return None

    def os_of(a):
        return a.get('platform') or _os_from_name(a.get('name'))

    def arch_of(a):
        return _norm_arch(a.get('arch') or _arch_from_name(a.get('name')))

    # 1) OS + 架构双精确（国内 manifest 的 5 个包都走这条）
    if hint != 'generic':
        for a in assets:
            if _os_from_name(os_of(a)) != hint:
                continue
            aa = arch_of(a)
            if want_arch and aa == want_arch:
                return a
    # 2) OS 精确但架构未知：至少不跨平台
    if hint != 'generic':
        for a in assets:
            if _os_from_name(os_of(a)) == hint:
                return a
    # 3) 平台未知时按架构挑（避免 macOS 用户拿到 Linux 包，仅限 generic）
    if hint == 'generic' and want_arch:
        for a in assets:
            if arch_of(a) == want_arch:
                return a
    # 4) 旧版兜底：保持原有行为，避免升级流程因字段缺失而中断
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
    """读取升级进度；超过阈值未更新的非终态进度就地收敛为 failed。

    终态（success/failed/rolled_back）原样返回，由前端自行隐藏进度条；
    陈旧进度写回 failed 终态，避免每次轮询都重复判定、也避免页面永久
    「升级中」。阈值可用 DBCHECK_UPGRADE_STALE_MINUTES 调整（默认 30 分钟）。
    """
    try:
        if not PROGRESS_FILE.exists():
            return None
        with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        phase = str(data.get('phase') or '')
        if phase in PROGRESS_TERMINAL_PHASES:
            return data
        try:
            age_s = time.time() - float(data.get('ts') or 0)
        except (TypeError, ValueError):
            age_s = float('inf')
        if age_s <= PROGRESS_STALE_MINUTES * 60:
            return data
        stale = dict(data)
        stale['phase'] = 'failed'
        stale['error'] = (
            f'升级进度已超过 {PROGRESS_STALE_MINUTES:g} 分钟未更新，自动判定失败；'
            '可重新发起升级（Docker 请按镜像更新指引操作）')
        stale['ts'] = time.time()
        stale['stale_at'] = stale['ts']
        _write_progress(**stale)
        return stale
    except Exception:  # noqa: BLE001
        pass
    return None


def sha256_file(path):
    """计算文件 SHA256（分块，返回 hex）。"""
    sha = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(DOWNLOAD_CHUNK)
            if not chunk:
                break
            sha.update(chunk)
    return sha.hexdigest()


def _normalize_digest(value):
    """归一化 sha256 值：去 'sha256:' 前缀、空白、转小写。"""
    return str(value or '').strip().lower().replace('sha256:', '').replace(' ', '')


def verify_package(package_path, expected_sha256):
    """强制校验发行包 SHA256。缺失/不匹配都抛 UpgradePreflightError。

    PR #95 P1 修复：'upload' 源过去完全不校验，任意路径可直接升级；
    这里统一为「必须提供 digest 且必须匹配」，缺失即拒绝升级而非跳过。
    """
    expected = _normalize_digest(expected_sha256)
    if not expected:
        raise UpgradePreflightError(
            '缺少发行包 SHA256，拒绝升级（离线包请确认上传时已生成 .sha256 校验文件）')
    if not re.fullmatch(r'[0-9a-f]{64}', expected):
        raise UpgradePreflightError('SHA256 格式非法（应为 64 位十六进制）')
    actual = sha256_file(package_path)
    if actual != expected:
        raise UpgradePreflightError(
            f'完整性校验失败：SHA256 不匹配（期望 {expected[:16]}…，'
            f'实际 {actual[:16]}…），升级已中止')
    return actual


def backup_result_ok(backup_result):
    """判定 ``data_manager.backup_data()`` 的返回是否可作为升级前备份。

    ``backup_data()`` 的契约是 ``success`` + ``errors``（没有 ``ok`` 字段）。
    旧实现用 ``backup_result.get('ok', True)`` 判定，缺失时默认通过，导致备份
    失败（success=False / errors 非空）仍继续升级。这里改为 fail closed：
    只有 success 为真且 errors 为空才算成功；任何异常结构一律拒绝。
    返回 ``(ok, reason)``，reason 在失败时给出可直接展示的原因。
    """
    if not isinstance(backup_result, dict):
        return False, '备份未返回有效结果'
    errors = backup_result.get('errors') or []
    if isinstance(errors, str):
        errors = [errors]
    else:
        try:
            errors = list(errors)
        except TypeError:
            errors = [str(errors)]
    if errors:
        return False, '；'.join(str(e) for e in errors)
    if not backup_result.get('success', False):
        return False, str(backup_result.get('error') or '备份返回 success=False')
    return True, ''


def _part_resume_offset(part_path, url):
    """返回 .part 可续传字节数；不存在或对应其它 URL 时清理并返回 0。"""
    meta = part_path + '.url'
    try:
        if os.path.exists(part_path):
            with open(meta, 'r', encoding='utf-8') as f:
                if f.read().strip() == url:
                    return os.path.getsize(part_path)
    except OSError:
        pass
    _cleanup_part(part_path)
    return 0


def _cleanup_part(part_path):
    """清理未完成的 .part 与来源标记。"""
    for p in (part_path, part_path + '.url'):
        try:
            os.remove(p)
        except OSError:
            pass


def download_package(url, dest_path, expected_sha256=None):
    """分块下载（Range 断点续传 + 重试）+ 可选 SHA256 校验。返回 sha256 hex。

    连接异常时保留 ``<dest>.part``，下一轮从已下载字节处发 Range 请求续传；
    服务器不支持 Range（忽略请求返回 200）或 .part 对应其它 URL 时自动从头下载。
    重试耗尽清理 .part，并把失败原因写入 ``update_progress.json``（终态 failed），
    避免页面停在半截进度且无错误提示。
    """
    dest_path = str(dest_path)
    part_path = dest_path + '.part'
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    user_agent = {'User-Agent': version_checker._USER_AGENT}

    last_error = None
    total_size = 0
    offset = _part_resume_offset(part_path, url)

    for attempt in range(DOWNLOAD_MAX_RETRIES + 1):
        try:
            headers = dict(user_agent)
            if offset:
                headers['Range'] = f'bytes={offset}-'
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                code = getattr(resp, 'status', 200)
                if offset and code != 206:
                    # 服务器忽略 Range，必须从头下载
                    offset = 0
                size_hdr = resp.headers.get('Content-Length')
                try:
                    body_size = int(size_hdr) if size_hdr else 0
                except (TypeError, ValueError):
                    body_size = 0
                total_size = offset + body_size if code == 206 else body_size
                with open(part_path, 'ab' if offset else 'wb') as f:
                    if not offset:
                        with open(part_path + '.url', 'w', encoding='utf-8') as m:
                            m.write(url)
                    downloaded = offset
                    _write_progress(phase='downloading', url=url,
                                    total_bytes=total_size,
                                    downloaded_bytes=downloaded,
                                    attempt=attempt + 1, error=None)
                    while True:
                        chunk = resp.read(DOWNLOAD_CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        f.flush()  # 中断时落盘字节与 .part 实际大小一致，保证续传不错位
                        downloaded += len(chunk)
                        _write_progress(phase='downloading', url=url,
                                        total_bytes=total_size,
                                        downloaded_bytes=downloaded,
                                        attempt=attempt + 1, error=None)
            part_size = os.path.getsize(part_path)
            if total_size and part_size != total_size:
                raise OSError(f'下载不完整（{part_size}/{total_size} 字节）')
            os.replace(part_path, dest_path)
            _cleanup_part(part_path)
            break
        except urllib.error.HTTPError as e:
            last_error = e
            if e.code == 416 and offset:
                # .part 已被服务端视为完整，保守起见清理后从头重下
                _cleanup_part(part_path)
                offset = 0
            part_bytes = os.path.getsize(part_path) if os.path.exists(part_path) else 0
            _write_progress(phase='downloading', url=url,
                            total_bytes=total_size, downloaded_bytes=part_bytes,
                            attempt=attempt + 1, error=f'HTTP {e.code}: {str(e)[:160]}')
        except Exception as e:  # noqa: BLE001
            last_error = e
            part_bytes = os.path.getsize(part_path) if os.path.exists(part_path) else 0
            _write_progress(phase='downloading', url=url,
                            total_bytes=total_size, downloaded_bytes=part_bytes,
                            attempt=attempt + 1,
                            error=f'{type(e).__name__}: {str(e)[:160]}')
        if attempt < DOWNLOAD_MAX_RETRIES:
            delay = min(DOWNLOAD_RETRY_SLEEP * (2 ** attempt), 10)
            part_bytes = os.path.getsize(part_path) if os.path.exists(part_path) else 0
            _write_progress(phase='downloading', url=url,
                            total_bytes=total_size, downloaded_bytes=part_bytes,
                            attempt=attempt + 1,
                            error=f'{type(last_error).__name__}: {str(last_error)[:160]}；'
                                  f'{delay}s 后重试（第 {attempt + 2}/{DOWNLOAD_MAX_RETRIES + 1} 次）')
            time.sleep(delay)
            offset = _part_resume_offset(part_path, url)
    else:
        _cleanup_part(part_path)
        err = (f'下载发行包失败（已重试 {DOWNLOAD_MAX_RETRIES} 次）：'
               f'{type(last_error).__name__}: {str(last_error)[:200]}')
        _write_progress(phase='failed', url=url, total_bytes=total_size,
                        downloaded_bytes=0, error=err)
        raise UpgradePreflightError(err) from last_error

    digest = sha256_file(dest_path)
    if expected_sha256:
        expected = _normalize_digest(expected_sha256)
        if digest != expected:
            try:
                os.remove(dest_path)
            except OSError:
                pass
            msg = (f'完整性校验失败：SHA256 不匹配（期望 {expected[:16]}…，'
                   f'实际 {digest[:16]}…），升级已中止')
            _write_progress(phase='failed', url=url,
                            total_bytes=total_size, downloaded_bytes=0, error=msg)
            raise UpgradePreflightError(msg)
    return digest


def resolve_upload_package(package_path=None):
    """离线上传包的路径与 digest 解析（P1 修复）。

    规则：
    1. 未指定路径：取 UPLOADS_DIR 下最新 .zip/.tar.gz/.tgz；
    2. 指定路径：realpath 必须落在 UPLOADS_DIR 内（拒绝 ../ 逃逸、绝对路径
       指向别处、符号链接指向别处）；
    3. digest 从同名 ``<file>.sha256`` 旁路文件读取（上传接口写入）；缺失拒绝。

    返回 ``(path, digest)``；失败抛 UpgradePreflightError。
    """
    try:
        uploads_root = UPLOADS_DIR.resolve(strict=False)
    except OSError as e:  # noqa: BLE001
        raise UpgradePreflightError(f'上传目录解析失败：{e}') from e

    if package_path:
        raw = str(package_path).replace('\\', '/')
        # routes 只传文件名：纯文件名拼 UPLOADS_DIR；含路径分隔符或绝对路径
        # 则按原路径 realpath 后在下方 commonpath 校验越界（拒绝任意外部路径）。
        if '/' in raw or os.path.isabs(raw):
            candidate = os.path.realpath(raw)
        else:
            candidate = os.path.realpath(str(uploads_root / raw))
        try:
            inside = os.path.commonpath([str(uploads_root), candidate]) == str(uploads_root)
        except ValueError:
            inside = False
        if not inside:
            raise UpgradePreflightError(
                '离线发行包路径必须位于上传目录内（拒绝越界路径）')
        if not os.path.isfile(candidate):
            raise UpgradePreflightError('指定的离线发行包不存在')
        pkg = candidate
    else:
        try:
            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            files = [os.path.join(str(UPLOADS_DIR), n)
                     for n in os.listdir(str(UPLOADS_DIR))
                     if n.lower().endswith(('.zip', '.tar.gz', '.tgz'))
                     and os.path.isfile(os.path.join(str(UPLOADS_DIR), n))]
            if not files:
                return None, None
            pkg = os.path.realpath(max(files, key=os.path.getmtime))
        except OSError:
            return None, None

    # 同名 .sha256 旁路文件（上传接口写入）；缺失即拒绝，不再"跳过校验"
    sidecar = pkg + '.sha256'
    try:
        with open(sidecar, 'r', encoding='utf-8') as f:
            digest = f.read().strip()
    except OSError as e:
        raise UpgradePreflightError(
            f'离线发行包缺少 SHA256 校验文件（{os.path.basename(sidecar)}），拒绝升级：{e}') from e
    if not _normalize_digest(digest):
        raise UpgradePreflightError('离线发行包 SHA256 校验文件为空，拒绝升级')
    return pkg, digest


# ── 主进程命令（worker 复用同一解释器/exe）─────────────────


def worker_command(extra_args):
    """构造升级工作进程命令行。"""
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
        kwargs['creationflags'] = (subprocess.DETACHED_PROCESS |
                                   subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs['start_new_session'] = True
    return subprocess.Popen(cmd, **kwargs)


# ── 延迟退出（P1 修复：优雅退出 + 可配置交接）─────────────


def request_deferred_exit():
    """延迟让位退出。由 start_upgrade 在 worker 派生成功后调用。

    - signal（POSIX 默认）：发 SIGTERM 给自己 → app.py 的 _request_shutdown
      （先停采集器、杀子进程，再 _hard_exit）；
    - hook（Windows 默认）：直接调用 app.py 注册的 shutdown hook。Windows 上
      ``os.kill(pid, SIGTERM)`` 是 TerminateProcess，不可捕获，会在采集器/JVM
      子进程清理前强杀；hook 模式避免这个回归（未注册则降级 signal）；
    - immediate：保留旧行为 os._exit(0)（应急/兼容用）。
    """
    global _exit_timer
    delay = exit_delay()
    mode = exit_mode()
    if mode == EXIT_MODE_HOOK and _shutdown_hook is None:
        mode = EXIT_MODE_SIGNAL  # 未注册 hook 时优雅降级

    def _do_exit():
        try:
            if mode == EXIT_MODE_HOOK:
                _shutdown_hook()
            elif mode == EXIT_MODE_IMMEDIATE:
                os._exit(0)
            else:
                os.kill(os.getpid(), signal.SIGTERM)
        except Exception:  # noqa: BLE001
            # 任何优雅路径失败都要保证进程最终让位，否则 worker 永远等不到
            try:
                os._exit(0)
            except Exception:
                pass

    _exit_timer = threading.Timer(delay, _do_exit)
    _exit_timer.daemon = True
    _exit_timer.start()
    return mode, delay


def cancel_deferred_exit():
    """升级派生 worker 后若主进程仍需继续（如测试/回滚），取消延迟退出。"""
    global _exit_timer
    if _exit_timer is not None:
        try:
            _exit_timer.cancel()
        except Exception:  # noqa: BLE001
            pass
        _exit_timer = None


# ── 编排入口 ───────────────────────────────────────────────


def start_upgrade(target_tag=None, channel=version_checker.CHANNEL_RELEASE,
                  source='github', package_path=None, operator=None,
                  deferred_exit=True):
    """启动一次升级（同步完成预检/下载/备份，异步执行替换）。

    ``deferred_exit=False`` 供测试与嵌入式调用：派生 worker 后不让主进程退出。

    返回::

        {'upgrade_id', 'from_version', 'to_version', 'source', 'package',
         'worker_pid', 'backup_name', 'sha256', 'exit_mode'}

    异常：``UpgradeBusyError``（并发）、``UpgradePreflightError``（预检/
    下载/校验/备份失败）。调用方（routes）负责转 HTTP 状态码。
    """
    from modules.config.version import __version__ as current_version
    from modules.web.data_manager import backup_data

    # Docker 里程序代码在镜像层，替换的是容器可写层，重建容器即回滚；
    # 而且 PID 1 是 web_ui.py，换代码必须退出容器。必须在加锁前拒绝，
    # 否则前端隐藏按钮后仍可能被直接 POST 调用。
    if is_docker():
        raise UpgradePreflightError(
            'Docker 容器不支持在线升级：程序代码在镜像层，替换后可写层会在'
            '容器重建时回滚。请按「Docker 容器升级」指引拉取新镜像并用原有数据卷重建容器。')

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
        _write_progress(phase='verifying', upgrade_id=upgrade_id,
                        from_version=current_version)
        if source == 'upload':
            # P1 修复：路径限定 UPLOADS_DIR + 强制 .sha256 校验
            pkg, expected_digest = resolve_upload_package(package_path)
            if not pkg:
                raise UpgradePreflightError(
                    '未找到离线上传的发行包：请先 POST /api/update/upload 上传官方包')
            package_name = os.path.basename(pkg)
            to_version = target_tag or _guess_version_from_filename(package_name)
            digest = verify_package(pkg, expected_digest)
        else:
            status = version_checker.check_for_updates(channel=channel, force=True)
            latest = status.get('latest')
            if not latest:
                raise UpgradePreflightError(
                    '未找到可用的新版本（GitHub Releases 不可达或无发行版）：'
                    f"{status.get('error') or '无匹配 release'}")
            if target_tag and target_tag != latest.get('tag_name'):
                raise UpgradePreflightError(
                    f'目标版本 {target_tag} 不在当前渠道（{channel}）的最新版中')
            asset = select_asset(latest)
            if not asset:
                raise UpgradePreflightError(
                    f'版本 {latest["tag_name"]} 没有可下载的发行包 asset')
            # 强制 sha256：GitHub Releases 现已为 asset 提供 digest；缺失时
            # 拒绝在线升级并引导离线上传（上传接口会生成 .sha256），不再静默跳过。
            asset_digest = _normalize_digest(asset.get('digest'))
            if not asset_digest:
                raise UpgradePreflightError(
                    f'版本 {latest["tag_name"]} 的发行包未提供 SHA256 digest，'
                    f'拒绝无校验升级；请下载官方包后走离线上传升级')
            package_name = asset['name']
            to_version = latest['tag_name']
            dest = str(DOWNLOADS_DIR / package_name)
            DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
            try:
                digest = download_package(asset['download_url'], dest,
                                          expected_sha256=asset_digest)
            except UpgradePreflightError:
                raise
            except Exception as e:  # noqa: BLE001
                raise UpgradePreflightError(f'下载发行包失败：{e}') from e
            pkg = dest

        # 4. 一致性备份（强制；失败即中止）—— #97 已修复 backup_data 对新装
        #    环境可选监控库缺失的误判；这里必须读 success/errors，
        #    backup_data 没有 ok 字段，用 ok 判定会把失败静默放行。
        _write_progress(phase='backing_up', upgrade_id=upgrade_id,
                        from_version=current_version, to_version=to_version)
        backup_name = f'pre_upgrade_{upgrade_id}'
        try:
            backup_result = backup_data(backup_name=backup_name)
        except Exception as e:  # noqa: BLE001
            raise UpgradePreflightError(
                f'升级前一致性备份失败，升级中止：{e}') from e
        bk_ok, bk_reason = backup_result_ok(backup_result)
        if not bk_ok:
            raise UpgradePreflightError(
                f'升级前一致性备份未成功：{bk_reason}')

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
            '--expected-sha256', _normalize_digest(digest) or '',
            '--port', str(paths.service_port()),
        ]
        if restart_mode() == RESTART_EXTERNAL:
            args.append('--external-restart')
        proc = _spawn_worker(args)
        spawned = True

        # 6. 主进程优雅让位（响应已返回；worker 等本进程消失后才替换程序文件）
        exit_info = None
        if deferred_exit:
            exit_mode, exit_delay_s = request_deferred_exit()
            exit_mode_label = f'{exit_mode}@{exit_delay_s:g}s'
        else:
            exit_mode, exit_mode_label = 'none', 'none'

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
            'exit_mode': exit_mode_label,
            'restart_handoff': restart_mode(),
        }
    except Exception:
        # worker 派生成功前的任何失败：释放锁，避免卡死后续升级
        if not spawned:
            release_lock()
        raise


def _guess_version_from_filename(name):
    """离线包文件名兜底猜版本：DBCheck-v26.12.13.0.zip → v26.12.13.0。"""
    m = re.search(r'v?\d+(?:\.\d+){1,3}', name or '')
    return ('v' + m.group(0).lstrip('v')) if m else 'unknown'
