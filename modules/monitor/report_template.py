# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
企业级报告模板配置模块（全局公共，不绑定 SLA 单一报表）。

设计要点
--------
- **全局公共**：本模块只描述「报告长什么样」（模板模式、品牌字段、排版），
  不依赖 SLA 统计逻辑；未来巡检报告、容量报告等可复用同一套配置与渲染元数据。
- **持久化策略**：
  - 结构化配置存入主配置文件 ``dbc_config.json`` 的 ``report_template`` 节点
    （路径锚定 ``DATA_DIR``，与 instances.db 同域；Docker 重建/打包升级不丢失），
    读写模式与 ``modules/notify`` 一致：读-改-写只替换本节点、原子写回。
  - 企业 Logo 二进制单独存 ``data/report_logo/logo.bin``（图片属二进制资产，
    不混入 JSON；独立文件便于替换且不污染配置结构）。内嵌报告时转 data URI。
- **三种模板模式**（品牌展示隔离机制）：
  - standard（标准报告）：品牌开关默认全部关闭，使用默认业务标题与默认主色；
  - enterprise（企业定制）：不显示 RaccoonX Logo 及非必要的平台品牌名称，
    按已填内容展示企业 Logo/企业名称/自定义页脚，报告标题用企业自定义
    标题（为空时用默认业务标题「数据库运行可用性分析报告」，不附加
    RaccoonX 品牌后缀），保留企业自定义主色；
  - original（原始品牌）：强制展示 RaccoonX Logo/名称/版本/社区版/标语，
    恢复默认标题与主色，``<title>`` 保留 `` - RaccoonX`` 后缀。
  模式是渲染预设，品牌开关覆盖规则按模式区分（见 ``build_render_meta``）：
  - enterprise：企业品牌三项开关（Logo/名称/页脚）全为默认（关）时，
    按已填内容自动开启；用户已有任意自定义勾选（True）则以用户值为准。
    配置会把所有开关补默认 False，服务端无法区分「显式关闭」与「未设置」，
    故三项全关一律按默认态推导；要单独隐藏某项须改用 standard 模式。
  - standard：保持开关原值（默认全关，即无品牌报告）；
  - original：无条件强制开启 5 项平台品牌开关（Logo/名称/版本/版次/标语），
    **会覆盖用户在该模式下的自定义勾选**——这是「原始品牌」模式的明确语义：
    选择 original 即代表要完整恢复平台品牌展示，不提供在该模式下隐藏
    平台品牌的选项；如需隐藏请改用 standard / enterprise 模式。
  必要的版权声明（页脚最小署名行）在所有模式保留——版权声明与视觉品牌
  展示分离，不删除许可证要求保留的版权及归属声明。
- **安全**：Logo 上传校验文件类型/大小，SVG 做安全净化（剥离脚本、事件属性、
  危险协议与容器元素），杜绝嵌入可执行内容；配置字段白名单过滤，未知键忽略。
- **口径忠实**：本模块只提供渲染元数据（模式/品牌/企业字段），不触碰任何
  统计计算；报告中的数字始终来自 ``build_sla_report`` 等统计模块。
"""

import base64
import datetime
import json
import os
import re
from pathlib import Path

from modules.core.paths import DBC_CONFIG_PATH, DATA_DIR

# ── 常量 ────────────────────────────────────────────────────────────────────

#: 三种报告模板模式（key → 中文名）
TEMPLATE_MODES = {
    'standard': '标准报告模式',
    'enterprise': '企业定制模式',
    'original': '原始品牌模式',
}

#: 报告类型注册表（key → 中文名）。仅登记项目中真实具备报告生成/导出
#: 能力的类型（2026-12-15 源码核查结论），尚无报告生成功能的功能不列入：
#: - sla:         SLA 在线率报表 — Excel/CSV/HTML 导出 + PDF 报告页（/report/sla）
#: - inspection:  数据库巡检报告 — DOCX 生成 + PDF 转换（modules/web/pdf_export）
#: - awr:         AWR 分析报告 — Word DOCX 生成（modules/web/build_awr_word_report）
#: - dm8_offline: DM8 离线存储检查报告 — Word DOCX 生成（generate_offline_report_word）
REPORT_TYPES = {
    'sla': 'SLA 在线率报表',
    'inspection': '数据库巡检报告',
    'awr': 'AWR 分析报告',
    'dm8_offline': 'DM8 离线存储检查报告',
}

#: 各报告类型独立配置的 enterprise 字段（其余 enterprise 字段属全局品牌
#: 配置，跨报告类型复用：企业名称/部门/宣传语/报告编号/密级/主色调/
#: 排版方向/Logo）。
_PER_REPORT_ENTERPRISE_KEYS = (
    'report_title', 'report_title_en',
    'prepared_by', 'reviewed_by', 'header_text', 'footer_text',
)

#: 各报告类型独立配置 enterprise 字段的长度上限（与全局字段口径一致）
_PER_REPORT_ENTERPRISE_MAXLEN = {
    'report_title': 120, 'report_title_en': 160,
    'prepared_by': 60, 'reviewed_by': 60,
    'header_text': 160, 'footer_text': 160,
}

#: 9 项独立品牌显示开关（key → 默认值；全部默认关闭 = 标准无品牌报告模式）。
#: 开启原始品牌展示能力时，须保留原项目许可证及署名（AGENTS.md 约束）。
BRAND_TOGGLES = {
    'show_enterprise_logo': False,   # 企业 Logo
    'show_enterprise_name': False,   # 企业名称
    'show_platform_logo': False,     # 平台 Logo（RaccoonX 品牌 PNG）
    'show_platform_name': False,     # 平台品牌名（RaccoonX）
    'show_version': False,           # 平台版本号
    'show_edition': False,           # community 社区版标识
    'show_slogan': False,            # 平台宣传语
    'show_staff_info': False,        # 编制及审核信息
    'show_custom_footer': False,     # 自定义页脚文本
}

#: 平台品牌开关：原始品牌模式预设展示，标准/企业模式预设隐藏（用户可再自定义）。
PLATFORM_BRAND_TOGGLES = (
    'show_platform_logo', 'show_platform_name', 'show_version',
    'show_edition', 'show_slogan',
)

#: 企业品牌开关：企业定制模式按已填内容自动开启（预设，用户可再自定义）。
ENTERPRISE_BRAND_TOGGLES = ('show_enterprise_logo', 'show_enterprise_name')

#: 默认配置（所有可选项都有默认值，不硬编码任何企业信息）
DEFAULT_CONFIG = {
    'mode': 'standard',
    'brand': dict(BRAND_TOGGLES),
    'enterprise': {
        'logo_data': '',                 # 仅存 data URI 或空；二进制在 logo.bin
        'enterprise_name': '',
        'department': '',
        'report_title': '',              # 报告标题（空 → 用默认「数据库运行可用性分析报告」）
        'report_title_en': '',           # 报告副标题
        'slogan_text': '',               # 平台宣传语（空 → 用默认标语）
        'report_no': '',                 # 报告编号
        'prepared_by': '',               # 编制人员
        'reviewed_by': '',               # 审核人员
        'primary_color': '#0A2A6E',      # 报告主色调（默认深蓝）
        'header_text': '',               # 自定义页眉文本
        'footer_text': '',               # 自定义页脚文本
        'confidentiality': '',           # 报告密级（空 → 不显示密级徽章）
        'page_orientation': 'landscape',  # A4 横纵向：landscape / portrait
    },
}

#: 保存时允许的顶层键（白名单）
_CONFIG_KEYS = ('mode', 'brand', 'enterprise')

#: Logo 上传限制
MAX_LOGO_BYTES = 1024 * 1024  # 1 MB
ALLOWED_LOGO_TYPES = {
    'image/png': 'png',
    'image/jpeg': 'jpg',
    'image/svg+xml': 'svg',
}

#: 默认导出文件名前缀（标准模式不含任何品牌前缀）
DEFAULT_FILE_NAME_PREFIX = '数据库运行可用性分析报告'

#: Logo 存储路径（独立二进制文件，不进 git）
LOGO_DIR = DATA_DIR / 'report_logo'
LOGO_FILE = LOGO_DIR / 'logo.bin'

#: 合法主色调（hex #RGB 或 #RRGGBB）
_COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$|^#[0-9A-Fa-f]{3}$')

#: 允许的页面方向
_ORIENTATIONS = ('landscape', 'portrait')


# ── 底层读写（与 modules/notify 相同的健壮模式）──────────────────────────────

def _read_config_file():
    """读 dbc_config.json；瞬时损坏时重试一次；文件持续不可读返回 None。

    返回 None 表示「不要写入」（调用方应放弃保存而不是覆盖坏文件）。
    """
    for attempt in (0, 1):
        try:
            with open(DBC_CONFIG_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (json.JSONDecodeError, OSError, ValueError):
            if attempt == 1:
                return None
            # 瞬时损坏：短暂等待后重试一次（可能被并发写占用）
            import time
            time.sleep(0.2)


def _atomic_write_json(path, data):
    """临时文件 + os.replace 原子写，避免写一半崩溃导致配置损坏。"""
    tmp = Path(str(path) + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(str(tmp), str(path))


def _load_raw():
    """读配置文件的 report_template 节点原始 dict（不做默认值合并）。"""
    data = _read_config_file()
    if data is None:
        return None
    node = data.get('report_template')
    return node if isinstance(node, dict) else {}


def _merge_defaults(node):
    """把节点与默认配置深度合并（未知键丢弃，缺失键取默认）。"""
    node = node or {}
    mode = node.get('mode')
    if mode not in TEMPLATE_MODES:
        mode = DEFAULT_CONFIG['mode']
    brand_in = node.get('brand') or {}
    brand = {}
    for k, default in BRAND_TOGGLES.items():
        brand[k] = bool(brand_in.get(k, default))
    ent_in = node.get('enterprise') or {}
    ent = {}
    ent['enterprise_name'] = _text(ent_in.get('enterprise_name'), 100)
    ent['department'] = _text(ent_in.get('department'), 100)
    ent['report_title'] = _text(ent_in.get('report_title'), 120)
    ent['report_title_en'] = _text(ent_in.get('report_title_en'), 160)
    ent['slogan_text'] = _text(ent_in.get('slogan_text'), 160)
    ent['report_no'] = _text(ent_in.get('report_no'), 60)
    ent['prepared_by'] = _text(ent_in.get('prepared_by'), 60)
    ent['reviewed_by'] = _text(ent_in.get('reviewed_by'), 60)
    ent['header_text'] = _text(ent_in.get('header_text'), 160)
    ent['footer_text'] = _text(ent_in.get('footer_text'), 160)
    ent['confidentiality'] = _text(ent_in.get('confidentiality'), 30)
    color = ent_in.get('primary_color')
    if not (isinstance(color, str) and _COLOR_RE.match(color)):
        color = DEFAULT_CONFIG['enterprise']['primary_color']
    ent['primary_color'] = color
    orient = ent_in.get('page_orientation')
    ent['page_orientation'] = orient if orient in _ORIENTATIONS else 'landscape'
    return {'mode': mode, 'brand': brand, 'enterprise': ent}


def _merge_report_node(node):
    """清洗单个报告类型独立配置节点（只保留白名单字段）。

    独立节点只覆盖它显式声明的字段；未声明字段在 ``resolve_config`` 中
    继承全局配置。未知键丢弃，字段清洗与全局节点同口径。
    """
    node = node if isinstance(node, dict) else {}
    out = {}
    mode = node.get('mode')
    if mode in TEMPLATE_MODES:
        out['mode'] = mode
    brand_in = node.get('brand')
    if isinstance(brand_in, dict):
        brand = {k: bool(brand_in[k]) for k in BRAND_TOGGLES
                 if k in brand_in}
        if brand:
            out['brand'] = brand
    ent_in = node.get('enterprise')
    if isinstance(ent_in, dict):
        ent = {}
        for k in _PER_REPORT_ENTERPRISE_KEYS:
            if k in ent_in:
                ent[k] = _text(ent_in.get(k),
                               _PER_REPORT_ENTERPRISE_MAXLEN[k])
        if ent:
            out['enterprise'] = ent
    return out


def resolve_config(report_type=None):
    """合并全局配置与报告类型独立配置，返回该报告类型的生效配置。

    继承规则（全局品牌配置 + 各报告独立模板配置机制）：
    - 全局节点（mode/brand/enterprise）跨报告类型复用；
    - ``reports.<type>`` 独立节点只覆盖显式声明的字段（mode/brand/报告
      标题/副标题/编制审核人员/页眉页脚），未声明字段继承全局；
    - 类型无独立节点（含旧版无 reports 节点的配置）→ 原样返回全局配置，
      完全向后兼容既有已保存的企业信息。
    """
    raw = _load_raw() or {}
    base = _merge_defaults(raw)
    if not report_type:
        return base
    reports = raw.get('reports')
    rep = reports.get(report_type) if isinstance(reports, dict) else None
    if not isinstance(rep, dict):
        return base
    rep = _merge_report_node(rep)
    out = dict(base)
    if 'mode' in rep:
        out['mode'] = rep['mode']
    if 'brand' in rep:
        out['brand'] = {**base['brand'], **rep['brand']}
    if 'enterprise' in rep:
        out['enterprise'] = {**base['enterprise'], **rep['enterprise']}
    return out


def _text(v, maxlen):
    """字符串字段清洗：非 str → 空串；strip + 截断。"""
    if not isinstance(v, str):
        return ''
    return v.strip()[:maxlen]


# ── 对外 API ─────────────────────────────────────────────────────────────────

def get_config(report_type=None):
    """返回合并默认值后的完整配置（含 Logo 存在性信息，供前端回显）。

    传入 report_type 时返回该报告类型的生效配置（全局品牌 + 类型独立
    覆盖），并附带 report_type / available_types 供前端渲染报告类型
    选择器。不传时按全局配置返回（report_type 缺省为 sla）。
    """
    cfg = resolve_config(report_type)
    cfg['report_type'] = (report_type if report_type in REPORT_TYPES
                          else next(iter(REPORT_TYPES)))
    cfg['available_types'] = [
        {'key': k, 'label': v} for k, v in REPORT_TYPES.items()]
    logo_info = {'exists': False, 'type': '', 'data_uri': ''}
    if LOGO_FILE.exists():
        try:
            st = LOGO_FILE.stat()
            logo_info['exists'] = True
            logo_info['size'] = st.st_size
            mime = _sniff_logo_type(_read_logo_bytes())
            logo_info['type'] = mime.split('/')[-1] if mime else ''
            uri = load_logo_data_uri()
            if uri:
                logo_info['data_uri'] = uri
        except OSError:
            pass
    cfg['logo'] = logo_info
    return cfg


def save_config(cfg, report_type=None):
    """保存配置（白名单字段；只替换 report_template 节点）。

    全局品牌配置 + 各报告独立模板配置机制：
    - 全局字段（企业名称/部门/宣传语/报告编号/密级/主色调/排版方向/Logo）
      写入全局节点，跨报告类型复用；
    - 传入合法 report_type 时，mode/brand 及标题/副标题/编制审核人员/
      页眉页脚另写入 ``reports.<type>`` 独立节点，不影响其他报告类型；
    - 旧版无 reports 节点的配置照常兼容（独立节点缺失时继承全局）。

    成功返回合并默认值后的完整配置 dict，失败返回 None（含日志）。
    配置文件持续不可读时放弃保存，不覆盖原文件。
    """
    if not isinstance(cfg, dict):
        return None
    merged = {}
    for k in _CONFIG_KEYS:
        if k in cfg:
            merged[k] = cfg[k]
    if not merged:
        return None
    data = _read_config_file()
    if data is None:
        return None
    old = data.get('report_template') or {}
    node = _merge_defaults({**old, **merged})
    # 保留并清洗既有的报告类型独立节点（旧版配置无此节点时置空字典）
    old_reports = old.get('reports')
    if isinstance(old_reports, dict):
        node['reports'] = {k: _merge_report_node(v)
                           for k, v in old_reports.items()
                           if isinstance(v, dict)}
    else:
        node['reports'] = {}
    # 报告类型独立配置：mode/brand 及独立 enterprise 字段拆分写入 reports.<type>
    if report_type and report_type in REPORT_TYPES:
        # 全局 mode/brand 保持为无独立节点类型的继承默认值，不随单类型
        # 保存漂移（各报告类型的 mode/brand 只写入 reports.<type>）
        old_mode = old.get('mode')
        node['mode'] = (old_mode if old_mode in TEMPLATE_MODES
                        else DEFAULT_CONFIG['mode'])
        old_brand = old.get('brand')
        if isinstance(old_brand, dict):
            node['brand'] = {k: bool(old_brand.get(k, default))
                             for k, default in BRAND_TOGGLES.items()}
        rep_in = {}
        if 'mode' in merged:
            rep_in['mode'] = merged['mode']
        if 'brand' in merged:
            rep_in['brand'] = merged['brand']
        ent_in = merged.get('enterprise')
        if isinstance(ent_in, dict):
            rep_ent = {k: ent_in[k] for k in _PER_REPORT_ENTERPRISE_KEYS
                       if k in ent_in}
            if rep_ent:
                rep_in['enterprise'] = rep_ent
        rep_node = _merge_report_node(rep_in)
        if rep_node:
            node['reports'][report_type] = rep_node
    data['report_template'] = node
    try:
        _atomic_write_json(DBC_CONFIG_PATH, data)
    except OSError:
        return None
    return node


def reset_config(report_type=None):
    """恢复默认配置并删除已存 Logo；返回恢复后的配置。

    全局节点与各报告类型独立节点（reports.*）一并恢复默认。
    读取失败保护与 save_config 同口径：配置文件持续不可读（返回 None）
    时跳过写入，避免用仅含默认值的空配置覆盖原有其他配置节点；
    Logo 仍被删除，返回值仍为合并默认后的配置（下次读取按默认合并）。
    传入 report_type 时返回该报告类型的生效配置（供前端回显当前类型）。
    """
    data = _read_config_file()
    if data is not None:
        reset_node = _merge_defaults({})
        reset_node['reports'] = {}  # 同时清空各报告类型独立配置
        data['report_template'] = reset_node
        try:
            _atomic_write_json(DBC_CONFIG_PATH, data)
        except OSError:
            pass  # 恢复默认失败不阻断（下次读取仍按默认合并）
    delete_logo()
    return get_config(report_type)


# ── Logo 存储 ─────────────────────────────────────────────────────────────────

def _read_logo_bytes():
    try:
        with open(LOGO_FILE, 'rb') as f:
            return f.read()
    except OSError:
        return b''


def _sniff_logo_type(raw):
    """按文件头魔数二次校验（不信任浏览器上报的 mimetype）。"""
    if not raw:
        return ''
    if raw[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if raw[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    try:
        text = raw[:512].decode('utf-8')
    except UnicodeDecodeError:
        return ''
    if '<svg' in text.lower():
        return 'image/svg+xml'
    return ''


def _sanitize_svg(text):
    """SVG 安全净化：剥离脚本、事件属性、危险协议与容器元素。

    规则（按序应用）：
    1. 删除 <script>…</script> 整段；
    2. 删除 on* 事件属性（onclick=… 等）；
    3. 把 javascript: / vbscript: / data:text/html 等危险协议替换为空；
    4. 删除可携带脚本的容器元素：foreignObject / use / iframe / embed / object /
       animate / set / handler；
    5. 删除 CSS expression()（旧式 IE 动态求值）；
    6. 删除 @import 外部样式表引入（可携带远程样式/脚本）；
    7. href / xlink:href 外部资源引用：仅保留 data: URI 与相对引用，
       http(s)://、协议相对 //、mailto: 等外部协议置空（纵深防御）。
    """
    text = re.sub(r'<script\b[^>]*>.*?</script\s*>', '', text,
                  flags=re.I | re.S)
    text = re.sub(r'\son\w+\s*=\s*"[^"]*"', '', text)
    text = re.sub(r"\son\w+\s*=\s*'[^']*'", '', text)
    text = re.sub(r'\son\w+\s*=\s*[^\s>]+', '', text)
    text = re.sub(r'(javascript|vbscript)\s*:', '', text, flags=re.I)
    text = re.sub(r'data\s*:\s*text/html', 'data:', text, flags=re.I)
    for tag in ('foreignobject', 'use', 'iframe', 'embed', 'object',
                'animate', 'set', 'handler'):
        text = re.sub(r'<%s\b[^>]*>.*?</%s\s*>' % (tag, tag), '', text,
                      flags=re.I | re.S)
        text = re.sub(r'<%s\b[^>]*/>' % tag, '', text, flags=re.I)
    text = re.sub(r'expression\s*\([^)]*\)', '', text, flags=re.I)
    # 6. @import 外部样式表引入（纵深防御：阻断远程样式/脚本携带）
    text = re.sub(r'@import\b[^;]*;?', '', text, flags=re.I)
    # 7. href / xlink:href 外部资源引用（仅保留 data: 与相对引用）
    text = re.sub(
        r'\b(xlink:href|href)\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)',
        lambda m: m.group(0) if _safe_href_value(m.group(2))
        else '%s=""' % m.group(1),
        text, flags=re.I)
    return text


def _safe_href_value(v):
    """href/xlink:href 属性值安全判定：保留 data: 与相对引用，拦截外部协议。

    放行：data: URI、#fragment、相对路径（/images/x.svg、logo.svg、?q=1）。
    拦截：http(s)://、ftp:// 等含 ``://`` 的协议、协议相对 ``//host/path``、
    mailto:/tel: 等其他带协议前缀的引用（Logo 场景无需外部链接）。
    """
    v = (v or '').strip().strip('"\'').strip().lower()
    if not v:
        return True
    if v.startswith(('data:', '#')):
        return True
    if v.startswith('//') or '://' in v:
        return False
    if re.match(r'^[a-z][a-z0-9+.-]*:', v):
        return False
    return True


def save_logo(content, mimetype):
    """校验并保存企业 Logo。返回 (True, 消息) 或 (False, 消息)。

    校验链：mimetype 白名单 → 大小上限 → 文件头魔数二次校验 →
    SVG 安全净化 → 原子落盘。
    """
    if not content:
        return False, 'Logo 文件内容为空'
    mime = (mimetype or '').split(';')[0].strip().lower()
    if mime not in ALLOWED_LOGO_TYPES:
        return False, ('不支持的 Logo 文件类型：%s（仅支持 PNG / JPG / SVG）'
                       % (mimetype or '未知'))
    if len(content) > MAX_LOGO_BYTES:
        return False, 'Logo 文件过大（上限 %d KB），请压缩后重试' % (
            MAX_LOGO_BYTES // 1024)
    sniffed = _sniff_logo_type(content)
    if not sniffed:
        return False, 'Logo 文件内容无法识别（文件头校验失败），请重新导出后再上传'
    if sniffed == 'image/svg+xml':
        try:
            text = content.decode('utf-8')
        except UnicodeDecodeError:
            return False, 'SVG Logo 必须为 UTF-8 文本编码'
        content = _sanitize_svg(text).encode('utf-8')
    try:
        LOGO_DIR.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(LOGO_FILE) + '.tmp')
        with open(tmp, 'wb') as f:
            f.write(content)
        os.replace(str(tmp), str(LOGO_FILE))
    except OSError as e:
        return False, 'Logo 写入失败：%s' % e
    ext = ALLOWED_LOGO_TYPES[sniffed]
    return True, '企业 Logo 已上传（%s，%d KB）' % (ext.upper(), len(content) // 1024 + 1)


def load_logo_data_uri():
    """读取 Logo 并转 data URI（供内嵌报告与界面预览）；无 Logo 返回 ''。"""
    raw = _read_logo_bytes()
    if not raw:
        return ''
    mime = _sniff_logo_type(raw) or 'image/png'
    if mime == 'image/svg+xml':
        try:
            raw = _sanitize_svg(raw.decode('utf-8')).encode('utf-8')
        except UnicodeDecodeError:
            return ''
    b64 = base64.b64encode(raw).decode('ascii')
    return 'data:%s;base64,%s' % (mime, b64)


def delete_logo():
    """删除已存企业 Logo（幂等）。"""
    try:
        if LOGO_FILE.exists():
            os.remove(str(LOGO_FILE))
    except OSError:
        pass


# ── 渲染元数据组装（供 app.py 导出/报告页调用）───────────────────────────────

def merge_preview_config(cfg, report_type=None):
    """把表单草稿合并到已保存配置，仅用于实时预览（不落盘）。

    ``get_config(report_type)`` 已包含 Logo 存在性信息；这里只覆盖
    mode / brand / enterprise 三个白名单节点，未知键丢弃，字段清洗沿用
    ``_merge_defaults``，与保存路径口径完全一致。草稿中的 report_type
    键仅用于选择继承基线（全局 + 类型独立覆盖），不写入配置节点。
    """
    if isinstance(cfg, dict) and not report_type:
        draft_type = cfg.get('report_type')
        if isinstance(draft_type, str) and draft_type in REPORT_TYPES:
            report_type = draft_type
    base = get_config(report_type)
    if not isinstance(cfg, dict):
        return base
    merged = {}
    for k in _CONFIG_KEYS:
        if k in cfg:
            merged[k] = cfg[k]
    node = _merge_defaults({**base, **merged})
    node['logo'] = base.get('logo') or {'exists': False, 'type': '', 'data_uri': ''}
    node['report_type'] = base.get('report_type')
    node['available_types'] = base.get('available_types')
    return node


def apply_mode_preset(cfg):
    """按模板模式生成实际渲染用配置（不修改传入 cfg，不落盘）。

    品牌显示 9 项开关一律以用户保存值（或实时预览草稿）为准：模板模式只是
    切换模式时的一次性预设（前端 rtApplyModePreset 负责套用），服务端不再
    强制覆盖，否则用户在「品牌显示控制」里的自定义勾选会在导出时被悄悄还原。
    模式仍决定标题/主色调口径：
    - standard / original：恢复默认报告标题与主色调（干净报告）。
    - enterprise：保留企业自定义标题与主色调。
    品牌隔离的默认态补全（enterprise 按内容开企业品牌开关、original 强制
    开平台品牌开关）在 ``build_render_meta`` 中执行，预览与导出共用。
    """
    cfg = cfg or {}
    mode = cfg.get('mode')
    if mode not in TEMPLATE_MODES:
        mode = DEFAULT_CONFIG['mode']
    raw_brand = cfg.get('brand') or {}
    brand = {}
    for k, default in BRAND_TOGGLES.items():
        brand[k] = bool(raw_brand.get(k, default))
    ent = dict(cfg.get('enterprise') or {})
    if mode in ('standard', 'original'):
        ent['report_title'] = ''
        ent['report_title_en'] = ''
        ent['primary_color'] = DEFAULT_CONFIG['enterprise']['primary_color']
    return mode, brand, ent


def preset_brand_for_mode(mode, cfg=None, logo_uri=None):
    """按模板模式生成 9 项品牌开关预设，口径与前端 rtApplyModePreset 一致。

    供导出/报告页临时切换模式时重置品牌开关使用：报告模板页保存的开关
    只属于它自己那个模式，不能被别的模式继承。本函数不读盘、不修改 cfg。

    - standard：全关（无品牌报告）；
    - enterprise：按已填内容开企业 Logo / 企业名称；
    - original：只开 5 项平台品牌开关，企业品牌保持关闭。
    """
    brand = {k: False for k in BRAND_TOGGLES}
    if mode == 'enterprise':
        ent = (cfg or {}).get('enterprise') or {}
        brand['show_enterprise_logo'] = bool(logo_uri)
        brand['show_enterprise_name'] = bool(
            str(ent.get('enterprise_name') or '').strip())
    elif mode == 'original':
        for k in PLATFORM_BRAND_TOGGLES:
            brand[k] = True
    return brand


def build_render_meta(report, from_ts, to_ts, group_label='', cfg=None):
    """组装 render_sla_html 所需的模板渲染元数据。

    :param cfg: 可选，已合并好的配置（实时预览用未保存草稿）；None 时读已保存配置。
    返回 dict：mode / brand（9 开关）/ enterprise（品牌字段）/
    logo_data_uri（内嵌 data URI，无 Logo 为 ''）。
    不修改 report 中的任何统计数字。

    品牌展示隔离（预览 / HTML 导出 / PDF 报告页共用同一入口，保证一致）：
    - standard：品牌开关保持用户配置原值（默认全关，即无品牌报告）。
    - enterprise：仅当 3 项企业品牌开关（Logo/名称/自定义页脚）全为默认
      （关）时，按已填内容自动开启；用户已勾选其中任意一项则以用户值为
      准。其余无关开关（如 show_staff_info）不参与该判断，避免用户勾选
      编制信息后企业 Logo/名称意外不再自动展示。注意配置结构会把所有开关
      补默认 False，服务端无法区分「显式关闭」与「未设置」，因此三项全关
      一律视为默认态并按内容推导；要单独隐藏某项须先开启任意一项进入
      自定义态，或改用 standard 模式。
    - original：无条件强制开启 5 项平台品牌开关（Logo/名称/版本/版次/
      标语），覆盖用户自定义值。原始品牌模式的语义就是完整恢复平台品牌，
      选择该模式即放弃在该模式下隐藏平台品牌的能力。
    """
    cfg = cfg or get_config()
    mode, brand, ent = apply_mode_preset(cfg)
    raw_brand = cfg.get('brand') if isinstance(cfg.get('brand'), dict) else {}
    logo_uri = load_logo_data_uri()
    ent_brand_keys = ('show_enterprise_logo', 'show_enterprise_name',
                      'show_custom_footer')
    if mode == 'enterprise' and not any(
            bool(raw_brand.get(k)) for k in ent_brand_keys):
        # 企业定制模式：按已填内容自动开启企业品牌开关
        brand['show_enterprise_logo'] = bool(logo_uri)
        brand['show_enterprise_name'] = bool(
            (ent.get('enterprise_name') or '').strip())
        brand['show_custom_footer'] = bool(
            (ent.get('footer_text') or '').strip())
    elif mode == 'original':
        # 原始品牌模式：无条件恢复平台品牌元素（版权署名行始终保留）
        for k in ('show_platform_logo', 'show_platform_name',
                  'show_version', 'show_edition', 'show_slogan'):
            brand[k] = True
    meta = {
        'mode': mode,
        'brand': brand,
        'enterprise': ent,
        'logo_data_uri': logo_uri if brand.get('show_enterprise_logo') else '',
    }
    return meta


def build_file_name(prefix, group_code, from_ts, to_ts):
    """拼接默认导出文件名：数据库运行可用性分析报告_ALL_20261110_20261210。

    prefix 为空时用 DEFAULT_FILE_NAME_PREFIX；日期段为 YYYYMMDD。
    """
    prefix = (prefix or '').strip() or DEFAULT_FILE_NAME_PREFIX
    try:
        d_from = datetime.datetime.fromtimestamp(float(from_ts)).strftime('%Y%m%d')
        d_to = datetime.datetime.fromtimestamp(float(to_ts)).strftime('%Y%m%d')
    except (TypeError, ValueError, OSError, OverflowError):
        today = datetime.datetime.now().strftime('%Y%m%d')
        d_from = d_to = today
    return '%s_%s_%s_%s' % (prefix, (group_code or 'ALL').upper(), d_from, d_to)
