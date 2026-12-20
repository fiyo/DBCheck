# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""版本检测：国内官网 manifest 优先、GitHub Releases 备用、渠道/缓存/后台检测。

实现模式对齐 app.py 的顶部公告（announcement）后台拉取：
- ``urllib`` 标准库请求（不引入新依赖），带 ``User-Agent``（GitHub API 要求）
  与 8 秒超时；
- 结果原子写缓存 ``<DATA_DIR>/update_cache.json``（``os.replace``，先写
  ``.tmp`` 再改名，避免半截文件）；
- 断网/接口异常时保留本地缓存并标记 ``source='cache'``，绝不让检测失败
  影响主应用；
- 后台守护线程懒启动（``ensure_update_checker``），周期由环境变量
  ``DBCHECK_UPDATE_CHECK_HOURS`` 控制（默认 6 小时）。

渠道语义（需求「正式版本 / 预览版本」）
--------------------------------------
- ``release``（默认）：只看 ``prerelease=false`` 的正式发布，取最新一条；
- ``preview``：允许预发布（``prerelease=true`` 也算），用于尝鲜渠道；
  无预发布时回落最新发布。

版本比较：``parse_version`` 把 ``v26.12.12.0`` 解析为 ``(26, 12, 12, 0)``
（容忍 v/V 前缀、段数不等、非数字尾缀如 ``-beta``），按元组逐段比较；
解析失败按 ``(0,)`` 处理（视为最旧），保证比较永不抛异常。
"""

import json
import os
import threading
import time
import urllib.request

from modules.core import paths

# 国内官网（华为云 nginx）发行清单：主数据源，避免 GitHub API 在国内卡顿。
# 清单与包同目录，上传 D://DBCheck-website//raccoonx//downloads 即可生效。
CN_MANIFEST_URL = os.environ.get(
    'DBCHECK_UPDATE_MANIFEST_URL',
    'https://raccoonx.cn/raccoonx/downloads/manifest.json')
# GitHub Releases API（仓库 fiyo/DBCheck）：国内源不可用时降级为备用。
GITHUB_API_BASE = 'https://api.github.com/repos/fiyo/DBCheck'
_RELEASES_URL = GITHUB_API_BASE + '/releases?per_page=15'
_HTTP_TIMEOUT = 8  # 秒；与公告拉取一致，检测失败不阻塞业务
_USER_AGENT = 'RaccoonX-DBCheck/Updater'

CHANNEL_RELEASE = 'release'
CHANNEL_PREVIEW = 'preview'
VALID_CHANNELS = (CHANNEL_RELEASE, CHANNEL_PREVIEW)

# 缓存与周期配置
CACHE_FILE = paths.DATA_DIR / 'update_cache.json'
CHECK_INTERVAL_HOURS = float(os.environ.get('DBCHECK_UPDATE_CHECK_HOURS', '6'))

_checker_started = False
_checker_lock = threading.Lock()


def parse_version(tag):
    """把版本标签解析为可比较的整数元组。

    ``'v26.12.12.0'`` / ``'26.12.12'`` → ``(26, 12, 12, 0)`` / ``(26, 12, 12)``；
    非数字段（如 ``-beta``、``rc1``）忽略；完全无法解析返回 ``(0,)``。
    """
    s = str(tag or '').strip().lstrip('vV')
    # 去掉预发布尾缀（-beta.1 / +build.2 等）
    for sep in ('-', '+'):
        if sep in s:
            s = s.split(sep, 1)[0]
    parts = []
    for chunk in s.split('.'):
        chunk = chunk.strip()
        if not chunk:
            continue
        # 只取前导数字（容忍 '12beta' 这类写法）
        num = ''
        for ch in chunk:
            if ch.isdigit():
                num += ch
            else:
                break
        if num:
            parts.append(int(num))
    return tuple(parts) if parts else (0,)


def _http_get_json(url, accept='application/json'):
    """GET JSON；失败抛异常由调用方降级。"""
    req = urllib.request.Request(url, headers={
        'User-Agent': _USER_AGENT,
        'Accept': accept,
    })
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _slim_asset(a):
    """裁剪 asset 字段，只保留升级需要的信息。

    国内 manifest 用 ``url`` / ``sha256`` / ``platform`` / ``arch``；
    GitHub Releases 用 ``browser_download_url`` / ``digest``，两种都兼容。
    SHA256 由 upgrader 强制校验，缺失会在升级前拒绝（不是跳过）。
    """
    return {
        'name': a.get('name') or '',
        'download_url': a.get('url') or a.get('browser_download_url') or '',
        'size': a.get('size') or 0,
        'digest': a.get('sha256') or a.get('digest') or '',
        'platform': a.get('platform') or '',
        'arch': a.get('arch') or '',
    }


def _slim_release(r):
    return {
        'tag_name': r.get('tag_name') or '',
        'name': r.get('name') or '',
        'published_at': r.get('published_at') or '',
        'html_url': r.get('html_url') or '',
        'body': (r.get('body') or '')[:8000],  # 更新日志截断，防缓存过大
        'prerelease': bool(r.get('prerelease')),
        'draft': bool(r.get('draft')),
        'assets': [_slim_asset(a) for a in (r.get('assets') or [])
                   if not a.get('draft')],
    }


def _slim_cn_releases(raw):
    """解析国内 manifest：``{"releases": [release, ...]}`` → slim release 列表。"""
    if not isinstance(raw, dict):
        raise ValueError('国内升级清单格式异常（应为 JSON 对象）')
    rows = raw.get('releases')
    if not isinstance(rows, list):
        raise ValueError('国内升级清单缺少 releases 数组')
    out = [_slim_release(r) for r in rows
           if isinstance(r, dict) and not r.get('draft')]
    return [r for r in out if r.get('tag_name')]


def fetch_releases_with_source():
    """优先国内 manifest，失败降级 GitHub Releases。

    返回 ``(releases, source)``，source 为 ``'cn'`` 或 ``'github'``。
    两者都失败时抛异常，由 check_for_updates 收敛为缓存状态。
    """
    cn_error = None
    try:
        raw = _http_get_json(CN_MANIFEST_URL)
        releases = _slim_cn_releases(raw)
        if releases:
            return releases, 'cn'
        cn_error = '国内清单无可用发行版'
    except Exception as e:  # noqa: BLE001
        cn_error = f'{type(e).__name__}: {e}'[:160]

    raw = _http_get_json(_RELEASES_URL, accept='application/vnd.github+json')
    if not isinstance(raw, list):
        raise ValueError(f'GitHub Releases 返回格式异常（国内源：{cn_error}）')
    releases = [_slim_release(r) for r in raw
                if isinstance(r, dict) and not r.get('draft')]
    return releases, 'github'


def fetch_releases():
    """拉取最近发行版（国内优先，GitHub 备用）；失败抛异常。"""
    return fetch_releases_with_source()[0]


def latest_for_channel(releases, channel=CHANNEL_RELEASE):
    """按渠道选最新 release。

    - ``release``：仅 ``prerelease=false``；
    - ``preview``：预发布也算（按发布时间/版本号取最新）；
    列表为空返回 ``None``。
    """
    if channel not in VALID_CHANNELS:
        channel = CHANNEL_RELEASE
    pool = releases or []
    if channel == CHANNEL_RELEASE:
        pool = [r for r in pool if not r.get('prerelease')]
    if not pool:
        return None
    # 按版本号降序（版本号相同再按发布时间）；解析失败不会抛异常
    return max(pool, key=lambda r: (parse_version(r['tag_name']),
                                    r.get('published_at') or ''))


def _write_cache(status):
    """原子写缓存（先 .tmp 后 os.replace），失败仅告警不抛。"""
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(CACHE_FILE) + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(status, f, ensure_ascii=False, indent=1)
        os.replace(tmp, str(CACHE_FILE))
    except Exception as e:  # noqa: BLE001
        print(f'[update][WARN] 版本检测缓存写入失败（不影响检测）: {e}')


def _read_cache():
    try:
        if CACHE_FILE.exists():
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        pass
    return None


def check_for_updates(channel=CHANNEL_RELEASE, force=False):
    """检测是否有新版本，返回状态 dict（永不抛异常）。

    返回字段::

        {
          'current_version': 当前版本（modules/config/version.py）,
          'channel': 本次使用的渠道,
          'has_update': 是否存在高于当前的版本,
          'latest': {tag_name, name, published_at, html_url, body,
                     prerelease, assets: [...]} 或 None,
          'checked_at': ISO 时间,
          'source': 'cn'（国内清单）| 'github'（备用源）| 'cache'（本地缓存）,
          'error': 联网失败原因（成功时为 None）,
        }

    ``force=False`` 且缓存未过期（``DBCHECK_UPDATE_CHECK_HOURS`` 内）时
    直接返回缓存，不发请求；``force=True`` 强制联网重查。
    """
    from modules.config.version import __version__ as current_version

    if channel not in VALID_CHANNELS:
        channel = CHANNEL_RELEASE

    cached = _read_cache()
    fresh = False
    if cached and not force:
        try:
            age_h = (time.time() - float(cached.get('checked_ts') or 0)) / 3600.0
            fresh = 0 <= age_h < CHECK_INTERVAL_HOURS
        except (TypeError, ValueError):
            fresh = False
    if fresh and cached:
        out = dict(cached)
        out['current_version'] = current_version  # 版本可能刚变，以实时为准
        out['has_update'] = _has_update(out.get('latest'), current_version,
                                       out.get('channel', channel))
        out['source'] = out.get('source') or 'cache'
        return out

    error = None
    latest = None
    source = 'cache'
    try:
        releases, source = fetch_releases_with_source()
        latest = latest_for_channel(releases, channel)
        if latest is None:
            error = '升级源暂无可用发行版'
    except Exception as e:  # noqa: BLE001
        error = f'{type(e).__name__}: {e}'[:200]

    now = time.time()
    status = {
        'current_version': current_version,
        'channel': channel,
        'latest': latest,
        'has_update': _has_update(latest, current_version, channel),
        'checked_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'checked_ts': now,
        'source': source if error is None else 'cache',
        'error': error,
    }
    if latest is not None or error is None:
        _write_cache(status)
    elif cached:
        # 联网失败但有过往缓存：保留缓存内容，仅更新时间与错误
        status['latest'] = cached.get('latest')
        status['has_update'] = _has_update(status['latest'], current_version,
                                           channel)
        _write_cache(status)
    return status


def _has_update(latest, current_version, channel):
    """latest 版本高于当前版本即认为有更新；任一解析失败都不误报。"""
    if not latest:
        return False
    try:
        return parse_version(latest.get('tag_name')) > parse_version(current_version)
    except Exception:  # noqa: BLE001
        return False


def get_status(force=False, channel=CHANNEL_RELEASE):
    """路由入口：读缓存或触发一次检测。"""
    return check_for_updates(channel=channel, force=force)


def _checker_loop():
    while True:
        try:
            check_for_updates()  # 默认 release 渠道、非强制（受周期缓存约束）
        except Exception as e:  # noqa: BLE001
            print(f'[update][WARN] 后台版本检测异常（忽略）: {e}')
        time.sleep(max(1.0, CHECK_INTERVAL_HOURS * 3600.0))


def ensure_update_checker():
    """懒启动后台定期检测线程（daemon，进程退出自动结束）。

    与 ``_ensure_announcement_refresher`` 同模式：首次调用才起线程，
    锁保护防重复；调用方为 ``/api/update/status`` 路由（用户打开系统
    管理页即触发，无需应用启动即拉网络）。
    """
    global _checker_started
    if _checker_started:
        return
    with _checker_lock:
        if _checker_started:
            return
        _checker_started = True
        t = threading.Thread(target=_checker_loop,
                             name='update-checker', daemon=True)
        t.start()
        print(f'[update] 后台版本检测已启动（每 {CHECK_INTERVAL_HOURS:g} 小时，'
              f'渠道 release/preview）')