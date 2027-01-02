# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""在线更新 REST 接口（蓝图前缀 ``/api/update``）。

| 方法 | 路径            | 权限   | 说明                                   |
|------|-----------------|--------|----------------------------------------|
| GET  | /status         | 登录   | 当前版本/最新版/是否有更新/进度/进行中升级 |
| GET  | /history        | 登录   | 升级历史（最新在前）                    |
| POST | /check          | 登录   | 强制联网重查（body 可带 channel）       |
| POST | /upgrade        | 管理员 | 启动升级（默认仅检测，升级须显式触发）  |
| POST | /upload         | 管理员 | 离线上传官方发行包（multipart 字段 file）|
| GET  | /guidance       | 登录   | Docker/离线环境升级指引（静态文案）     |

权限复用 ``modules.user_management.utils.auth_decorator``：
``login_required``（JWT 或 session）与 ``require_admin``（admin 角色或
system_manage 菜单权限）——与系统管理区其它接口同一套鉴权。

响应统一 ``{'ok': bool, ...}``；错误码沿用项目惯例（401 未登录、
403 权限不足、409 冲突、500 服务端异常）。

安全约定（PR #95 P1 修复）
--------------------------
- ``/upload`` 保存文件后立即生成同名 ``<file>.sha256`` 旁路文件；
- ``/upgrade`` 的 ``package_path`` 只接受**文件名**（不接受任意绝对路径），
  由 upgrader.resolve_upload_package() 限定在 UPLOADS_DIR 内并强制 digest 校验；
- 写入类接口均需管理员权限。
"""

import hashlib
import logging
import os
import time

from flask import Blueprint, jsonify, request

from modules.update import docker_bridge, store, upgrader, version_checker
from modules.user_management.utils.auth_decorator import (
    login_required, require_admin,
)

logger = logging.getLogger(__name__)

update_bp = Blueprint('update', __name__, url_prefix='/api/update')


@update_bp.route('/status', methods=['GET'])
@login_required
def api_update_status():
    """版本状态：缓存或强制检测（?refresh=1 强制），附进度与进行中升级。"""
    version_checker.ensure_update_checker()
    channel = request.args.get('channel') or version_checker.CHANNEL_RELEASE
    force = request.args.get('refresh', '') in ('1', 'true', 'yes')
    try:
        status = version_checker.get_status(force=force, channel=channel)
    except Exception as e:  # noqa: BLE001
        logger.exception('版本检测失败')
        return jsonify({'ok': False, 'error': str(e)[:200]}), 500
    status.pop('checked_ts', None)
    history = store.get_history(limit=1)
    progress = upgrader.read_progress()
    active = store.get_active_upgrade()
    # 下载/备份阶段 start_upgrade 仍在请求线程内同步执行，此时 store 尚未写
    # started 记录（record_start 在备份完成后才调用），仅凭 active_upgrade 会
    # 让前端误判「没有升级在跑」。用非终态进度合成 upgrade_running，供页面
    # 重入时恢复「升级中」界面、隐藏一键升级按钮；不写库、不改升级链路时序。
    live_phases = ('verifying', 'downloading', 'backing_up', 'upgrading',
                   'extracting', 'switching', 'starting', 'health_checking')
    progress_phase = str((progress or {}).get('phase') or '')
    upgrade_running = bool(active) or progress_phase in live_phases
    target_version = ((active or {}).get('to_version')
                      or (progress or {}).get('to_version')
                      or (status.get('latest') or {}).get('tag_name') or '')
    return jsonify({
        'ok': True,
        'status': status,
        'progress': progress,
        'active_upgrade': active,
        'upgrade_running': upgrade_running,
        'upgrade_target_version': target_version,
        'last_upgrade': history[0] if history else None,
        'platform': upgrader.platform_hint(),
        # Docker 容器只能靠新镜像换版本，前端据此隐藏「立即升级」按钮
        'is_docker': upgrader.is_docker(),
        # sidecar 自动升级：已部署时前端显示「自动升级」按钮并轮询状态
        'upgrade_mode': 'sidecar' if docker_bridge.enabled() else 'manual',
        'sidecar_state': docker_bridge.read_state(),
        'sidecar_active': docker_bridge.active_upgrade(),
    })


@update_bp.route('/history', methods=['GET'])
@login_required
def api_update_history():
    limit = request.args.get('limit', default=50, type=int)
    return jsonify({'ok': True, 'history': store.get_history(limit=limit)})


@update_bp.route('/check', methods=['POST'])
@login_required
def api_update_check():
    """强制联网重查（忽略缓存周期）。body: {channel?: release|preview}。"""
    body = request.get_json(silent=True) or {}
    channel = body.get('channel') or version_checker.CHANNEL_RELEASE
    status = version_checker.check_for_updates(channel=channel, force=True)
    status.pop('checked_ts', None)
    return jsonify({'ok': True, 'status': status})


@update_bp.route('/upgrade', methods=['POST'])
@require_admin
def api_update_upgrade():
    """启动升级（管理员）。

    body（均可选）::

        {
          'target_tag': 'v27.1.2.1',        # 指定目标版本（缺省=渠道最新）
          'channel': 'release'|'preview',     # 缺省 release
          'source': 'github'|'upload',        # 缺省 github（在线下载）
          'package_path': 'name.zip',         # source=upload 时文件名（禁绝对路径）
          'operator': 'username'              # 缺省取当前登录用户
        }

    成功返回 202（worker 已派生，主进程即将优雅退出）；409=已有升级在跑或
    预检失败；500=其它异常。升级全程异步，进度经 /status 轮询。
    """
    # Docker + sidecar 模式下不要走本地替换文件流程，明确引导到专用接口
    if docker_bridge.enabled():
        return jsonify({
            'ok': False, 'code': 409,
            'error': '当前为 Docker sidecar 自动升级模式，请调用 POST /api/update/docker-upgrade',
        }), 409

    body = request.get_json(silent=True) or {}
    channel = body.get('channel') or version_checker.CHANNEL_RELEASE
    source = body.get('source') or 'github'
    target_tag = body.get('target_tag') or None
    package_path = body.get('package_path') or None
    operator = body.get('operator')
    if not operator:
        try:
            operator = (request.args.get('username') or _session_username())
        except Exception:  # noqa: BLE001
            operator = None

    # P1 修复：upload 源只接受文件名（basename），拒绝任何路径成分
    if source == 'upload' and package_path:
        package_path = os.path.basename(str(package_path).replace('\\', '/'))
        if not package_path:
            return jsonify({'ok': False, 'code': 400,
                            'error': 'package_path 非法'}), 400

    active = store.get_active_upgrade()
    if active:
        return jsonify({
            'ok': False, 'code': 409,
            'error': f'已有升级在进行中（{active.get("id")}，'
                     f'{active.get("from_version")} → {active.get("to_version")}）',
        }), 409

    try:
        result = upgrader.start_upgrade(
            target_tag=target_tag, channel=channel, source=source,
            package_path=package_path, operator=operator)
    except upgrader.UpgradeBusyError as e:
        return jsonify({'ok': False, 'code': 409, 'error': str(e)}), 409
    except upgrader.UpgradePreflightError as e:
        return jsonify({'ok': False, 'code': 409, 'error': str(e)}), 409
    except Exception as e:  # noqa: BLE001
        logger.exception('升级启动失败')
        return jsonify({'ok': False, 'code': 500,
                        'error': f'{type(e).__name__}: {e}'[:300]}), 500

    return jsonify({'ok': True, 'code': 202,
                    'message': '升级已启动，主进程即将退出，约 1-2 分钟后刷新页面',
                    'upgrade': result}), 202


@update_bp.route('/docker-upgrade', methods=['POST'])
@require_admin
def api_update_docker_upgrade():
    """Docker sidecar 自动升级（管理员）：向共享卷投递升级命令。

    body（可选）::

        {'target_tag': 'v27.1.2.1', 'image': 'jackge12345/dbcheck:latest',
         'operator': 'username'}

    sidecar 消费命令后执行「拉新镜像 → 重建容器 → 健康检查」，
    进度经 /status 的 ``sidecar_state`` 字段轮询。202=命令已投递。
    """
    if not docker_bridge.enabled():
        return jsonify({'ok': False, 'code': 409,
                        'error': '当前未部署升级 sidecar，请使用手动升级指引'}), 409
    body = request.get_json(silent=True) or {}
    operator = body.get('operator')
    if not operator:
        try:
            operator = (request.args.get('username') or _session_username())
        except Exception:  # noqa: BLE001
            operator = None
    status = version_checker.get_status()
    target_tag = body.get('target_tag') or (status.get('latest') or {}).get('tag_name')
    if not target_tag:
        return jsonify({'ok': False, 'code': 400,
                        'error': '无法确定目标版本，请先点击「检查更新」'}), 400
    image = body.get('image') or os.environ.get(
        'DBCHECK_IMAGE', 'jackge12345/dbcheck:latest')
    ok, result = docker_bridge.submit_command(
        target_tag=target_tag, image=image,
        from_version=status.get('current_version'), operator=operator)
    if not ok:
        return jsonify({'ok': False, 'code': 409, 'error': result}), 409
    logger.info('[update] Docker sidecar 升级命令已投递: %s -> %s by %s',
                status.get('current_version'), target_tag, operator)
    return jsonify({'ok': True, 'code': 202, 'command_id': result,
                    'target_tag': target_tag,
                    'message': '升级命令已投递，sidecar 正在拉取新镜像并重建容器；'
                               '服务会短暂中断，约 1-3 分钟后自动恢复'}), 202


@update_bp.route('/upload', methods=['POST'])
@require_admin
def api_update_upload():
    """离线上传官方发行包（需求「离线环境保留手动上传入口」）。

    multipart 字段 ``file``；落盘 ``<DATA_DIR>/update_uploads/``，文件名
    安全清洗（basename）；保存后立即计算 SHA256 写入同名 ``.sha256``
    旁路文件——升级时强制校验，缺失即拒绝。
    """
    f = request.files.get('file')
    if not f or not f.filename:
        return jsonify({'ok': False, 'code': 400,
                        'error': '缺少文件字段 file'}), 400
    name = os.path.basename(f.filename.replace('\\', '/'))
    if not name or name in ('.', '..'):
        return jsonify({'ok': False, 'code': 400, 'error': '文件名非法'}), 400
    if not name.lower().endswith(('.zip', '.tar.gz', '.tgz')):
        return jsonify({'ok': False, 'code': 400,
                        'error': '仅支持 .zip / .tar.gz / .tgz 官方发行包'}), 400

    base, ext = _split_ext(name)
    name = f'{base}_{time.strftime("%Y%m%d%H%M%S")}{ext}'
    upgrader.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dest = str(upgrader.UPLOADS_DIR / name)
    f.save(dest)
    size = os.path.getsize(dest)

    # 生成 SHA256 旁路文件（原子写），供升级阶段强制校验
    digest = upgrader.sha256_file(dest)
    sidecar = dest + '.sha256'
    tmp = sidecar + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(digest + '\n')
        os.replace(tmp, sidecar)
    except OSError as e:  # noqa: BLE001
        try:
            os.remove(dest)
        except OSError:
            pass
        logger.exception('[update] SHA256 旁路文件写入失败')
        return jsonify({'ok': False, 'code': 500,
                        'error': f'校验文件写入失败：{e}'}), 500

    logger.info('[update] 离线发行包已上传: %s (%.1fMB, sha256=%s)',
                name, size / 1048576, digest[:16])
    return jsonify({'ok': True, 'package': name, 'path': dest, 'size': size,
                    'sha256': digest,
                    'hint': '调用 POST /api/update/upgrade {source:"upload"} 开始升级'})


@update_bp.route('/guidance', methods=['GET'])
@login_required
def api_update_guidance():
    """Docker / 离线环境的升级指引（前端按语言渲染，此处给结构化文案）。"""
    return jsonify({'ok': True, 'guidance': {
        'docker': {
            'title_zh': 'Docker 手动升级（未启用 sidecar 时使用）',
            'steps_zh': [
                '确认数据卷：docker inspect dbcheck --format '
                "'{{range .Mounts}}{{.Name}} -> {{.Destination}}{{end}}' "
                '（应看到 dbcheck_data、dbcheck_pro_data、dbcheck_reports 三个具名卷）。',
                '升级前备份主卷：docker run --rm -v dbcheck_data:/data '
                '-v "$PWD":/backup alpine tar czf '
                '/backup/dbcheck_data_$(date +%F).tar.gz -C /data . '
                '（另外两个卷按需同样备份）。',
                '拉取新镜像：docker pull jackge12345/dbcheck:latest（不需要先删镜像）。',
                '停止旧容器：docker stop dbcheck（不要加 -v）。',
                '用同一批卷启动新容器：docker run -d --name dbcheck -p 5003:5003 '
                '-v dbcheck_data:/app/data -v dbcheck_pro_data:/app/data/pro_data '
                '-v dbcheck_reports:/app/data/reports --restart unless-stopped '
                'jackge12345/dbcheck:latest',
                '打开浏览器验证：http://<主机>:5003，确认数据源、SLA 历史、报告都在。',
            ],
            'note_zh': '若页面提示已启用 sidecar（按钮显示「自动升级」），无需执行以下命令，'
                       '直接在页面点「自动升级」即可。'
                       '程序代码在镜像层，用户数据在 /app/data 卷里；换版本只需新镜像 + '
                       '原有卷，不需要备份再还原 /app/data（卷在容器重建后原样保留）。'
                       '严禁 docker compose down -v / docker volume rm / docker rm -v：'
                       '这些命令会永久删除卷内数据（含 .db_key，丢失后历史密码无法解密）。',
        },
        'docker_sidecar': {
            'title_zh': 'Docker 自动升级（sidecar，推荐）',
            'steps_zh': [
                '在 deploy 目录执行 docker compose pull && docker compose up -d，会拉起 dbcheck-upgrader 边车容器（持有 docker.sock，不暴露端口）。',
                '在系统管理 → 在线更新页点击「检查更新」，发现新版本后点「自动升级」。',
                'sidecar 会依次：拉取新镜像 → 校验镜像内版本 → 备份数据卷到共享卷 → 停止并重建容器（复用原有卷/网络/端口/环境变量）→ 健康检查。',
                '升级期间服务短暂中断，页面会自动轮询进度；完成后版本号更新即为成功。',
            ],
            'note_zh': 'sidecar 只操作名为 dbcheck 的容器，任何情况下都不会删除数据卷（docker rm 不带 -v）。'
                       '如不接受容器持有 docker.sock 的权限模型，可移除 upgrader 服务，主容器会自动回退为手动升级指引模式。',
        },
        'offline': {
            'title_zh': '离线环境升级',
            'steps_zh': [
                '在可联网机器从官网下载中心（国内源）下载官方发行包',
                '通过「系统管理 → 在线更新」页上传发行包（POST /api/update/upload），上传时自动生成 SHA256 校验文件',
                '点击「立即升级」（POST /api/update/upgrade，source=upload），校验失败将拒绝升级',
                '升级期间服务短暂中断，完成后自动重启并健康检查',
            ],
            'note_zh': '离线升级与在线升级走同一套备份/校验/替换/回滚流程，'
                       '历史数据同样无损。',
        },
        'restart': {
            'title_zh': 'systemd / Windows 服务的重启交接',
            'steps_zh': [
                '默认由升级工作进程拉起新版本（DBCHECK_UPGRADE_RESTART_HANDOFF=worker）',
                '若由 systemd / Windows 服务等外部管理器负责拉起，请设 DBCHECK_UPGRADE_RESTART_HANDOFF=external，避免双实例；升级前需先停止服务（端口空闲才交换文件），并确认 RestartSec 小于健康检查超时',
                'POSIX 默认 SIGTERM 优雅退出；Windows 默认 hook 回调（Windows 的 SIGTERM 不可捕获），两者都会先停采集器与子进程再退出',
                '冻结包升级会先把新版本暂存到安装目录旁的 .update_new_*，再由新版本 exe 完成目录交换，避免运行中 DLL 被占用',
            ],
            'note_zh': '健康检查会校验首页版本号，旧进程仍监听时不会误判成功；external 模式未观测到新版本启动时只回滚文件，需外部管理器重启旧版本。',
        },
    }})


def _split_ext(name):
    """拆 'DBCheck-v1.2.3.tar.gz' → ('DBCheck-v1.2.3', '.tar.gz')。"""
    lower = name.lower()
    for ext in ('.tar.gz', '.tgz', '.zip'):
        if lower.endswith(ext):
            return name[:-len(ext)], ext
    return os.path.splitext(name)


def _session_username():
    """从 Flask session 取当前用户名（升级操作人记录）。"""
    from flask import session
    return session.get('username') or session.get('user_id') or None
