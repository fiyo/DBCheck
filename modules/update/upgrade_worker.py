# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""独立升级工作进程（``--upgrade-worker`` / ``--upgrade-switch`` 分发入口）。

为什么需要独立进程：升级要**替换正在运行的程序文件**（Windows 下运行中的
exe/dll 被占用无法覆盖），主进程先退出；worker 接管「解压 → 重启 → 健康检查
→ 失败回滚」。冻结包（PyInstaller one-folder）下 worker 自身也占着
``_internal/*.dll``，因此不能由它直接覆盖安装目录——本模块把新版本先解压到
``<安装目录>/.update_new_<id>/``，再由**该目录里的新 exe** 以
``--upgrade-switch`` 模式完成目录交换（此时旧 exe/worker 均已退出，旧
_internal 不再被占用），由新版本自身的代码执行健康检查、回滚与结果落库。

两种执行路径
------------
- 源码运行（``python web_ui.py``）：worker 直接解压到 PROJECT_ROOT，重启
  ``python web_ui.py``；无 DLL 占用问题；
- 冻结包（``dbcheck.exe``）：worker 只 stage，随即派生 staged exe 的
  ``--upgrade-switch`` 进程并退出；切换进程用新版本的运行时完成交换。

安全红线
--------
- tar/zip 解压目录穿越防护**不依赖 Python 版本**：逐成员校验路径（拒绝绝对
  路径、盘符、``..``、symlink/hardlink、非普通文件）；不用 ``filter='data'``；
- 解压前强制校验 SHA256；
- 健康检查校验首页版本标识与 ``to_version`` 一致，避免旧进程仍在监听时假成功；
- external 模式要求外部管理器先停服（端口空闲才交换），否则直接失败而非
  在旧进程占用文件时强行覆盖；
- DATA_DIR 全程不删除/不重置；#97 的幂等迁移由新版本启动时完成。
"""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

from modules.core import paths
from modules.update import store, upgrader

LOG_FILE = paths.DATA_DIR / 'logs' / 'upgrade.log'
HEALTH_TIMEOUT_S = 90
HEALTH_INTERVAL_S = 3
PARENT_EXIT_TIMEOUT_S = 180
PORT_FREE_TIMEOUT_S = 60
ROLLBACK_HEALTH_TIMEOUT_S = 60

# 解压安全上限：成员数 / 单文件解压后大小 / 累计大小（防 zip bomb）
MAX_MEMBERS = 20000
MAX_MEMBER_BYTES = 512 * 1024 * 1024      # 单文件 512MB
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024  # 总解压 2GB
MAX_PATH_LEN = 4096

# 安装根顶层这些条目不是程序文件，交换/回滚时必须保留（尤其 data/ 用户数据）
RESERVED_TOP = frozenset({
    'data', '.git', '__pycache__', '.pytest_cache', 'node_modules',
    '.dbcheck.lock',
})


def _log(msg):
    line = '[upgrade-worker %s] %s' % (time.strftime('%H:%M:%S'), msg)
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(str(LOG_FILE), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError:
        pass


def _finish(history_id, status, message, phase=None):
    """统一收尾：升级历史 + 进度终态 + 释放并发锁。"""
    try:
        store.record_result(history_id, status, message)
    except Exception as e:  # noqa: BLE001
        _log(f'升级历史写入失败（不影响主流程）: {e}')
    try:
        upgrader.write_progress(
            phase=phase or ('success' if status == store.STATUS_SUCCESS
                            else 'failed' if status == store.STATUS_FAILED
                            else 'rolled_back'),
            upgrade_id=history_id, message=(message or '')[:300],
            status=status, ts=time.time())
    except Exception:  # noqa: BLE001
        pass
    upgrader.release_lock()


# ── 解压安全校验（不依赖 Python 版本）─────────────────────


def _safe_member_path(root, member_name):
    """校验成员相对路径并返回绝对目标路径；非法抛 ValueError。"""
    name = str(member_name or '')
    if not name or len(name) > MAX_PATH_LEN:
        raise ValueError(f'发行包内含非法路径（空或过长）：{name[:120]}')
    normalized = name.replace('\\', '/')
    if normalized.startswith('/') or normalized.startswith('//'):
        raise ValueError(f'发行包内含绝对路径，拒绝解压：{name[:120]}')
    if _has_drive(normalized):
        raise ValueError(f'发行包内含盘符绝对路径，拒绝解压：{name[:120]}')
    parts = [p for p in normalized.split('/') if p not in ('', '.')]
    if any(p == '..' for p in parts):
        raise ValueError(f'发行包内含 .. 逃逸路径，拒绝解压：{name[:120]}')
    root_real = os.path.realpath(root)
    target = os.path.realpath(os.path.join(root_real, *parts))
    try:
        inside = os.path.commonpath([root_real, target]) == root_real
    except ValueError:
        inside = False
    if not inside:
        raise ValueError(f'发行包成员解压后越界，拒绝解压：{name[:120]}')
    return target


def _has_drive(path):
    """Windows 盘符路径判断（如 'C:/x'），跨平台生效。"""
    return len(path) >= 2 and path[1] == ':' and path[0].isalpha()


def _validate_zip(zf, root):
    infos = zf.infolist()
    if len(infos) > MAX_MEMBERS:
        raise ValueError(f'发行包成员数超限（{len(infos)} > {MAX_MEMBERS}）')
    total = 0
    for info in infos:
        _safe_member_path(root, info.filename)
        mode = (info.external_attr >> 16) & 0xFFFF
        if mode & 0o170000 == 0o120000:  # S_IFLNK
            raise ValueError(f'发行包含符号链接，拒绝解压：{info.filename[:120]}')
        if info.file_size > MAX_MEMBER_BYTES:
            raise ValueError(f'发行包单文件过大：{info.filename[:120]}')
        total += info.file_size
    if total > MAX_TOTAL_BYTES:
        raise ValueError(f'发行包解压总大小超限（{total} > {MAX_TOTAL_BYTES}）')
    return infos


def _validate_tar_members(tf, root):
    members = tf.getmembers()
    if len(members) > MAX_MEMBERS:
        raise ValueError(f'发行包成员数超限（{len(members)} > {MAX_MEMBERS}）')
    total = 0
    for m in members:
        _safe_member_path(root, m.name)
        if m.issym() or m.islnk():
            raise ValueError(f'发行包含链接成员，拒绝解压：{m.name[:120]}')
        if not (m.isfile() or m.isdir()):
            raise ValueError(f'发行包含非普通文件成员（设备/FIFO），拒绝解压：{m.name[:120]}')
        if m.size > MAX_MEMBER_BYTES:
            raise ValueError(f'发行包单文件过大：{m.name[:120]}')
        total += m.size
    if total > MAX_TOTAL_BYTES:
        raise ValueError(f'发行包解压总大小超限（{total} > {MAX_TOTAL_BYTES}）')
    return members


def _common_top_dir(names):
    """若全部成员同处一个顶层目录（官方 release 布局），返回该目录名。

    必须所有成员都含 '/' 且首段唯一；扁平包（如手工整理过的目录）返回 None，
    避免把单个根文件误当成前缀剥掉。
    """
    cleaned = [str(n or '').replace('\\', '/').strip('/') for n in names]
    cleaned = [n for n in cleaned if n and n != '.']
    if not cleaned or not all('/' in n for n in cleaned):
        return None
    firsts = {n.split('/')[0] for n in cleaned}
    if len(firsts) != 1:
        return None
    cand = firsts.pop()
    return cand if cand not in ('.', '..') else None


def _strip_prefix(name, prefix):
    normalized = str(name or '').replace('\\', '/')
    if not prefix:
        return normalized
    if normalized == prefix:
        return ''
    if normalized.startswith(prefix + '/'):
        return normalized[len(prefix) + 1:]
    return normalized


def _protected_member(root, relative, data_dir=None):
    """成员若指向保留目录或真实数据目录，返回拒绝原因；否则 None。

    双保险：
    1. 顶层名命中 RESERVED_TOP（含 data）——拦截误打包的用户数据目录；
    2. 解压目标 realpath 落在真实 DATA_DIR 内——即使数据目录被改名/移到别处，
       也不会被发行包里的文件覆盖（fail closed，整个包拒绝解压）。
    """
    normalized = str(relative or '').replace('\\', '/').strip('/')
    while normalized.startswith('./'):
        normalized = normalized[2:]
    first = normalized.split('/', 1)[0] if normalized else ''
    if first in RESERVED_TOP or first.startswith(('.update_new_', '.tmp-')):
        return f'保留目录 {first}'
    parts = [p for p in normalized.split('/') if p not in ('', '.')]
    if not parts:
        return None
    target = os.path.realpath(os.path.join(os.path.realpath(root), *parts))
    dd = os.path.realpath(str(data_dir or paths.DATA_DIR))
    try:
        if os.path.commonpath([dd, target]) == dd and target != dd:
            return f'数据目录 {dd}'
    except ValueError:
        pass
    return None


def _write_entry(root, relative, src_handle, is_dir=False, mode=None):
    target = _safe_member_path(root, relative)
    if is_dir:
        os.makedirs(target, exist_ok=True)
        return
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(target, 'wb') as out:
        shutil.copyfileobj(src_handle, out, length=1024 * 256)
    if mode and os.name != 'nt':
        try:
            os.chmod(target, mode & 0o777)
        except OSError:
            pass


def _extract_package(package_path, expected_sha256=None, dest_root=None, data_dir=None):
    """校验 SHA256 + 安全解压到 dest_root（默认安装根），自动剥离单一顶层目录。

    发行包不得包含 data/ 等用户数据目录，也不得落进真实 DATA_DIR；命中即
    拒绝整个包（fail closed），防止不规范打包把用户库覆盖掉。
    """
    if expected_sha256:
        actual = upgrader.verify_package(package_path, expected_sha256)
        _log(f'发行包 SHA256 校验通过：{actual[:16]}…')
    root = str(Path(dest_root or _install_root()).resolve())
    os.makedirs(root, exist_ok=True)
    name = os.path.basename(package_path).lower()
    if name.endswith('.zip'):
        with zipfile.ZipFile(package_path) as zf:
            infos = _validate_zip(zf, root)
            prefix = _common_top_dir([i.filename for i in infos])
            for info in infos:
                relative = _strip_prefix(info.filename, prefix)
                if not relative:
                    continue
                why = _protected_member(root, relative, data_dir)
                if why:
                    raise ValueError(
                        f'发行包含用户数据文件，拒绝解压以防覆盖（{why}）：'
                        f'{info.filename[:120]}')
                if info.is_dir():
                    _write_entry(root, relative, None, is_dir=True)
                else:
                    with zf.open(info) as src:
                        _write_entry(root, relative, src)
    elif name.endswith(('.tar.gz', '.tgz')):
        with tarfile.open(package_path, 'r:gz') as tf:
            members = _validate_tar_members(tf, root)
            prefix = _common_top_dir([m.name for m in members])
            for m in members:
                relative = _strip_prefix(m.name, prefix)
                if not relative:
                    continue
                why = _protected_member(root, relative, data_dir)
                if why:
                    raise ValueError(
                        f'发行包含用户数据文件，拒绝解压以防覆盖（{why}）：'
                        f'{m.name[:120]}')
                if m.isdir():
                    _write_entry(root, relative, None, is_dir=True)
                else:
                    with tf.extractfile(m) as src:
                        _write_entry(root, relative, src, mode=m.mode)
    else:
        raise ValueError(f'不支持的发行包格式：{name}（需 .zip / .tar.gz / .tgz）')
    _log(f'新版本程序文件已解压到 {root}'
         + (f'（已剥离顶层目录 {prefix}）' if prefix else ''))
    return root


# ── 安装根 / 程序文件交换 ──────────────────────────────────


def _install_root():
    """冻结包 = exe 同级安装根；源码 = 项目根。

    注意 frozen 下 ``paths.PROJECT_ROOT`` 是 ``<安装根>/_internal``，不是安装
    根本身；官方 release zip 的 exe/start.bat/_internal 都在安装根。
    """
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(paths.PROJECT_ROOT).resolve()


def _program_entries(root):
    """安装根顶层需要随版本交换的条目。

    排除对象：
    - RESERVED_TOP（含 data/.git 等固定保留名）；
    - 升级运行期目录 .update_new_* / .tmp-*；
    - **真实 DATA_DIR 在安装根内时的顶层目录名**——用户可用 DBCHECK_DATA_DIR
      把数据目录改成任意名字（如 <安装根>/mydata），这类目录绝不能进交换清单，
      否则升级交换/回滚会把用户库当成旧程序文件删除（数据安全红线）。
    """
    protected = set(RESERVED_TOP)
    try:
        root_r = Path(root).resolve()
        data_r = Path(paths.DATA_DIR).resolve()
        # DATA_DIR 直接在安装根下：保护它的顶层名
        if data_r.parent == root_r:
            protected.add(data_r.name)
        # DATA_ROOT 在安装根下（默认 frozen 形态 <root>/data）：DATA_DIR 通常
        # = DATA_ROOT/data；逐层确认 data_r 的首段相对 root 并保护
        try:
            rel = data_r.relative_to(root_r)
            if rel.parts:
                protected.add(rel.parts[0])
        except ValueError:
            pass
    except OSError:
        pass
    entries = []
    try:
        for p in Path(root).iterdir():
            n = p.name
            if n in protected or n.startswith(('.update_new_', '.tmp-')):
                continue
            entries.append(n)
    except OSError:
        pass
    return sorted(entries)


def _remove_path(path):
    p = Path(path)
    try:
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
        elif p.exists() or p.is_symlink():
            p.unlink()
    except OSError:
        pass


def _copy_entry(src, dest):
    if src.is_dir():
        shutil.copytree(str(src), str(dest), dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache'))
    else:
        shutil.copy2(str(src), str(dest))


def _backup_program_files(tag, install_root=None):
    """备份安装根的程序条目到 DATA_DIR/update_staging/（data/ 不动）。"""
    root = Path(install_root or _install_root())
    dest = upgrader.STAGING_DIR / f'program_backup_{tag}'
    if dest.exists():
        shutil.rmtree(str(dest), ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    entries = _program_entries(root)
    for n in entries:
        src = root / n
        if src.exists():
            _copy_entry(src, dest / n)
    with open(str(dest / 'program_manifest.json'), 'w', encoding='utf-8') as f:
        json.dump({'entries': entries, 'created_at': time.time()}, f)
    _log(f'程序文件已备份到 {dest}（{len(entries)} 个顶层条目）')
    return str(dest)


def _copy_program_entries(stage_root, install_root):
    """把 staged 新版本条目同步到安装根（先删旧版独有条目，staging 保留供回滚）。"""
    stage_entries = set(_program_entries(stage_root))
    for n in _program_entries(install_root):
        if n not in stage_entries:
            _remove_path(Path(install_root) / n)
    for n in _program_entries(stage_root):
        _copy_entry(Path(stage_root) / n, Path(install_root) / n)
    _log(f'新版本条目已同步到安装根 {install_root}')


def _restore_program_files(backup_dir, install_root):
    """精确回滚：删除新版本新增条目 + 恢复备份中的全部旧条目。

    旧实现只做 ``copytree(dirs_exist_ok=True)``，新版本新增的模块/文件会残留，
    形成「半新半旧」的混装状态；这里用备份时的顶层清单做集合差，保证还原到
    升级前的程序文件集合。data/ 等保留条目从不触碰。
    """
    root = Path(install_root)
    manifest_path = Path(backup_dir) / 'program_manifest.json'
    entries = None
    if manifest_path.exists():
        try:
            with open(str(manifest_path), 'r', encoding='utf-8') as f:
                entries = set(json.load(f).get('entries') or [])
        except (OSError, ValueError):
            entries = None
    if entries is None:
        # 兼容旧版无清单备份：只覆盖，不删除（优于完全无法回滚）
        shutil.copytree(str(backup_dir), str(root), dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('program_manifest.json'))
        _log(f'旧格式备份已覆盖回滚（无清单，可能残留新文件）: {backup_dir}')
        return
    for n in _program_entries(root):
        if n not in entries:
            _remove_path(root / n)
    for n in entries:
        src = Path(backup_dir) / n
        if src.exists():
            _remove_path(root / n)
            _copy_entry(src, root / n)
    _log(f'已精确回滚程序文件到升级前状态（{len(entries)} 个条目）')


def _cleanup_stale_stages(install_root, current_id=None):
    """清理超过 24h 的旧 staging 目录，避免每次升级残留数百 MB。"""
    now = time.time()
    for p in Path(install_root).glob('.update_new_*'):
        if current_id and p.name.endswith(current_id):
            continue
        try:
            if now - p.stat().st_mtime > 86400:
                shutil.rmtree(str(p), ignore_errors=True)
        except OSError:
            pass


# ── 进程 / 端口 / 健康检查 ─────────────────────────────────


def _wait_parent_exit(parent_pid, timeout_s=PARENT_EXIT_TIMEOUT_S):
    """等指定 PID 退出。返回 True=已退出，False=超时（继续执行并告警）。"""
    if not parent_pid:
        return True
    try:
        import psutil
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if not psutil.pid_exists(int(parent_pid)):
                _log(f'进程 PID {parent_pid} 已退出')
                return True
            time.sleep(2)
        _log(f'等待进程 {parent_pid} 退出超时（{timeout_s}s）')
        return False
    except ImportError:
        _log('psutil 不可用，退化为固定等待 15s')
        time.sleep(15)
        return True
    except (TypeError, ValueError):
        return True


def _port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(('127.0.0.1', int(port))) == 0


def _wait_port_free(port, timeout_s=PORT_FREE_TIMEOUT_S):
    """等端口释放。external 模式必须确认外部管理器已真正停服再交换文件。"""
    deadline = time.time() + max(0, timeout_s)
    while time.time() < deadline:
        if not _port_in_use(port):
            return True
        time.sleep(2)
    return not _port_in_use(port)


def _normalize_version(value):
    return str(value or '').strip().lstrip('vV').strip()


def _health_check(port, expected_version=None, timeout_s=HEALTH_TIMEOUT_S,
                  interval_s=HEALTH_INTERVAL_S):
    """轮询首页直到 HTTP 正常且（指定时）版本号匹配。

    返回 ``(ok, reason)``。只看 `<500` 会把仍监听的旧进程误判为新版本成功；
    首页 ``id="version-badge"`` 渲染了真实版本号，用它做身份校验。
    """
    import urllib.error
    import urllib.request
    url = f'http://127.0.0.1:{port}/'
    deadline = time.time() + timeout_s
    last_reason = '无响应'
    while time.time() < deadline:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'RaccoonX-Healthcheck'})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status >= 500:
                    last_reason = f'HTTP {resp.status}'
                else:
                    body = resp.read(1024 * 512).decode('utf-8', 'ignore')
                    if not expected_version:
                        return True, ''
                    m = re.search(
                        r'id=["\'](?:version-badge|about-version)["\'][^>]*>'
                        r'\s*([^<]+?)\s*<', body)
                    observed = _normalize_version(m.group(1)) if m else ''
                    want = _normalize_version(expected_version)
                    if observed and observed == want:
                        return True, ''
                    last_reason = (f'版本不符（期望 {want or "?"}，实际 '
                                   f'{observed or "未返回版本标识"}）')
        except urllib.error.HTTPError as e:
            if e.code < 500:
                if not expected_version:
                    return True, ''
                last_reason = 'HTTP 错误页，无版本标识'
            else:
                last_reason = f'HTTP {e.code}'
        except Exception:  # noqa: BLE001
            pass
        time.sleep(interval_s)
    return False, last_reason


def _app_command(install_root=None):
    """新版本启动命令（与 upgrader.worker_command 同规则）。"""
    root = Path(install_root or _install_root())
    if getattr(sys, 'frozen', False):
        exe = root / ('dbcheck.exe' if os.name == 'nt' else 'dbcheck')
        return [str(exe if exe.exists() else sys.executable)]
    return [sys.executable, str(root / 'web_ui.py')]


def _spawn_app(install_root=None):
    kwargs = {'cwd': str(install_root or _install_root())}
    if os.name == 'nt':
        kwargs['creationflags'] = (subprocess.DETACHED_PROCESS |
                                   subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs['start_new_session'] = True
    return subprocess.Popen(_app_command(install_root), **kwargs)


def _spawn_detached(cmd, env=None):
    kwargs = {'cwd': str(_install_root())}
    if os.name == 'nt':
        kwargs['creationflags'] = (subprocess.DETACHED_PROCESS |
                                   subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs['start_new_session'] = True
    if env is not None:
        kwargs['env'] = env
    return subprocess.Popen(cmd, **kwargs)


def _stop_process(proc, timeout_s=20):
    """终止本进程拉起的新版本：terminate → wait → kill（避免占用文件回滚失败）。"""
    if proc is None:
        return
    try:
        proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=timeout_s)
        return
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except Exception:  # noqa: BLE001
        pass


def _write_monitor_heartbeats():
    """升级窗口开始前：为全部实例写 MONITOR 心跳（用户确认口径）。"""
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


# ── 参数 ───────────────────────────────────────────────────


def _base_parser():
    p = argparse.ArgumentParser(prog='--upgrade-worker')
    p.add_argument('--package', required=True, help='发行包路径（zip/tar.gz）')
    p.add_argument('--from-version', default='')
    p.add_argument('--to-version', default='')
    p.add_argument('--history-id', default='')
    p.add_argument('--operator', default='system')
    p.add_argument('--parent-pid', type=int, default=0)
    p.add_argument('--backup-name', default='')
    p.add_argument('--expected-sha256', default='')
    p.add_argument('--external-restart', action='store_true',
                   help='由 systemd/Windows 服务等外部管理器拉起新版本，worker 不自行 spawn')
    p.add_argument('--port', type=int, default=paths.service_port(),
                   help='健康检查端口（与 app 共用 paths.service_port 单一来源）')
    return p


def _switch_cmd(args, stage_root, install_root, worker_pid):
    """构造 staged exe 的切换命令（把升级上下文完整交给新版本运行时）。"""
    cmd = [
        sys.executable if not getattr(sys, 'frozen', False)
        else str(Path(stage_root) / ('dbcheck.exe' if os.name == 'nt' else 'dbcheck')),
        '--upgrade-switch',
        '--package', str(args.package),
        '--from-version', args.from_version,
        '--to-version', args.to_version,
        '--history-id', args.history_id,
        '--operator', args.operator,
        '--parent-pid', str(args.parent_pid),
        '--backup-name', args.backup_name,
        '--expected-sha256', args.expected_sha256,
        '--port', str(args.port),
        '--stage-root', str(stage_root),
        '--install-root', str(install_root),
        '--worker-pid', str(worker_pid),
    ]
    if args.external_restart:
        cmd.append('--external-restart')
    if not getattr(sys, 'frozen', False):
        # 源码模式走直接解压，不产生 switch；此分支仅供测试构造
        cmd.insert(1, str(Path(paths.PROJECT_ROOT) / 'web_ui.py'))
    return cmd


def main(argv=None):
    """worker 模式：预检 → stage（冻结）或直接替换（源码）→ 交接。"""
    args = _base_parser().parse_args(argv)
    _log(f'升级开始：{args.from_version} → {args.to_version}'
         f'（操作人 {args.operator}，包 {os.path.basename(args.package)}'
         f'{"，外部重启交接" if args.external_restart else ""}）')

    if not os.path.exists(args.package):
        _finish(args.history_id, store.STATUS_FAILED,
                f'发行包不存在：{args.package}')
        return 1
    if args.expected_sha256:
        try:
            upgrader.verify_package(args.package, args.expected_sha256)
        except Exception as e:  # noqa: BLE001
            _finish(args.history_id, store.STATUS_FAILED,
                    f'发行包 SHA256 校验失败，升级中止：{e}')
            return 1

    install_root = _install_root()
    _cleanup_stale_stages(install_root, args.history_id)

    # 冻结包：先 stage 到安装根旁的新目录，再交给 staged exe 交换
    if getattr(sys, 'frozen', False):
        stage_root = Path(install_root) / f'.update_new_{args.history_id}'
        try:
            _write_monitor_heartbeats()
            upgrader.write_progress(phase='extracting', upgrade_id=args.history_id,
                                    from_version=args.from_version,
                                    to_version=args.to_version)
            _extract_package(args.package, args.expected_sha256, stage_root)
            switch_exe = Path(stage_root) / (
                'dbcheck.exe' if os.name == 'nt' else 'dbcheck')
            if not switch_exe.exists():
                raise RuntimeError(f'发行包缺少可执行文件：{switch_exe.name}')
            env = os.environ.copy()
            env['DBCHECK_DATA_DIR'] = str(paths.DATA_DIR)
            _spawn_detached(_switch_cmd(args, stage_root, install_root,
                                        os.getpid()), env=env)
        except Exception as e:  # noqa: BLE001
            shutil.rmtree(str(stage_root), ignore_errors=True)
            _finish(args.history_id, store.STATUS_FAILED, f'升级包暂存失败：{e}')
            _log(f'升级包暂存失败：{e}')
            return 1
        upgrader.write_progress(phase='switching', upgrade_id=args.history_id,
                                from_version=args.from_version,
                                to_version=args.to_version)
        _log(f'新版本已暂存 {stage_root}，切换进程接管（本 worker 即将退出）')
        # 并发锁由切换进程收尾释放，此处不 release
        return 0

    # 源码模式：直接替换 PROJECT_ROOT（无运行中 DLL 占用）
    _wait_parent_exit(args.parent_pid)
    _write_monitor_heartbeats()
    if not _wait_port_free(args.port, PORT_FREE_TIMEOUT_S):
        _finish(args.history_id, store.STATUS_FAILED,
                f'端口 {args.port} 仍被占用，拒绝替换程序文件（请确认旧实例已停止）')
        return 1
    try:
        backup_dir = _backup_program_files(args.history_id or
                                           time.strftime('%Y%m%d%H%M%S'),
                                           install_root)
    except Exception as e:  # noqa: BLE001
        _finish(args.history_id, store.STATUS_FAILED, f'程序文件备份失败：{e}')
        return 1

    app_proc = None
    try:
        upgrader.write_progress(phase='extracting', upgrade_id=args.history_id,
                                from_version=args.from_version,
                                to_version=args.to_version)
        _extract_package(args.package, args.expected_sha256, install_root)
        upgrader.write_progress(phase='switching', upgrade_id=args.history_id,
                                from_version=args.from_version,
                                to_version=args.to_version)
        if not args.external_restart:
            _log('新版本文件就绪，启动新版本服务...')
            upgrader.write_progress(phase='starting', upgrade_id=args.history_id,
                                    from_version=args.from_version,
                                    to_version=args.to_version)
            app_proc = _spawn_app(install_root)
        else:
            _log('新版本文件就绪，等待外部进程管理器拉起新版本...')
            upgrader.write_progress(phase='starting', upgrade_id=args.history_id,
                                    from_version=args.from_version,
                                    to_version=args.to_version)
        upgrader.write_progress(phase='health_checking', upgrade_id=args.history_id,
                                from_version=args.from_version,
                                to_version=args.to_version)
        ok, reason = _health_check(args.port, args.to_version)
        if ok:
            _finish(args.history_id, store.STATUS_SUCCESS,
                    f'升级成功：{args.from_version} → {args.to_version}')
            _log(f'升级成功，新版本已在 {args.port} 端口提供 {args.to_version}')
            return 0
        raise RuntimeError(f'新版本健康检查失败（{reason}）')
    except Exception as e:  # noqa: BLE001
        _log(f'升级失败：{e}，开始回滚...')
        _stop_process(app_proc)
        try:
            _restore_program_files(backup_dir, install_root)
            if not args.external_restart:
                app_proc = _spawn_app(install_root)
                ok2, reason2 = _health_check(
                    args.port, args.from_version,
                    timeout_s=ROLLBACK_HEALTH_TIMEOUT_S)
                if ok2:
                    status = store.STATUS_ROLLED_BACK
                    msg = f'已回滚到 {args.from_version}：{e}'
                else:
                    status = store.STATUS_FAILED
                    msg = (f'程序文件已回滚，但旧版本未能启动（{reason2}），'
                           f'需人工处理：{e}')
            else:
                status = store.STATUS_FAILED
                msg = (f'程序文件已回滚，但 external 模式需外部管理器重启旧版本；'
                       f'本次升级未生效：{e}')
        except Exception as e2:  # noqa: BLE001
            status = store.STATUS_FAILED
            msg = f'回滚亦失败（需人工恢复，备份在 {backup_dir}）：{e2}'
        _finish(args.history_id, status, msg)
        _log(msg)
        return 1


def switch_main(argv=None):
    """staged exe 模式：新版本运行时接管目录交换 / 重启 / 健康检查 / 回滚。"""
    parser = _base_parser()
    parser.add_argument('--stage-root', required=True)
    parser.add_argument('--install-root', required=True)
    parser.add_argument('--worker-pid', type=int, default=0)
    args = parser.parse_args(argv)
    install_root = Path(args.install_root).resolve()
    stage_root = Path(args.stage_root).resolve()
    _log(f'切换进程接管：{stage_root} → {install_root}'
         f'（{"external" if args.external_restart else "worker"} 重启模式）')

    _wait_parent_exit(args.parent_pid)
    _wait_parent_exit(args.worker_pid)
    if not _wait_port_free(args.port, PORT_FREE_TIMEOUT_S):
        msg = (f'端口 {args.port} 仍被占用，拒绝交换程序文件；'
               f'若使用 systemd/Windows 服务，请先停止服务或设置 Restart=no 后重试')
        _finish(args.history_id, store.STATUS_FAILED, msg)
        _log(msg)
        return 1

    try:
        backup_dir = _backup_program_files(
            args.history_id or time.strftime('%Y%m%d%H%M%S'), install_root)
    except Exception as e:  # noqa: BLE001
        _finish(args.history_id, store.STATUS_FAILED,
                f'切换前备份失败，升级中止：{e}')
        return 1

    app_proc = None
    try:
        upgrader.write_progress(phase='switching', upgrade_id=args.history_id,
                                from_version=args.from_version,
                                to_version=args.to_version)
        _copy_program_entries(stage_root, install_root)
        if not args.external_restart:
            _log('新版本文件就绪，启动新版本服务...')
            upgrader.write_progress(phase='starting', upgrade_id=args.history_id,
                                    from_version=args.from_version,
                                    to_version=args.to_version)
            app_proc = _spawn_app(install_root)
        else:
            _log('等待外部进程管理器拉起新版本...')
            upgrader.write_progress(phase='starting', upgrade_id=args.history_id,
                                    from_version=args.from_version,
                                    to_version=args.to_version)
        upgrader.write_progress(phase='health_checking', upgrade_id=args.history_id,
                                from_version=args.from_version,
                                to_version=args.to_version)
        ok, reason = _health_check(args.port, args.to_version)
        if ok:
            _finish(args.history_id, store.STATUS_SUCCESS,
                    f'升级成功：{args.from_version} → {args.to_version}')
            _log(f'升级成功，新版本已在 {args.port} 端口提供 {args.to_version}')
            return 0
        raise RuntimeError(f'新版本健康检查失败（{reason}）')
    except Exception as e:  # noqa: BLE001
        _log(f'升级失败：{e}，开始回滚...')
        _stop_process(app_proc)
        try:
            _restore_program_files(backup_dir, install_root)
            if not args.external_restart:
                app_proc = _spawn_app(install_root)
                ok2, reason2 = _health_check(
                    args.port, args.from_version,
                    timeout_s=ROLLBACK_HEALTH_TIMEOUT_S)
                if ok2:
                    status = store.STATUS_ROLLED_BACK
                    msg = f'已回滚到 {args.from_version}：{e}'
                else:
                    status = store.STATUS_FAILED
                    msg = (f'程序文件已回滚，但旧版本未能启动（{reason2}），'
                           f'需人工处理：{e}')
            else:
                status = store.STATUS_FAILED
                msg = (f'程序文件已回滚，但 external 模式需外部管理器重启旧版本；'
                       f'本次升级未生效：{e}')
        except Exception as e2:  # noqa: BLE001
            status = store.STATUS_FAILED
            msg = f'回滚亦失败（需人工恢复，备份在 {backup_dir}）：{e2}'
        _finish(args.history_id, status, msg)
        _log(msg)
        return 1


if __name__ == '__main__':
    sys.exit(main())
