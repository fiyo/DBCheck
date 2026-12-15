# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""官网静态 JSON（公告/捐赠名单）多域名静默拉取专项验证。

覆盖：
  [1] 域名优先级与 URL 拼装（dbcheck.top → raccoonx.cn → 裸 IP）；
  [2] SSL 上下文白名单：仅裸 IP 放宽校验，域名保持默认严格校验；
  [3] 短路语义：首个成功即停止，不再请求后续域名；
  [4] 失败容错：超时/非法 JSON/校验不通过均继续下一个域名；
  [5] 全部失败：返回 (None, None)，不抛异常、零 stdout/stderr 输出；
  [6] app.py 两处刷新函数改走静默通道、失败路径无 print。

运行：python scripts/verify_official_json_fetch.py
"""

import io
import json
import os
import sys
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from modules.config import official_json as oj  # noqa: E402

PASSES = []
FAILS = []


def check(name, cond, detail=''):
    print(('  PASS  ' if cond else '  FAIL  ') + name +
          (' | ' + detail if detail else ''))
    if cond:
        PASSES.append(name)
    else:
        FAILS.append(name)


class FakeResp:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def main():
    print('=== [1] 域名优先级与 URL 拼装 ===')
    check('域名顺序正确',
          oj.OFFICIAL_BASES == (
              'https://dbcheck.top', 'https://raccoonx.cn',
              'https://123.249.38.153'),
          str(oj.OFFICIAL_BASES))
    urls = oj.official_urls('/announcement.json')
    check('URL 按优先级拼装', urls == (
        'https://dbcheck.top/announcement.json',
        'https://raccoonx.cn/announcement.json',
        'https://123.249.38.153/announcement.json'), str(urls))

    print('=== [2] SSL 上下文白名单 ===')
    check('域名用默认严格校验',
          oj.ssl_context_for('https://dbcheck.top/announcement.json') is None and
          oj.ssl_context_for('https://raccoonx.cn/donors.json') is None)
    ip_ctx = oj.ssl_context_for('https://123.249.38.153/announcement.json')
    check('裸 IP 放宽证书校验', ip_ctx is not None and
          getattr(ip_ctx, 'verify_mode', None) is not None)
    check('外部域名不放宽',
          oj.ssl_context_for('https://evil.example/announcement.json') is None)

    print('=== [3] 首个成功即短路 ===')
    calls = []

    def ok_first(req, **kwargs):
        calls.append(req.full_url)
        return FakeResp({'enabled': True, 'items': [{'text': '公告A'}]})

    with mock.patch.object(oj.urllib.request, 'urlopen', side_effect=ok_first):
        data, url = oj.fetch_official_json('/announcement.json', 'UA/1.0', 3)
    check('返回首个域名结果',
          data['items'][0]['text'] == '公告A' and
          url == 'https://dbcheck.top/announcement.json', str(url))
    check('短路：只请求 1 次', len(calls) == 1, str(calls))

    def ok_second(req, **kwargs):
        calls.append(req.full_url)
        if req.full_url.startswith('https://dbcheck.top'):
            raise TimeoutError('timed out')
        return FakeResp({'names': ['Jack', '张三']})

    calls.clear()
    with mock.patch.object(oj.urllib.request, 'urlopen', side_effect=ok_second):
        data, url = oj.fetch_official_json('/donors.json', 'UA/1.0', 3)
    check('首个超时后尝试第二个',
          data['names'] == ['Jack', '张三'] and
          url == 'https://raccoonx.cn/donors.json', str(url))
    check('短路：共请求 2 次', len(calls) == 2, str(calls))

    print('=== [4] 失败容错继续下一个域名 ===')
    calls.clear()

    def bad_json_then_ok(req, **kwargs):
        calls.append(req.full_url)
        if req.full_url.startswith('https://dbcheck.top'):
            return mock.MagicMock(read=lambda: b'not-json')
        return FakeResp({'names': ['李四']})

    with mock.patch.object(oj.urllib.request, 'urlopen',
                           side_effect=bad_json_then_ok):
        data, url = oj.fetch_official_json('/donors.json', 'UA/1.0', 3)
    check('非法 JSON 后继续下一域名',
          data['names'] == ['李四'] and len(calls) == 2, str(calls))

    def invalid_then_ok(req, **kwargs):
        calls.append(req.full_url)
        if req.full_url.startswith('https://dbcheck.top'):
            return FakeResp({'names': []})  # 校验不通过
        return FakeResp({'names': ['王五']})

    calls.clear()
    with mock.patch.object(oj.urllib.request, 'urlopen', side_effect=invalid_then_ok):
        data, url = oj.fetch_official_json(
            '/donors.json', 'UA/1.0', 3,
            validator=lambda d: bool(d.get('names')))
    check('校验不通过后继续下一域名',
          data['names'] == ['王五'] and len(calls) == 2, str(calls))

    print('=== [5] 全部失败：静默返回，不抛异常 ===')

    def always_fail(req, **kwargs):
        raise OSError('<urlopen error timed out>')

    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(oj.urllib.request, 'urlopen', side_effect=always_fail):
        with redirect_stdout(out), redirect_stderr(err):
            data, url = oj.fetch_official_json('/announcement.json', 'UA/1.0', 3)
    check('全失败返回 (None, None)', data is None and url is None)
    check('全失败零 stdout 输出', out.getvalue() == '', repr(out.getvalue()))
    check('全失败零 stderr 输出', err.getvalue() == '', repr(err.getvalue()))

    print('=== [6] app.py 刷新函数改走静默通道 ===')
    idx = (Path(ROOT) / 'modules' / 'web' / 'app.py').read_text(encoding='utf-8')
    check('公告刷新调用 fetch_official_json',
          "fetch_official_json(\n        '/announcement.json'" in idx)
    check('名单刷新调用 fetch_official_json',
          "fetch_official_json(\n        '/donors.json'" in idx)
    check('旧单 IP 常量已移除',
          '_ANNOUNCEMENT_REMOTE_URL' not in idx and
          '_DONORS_REMOTE_URL' not in idx)
    check('旧 SSL 白名单函数已移除', '_official_json_ssl_context' not in idx)
    # 两个刷新函数区间内不得有 print
    seg_a = idx[idx.index('def _refresh_announcement_cache'):
                idx.index('def _announcement_refresher_loop')]
    seg_d = idx[idx.index('def _refresh_donors_cache'):
                idx.index('def _donors_refresher_loop')]
    check('公告刷新零 print', 'print(' not in seg_a)
    check('名单刷新零 print', 'print(' not in seg_d)

    print('\nRESULT: %d PASS / %d FAIL' % (len(PASSES), len(FAILS)))
    if FAILS:
        print('FAILED:', ', '.join(FAILS))
        sys.exit(1)


if __name__ == '__main__':
    main()
