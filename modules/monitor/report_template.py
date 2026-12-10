# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""
企业级报告模板配置（全局公共模块，独立于具体报表类型）。

设计要点
--------
- 全局公共配置：与 SLA 报表解耦，任何巡检报告（数据库巡检、容量报告等）
  均可复用本模块的配置模型与渲染参数，便于后续扩展。
- 持久化锚定 DATA_DIR：配置存于 ``data/dbc_config.json`` 的 ``report_template``
  节点（与 instances.db / um_rbac.db 同域），Docker 容器重建、打包版升级、
  git 操作均不会丢失用户自定义配置。
- 三种模板模式：
  - ``standard``   标准报告模式（默认）：正式简洁、无平台品牌元素；
  - ``enterprise`` 企业定制模式：企业 Logo/名称/主色调等自定义品牌；
  - ``original``   原始品牌模式：保留 DBCheck/RaccoonX 原始品牌展示。
- 品牌显示开关：企业 Logo、企业名称、平台 Logo、平台品牌名、平台版本号、
  社区版标识、平台宣传语、编制及审核信息、自定义页脚共 9 项，默认全部
  关闭（标准无品牌模式），用户可按需开启。
- Logo 持久化：上传的 Logo 存 ``data/report_logo`` 目录（不进 git），
  报告渲染时以 data URI 内嵌，导出文件离线可显示。
- 安全：Logo 上传做文件类型/大小校验；SVG 强制净化（剥离脚本/事件属性/
  外部引用），防止 SVG 内嵌可执行代码。
- 只读安全：模块本身不做任何高危操作；写配置仅限授权管理员（由 Web 层
  校验 ``session.is_admin``）。
"""

import base64
import datetime
import json
import os
import re
import time

from modules.core.paths import DBC_CONFIG_PATH, DATA_DIR

# Logo 持久化目录（data/report_logo，不进 git；用户上传的企业 Logo）
LOGO_DIR = DATA_DIR / 'report_logo'
LOGO_FILE = LOGO_DIR / 'logo.bin'
# 单文件大小上限：1 MB（PNG/JPG/SVG 均按此限制）
MAX_LOGO_BYTES = 1024 * 1024
# 允许的 Logo 文件类型
ALLOWED_LOGO_TYPES = {
    'image/png': 'png',
    'image/jpeg': 'jpg',
    'image/svg+xml': 'svg',
}

# 三种模板模式（键 → 显示名）
TEMPLATE_MODES = {
    'standard': '标准报告模式',
    'enterprise': '企业定制模式',
    'original': '原始品牌模式',
}

# 9 项品牌显示开关（键 → 默认值；默认全部关闭 = 标准无品牌报告模式）
BRAND_TOGGLES = {
    'show_enterprise_logo': False,   # 企业 Logo
    'show_enterprise_name': False,   # 企业名称
    'show_platform_logo': False,     # 平台 Logo（RaccoonX/浣熊）
    'show_platform_name': False,     # 平台品牌名
    'show_version': False,           # 平台版本号
    'show_edition': False,           # 社区版标识
    'show_slogan': False,            # 平台宣传语
    'show_staff_info': False,        # 编制及审核信息
    'show_custom_footer': False,     # 自定义页脚
}

# 默认配置（所有字段可选，空值即隐藏；不硬编码任何企业信息）
DEFAULT_CONFIG = {
    'mode': 'standard',
    # — 企业品牌（enterprise 模式生效；字段全部可选）—
    'enterprise': {
        'logo_data': None,           # data URI（上传后内嵌）或 None
        'enterprise_name': '',       # 企业名称
        'department': '',            # 编制部门
        'report_title': '',          # 中文报告标题（空则用默认标题）
        'report_title_en': '',       # 英文报告副标题（空则用默认副标题）
        'report_no': '',             # 报告编号
        'prepared_by': '',           # 编制人员
        'reviewed_by': '',           # 审核人员
        'primary_color': '#0A2A6E',  # 报告主色调（默认深蓝）
        'header_text': '',           # 自定义页眉文本
        'footer_text': '',           # 自定义页脚文本
        'confidentiality': '',       # 报告密级（内部/秘密/机密等，可选）
        'page_orientation': 'landscape',  # A4 横纵向：landscape / portrait
    },
    # — 品牌显示开关（9 项，默认全关）—
    'brand': dict(BRAND_TOGGLES),
}

# 默认报告文件名前缀（标准模式导出：数据库运行可用性分析报告_分组_起_止）
DEFAULT_FILE_NAME_PREFIX = '数据库运行可用性分析报告'


# ── 配置读写 ────────────────────────────────────────────────

def _read_config_file():
    """读取 dbc_config.json；瞬时损坏重试一次，持续损坏返回 None。"""
    for attempt in (1, 2):
        if not os.path.exists(DBC_CONFIG_PATH):
            return {}
        try:
            with open(DBC_CONFIG_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            if attempt == 1:
                time.sleep(0.05)
    return None


def _atomic_write_json(path, data):
    """原子写 JSON：先写临时文件再 os.replace，避免并发读到半截文件。"""
    tmp = str(path) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, str(path))


def get_config():
    """读取报告模板配置（合并默认值，保证字段齐全）。

    返回结构：{'mode': ..., 'enterprise': {...}, 'brand': {...},
    'logo': {'exists': bool, 'type': 'png'|'jpg'|'svg'|None}}。
    logo 字段不含文件内容本身（避免大 JSON），Logo 以独立文件持久化。
    """
    cfg = _read_config_file()
    node = (cfg or {}).get('report_template') or {}
    merged = {
        'mode': node.get('mode') or DEFAULT_CONFIG['mode'],
        'enterprise': dict(DEFAULT_CONFIG['enterprise']),
        'brand': dict(DEFAULT_CONFIG['brand']),
    }
    ent = node.get('enterprise') or {}
    if isinstance(ent, dict):
        for k in merged['enterprise']:
            if k in ent and ent[k] is not None:
                merged['enterprise'][k] = ent[k]
    brand = node.get('brand') or {}
    if isinstance(brand, dict):
        for k in merged['brand']:
            if k in brand:
                merged['brand'][k] = bool(brand[k])
    # Logo 状态：只报告存在性与类型，不内嵌文件内容
    merged['logo'] = {'exists': LOGO_FILE.exists(), 'type': _detect_logo_type()}
    return merged


def save_config(cfg):
    """保存报告模板配置（只更新 report_template 节点，保留其他配置）。

    仅保存字段白名单内的键；enterprise 节点整体替换（Logo 以独立文件
    持久化，不写入 JSON）。返回 True 表示成功；配置文件持续不可读时
    返回 False 并放弃保存，避免以空配置覆盖其他节点。
    """
    cfg = cfg or {}
    save = {'mode': DEFAULT_CONFIG['mode']}
    mode = str(cfg.get('mode') or 'standard')
    if mode in TEMPLATE_MODES:
        save['mode'] = mode
    ent = cfg.get('enterprise') or {}
    ent_save = {}
    for k, v in DEFAULT_CONFIG['enterprise'].items():
        if k in ent and ent[k] is not None:
            ent_save[k] = ent[k]
    save['enterprise'] = ent_save
    brand = cfg.get('brand') or {}
    brand_save = {}
    for k in BRAND_TOGGLES:
        if k in brand:
            brand_save[k] = bool(brand[k])
    save['brand'] = brand_save

    config = _read_config_file()
    if config is None:
        print('[report_template] dbc_config.json 读取失败，已放弃保存报告模板配置')
        return False
    config['report_template'] = save
    try:
        _atomic_write_json(DBC_CONFIG_PATH, config)
        return True
    except Exception as e:
        print('[report_template] 保存报告模板配置失败: %s' % e)
        return False


def reset_config():
    """恢复默认配置（标准报告模式、无品牌元素），返回保存后的配置。"""
    import copy
    save = {
        'mode': DEFAULT_CONFIG['mode'],
        'enterprise': dict(DEFAULT_CONFIG['enterprise']),
        'brand': dict(BRAND_TOGGLES),
    }
    config = _read_config_file() or {}
    config['report_template'] = save
    try:
        _atomic_write_json(DBC_CONFIG_PATH, config)
    except Exception as e:
        print('[report_template] 恢复默认配置失败: %s' % e)
    # 删除已上传 Logo（恢复默认应清除企业品牌文件）
    try:
        if LOGO_FILE.exists():
            LOGO_FILE.unlink()
    except OSError:
        pass
    return copy.deepcopy(save)


# ── Logo 存储与安全校验 ─────────────────────────────────────

def _detect_logo_type():
    """检测已存 Logo 的类型（读取文件头），无文件返回 None。"""
    if not LOGO_FILE.exists():
        return None
    try:
        with open(LOGO_FILE, 'rb') as f:
            head = f.read(16)
        if head[:8] == b'\x89PNG\r\n\x1a\n':
            return 'png'
        if head[:3] == b'\xff\xd8\xff':
            return 'jpg'
        if head.lstrip()[:5].lower().startswith(b'<svg'):
            return 'svg'
        # 退化为读全文件（SVG 可能以 <?xml 开头）
        with open(LOGO_FILE, 'rb') as f:
            body = f.read(4096).lstrip()
        if body[:5].lower().startswith(b'<svg'):
            return 'svg'
    except OSError:
        pass
    return None


def _sanitize_svg(text):
    """SVG 净化：剥离可执行内容，只保留安全的展示性标记。

    移除：<script> 元素、on* 事件属性、javascript:/data: 协议引用、
    <foreignObject>/<use href=外部> 等可嵌入脚本的容器；保留基础形状、
    路径、渐变、滤镜等展示性元素。返回净化后的 SVG 文本。
    """
    s = text
    # 1. 移除 script 元素（含自闭合）
    s = re.sub(r'<script[^>]*>.*?</script>', '', s, flags=re.S | re.I)
    s = re.sub(r'<script[^>]*/>', '', s, flags=re.I)
    # 2. 移除 on* 事件属性（onclick 等）
    s = re.sub(r'\son[a-z]+\s*=\s*"[^"]*"', '', s, flags=re.I)
    s = re.sub(r"\son[a-z]+\s*=\s*'[^']*'", '', s, flags=re.I)
    s = re.sub(r'\son[a-z]+\s*=\s*[^\s>]+', '', s, flags=re.I)
    # 3. 移除 javascript:/data: 协议（href、xlink:href、src 等）
    s = re.sub(r'(href|xlink:href|src)\s*=\s*"(?:\s*javascript:|data:text/html)[^"]*"',
               r'\1=""', s, flags=re.I)
    s = re.sub(r"(href|xlink:href|src)\s*=\s*'(?:\s*javascript:|data:text/html)[^']*'",
               r"\1=''", s, flags=re.I)
    # 4. 移除可嵌入脚本的容器元素
    for tag in ('foreignObject', 'use', 'iframe', 'embed', 'object', 'animate'):
        s = re.sub(r'<%s\b[^>]*/?>.*?(</%s>)?' % (tag, tag), '', s, flags=re.S | re.I)
    # 5. 移除 style 中可能的 expression()（旧 IE CSS 脚本）
    s = re.sub(r'expression\s*\([^)]*\)', '', s, flags=re.I)
    return s


def save_logo(content, mimetype):
    """保存上传的 Logo 到 data/report_logo/logo.bin。

    :param content:  bytes 内容
    :param mimetype: 上传文件 MIME（image/png / image/jpeg / image/svg+xml）
    :return: (ok: bool, message: str)；成功时 message 为 '已保存'。
    """
    if not content:
        return False, 'Logo 文件为空'
    if len(content) > MAX_LOGO_BYTES:
        return False, 'Logo 文件超过 1MB 大小限制'
    mt = (mimetype or '').lower().split(';')[0].strip()
    if mt not in ALLOWED_LOGO_TYPES:
        return False, '仅支持 PNG、JPG、SVG 格式的 Logo'
    # 内容类型二次校验（防伪造 MIME）
    if mt == 'image/png':
        if content[:8] != b'\x89PNG\r\n\x1a\n':
            return False, '文件内容与 PNG 类型不符'
    elif mt == 'image/jpeg':
        if content[:3] != b'\xff\xd8\xff':
            return False, '文件内容与 JPEG 类型不符'
    elif mt == 'image/svg+xml':
        try:
            text = content.decode('utf-8')
        except UnicodeDecodeError:
            return False, 'SVG 文件必须为 UTF-8 编码文本'
        if not text.lstrip().startswith(('<svg', '<?xml')):
            return False, '文件内容不是有效的 SVG'
        # SVG 安全净化后重新保存（剥离脚本与事件属性）
        content = _sanitize_svg(text).encode('utf-8')
    try:
        LOGO_DIR.mkdir(parents=True, exist_ok=True)
        _atomic_write_binary(LOGO_FILE, content)
        return True, '已保存'
    except OSError as e:
        return False, 'Logo 保存失败: %s' % e


def _atomic_write_binary(path, data):
    """原子写二进制文件（Logo）：先写临时文件再 os.replace。"""
    tmp = str(path) + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, str(path))


def delete_logo():
    """删除已存 Logo（恢复默认/更换前清理），返回是否删除了文件。"""
    try:
        if LOGO_FILE.exists():
            LOGO_FILE.unlink()
            return True
    except OSError:
        pass
    return False


def load_logo_data_uri():
    """读取已存 Logo 并转为 data URI（供报告内嵌，离线可用）。

    返回 None 表示无 Logo。SVG 返回时再次净化（防历史文件含脚本）。
    """
    if not LOGO_FILE.exists():
        return None
    try:
        with open(LOGO_FILE, 'rb') as f:
            content = f.read()
    except OSError:
        return None
    ltype = _detect_logo_type()
    if ltype == 'png':
        return 'data:image/png;base64,%s' % base64.b64encode(content).decode('ascii')
    if ltype == 'jpg':
        return 'data:image/jpeg;base64,%s' % base64.b64encode(content).decode('ascii')
    if ltype == 'svg':
        text = _sanitize_svg(content.decode('utf-8', errors='replace'))
        return 'data:image/svg+xml;base64,%s' % base64.b64encode(
            text.encode('utf-8')).decode('ascii')
    return None


# ── 渲染辅助 ────────────────────────────────────────────────

def build_render_meta(report, from_ts, to_ts, group_label=None):
    """为渲染器准备品牌相关 meta（供 render_sla_html 消费）。

    返回 dict：mode / 品牌显示开关 / 企业品牌字段 / 主色调 / Logo data URI。
    与 SLA 统计逻辑完全解耦——只读取配置，不改动任何统计量。
    """
    cfg = get_config()
    ent = cfg.get('enterprise') or {}
    brand = cfg.get('brand') or {}
    logo_uri = load_logo_data_uri() if brand.get('show_enterprise_logo') else None
    meta = {
        'mode': cfg.get('mode') or 'standard',
        'brand': dict(BRAND_TOGGLES),
        'enterprise': {
            'enterprise_name': ent.get('enterprise_name') or '',
            'department': ent.get('department') or '',
            'report_title': ent.get('report_title') or '',
            'report_title_en': ent.get('report_title_en') or '',
            'report_no': ent.get('report_no') or '',
            'prepared_by': ent.get('prepared_by') or '',
            'reviewed_by': ent.get('reviewed_by') or '',
            'primary_color': ent.get('primary_color') or '#0A2A6E',
            'header_text': ent.get('header_text') or '',
            'footer_text': ent.get('footer_text') or '',
            'confidentiality': ent.get('confidentiality') or '',
            'page_orientation': ent.get('page_orientation') or 'landscape',
        },
        'logo_data_uri': logo_uri,
        'date_range': _date_range_text(from_ts, to_ts),
        'group_label': group_label or '',
    }
    return meta


def _date_range_text(from_ts, to_ts):
    """统计起止日期文本（YYYYMMDD 格式，用于文件名与报告头部）。"""
    try:
        d1 = datetime.datetime.fromtimestamp(float(from_ts)).strftime('%Y%m%d')
        d2 = datetime.datetime.fromtimestamp(float(to_ts)).strftime('%Y%m%d')
        return '%s_%s' % (d1, d2)
    except (TypeError, ValueError, OSError, OverflowError):
        return ''


def build_file_name(prefix, group_code, from_ts, to_ts):
    """构造导出文件名：数据库运行可用性分析报告_统计分组_开始_结束。

    标准模式不含 RaccoonX 前缀；保留 .html/.pdf 后缀由调用方追加。
    """
    date_part = _date_range_text(from_ts, to_ts)
    parts = [prefix or DEFAULT_FILE_NAME_PREFIX,
             (group_code or 'ALL').upper()]
    if date_part:
        parts.append(date_part)
    return '_'.join(parts)