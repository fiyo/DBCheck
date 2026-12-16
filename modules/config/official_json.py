# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""官网静态 JSON（公告 / 捐赠名单）的静默拉取工具。

设计约束：
  1. 域名按 ``https://dbcheck.top`` → ``https://raccoonx.cn`` →
     ``https://123.249.38.153`` 顺序尝试，任一拉取成功即停止，不再尝试后续；
  2. **完全静默**：拉取发生在巡检进程的后台线程，任何 print 都会混进巡检日志。
     超时 / 网络错误 / 非法内容一律不输出、不抛异常，返回 ``(None, None)``，
     由调用方沿用本地缓存 / 出厂快照；
  3. 仅裸 IP 端点放宽证书校验（无匹配 SAN），两个域名保持默认严格校验；
  4. 所有 URL 由本模块硬编码常量拼装，不接受外部输入，杜绝 SSRF。
"""

import json
import ssl
import urllib.request

#: 官网候选域名（按优先级顺序，首个成功即短路）
OFFICIAL_BASES = (
    'https://dbcheck.top',
    'https://raccoonx.cn',
    'https://123.249.38.153',
)

#: 仅该裸 IP 端点需要放宽证书校验（无 SAN，默认 urllib 会拒绝）
_INSECURE_BASE = 'https://123.249.38.153'


def official_urls(path):
    """按优先级返回完整 URL 元组（path 需以 '/' 开头）。"""
    return tuple(base + path for base in OFFICIAL_BASES)


def ssl_context_for(url):
    """仅裸 IP 端点返回 unverified 上下文；域名端点返回 None（默认严格校验）。"""
    if url.startswith(_INSECURE_BASE + '/'):
        return ssl._create_unverified_context()
    return None


def fetch_official_json(path, user_agent, timeout, validator=None):
    """按域名优先级拉取 JSON，任一成功即返回 ``(data, url)``。

    :param path: URL 路径，如 ``/announcement.json``
    :param user_agent: 请求头 User-Agent
    :param timeout: 单次请求超时（秒）
    :param validator: 可选 callable(data) -> bool；返回 False 视为本次拉取失败，
                      继续尝试下一个域名（用于业务内容合法性校验）
    :return: ``(data, url)`` 成功；``(None, None)`` 全部失败（静默，不抛异常）
    """
    for url in official_urls(path):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': user_agent})
            kwargs = {'timeout': timeout}
            ctx = ssl_context_for(url)
            if ctx is not None:
                kwargs['context'] = ctx
            with urllib.request.urlopen(req, **kwargs) as resp:
                data = json.loads(resp.read().decode('utf-8'))
            if validator is not None and not validator(data):
                continue
            return data, url
        except Exception:
            # 静默失败：超时 / 断网 / HTTP 错误 / JSON 非法 / 校验不通过，
            # 全部继续下一个域名；全部失败由调用方回退本地文件。
            continue
    return None, None
