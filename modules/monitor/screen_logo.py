# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""监控大屏企业 Logo 存储模块（与报告模板品牌配置相互独立）。

设计要点（参照 modules/monitor/report_template.py 的 Logo 管理模式，
但不改动报告模板/导出业务逻辑）：
- **配置独立**：大屏品牌配置与报告模板品牌配置互不影响——更新大屏 Logo
  不会改变报告导出效果；二者各自存储独立的二进制资产。
- **持久化**：Logo 二进制存 ``data/screen_logo/logo.bin``（路径锚定
  ``paths.DATA_DIR``，Docker 重建/打包升级不丢失；``/data/`` 整目录忽略，
  运行时资源不进入公开 Git 仓库）。
- **显示偏好**：标题模式/自定义标题/版本号/Logo 高度/Logo 来源等偏好由
  前端 localStorage 持久化（复用大屏「显示设置」既有机制），本模块只
  负责 Logo 二进制资产的校验与存取。
- **安全**：上传校验文件类型（按魔数嗅探，不信任浏览器 mimetype）、大小
  （≤1 MB）、图片尺寸（16~8192 像素）；仅允许 PNG / JPG / WebP 栅格图。
"""

import base64
import struct

from modules.core.paths import DATA_DIR

# ── 常量 ────────────────────────────────────────────────────────────────────

#: 上传大小上限（与报告模板 Logo 同口径：1 MB）
MAX_LOGO_BYTES = 1024 * 1024

#: 允许的图片类型（魔数嗅探结果 → 扩展名）；大屏仅接受栅格图
ALLOWED_LOGO_TYPES = {
    'image/png': 'png',
    'image/jpeg': 'jpg',
    'image/webp': 'webp',
}

#: 图片尺寸校验范围（像素）：过小的图放大后失真，过大的图拖慢顶栏渲染
MIN_LOGO_DIM = 16
MAX_LOGO_DIM = 8192

#: Logo 存储路径（独立二进制文件，不进 git）
LOGO_DIR = DATA_DIR / 'screen_logo'
LOGO_FILE = LOGO_DIR / 'logo.bin'


# ── 内部工具 ─────────────────────────────────────────────────────────────────

def _read_logo_bytes():
    try:
        with open(LOGO_FILE, 'rb') as f:
            return f.read()
    except OSError:
        return b''


def sniff_logo_type(raw):
    """按文件头魔数二次校验类型（不信任浏览器上报的 mimetype）。"""
    if not raw:
        return ''
    if raw[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if raw[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return 'image/webp'
    return ''


def _image_dimensions(raw, mime):
    """纯 Python 解析图片宽高（不引入新依赖）；解析失败返回 None（宽容放行）。

    支持 PNG（IHDR）、JPEG（SOF 段）、WebP（VP8 / VP8L / VP8X 块）。
    """
    try:
        if mime == 'image/png' and len(raw) >= 24:
            w, h = struct.unpack('>II', raw[16:24])
            return (int(w), int(h))
        if mime == 'image/jpeg':
            i, n = 2, len(raw)
            while i + 1 < n:
                if raw[i] != 0xFF:
                    i += 1
                    continue
                marker = raw[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                              0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack('>HH', raw[i + 5:i + 9])
                    return (int(w), int(h))
                if marker == 0xD8 or marker == 0x01 or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                if i + 3 < n:
                    seg = struct.unpack('>H', raw[i + 2:i + 4])[0]
                    i += 2 + seg
                else:
                    break
            return None
        if mime == 'image/webp' and len(raw) > 30:
            fourcc = raw[12:16]
            if fourcc == b'VP8L' and raw[20] == 0x2F:
                v = (raw[21] | (raw[22] << 8) | (raw[23] << 16)
                     | (raw[24] << 24))
                return ((v & 0x3FFF) + 1, ((v >> 14) & 0x3FFF) + 1)
            if fourcc == b'VP8X':
                w = int.from_bytes(raw[24:27], 'little') + 1
                h = int.from_bytes(raw[27:30], 'little') + 1
                return (w, h)
            if fourcc == b'VP8 ':
                w = struct.unpack('<H', raw[26:28])[0] & 0x3FFF
                h = struct.unpack('<H', raw[28:30])[0] & 0x3FFF
                return (w, h)
    except (struct.error, IndexError, ValueError, TypeError):
        pass
    return None


# ── 对外接口 ─────────────────────────────────────────────────────────────────

def save_logo(content, mimetype=''):
    """校验并保存企业 Logo 二进制；返回 ``(ok, message)``。

    校验顺序：非空 → 类型（魔数优先，mimetype 兜底）→ 大小 → 尺寸。
    """
    if not content:
        return False, 'Logo 文件为空'
    mime = sniff_logo_type(content)
    if mime not in ALLOWED_LOGO_TYPES:
        # 魔数未识别时回退信任浏览器 mimetype（仅限白名单内类型）
        if mimetype in ALLOWED_LOGO_TYPES:
            mime = mimetype
        else:
            return False, '仅支持 PNG / JPG / WebP 图片格式'
    if len(content) > MAX_LOGO_BYTES:
        return False, 'Logo 文件不能超过 1 MB'
    dims = _image_dimensions(content, mime)
    if dims:
        w, h = dims
        if not (MIN_LOGO_DIM <= w <= MAX_LOGO_DIM
                and MIN_LOGO_DIM <= h <= MAX_LOGO_DIM):
            return False, 'Logo 尺寸需在 16 ~ 8192 像素之间'
    try:
        LOGO_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOGO_FILE, 'wb') as f:
            f.write(content)
    except OSError as e:
        return False, 'Logo 保存失败：%s' % e
    return True, '企业 Logo 已上传'


def delete_logo():
    """删除已存企业 Logo；返回是否实际删除了文件。"""
    try:
        if LOGO_FILE.exists():
            LOGO_FILE.unlink()
            return True
    except OSError:
        pass
    return False


def load_logo_data_uri():
    """读取已存 Logo 并转 data URI（前端 <img> 直接可用）；无 Logo 返回 ''。"""
    raw = _read_logo_bytes()
    if not raw:
        return ''
    mime = sniff_logo_type(raw) or 'image/png'
    return 'data:%s;base64,%s' % (mime, base64.b64encode(raw).decode('ascii'))


def get_logo_info():
    """Logo 存在性信息（供前端回显）：{'exists', 'type', 'size'}。"""
    raw = _read_logo_bytes()
    if not raw:
        return {'exists': False, 'type': '', 'size': 0}
    return {
        'exists': True,
        'type': ALLOWED_LOGO_TYPES.get(sniff_logo_type(raw), ''),
        'size': len(raw),
    }