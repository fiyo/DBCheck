# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""启动横幅展示层：RX 图案与对外品牌名的单一出口。

品牌升级原则与 brand.py 一致：对外展示名 RaccoonX / 浣巡，
内部代号 dbcheck（包名、命令、路径、变量）保持不变。

图案只保留 RX 两个字母作为视觉锚点（16 列），完整产品名由版本行承载，
避免 RACCOONX 九字母大字在窄终端折行。所有 CLI / Web 入口均调用本模块，
不再各自维护一份 ASCII 图案。
"""

import shutil
import sys

from modules.core.brand import PRODUCT_NAME_EN

__all__ = ["ASCII_ART", "PRODUCT_NAME_EN", "banner_art"]

ASCII_ART = "\n".join((
    "  ██████╗  ██╗  ██╗",
    "  ██╔══██╗ ╚██╗██╔╝",
    "  ██████╔╝  ╚███╔╝ ",
    "  ██╔══██╗  ██╔██╗ ",
    "  ██║  ██║ ██╔╝ ██╗",
    "  ╚═╝  ╚═╝ ╚═╝  ╚═╝",
))


def banner_art():
    """返回图案；窄终端或非 TTY（日志/管道）时省略，只保留文字行。"""
    try:
        cols = shutil.get_terminal_size((80, 20)).columns
    except Exception:
        cols = 80
    if cols < 48 or not sys.stdout.isatty():
        return ""
    return ASCII_ART
