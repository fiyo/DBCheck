# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""发版时从 CHANGELOG.md 动态生成 GitHub Release 追加说明。

用法: python3 gen_release_append.py <tag>   # 如 v26.11.13.1

输出（stdout）:
  --- + ✨ 主要更新（CHANGELOG 中该版本段落） + 🐳 Docker 部署（docker compose 优先，
  tag 动态注入且带 v 前缀）+ ⚠️ 安装注意事项 + 📦 二进制包说明

背景: 此前 .github/release_append.md 是静态文件，v26.9.20.0 生成后从未更新，
导致每次 GitHub Release 的「主要更新」与 Docker tag 都是旧内容（Issue 反馈 2026-09-24）。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

INSTALL_NOTES = """## ⚠️ 安装注意事项
- **macOS**：当前分发包**未做 Apple 公证（二进制未签名）**。首次打开若被 Gatekeeper 拦截，请右键点击 App / 可执行文件 →「打开」并在弹窗中确认即可运行；如需彻底消除提示，后续可接入 Apple 开发者证书做正式公证。
- **Windows**：解压后双击 `start.bat` 启动，浏览器访问 http://localhost:5003 。
- **Linux**：提供 x86_64 与 aarch64 两个原生包（`RaccoonX-Linux-x86_64-*.tar.gz` / `RaccoonX-Linux-aarch64-*.tar.gz`），均基于 manylinux_2_28 构建，需 glibc >= 2.28（RHEL 8 / 银河麒麟 V10 SP3 / 统信 UOS 等）；按 `uname -m` 选包，解压后执行 `bash start.sh`，浏览器访问 http://localhost:5003 。glibc 2.17 的旧系统请使用上方 Docker 多架构镜像。

## 📦 二进制包
下方 Assets 提供 Windows / Linux（x86_64 与 aarch64）/ macOS 客户端压缩包；需要源码编译的请下载 `Source code`。
"""


def extract_changelog_section(tag: str) -> str:
    """从 CHANGELOG.md 提取 `## <tag>` 到下一个 `## ` 之间的段落。"""
    text = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.strip().split(' ')[0:2] == ['##', tag] or ln.strip() == f'## {tag}':
            start = i + 1
            break
    if start is None:
        return ''
    body = []
    for ln in lines[start:]:
        if ln.startswith('## '):
            break
        body.append(ln)
    while body and not body[-1].strip():
        body.pop()
    return '\n'.join(body).strip()


def main() -> int:
    tag = sys.argv[1] if len(sys.argv) > 1 else ''
    if not tag:
        print('usage: gen_release_append.py <tag>', file=sys.stderr)
        return 2
    ver = tag.lstrip('v')
    section = extract_changelog_section(tag)
    out = ['---', '']
    out.append('## ✨ 主要更新')
    if section:
        out.append(section)
    else:
        out.append(f'> 本版本（{tag}）的更新说明缺失，请参阅仓库 [CHANGELOG.md](https://github.com/fiyo/DBCheck/blob/main/CHANGELOG.md)。')
    out.append('')
    out.append('## 🐳 Docker 部署（推荐 docker compose）')
    out.append('')
    out.append('在仓库 `deploy/` 目录执行，一条命令拉起主容器 + 自动升级边车，数据卷自动持久化：')
    out.append('')
    out.append('```bash')
    out.append('cd deploy')
    out.append('docker compose pull && docker compose up -d')
    out.append('```')
    out.append('')
    out.append('之后在系统管理 → 在线更新页点「自动升级」即可完成版本更新，无需手动敲命令。')
    out.append('compose 已配好三个数据卷、端口 `5003:5003`、网络与达梦 DM8 的 `LD_LIBRARY_PATH`，无需再手写 `-v` / `-e` 参数。')
    out.append('')
    out.append('如需固定版本，镜像 tag **带 `v` 前缀**（不带 v 的 tag 不存在）；编辑 `deploy/docker-compose.yml` 把 `image:` 的 `latest` 换成 `' + tag + '` 即可：')
    out.append('')
    out.append('```bash')
    out.append(f'docker pull jackge12345/dbcheck:{tag}')
    out.append(f'# 或 GHCR：docker pull ghcr.io/fiyo/dbcheck:{tag}')
    out.append('```')
    out.append('')
    out.append('> 镜像同时支持 `linux/amd64` 与 `linux/arm64`（ARM64 信创主机）；`latest` 在每次打 tag 发版时由 CI 自动更新为 `' + tag + '`。')
    out.append('')
    out.append(INSTALL_NOTES.rstrip())
    out.append('')
    print('\n'.join(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
