#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""RaccoonX Docker 自动升级 sidecar。

职责边界（重要）
----------------
- 本进程是唯一持有 ``docker.sock`` 的组件；Web 主容器**不挂** docker.sock，
  只能通过一个共享卷投递「升级命令」和读取「升级状态」。
- 只操作白名单容器（``DBCHECK_TARGET_CONTAINER``，默认 ``dbcheck``），
  绝不删除任何卷（``docker rm`` 不带 ``-v``）。
- 升级动作 = 拉新镜像 → 校验镜像内版本 → 备份数据卷 → 停旧容器 →
  用**原容器完全相同的卷/网络/端口/环境变量/标签**重建 → 健康检查 →
  写终态。失败时尽力用升级前打的回滚 tag 重建旧容器。

与主容器的文件协议（共享卷 ``/bridge``）
----------------------------------------
``command.json``  主容器写、sidecar 读后消费（删除）：
    {"id": "upg_xxx", "target_tag": "v26.12.31.2",
     "image": "jackge12345/dbcheck:latest", "from_version": "...",
     "operator": "admin", "requested_at": "..."}

``state.json``    sidecar 写、主容器读（原子替换）：
    {"id": "...", "phase": "verifying|downloading|backing_up|upgrading|
            starting|health_checking|success|failed",
     "from_version": "...", "to_version": "...", "message": "...",
     "ok": true/false/null, "ts": 1234567890, "finished_at": "..."}
  phase 与前端 ``_UPDATE_PHASES`` 对齐，可直接复用进度条。

安全约定
--------
- 容器需 ``read_only: true`` + ``tmpfs: /tmp``，不暴露端口到宿主机。
- docker.sock 必须挂载（stop/rm/run 需要写权限），故用代码白名单把破坏面
  限制在单个容器名；不要在 sidecar 里执行用户提供的任意命令。
"""

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

# ── 配置（全部可用环境变量覆盖） ────────────────────────────────────────────
STATE_DIR = Path(os.environ.get('DBCHECK_UPGRADE_BRIDGE', '/bridge'))
CMD_FILE = STATE_DIR / 'command.json'
STATE_FILE = STATE_DIR / 'state.json'
BACKUPS_DIR = STATE_DIR / 'backups'

TARGET = os.environ.get('DBCHECK_TARGET_CONTAINER', 'dbcheck')
IMAGE = os.environ.get('DBCHECK_IMAGE', 'jackge12345/dbcheck:latest')
POLL_SECONDS = float(os.environ.get('DBCHECK_SIDECAR_POLL_SECONDS', '2'))
PULL_TIMEOUT_S = int(os.environ.get('DBCHECK_SIDECAR_PULL_TIMEOUT', '1800'))
HEALTH_TIMEOUT_S = int(os.environ.get('DBCHECK_SIDECAR_HEALTH_TIMEOUT', '240'))
HEALTH_URL = os.environ.get('DBCHECK_SIDECAR_HEALTH_URL',
                            'http://dbcheck:5003/api/v1/health')
DO_BACKUP = os.environ.get('DBCHECK_SIDECAR_BACKUP', '1').strip().lower() not in (
    '0', 'false', 'no', 'off')
KEEP_BACKUPS = int(os.environ.get('DBCHECK_SIDECAR_KEEP_BACKUPS', '3'))

TERMINAL_PHASES = ('success', 'failed')


def log(msg):
    print('[dbcheck-sidecar] %s' % msg, flush=True)


# ── 共享卷文件协议 ──────────────────────────────────────────────────────────
def _atomic_write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(path) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, str(path))


def read_state():
    try:
        if STATE_FILE.exists():
            with open(STATE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:  # noqa: BLE001
        log('读取状态文件失败: %s' % e)
    return {}


def write_state(**kw):
    """合并写入状态：只改传入字段，保留其余（如 message）。"""
    cur = read_state()
    cur.update(kw)
    cur['ts'] = time.time()
    _atomic_write(STATE_FILE, cur)
    return cur


def take_command():
    """读取并消费命令文件；读后立刻移走，防止 sidecar 重启后重复执行。"""
    if not CMD_FILE.exists():
        return None
    try:
        with open(CMD_FILE, 'r', encoding='utf-8') as f:
            cmd = json.load(f)
        if not isinstance(cmd, dict):
            raise ValueError('命令格式异常')
    except Exception as e:  # noqa: BLE001
        log('命令文件损坏，丢弃: %s' % e)
        try:
            CMD_FILE.unlink()
        except OSError:
            pass
        return None
    try:
        CMD_FILE.unlink()
    except OSError:
        return None
    return cmd


# ── docker CLI 封装 ─────────────────────────────────────────────────────────
def docker(*args, timeout=None, check=True):
    """调用 docker CLI；返回 stdout（去掉尾随空白）。失败抛 RuntimeError。"""
    cmd = ['docker'] + [str(a) for a in args]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError('docker %s 超时（%ss）' % (args[0], timeout))
    if check and p.returncode != 0:
        raise RuntimeError('docker %s 失败: %s' % (
            args[0], (p.stderr or p.stdout or '').strip()[:400]))
    return (p.stdout or '').strip()


def inspect_container(name):
    raw = docker('inspect', name)
    rows = json.loads(raw)
    if not rows:
        raise RuntimeError('容器 %s 不存在' % name)
    return rows[0]


def build_run_args(info, image):
    """从 inspect 结果还原容器的 run 参数，只替换镜像。

    保留：卷挂载、网络、端口、环境变量、标签、重启策略、资源限制、入口命令。
    这样升级前后用户对容器做的自定义配置不会丢失。
    """
    cfg = info.get('Config') or {}
    host = info.get('HostConfig') or {}
    args = ['-d', '--name', TARGET]

    # 卷挂载（具名卷 / bind mount 原样保留；绝不转换为 -v 删除语义）
    for bind in (host.get('Binds') or []):
        args += ['-v', bind]

    # 网络：自定义网络必须显式指定，否则会掉回默认 bridge 而失联
    net_mode = host.get('NetworkMode') or ''
    if net_mode and net_mode not in ('default', 'bridge', 'host', 'none', 'container'):
        args += ['--network', net_mode]

    # 端口映射（TCP 去掉 /tcp 后缀用默认写法，UDP 保留 /udp）
    for container_port, rules in (host.get('PortBindings') or {}).items():
        port_spec = container_port[:-4] if container_port.endswith('/tcp') else container_port
        for rule in rules or []:
            host_port = rule.get('HostPort') or ''
            host_ip = rule.get('HostIp') or ''
            spec = (host_ip + ':') if host_ip else ''
            spec += (host_port + ':') if host_port else ''
            spec += port_spec
            args += ['-p', spec]

    # 环境变量（含 DBCHECK_IN_DOCKER / 线程护栏等）
    for env in (cfg.get('Env') or []):
        args += ['-e', env]

    # 标签（compose 通过 label 识别项目/服务，必须保留）
    for key, val in (cfg.get('Labels') or {}).items():
        args += ['-l', '%s=%s' % (key, val)]

    # 重启策略
    restart = (host.get('RestartPolicy') or {}).get('Name') or ''
    if restart and restart != 'no':
        args += ['--restart', restart]

    # 资源限制（用户可能设置过 --memory / --cpus）
    if host.get('Memory'):
        args += ['--memory', str(host['Memory'])]
    if host.get('MemorySwap'):
        args += ['--memory-swap', str(host['MemorySwap'])]
    if host.get('NanoCpus'):
        args += ['--cpus', '%.3f' % (float(host['NanoCpus']) / 1e9)]

    args.append(image)
    # Config.Cmd 非空时附加（主镜像用 ENTRYPOINT + 空 Cmd，通常不触发）
    for c in (cfg.get('Cmd') or []):
        args.append(c)
    return args


def bridge_volume_name():
    """从 sidecar 自身挂载里找出 /bridge 对应的具名卷，供备份容器写入。"""
    try:
        self_id = os.environ.get('HOSTNAME', '')
        info = inspect_container(self_id)
        for mount in (info.get('Mounts') or []):
            if mount.get('Destination') == '/bridge' and mount.get('Type') == 'volume':
                return mount.get('Name') or ''
    except Exception as e:  # noqa: BLE001
        log('探测 bridge 卷名失败（备份将跳过）: %s' % e)
    return ''


def verify_image_version(image, target_tag):
    """用一次性容器读取镜像内 VERSION.txt，确认与清单目标版本一致。"""
    out = docker('run', '--rm', '--entrypoint', 'cat', image, '/app/VERSION.txt',
                 timeout=120)
    actual = out.strip().lstrip('vV')
    want = str(target_tag or '').strip().lstrip('vV')
    return actual, want, (actual == want)


def backup_volumes(binds, stamp):
    """把数据卷 tar 到共享卷 backups/（保留最近 N 份）。

    只备份具名卷（Binds 中不含 '/' 开头的源），跳过 /etc/localtime 等 bind。
    """
    vol = bridge_volume_name()
    if not vol:
        log('未找到 bridge 卷名，跳过备份')
        return []
    names = []
    for bind in binds:
        src = bind.split(':', 1)[0]
        if src and not src.startswith('/') and not src.startswith('.'):
            names.append(src)
    if not names:
        return []
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    made = []
    for name in names:
        dest = 'backups/%s_%s.tar.gz' % (name, stamp)
        try:
            docker('run', '--rm', '-v', '%s:/__data' % name,
                   '-v', '%s:/__backup' % vol, 'alpine:3.20',
                   'tar', 'czf', '/__backup/%s' % dest, '-C', '/__data', '.',
                   timeout=600)
            made.append(dest)
            log('已备份卷 %s -> %s' % (name, dest))
        except Exception as e:  # noqa: BLE001
            log('卷 %s 备份失败（继续升级）: %s' % (name, e))
    # 清理旧备份
    try:
        files = sorted(BACKUPS_DIR.glob('*.tar.gz'),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[KEEP_BACKUPS:]:
            old.unlink()
    except Exception as e:  # noqa: BLE001
        log('清理旧备份失败: %s' % e)
    return made


def wait_health(timeout_s):
    """轮询主服务健康接口；返回 (是否健康, 最后一条错误)。"""
    deadline = time.time() + timeout_s
    last = ''
    while time.time() < deadline:
        try:
            req = urllib.request.Request(HEALTH_URL, headers={'User-Agent': 'RaccoonX-Sidecar/1'})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    return True, ''
                last = 'HTTP %s' % resp.status
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
        time.sleep(3)
    return False, last


# ── 升级主流程 ──────────────────────────────────────────────────────────────
def perform_upgrade(cmd):
    uid = str(cmd.get('id') or 'upg_unknown')[:64]
    target_tag = str(cmd.get('target_tag') or '').strip()
    image = str(cmd.get('image') or IMAGE).strip()
    from_version = str(cmd.get('from_version') or '').strip()
    log('收到升级命令 %s: %s -> %s' % (uid, from_version or '?', target_tag or '?'))

    rollback_tag = None
    info = None
    run_args = None
    stamp = time.strftime('%Y%m%d_%H%M%S')

    try:
        # 1) 预检：目标容器存在
        write_state(id=uid, phase='verifying', ok=None, finished_at=None,
                    from_version=from_version, to_version=target_tag,
                    message='正在检查目标容器与目标版本')
        info = inspect_container(TARGET)
        old_image_id = info.get('Image') or ''
        if not old_image_id:
            raise RuntimeError('无法获取旧容器镜像 ID，拒绝升级（无法建立回滚点）')

        # 2) 拉新镜像（带总超时，避免"卡两小时"）
        write_state(phase='downloading', message='正在拉取新镜像 %s' % image)
        docker('pull', image, timeout=PULL_TIMEOUT_S)

        # 3) 校验镜像内版本 == 清单版本（防止镜像尚未发布就点升级）
        write_state(phase='backing_up', message='正在校验镜像版本并备份数据卷')
        actual, want, matched = verify_image_version(image, target_tag)
        if want and not matched:
            raise RuntimeError('镜像版本 %s 与目标 %s 不一致，请等待新镜像发布后再试' % (
                actual or '?', want))
        if not want:
            log('命令未带 target_tag，跳过版本一致性校验')

        # 4) 建立回滚点：给旧镜像打 tag（latest 被 pull 覆盖后仍能找回旧的）
        base, sep, _old_tag = image.rpartition(':')
        if not sep:
            base = image
        rollback_tag = '%s:pre_upgrade_%s' % (base, uid.replace('upg_', '')[:12])
        try:
            docker('tag', old_image_id, rollback_tag)
            log('回滚点已建立: %s' % rollback_tag)
        except Exception as e:  # noqa: BLE001
            log('打回滚 tag 失败（不阻断升级）: %s' % e)
            rollback_tag = None

        binds = (info.get('HostConfig') or {}).get('Binds') or []
        if DO_BACKUP:
            backup_volumes(binds, stamp)

        # 5) 停旧容器 + 删除容器（**不带 -v**，卷永远保留）
        write_state(phase='upgrading', message='正在停止旧容器并重建')
        docker('stop', TARGET, timeout=60)
        docker('rm', TARGET)  # 关键：绝不加 -v

        # 6) 用相同配置 + 新镜像重建
        run_args = build_run_args(info, image)
        write_state(phase='starting', message='新容器已创建，正在启动')
        docker('run', *run_args, timeout=120)

        # 7) 健康检查
        write_state(phase='health_checking', message='正在等待服务健康检查通过')
        healthy, err = wait_health(HEALTH_TIMEOUT_S)
        if not healthy:
            raise RuntimeError('新容器健康检查超时: %s' % (err or '无响应'))

        write_state(phase='success', ok=True, finished_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                    message='升级完成，%s -> %s' % (from_version or '?', target_tag or '?'))
        log('升级完成: %s' % uid)

    except Exception as e:  # noqa: BLE001
        err = str(e)[:500]
        log('升级失败 %s: %s' % (uid, err))
        # 尽力回滚：只要旧容器已被删除，就用回滚 tag 重建
        if info is not None and run_args is not None:
            try:
                exists = docker('ps', '-aq', '--filter', 'name=^/%s$' % TARGET)
                if not exists:
                    docker('rm', '-f', TARGET, check=False)
                    fallback = rollback_tag if rollback_tag else info.get('Image')
                    if fallback:
                        docker('run', *build_run_args(info, fallback), timeout=120)
                        log('已回滚到 %s' % fallback)
            except Exception as rb:  # noqa: BLE001
                log('回滚失败（需人工介入）: %s' % rb)
        write_state(phase='failed', ok=False, finished_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                    message=err)


def recover_interrupted():
    """sidecar 重启时若上次停在非终态，收敛为 failed（避免永久"升级中"）。"""
    st = read_state()
    phase = str(st.get('phase') or '')
    if phase and phase not in TERMINAL_PHASES:
        write_state(phase='failed', ok=False,
                    finished_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                    message='升级进程重启，上次升级状态未知；请检查容器健康后重试')


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    recover_interrupted()
    log('sidecar 就绪：target=%s image=%s bridge=%s poll=%ss' % (
        TARGET, IMAGE, STATE_DIR, POLL_SECONDS))
    while True:
        try:
            cmd = take_command()
            if cmd:
                # 只接受 id，杜绝任意字段被当作命令执行
                if not cmd.get('id'):
                    log('命令缺少 id，忽略')
                else:
                    perform_upgrade(cmd)
        except Exception as e:  # noqa: BLE001
            log('主循环异常（忽略）: %s' % e)
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    main()
