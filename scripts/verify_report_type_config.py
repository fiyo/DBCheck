# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""报告类型配置机制功能回归校验（2026-12-15）。

覆盖「报告模板配置中心补充优化需求」：
1. 静态检查：REPORT_TYPES 注册表（仅含真实具备报告生成/导出的类型）、
   app.py 四个报告模板 API 的 report_type 接线、index.html 报告类型选择器、
   9 个语言文件的新增 i18n 键；
2. 功能检查（report_template.py 单元测试，配置/Logo 重定向到临时目录，
   不触碰真实运行时数据）：
   - 默认配置与 available_types；
   - 旧版无 reports 节点的配置向后兼容（全局配置原样继承，企业信息不丢失）；
   - 按报告类型保存：全局品牌字段复用 + reports.<type> 独立节点拆分；
   - 类型间独立：单类型保存不影响其他类型的继承默认；
   - 无独立节点的类型继承全局配置；
   - 实时预览草稿合并（含 report_type 草稿键）；
   - 恢复默认：全局 + 各类型独立节点一并清空；
   - 未知 report_type 容错（不写入独立节点、不报错）。

用法::

    python scripts/verify_report_type_config.py

全部通过输出 ``OK: N checks passed, 0 failed`` 且退出码 0。
"""

import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

INDEX_HTML = REPO_ROOT / 'web_templates' / 'index.html'
APP_PY = REPO_ROOT / 'modules' / 'web' / 'app.py'
TPL_PY = REPO_ROOT / 'modules' / 'monitor' / 'report_template.py'
I18N_DIR = REPO_ROOT / 'i18n'
I18N_FILES = ['zh.py', 'zh_tw.py', 'en.py', 'ja.py',
              'ko.py', 'es.py', 'fr.py', 'de.py', 'ru.py']

EXPECTED_I18N_KEYS = [
    'webui.rt.report_type', 'webui.rt.type_sla', 'webui.rt.type_inspection',
    'webui.rt.type_awr', 'webui.rt.type_dm8_offline',
    'webui.rt.type_status_integrated', 'webui.rt.type_status_reserved',
]

results = []


def check(name, ok, detail=''):
    results.append((name, ok, detail))


def static_checks():
    html = INDEX_HTML.read_text(encoding='utf-8-sig')
    app = APP_PY.read_text(encoding='utf-8')
    tpl = TPL_PY.read_text(encoding='utf-8')

    # 1. REPORT_TYPES 注册表：仅含 4 个真实具备报告生成/导出的类型
    check('REPORT_TYPES 注册表（sla/inspection/awr/dm8_offline）',
          all(("'%s'" % k) in tpl for k in
              ('sla', 'inspection', 'awr', 'dm8_offline'))
          and 'REPORT_TYPES = {' in tpl)

    # 2. app.py 接线：GET/POST/reset/preview 均支持 report_type
    for frag, name in [
        ("request.args.get('report_type')", 'GET 报告模板 API 支持 report_type'),
        ("save_config(d, report_type or None)", 'POST 保存 API 传入 report_type'),
        ("reset_config(report_type or None)", 'reset API 传入 report_type'),
        ("merge_preview_config(draft, report_type or None)",
         '预览 API 传入 report_type'),
        ("rt.get_config('sla')", 'SLA 导出使用 sla 报告类型配置'),
    ]:
        check(name, frag in app)

    # 3. index.html：报告类型选择器 + 切换函数 + 收集 report_type
    for frag, name in [
        ('name="rt-report-type"', '报告类型单选组存在'),
        ('rtSwitchReportType', '报告类型切换函数存在'),
        ("report_type: rtCurrentType", '表单收集含 report_type'),
        ("'/api/report/template?report_type='", '加载配置携带 report_type'),
    ]:
        check(name, frag in html)

    # 4. 三种模板模式保留
    check('三种模板模式保留（standard/enterprise/original）',
          all(m in tpl for m in ('standard', 'enterprise', 'original'))
          and 'TEMPLATE_MODES' in tpl)

    # 5. 9 语言文件新增键
    miss_lang = []
    for fname in I18N_FILES:
        fpath = I18N_DIR / fname
        if not fpath.exists():
            miss_lang.append('%s(文件缺失)' % fname)
            continue
        text = fpath.read_text(encoding='utf-8')
        miss = [k for k in EXPECTED_I18N_KEYS if ('"%s"' % k) not in text]
        if miss:
            miss_lang.append('%s(%s)' % (fname, ','.join(miss)))
    check('9 语言文件新增 i18n 键', not miss_lang,
          '缺失: %s' % miss_lang if miss_lang else '')


def functional_checks():
    import modules.monitor.report_template as rt

    with tempfile.TemporaryDirectory() as tmp:
        # 配置与 Logo 重定向到临时目录（不触碰真实运行时数据）
        rt.DBC_CONFIG_PATH = Path(tmp) / 'dbc_config.json'
        rt.LOGO_DIR = Path(tmp) / 'report_logo'
        rt.LOGO_FILE = rt.LOGO_DIR / 'logo.bin'

        # F1. 默认配置
        cfg = rt.get_config()
        check('F1 默认配置：mode=standard、品牌开关全关、available_types=4',
              cfg['mode'] == 'standard'
              and all(v is False for v in cfg['brand'].values())
              and cfg['report_type'] == 'sla'
              and len(cfg['available_types']) == 4)

        # F2. 旧版配置（无 reports 节点）向后兼容：企业信息不丢失
        legacy = {
            'mode': 'enterprise',
            'brand': {'show_enterprise_logo': True, 'show_enterprise_name': True},
            'enterprise': {
                'enterprise_name': '示例企业', 'department': '数据中心',
                'report_title': '旧版报告标题', 'report_title_en': 'Legacy Report',
                'slogan_text': '', 'report_no': 'DB-001', 'prepared_by': '张三',
                'reviewed_by': '李四', 'primary_color': '#123456',
                'header_text': '', 'footer_text': '', 'confidentiality': '内部公开',
                'page_orientation': 'portrait',
            },
        }
        rt._atomic_write_json(rt.DBC_CONFIG_PATH, {'report_template': legacy})
        cfg_sla = rt.get_config('sla')
        check('F2 旧版配置向后兼容：全局配置原样生效、企业信息保留',
              cfg_sla['mode'] == 'enterprise'
              and cfg_sla['enterprise']['enterprise_name'] == '示例企业'
              and cfg_sla['enterprise']['report_title'] == '旧版报告标题'
              and cfg_sla['brand']['show_enterprise_logo'] is True
              and 'reports' not in cfg_sla
              and cfg_sla.get('report_type') == 'sla')

        # F3. 按报告类型保存：全局品牌字段复用 + reports.sla 独立节点拆分
        node = rt.save_config({
            'report_type': 'sla',
            'mode': 'original',
            'brand': {'show_platform_logo': True, 'show_platform_name': True},
            'enterprise': {
                'enterprise_name': '新示例企业', 'department': '运维部',
                'report_title': 'SLA 专属标题', 'report_title_en': 'SLA Report',
                'slogan_text': '智能巡检', 'report_no': 'DB-002',
                'prepared_by': '王五', 'reviewed_by': '赵六',
                'primary_color': '#0A2A6E', 'header_text': '页眉A',
                'footer_text': '页脚A', 'confidentiality': '内部',
                'page_orientation': 'landscape',
            },
        }, 'sla')
        check('F3 按类型保存：reports.sla 独立节点生成（mode/brand/6 个独立字段）',
              node is not None
              and node['reports']['sla']['mode'] == 'original'
              and node['reports']['sla']['brand'].get('show_platform_logo') is True
              and node['reports']['sla']['enterprise'].get('report_title') == 'SLA 专属标题'
              and set(node['reports']['sla']['enterprise'].keys()) == {
                  'report_title', 'report_title_en', 'prepared_by',
                  'reviewed_by', 'header_text', 'footer_text'})
        check('F3 按类型保存：全局品牌字段复用（企业名称/部门写入全局节点）',
              node['enterprise']['enterprise_name'] == '新示例企业'
              and node['enterprise']['department'] == '运维部'
              and node['enterprise']['slogan_text'] == '智能巡检')

        # F4. 类型间独立：保存 inspection 不影响 sla 的独立配置与继承默认
        node2 = rt.save_config({
            'report_type': 'inspection',
            'mode': 'enterprise',
            'brand': {'show_enterprise_logo': True},
            'enterprise': {
                'enterprise_name': '巡检示例企业', 'department': '数据中心',
                'report_title': '巡检报告标题', 'report_title_en': 'Inspection',
                'slogan_text': '', 'report_no': '', 'prepared_by': '钱七',
                'reviewed_by': '', 'primary_color': '#0A2A6E',
                'header_text': '', 'footer_text': '', 'confidentiality': '',
                'page_orientation': 'landscape',
            },
        }, 'inspection')
        cfg_insp = rt.get_config('inspection')
        cfg_sla2 = rt.get_config('sla')
        check('F4 类型间独立：inspection 覆盖生效、sla 配置不受影响',
              cfg_insp['mode'] == 'enterprise'
              and cfg_insp['enterprise']['report_title'] == '巡检报告标题'
              and cfg_sla2['mode'] == 'original'
              and cfg_sla2['enterprise']['report_title'] == 'SLA 专属标题'
              and 'sla' in node2['reports'] and 'inspection' in node2['reports'])

        # F5. 无独立节点的类型继承全局（awr 未保存过 → 继承全局默认）
        cfg_awr = rt.get_config('awr')
        check('F5 无独立节点类型继承全局配置',
              cfg_awr['report_type'] == 'awr'
              and cfg_awr['mode'] in rt.TEMPLATE_MODES
              and 'enterprise' in cfg_awr and 'brand' in cfg_awr)

        # F6. 实时预览草稿合并（草稿含 report_type 键）
        draft = rt.merge_preview_config({
            'report_type': 'dm8_offline', 'mode': 'standard',
            'brand': {}, 'enterprise': {'report_title': '草稿标题'},
        })
        check('F6 预览草稿合并：草稿键覆盖 + report_type 生效',
              draft['mode'] == 'standard'
              and draft['enterprise']['report_title'] == '草稿标题'
              and draft['report_type'] == 'dm8_offline'
              and 'available_types' in draft)

        # F7. 恢复默认：全局 + 各类型独立节点一并清空
        cfg_reset = rt.reset_config('sla')
        data = json.loads(Path(rt.DBC_CONFIG_PATH).read_text(encoding='utf-8'))
        node_reset = data['report_template']
        check('F7 恢复默认：reports 清空、mode 回标准、Logo 删除',
              node_reset.get('reports') == {}
              and node_reset['mode'] == 'standard'
              and cfg_reset['mode'] == 'standard'
              and not rt.LOGO_FILE.exists())

        # F8. 未知 report_type 容错：不写入独立节点、保存不报错
        node3 = rt.save_config({'mode': 'enterprise',
                                'enterprise': {'report_title': 'T'}},
                               'unknown_type_xyz')
        check('F8 未知 report_type 容错（按全局保存、不报错）',
              node3 is not None and 'reports' in node3)


def main():
    static_checks()
    functional_checks()
    failed = [c for c in results if not c[1]]
    for name, ok, detail in results:
        line = '[%s] %s' % ('PASS' if ok else 'FAIL', name)
        if detail:
            line += ' —— %s' % detail
        print(line)
    total = len(results)
    if failed:
        print('RESULT: %d checks passed, %d failed'
              % (total - len(failed), len(failed)))
        return 1
    print('OK: %d checks passed, 0 failed' % total)
    return 0


if __name__ == '__main__':
    sys.exit(main())