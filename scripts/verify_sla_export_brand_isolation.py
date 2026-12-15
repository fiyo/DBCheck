# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""SLA 报告导出「三种模板模式品牌隔离」回归断言。

背景：导出对话框临时切换 mode 时，旧实现只覆盖 cfg['mode']，品牌开关仍沿用
报告模板页保存值，导致「标准报告版仍有企业 Logo」「原始品牌版企业 Logo 与
平台 Logo 双重展示」。修复后，临时模式与全局模式不同时按模式预设重置 9 项
开关（口径与前端 rtApplyModePreset 一致）。

覆盖：
  [1] preset_brand_for_mode 三模式预设与纯函数性（不改传入 cfg）；
  [2] 与 build_render_meta 联动后三模式品牌开关严格隔离；
  [3] 临时模式等于全局模式时保留用户自定义开关；
  [4] render_sla_html 实际输出中品牌块随模式过滤（精确到元素，非 CSS 文本）。

所有操作在临时沙箱内进行，不触碰真实 data/。

运行：python scripts/verify_sla_export_brand_isolation.py
"""

import atexit
import copy
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_SANDBOX = tempfile.TemporaryDirectory(prefix='verify-sla-brand-')
os.environ['DBCHECK_DATA_DIR'] = str(Path(_SANDBOX.name) / 'data')
atexit.register(_SANDBOX.cleanup)

from modules.monitor import report_template as rt  # noqa: E402
from modules.monitor.sla_html_report import render_sla_html  # noqa: E402

PASSES = []
FAILS = []


def check(name, cond, detail=''):
    print(('  PASS  ' if cond else '  FAIL  ') + name +
          (' | ' + detail if detail else ''))
    if cond:
        PASSES.append(name)
    else:
        FAILS.append(name)


def enabled_brand(meta_brand):
    return sorted(k for k, v in meta_brand.items() if v)


LOGO = 'data:image/png;base64,AAAA'
ENTERPRISE = {
    'enterprise_name': '测试企业有限公司',
    'department': '数据中心',
    'report_title': '企业定制报告',
    'footer_text': '企业页脚',
}

# 模拟用户在报告模板页保存的配置：全局 enterprise 模式、企业品牌开。
SAVED = {
    'mode': 'enterprise',
    'brand': {
        'show_enterprise_logo': True,
        'show_enterprise_name': True,
        'show_custom_footer': False,
        'show_platform_logo': False,
        'show_platform_name': False,
        'show_version': False,
        'show_edition': False,
        'show_slogan': False,
        'show_staff_info': False,
    },
    'enterprise': ENTERPRISE,
}


def render_cfg_for(mode, saved=SAVED):
    """复刻 _sla_render_cfg 的覆盖逻辑（不导入 app.py，避免 Flask 依赖）。"""
    cfg = copy.deepcopy(saved)
    if mode and mode != cfg.get('mode'):
        cfg['brand'] = rt.preset_brand_for_mode(mode, cfg, LOGO)
    if mode:
        cfg['mode'] = mode
    return cfg


def brand_block(html):
    """提取 <div class="rpt-brand..."> 的 inner HTML；无品牌块返回 ''。"""
    m = re.search(r'<div class="rpt-brand[^"]*">(.*?)</div>', html, re.S)
    return m.group(1) if m else ''


def rendered_html_for(mode):
    cfg = render_cfg_for(mode)
    meta = rt.build_render_meta({}, 0, 1, cfg=cfg)
    ctx = {
        'from_ts': 0, 'to_ts': 1, 'generated': '2026-12-15 13:00:00',
        'scope_label': '全部分组', 'group_labels': {}, 'lang': 'zh',
        'version': '26.12.14.1', 'edition': 'community',
    }
    ctx.update(meta)
    return render_sla_html({}, ctx)


def main():
    print('=== [1] preset_brand_for_mode 三模式预设 ===')
    snapshot = copy.deepcopy(SAVED)
    b_std = rt.preset_brand_for_mode('standard', SAVED, LOGO)
    check('standard 全关', not any(b_std.values()), str(enabled_brand(b_std)))
    b_ent = rt.preset_brand_for_mode('enterprise', SAVED, LOGO)
    check('enterprise 开企业 Logo/名称',
          b_ent['show_enterprise_logo'] and b_ent['show_enterprise_name'],
          str(enabled_brand(b_ent)))
    check('enterprise 不开平台品牌',
          not any(b_ent[k] for k in rt.PLATFORM_BRAND_TOGGLES))
    b_orig = rt.preset_brand_for_mode('original', SAVED, LOGO)
    check('original 只开 5 项平台品牌',
          enabled_brand(b_orig) == sorted(rt.PLATFORM_BRAND_TOGGLES),
          str(enabled_brand(b_orig)))
    check('original 不开企业品牌',
          not b_orig['show_enterprise_logo'] and not b_orig['show_enterprise_name'])
    check('预设函数不修改传入 cfg', SAVED == snapshot)
    check('enterprise 无 Logo/无企业名时不开企业品牌',
          not any(rt.preset_brand_for_mode('enterprise', {'enterprise': {}}, '').values()))

    print('=== [2] build_render_meta 三模式严格隔离 ===')
    meta_std = rt.build_render_meta({}, 0, 1, cfg=render_cfg_for('standard'))
    check('standard 导出零品牌', enabled_brand(meta_std['brand']) == [],
          str(enabled_brand(meta_std['brand'])))
    meta_ent = rt.build_render_meta({}, 0, 1, cfg=render_cfg_for('enterprise'))
    check('enterprise 仅企业品牌',
          enabled_brand(meta_ent['brand']) ==
          sorted(['show_enterprise_logo', 'show_enterprise_name']),
          str(enabled_brand(meta_ent['brand'])))
    meta_orig = rt.build_render_meta({}, 0, 1, cfg=render_cfg_for('original'))
    check('original 仅平台品牌',
          enabled_brand(meta_orig['brand']) == sorted(rt.PLATFORM_BRAND_TOGGLES),
          str(enabled_brand(meta_orig['brand'])))

    print('=== [3] 同模式保留用户自定义 ===')
    cfg_same = render_cfg_for('enterprise')
    cfg_same['brand']['show_custom_footer'] = True
    meta_same = rt.build_render_meta({}, 0, 1, cfg=cfg_same)
    check('临时模式=全局模式时不重置开关',
          meta_same['brand']['show_custom_footer'] is True)

    print('=== [4] render_sla_html 实际品牌块 ===')
    b_std_html = brand_block(rendered_html_for('standard'))
    check('标准版品牌块为空', b_std_html.strip() == '', repr(b_std_html[:120]))
    b_ent_html = brand_block(rendered_html_for('enterprise'))
    check('企业版品牌块含企业名', '测试企业有限公司' in b_ent_html,
          repr(b_ent_html[:120]))
    check('企业版品牌块无平台 Logo', 'class="rpt-logo"' not in b_ent_html)
    b_orig_html = brand_block(rendered_html_for('original'))
    check('原始版品牌块含平台 Logo', 'class="rpt-logo"' in b_orig_html)
    check('原始版品牌块含社区版徽标', 'class="bedition"' in b_orig_html)
    check('原始版品牌块无企业名', '测试企业有限公司' not in b_orig_html)

    print('\nRESULT: %d PASS / %d FAIL' % (len(PASSES), len(FAILS)))
    if FAILS:
        print('FAILED:', ', '.join(FAILS))
        sys.exit(1)


if __name__ == '__main__':
    main()
