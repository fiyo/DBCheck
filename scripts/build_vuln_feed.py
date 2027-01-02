# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""构建数据库漏洞风险检测的标准离线情报包（< 1 MB，硬上限 2 MiB）。

数据来源（均为公共领域，许可与归属写入 NOTICE.txt / manifest.json）：
  * NVD API 2.0（CPE 配置 + CVSS 基础分）
  * CISA KEV（在野利用目录，仅标记 kev）

产物：
  <out_dir>/vuln-<package_id>.zip   标准整包（manifest.json + cve.db + NOTICE.txt）
  <out_dir>/manifest.json           官网发布清单（含 package_url / sha256）

NVD 无 API Key 时限流 5 req / 30s，脚本自动按 6.5s 间隔串行请求并缓存响应；
设置环境变量 NVD_API_KEY 可提速。可用 --use-cache 离线复现构建。
"""

import argparse
import hashlib
import html as html_mod
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from modules.vulnerability.feed_schema import (  # noqa: E402
    MAX_PACKAGE_BYTES, SCHEMA_VERSION, verify_package,
)
from modules.vulnerability.feed_store import SCHEMA_SQL  # noqa: E402

NVD_API = 'https://services.nvd.nist.gov/rest/json/cves/2.0'
KEV_URL = ('https://www.cisa.gov/sites/default/files/feeds/'
           'known_exploited_vulnerabilities.json')
NVD_DELAY_NO_KEY = 6.5
NVD_DELAY_WITH_KEY = 1.2
NVD_MAX_RETRIES = 3

# NVD CPE 厂商/产品白名单防止跨组件误挂；cpe 为空者仅由厂商公告 / 上游参考适配
PRODUCTS = {
    'mysql': {
        'cpe': 'cpe:2.3:a:oracle:mysql:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('oracle', 'mysql')}),
        'label': 'MySQL',
    },
    'mariadb': {
        'cpe': 'cpe:2.3:a:mariadb:mariadb:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('mariadb', 'mariadb')}),
        'label': 'MariaDB',
    },
    'postgresql': {
        'cpe': 'cpe:2.3:a:postgresql:postgresql:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('postgresql', 'postgresql')}),
        'label': 'PostgreSQL',
    },
    'oracle': {
        'cpe': 'cpe:2.3:a:oracle:oracle_database:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('oracle', 'oracle_database')}),
        'label': 'Oracle Database',
    },
    'sqlserver': {
        'cpe': 'cpe:2.3:a:microsoft:sql_server:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('microsoft', 'sql_server')}),
        'label': 'Microsoft SQL Server',
    },
    'dm8': {
        'cpe': 'cpe:2.3:a:dameng:dameng_db:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('dameng', 'dameng_db')}),
        'label': '达梦 DM8',
    },
    # 以下 5 类为在用主流/国产数据库：NVD CPE 无覆盖或极稀疏，按厂商公告口径补齐
    'db2': {
        'cpe': 'cpe:2.3:a:ibm:db2:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('ibm', 'db2')}),
        'label': 'IBM DB2',
    },
    'redis': {
        'cpe': 'cpe:2.3:a:redis:redis:*:*:*:*:*:*:*:*',
        'allowed': frozenset({('redis', 'redis')}),
        'label': 'Redis',
    },
    'hgdb': {'cpe': '', 'allowed': frozenset(), 'label': '瀚高 HGDB'},
    'vastbase': {'cpe': '', 'allowed': frozenset(), 'label': 'Vastbase'},
    'oceanbase': {'cpe': '', 'allowed': frozenset(), 'label': 'OceanBase'},
}

SOURCES = [
    {
        'id': 'nvd',
        'license': 'Public Domain',
        'attribution': '本产品使用 NVD 数据，但未经 NVD 认可或认证。',
        'url': 'https://nvd.nist.gov/',
    },
    {
        'id': 'cisa_kev',
        'license': 'Public Domain',
        'attribution': 'CISA Known Exploited Vulnerabilities Catalog（美国政府作品，公共领域）。',
        'url': 'https://www.cisa.gov/known-exploited-vulnerabilities-catalog',
    },
    {
        'id': 'oracle_cpu',
        'license': 'Vendor Advisory (facts & link-out only)',
        'attribution': 'Oracle Critical Patch Update Risk Matrix：仅提炼 CVE/受影响版本/修复版事实并附官方链接，不全文转载。',
        'url': 'https://www.oracle.com/security-alerts/',
    },
    {
        'id': 'ibm_psirt',
        'license': 'Vendor Advisory (facts & link-out only)',
        'attribution': 'IBM PSIRT Security Bulletins：仅提炼受影响版本与修复包事实并附官方链接。',
        'url': 'https://www.ibm.com/support/pages/security-bulletins',
    },
    {
        'id': 'redis_advisory',
        'license': 'Vendor Advisory (facts & link-out only)',
        'attribution': 'Redis Security Advisories：仅提炼受影响/修复版本事实并附官方链接。',
        'url': 'https://redis.io/blog/',
    },
    {
        'id': 'highgo_security',
        'license': 'Vendor Advisory (facts & link-out only)',
        'attribution': '瀚高数据库安全公告（HGVE）：按厂商公告口径标注，不直接套用 PostgreSQL CVE。',
        'url': 'https://www.highgo.com/safety-notice/security-notice',
    },
    {
        'id': 'oceanbase_obvd',
        'license': 'Vendor Advisory (facts & link-out only)',
        'attribution': 'OceanBase 安全公告（OBVD）与 GitHub Security Advisories：按 BP/hotfix 粒度标注。',
        'url': 'https://www.oceanbase.com/legal',
    },
    {
        'id': 'opengauss_cve',
        'license': 'Community Advisory (upstream reference only)',
        'attribution': 'openGauss 社区安全公告：仅作 Vastbase 上游内核参考，未断言厂商版本对应关系。',
        'url': 'https://opengauss.org/zh/cve/',
    },
]
SOURCE_IDX = {s['id']: i for i, s in enumerate(SOURCES)}

# Oracle CPU 官方风险矩阵：补齐 NVD CPE 在 MySQL 8.0.33+ 的覆盖空档
ORACLE_CPU_SLUGS = ('cpuoct2026', 'cpujul2026', 'cpuapr2026', 'cpujan2026')
ORACLE_CPU_URL = 'https://www.oracle.com/security-alerts/%s.html'

# 官方生命周期与 LTS 分支 EOL 日期（仅收录已核实的官方日期，不做推测）
LTS_EOL = {
    ('mysql', '5.7'): ('2023-10-31', 'https://www.oracle.com/support/lifetime-support/', 'MySQL 5.7 已结束 Premier/Extended Support'),
    ('mysql', '8.0'): ('2026-04-30', 'https://downloads.mysql.com/docs/mysql-8.0-relnotes-en.a4.pdf', 'MySQL 8.0 随 8.0.46 于 2026-04 EOL，建议升级至 8.4 LTS'),
    ('mysql', '8.4'): ('2029-04-30', 'https://www.oracle.com/support/lifetime-support/', 'MySQL 8.4 LTS Premier Support 截止日'),
    ('mariadb', '10.6'): ('2026-07-06', 'https://mariadb.org/about/#maintenance-policy', 'MariaDB 10.6 LTS 维护截止日'),
    ('mariadb', '10.11'): ('2028-02-16', 'https://mariadb.org/about/#maintenance-policy', 'MariaDB 10.11 LTS 维护截止日'),
    ('mariadb', '11.4'): ('2029-05-29', 'https://mariadb.org/about/#maintenance-policy', 'MariaDB 11.4 LTS 维护截止日'),
    ('postgresql', '14'): ('2028-11-14', 'https://www.postgresql.org/support/versioning/', 'PostgreSQL 14 维护截止日'),
    ('postgresql', '15'): ('2029-11-09', 'https://www.postgresql.org/support/versioning/', 'PostgreSQL 15 维护截止日'),
    ('postgresql', '16'): ('2030-11-14', 'https://www.postgresql.org/support/versioning/', 'PostgreSQL 16 维护截止日'),
    ('postgresql', '17'): ('2031-11-14', 'https://www.postgresql.org/support/versioning/', 'PostgreSQL 17 维护截止日'),
    ('oracle', '11c'): ('2020-12-31', 'https://www.oracle.com/assets/lsp-tech-chart-069290.pdf', 'Oracle Database 11.2 扩展支持截止日，请升级至 19c/23ai'),
    ('oracle', '12c'): ('2022-03-31', 'https://www.oracle.com/assets/lsp-tech-chart-069290.pdf', 'Oracle Database 12.1/12.2 官方支持已结束，请升级至 19c/23ai'),
    ('oracle', '18c'): ('2021-06-30', 'https://www.oracle.com/assets/lsp-tech-chart-069290.pdf', 'Oracle Database 18c 官方支持已结束，请升级至 19c/23ai'),
    ('oracle', '19c'): ('2032-12-31', 'https://www.oracle.com/support/lifetime-support/', 'Oracle Database 19c Extended Support 截止日'),
    ('oracle', '21c'): ('2027-08-31', 'https://www.oracle.com/support/lifetime-support/', 'Oracle Database 21c 支持截止日'),
    ('sqlserver', '15.0'): ('2030-01-14', 'https://learn.microsoft.com/lifecycle/products/sql-server-2019', 'SQL Server 2019 支持截止日'),
    ('sqlserver', '16.0'): ('2032-01-13', 'https://learn.microsoft.com/lifecycle/products/sql-server-2022', 'SQL Server 2022 支持截止日'),
}

# 无法自动结构化抓取的厂商公告入口，写入基线备注供用户人工核对
VENDOR_BULLETIN_NOTES = {
    'db2': ('IBM PSIRT Security Bulletins（https://www.ibm.com/support/pages/security-bulletins）'
            '，按公告核对 Fix Central 特构包'),
    'redis': ('Redis Security Advisories（https://redis.io/blog/），区分 OSS/CE 与 Redis Software 版本线'),
    'hgdb': ('瀚高安全公告 HGVE（https://www.highgo.com/safety-notice/security-notice）'
             '，HGVE 与 PostgreSQL 版本体系不同，不直接套用 PG CVE'),
    'vastbase': ('上游 openGauss 安全公告（https://opengauss.org/zh/cve/）仅供参考'
                 '，Vastbase 无独立 CVE 体系，未断言版本对应关系'),
    'oceanbase': ('OceanBase 安全公告 OBVD（https://www.oceanbase.com/legal）按 BP/hotfix 粒度核对'),
    'dm8': ('达梦安全公告与 CNVD 口径，按厂商正式公告核对'),
}

ATTRIBUTION = (
    '本情报包包含 NVD（National Vulnerability Database）、CISA KEV 与厂商官方安全公告'
    '（Oracle CPU / IBM PSIRT / Redis / 瀚高 HGVE / OceanBase OBVD / openGauss 社区）事实区间。'
    '本产品使用 NVD 数据，但未经 NVD 认可或认证；厂商公告仅提炼事实并附官方链接，不全文转载。'
    '仅用于只读版本/补丁风险提示，未覆盖 ≠ 无漏洞。'
)
NOTICE = """RaccoonX / DBCheck 数据库漏洞风险检测情报包归属声明
========================================================

本情报包以公共领域与厂商公开公告事实区间构建，按 Apache License 2.0 随社区版再分发。
厂商公告仅提炼 CVE 编号、受影响版本、修复版本与官方链接，不转载公告全文。

1. NVD (National Vulnerability Database) — https://nvd.nist.gov/
   美国国家标准与技术研究院（NIST）构建，美国政府作品，公共领域。
   声明：本产品使用 NVD 数据，但未经 NVD 认可或认证。

2. CISA Known Exploited Vulnerabilities Catalog — https://www.cisa.gov/known-exploited-vulnerabilities-catalog
   美国网络安全与基础设施安全局（CISA）发布，美国政府作品，公共领域。
   仅用于在野利用（KEV）标签，不参与版本区间判定。

3. Oracle Critical Patch Update Risk Matrix — https://www.oracle.com/security-alerts/
   用于补齐 MySQL Server 官方受影响版本/修复版事实区间（NVD CPE 稀疏区）。

4. 其它厂商与社区公告入口（仅事实口径与外链，未全文转载）：
   - IBM PSIRT: https://www.ibm.com/support/pages/security-bulletins
   - Redis Security Advisories: https://redis.io/blog/
   - 瀚高 HGVE: https://www.highgo.com/safety-notice/security-notice
   - OceanBase OBVD: https://www.oceanbase.com/legal
   - openGauss 社区 CVE: https://opengauss.org/zh/cve/（仅作 Vastbase 上游内核参考）

免责声明：
本情报包仅提供基于版本/补丁区间的风险提示，未覆盖 ≠ 无漏洞；
不进行端口扫描、爆破、漏洞利用验证或 PoC 下发。请以厂商官方公告与修复版本为准。
"""

SEV_LABELS = {0: '低危', 1: '中危', 2: '高危', 3: '严重'}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _get_json(url, api_key='', timeout=60):
    headers = {'User-Agent': 'RaccoonX-VulnFeedBuilder/1.0'}
    if api_key:
        headers['apiKey'] = api_key
    last_err = None
    for attempt in range(NVD_MAX_RETRIES):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            last_err = exc
            if attempt + 1 < NVD_MAX_RETRIES:
                time.sleep(3 * (attempt + 1))
    raise RuntimeError('拉取 %s 失败：%s' % (url, last_err))


def fetch_nvd(product_key, cpe, cache_dir, use_cache, api_key, delay,
              prefer_cache=False):
    cache = cache_dir / ('nvd_%s.json' % product_key)
    if (use_cache or prefer_cache) and cache.is_file():
        print('  [cache] %s: %s' % (product_key, cache))
        return json.loads(cache.read_text(encoding='utf-8'))

    params = {'virtualMatchString': cpe, 'resultsPerPage': 2000, 'startIndex': 0}
    all_vulns = []
    total = 0
    while True:
        url = NVD_API + '?' + urllib.parse.urlencode(params)
        data = _get_json(url, api_key=api_key)
        vulns = data.get('vulnerabilities') or []
        all_vulns.extend(vulns)
        total = int(data.get('totalResults') or 0)
        print('  [nvd] %s: %d / %d' % (product_key, len(all_vulns), total))
        if not vulns or len(all_vulns) >= total:
            break
        params['startIndex'] = len(all_vulns)
        time.sleep(delay)
    result = {'totalResults': total, 'vulnerabilities': all_vulns}
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    return result


def fetch_kev(cache_dir, use_cache, prefer_cache=False):
    cache = cache_dir / 'cisa_kev.json'
    if (use_cache or prefer_cache) and cache.is_file():
        raw = json.loads(cache.read_text(encoding='utf-8'))
    else:
        raw = _get_json(KEV_URL, timeout=40)
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    return {str(v.get('cveID') or '') for v in (raw.get('vulnerabilities') or [])
            if v.get('cveID')}


def _get_text(url, cache_dir, use_cache, cache_name, timeout=30,
              prefer_cache=False):
    """拉取文本型公告页面（支持 --use-cache / --prefer-cache）。"""
    cache = cache_dir / cache_name
    if (use_cache or prefer_cache) and cache.is_file():
        return cache.read_text(encoding='utf-8', errors='replace')
    req = urllib.request.Request(url, headers={'User-Agent': 'RaccoonX-VulnFeedBuilder/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read(2 * 1024 * 1024).decode('utf-8', 'replace')
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(text, encoding='utf-8')
    return text


def _next_patch(ver):
    """8.0.45 -> 8.0.46；8.4.8 -> 8.4.9；19.3.0 -> 19.3.1。"""
    parts = str(ver or '').split('.')
    if not parts or not parts[-1].isdigit():
        return ''
    parts[-1] = str(int(parts[-1]) + 1)
    return '.'.join(parts)


def _html_cells(row_html):
    return [html_mod.unescape(re.sub(r'<[^>]+>', ' ', c)).strip()
            for c in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', row_html, re.S | re.I)]


def parse_oracle_cpu_mysql(page_html, url):
    """解析 Oracle CPU 的 Oracle MySQL Risk Matrix，仅取 MySQL Server 行。

    CPU 官方风险矩阵按季度列出受支持版本的精确受影响区间（如 8.0.0-8.0.49），
    正好覆盖 NVD CPE 在 MySQL 8.0.33+ 的映射空档。
    """
    idx = page_html.find('id="AppendixMSQL"')
    if idx < 0:
        return []
    segment = page_html[idx:idx + 220000]
    end = segment.find('id="Appendix', 40)
    if end > 0:
        segment = segment[:end]
    tb = re.search(r'<tbody[^>]*>(.*?)</tbody>', segment, re.S | re.I)
    if not tb:
        return []
    rules = {}
    version_range = re.compile(r'(\d+\.\d+\.\d+)\s*-\s*(\d+\.\d+\.\d+)')
    for row_html in re.findall(r'<tr[^>]*>(.*?)</tr>', tb.group(1), re.S | re.I):
        cells = _html_cells(row_html)
        if len(cells) < 12:
            continue
        aid = cells[0].strip()
        product = cells[1].strip()
        # 部分期次 Product 列为组合（如「MySQL Server, MySQL Cluster」），
        # 只要明确包含 MySQL Server 即取该行，Workbench/Backup/Connectors 行排除。
        if not re.match(r'^CVE-\d{4}-\d+$', aid) or 'MySQL Server' not in product:
            continue
        try:
            cvss = float(cells[5])
        except (ValueError, IndexError):
            cvss = None
        affected_cell = cells[-2]
        # 组合行会同时列出多个产品的版本段，只取 MySQL Server 那一段
        ms = re.search(r'MySQL Server\s*:\s*(.*?)(?:;|$)', affected_cell, re.I)
        if ms:
            affected_cell = ms.group(1)
        for m in version_range.finditer(affected_cell):
            vfrom, vto = m.group(1), m.group(2)
            fix = _next_patch(vto)
            key = (aid, 'mysql', '', vfrom, 1, vto, 1)
            rules[key] = {
                'aid': aid, 'prod': 'mysql', 'br': '',
                'vfrom': vfrom, 'vfrom_incl': 1, 'vto': vto, 'vto_incl': 1,
                'fix': fix, 'mode': 'range', 'conf': 'confirmed',
                'src': SOURCE_IDX['oracle_cpu'], 'url': url,
                'sev': _severity(cvss), 'cvss': cvss, 'kev': 0,
                'year': int(aid.split('-')[1]),
                'summary_zh': ('MySQL Server 官方 CPU 风险矩阵（%s）：受影响版本 %s-%s，'
                               '建议升级至 %s 或更高版本，详情见 Oracle 公告。'
                               % (url.rsplit('/', 1)[-1].replace('.html', '').upper(),
                                  vfrom, vto, fix)),
            }
    return list(rules.values())


def parse_oracle_cpu_db(page_html, url):
    """解析 Oracle CPU Oracle Database Products Risk Matrix，仅取 RDBMS 核心组件行。

    NVD 对 oracle_database 的 CPE 覆盖极少（仅 3 个老 CVE）；Oracle CPU 官方
    风险矩阵按季度列出 19c/21c/23ai 的精确受影响 Release Update 区间。
    """
    heads = [m.start() for m in re.finditer(r'<h4 id="AppendixDB"', page_html)]
    idx = heads[-1] if heads else page_html.rfind('id="AppendixDB"')
    if idx < 0:
        return []
    segment = page_html[idx:idx + 40000]
    end = segment.find('<h4 id="Appendix', 40)
    if end > 0:
        segment = segment[:end]
    tb = re.search(r'<tbody[^>]*>(.*?)</tbody>', segment, re.S | re.I)
    if not tb:
        return []
    rules = {}
    version_range = re.compile(r'(\d+(?:\.\d+)+)\s*-\s*(\d+(?:\.\d+)+)')
    for row_html in re.findall(r'<tr[^>]*>(.*?)</tr>', tb.group(1), re.S | re.I):
        cells = _html_cells(row_html)
        if len(cells) < 12:
            continue
        aid = cells[0].strip()
        product = cells[1].strip()
        if not re.match(r'^CVE-\d{4}-\d+$', aid):
            continue
        if not ('RDBMS' in product or product == 'VPD' or product.startswith('Oracle Database')):
            continue
        try:
            cvss = float(cells[5])
        except (ValueError, IndexError):
            cvss = None
        for m in version_range.finditer(cells[-2]):
            vfrom_raw, vto = m.group(1), m.group(2)
            major = vfrom_raw.split('.')[0]
            if major not in ('19', '21', '23', '26'):
                continue
            # CPU 以 RU 起点（如 19.3）标注受影响区间，归一到分支起点（19.0）
            # 以覆盖未应用当期 RU 的该分支实例；v$version 不含 PSU，结论标 tentative。
            br, vfrom = major + 'c', major + '.0'
            key = (aid, 'oracle', br, vfrom, 1, vto, 1)
            rules[key] = {
                'aid': aid, 'prod': 'oracle', 'br': br,
                'vfrom': vfrom, 'vfrom_incl': 1, 'vto': vto, 'vto_incl': 1,
                'fix': _next_patch(vto), 'mode': 'range', 'conf': 'confirmed',
                'src': SOURCE_IDX['oracle_cpu'], 'url': url,
                'sev': _severity(cvss), 'cvss': cvss, 'kev': 0,
                'year': int(aid.split('-')[1]),
                'summary_zh': ('Oracle Database %s 官方 CPU 风险矩阵（%s）：受影响版本 %s-%s，'
                               '请应用 %s 或更高 Release Update，详情见 Oracle 公告。'
                               % (br, url.rsplit('/', 1)[-1].replace('.html', '').upper(),
                                  vfrom_raw, vto, _next_patch(vto))),
            }
    return list(rules.values())


IBM_DB2_LIST_URL = 'https://www.ibm.com/support/docview.wss?uid=swg21984819'
IBM_MAX_BULLETINS = 12


def parse_ibm_bulletin(page_html, url):
    """解析 IBM PSIRT Db2 安全公告：内嵌 CVE JSON + Affected Products 版本表。"""
    details = []
    for m in re.finditer(r'cvedetailsstart(\{.*?\})cvedetailsend', page_html, re.S):
        try:
            data = json.loads(html_mod.unescape(m.group(1)))
        except (ValueError, TypeError):
            continue
        for v in data.get('vulns') or []:
            aid = str(v.get('id') or '')
            if re.match(r'^CVE-\d{4}-\d+$', aid):
                try:
                    score = float(v.get('score'))
                except (TypeError, ValueError):
                    score = None
                details.append((aid, score, int(str(v.get('reported') or '')[:4]) or 0))
    if not details:
        return []
    idx = page_html.find('Affected Products and Versions')
    seg = page_html[idx:idx + 16000] if idx >= 0 else ''
    ranges = []
    for row_html in re.findall(r'<tr[^>]*>(.*?)</tr>', seg, re.S | re.I):
        cells = _html_cells(row_html)
        if len(cells) < 2 or 'db2' not in cells[0].lower():
            continue
        for m in re.finditer(r'(\d+\.\d+\.\d+)\s*-\s*(\d+\.\d+\.\d+)', cells[1]):
            if (m.group(1), m.group(2)) not in ranges:
                ranges.append((m.group(1), m.group(2)))
    out = []
    for aid, score, year in details:
        for vfrom, vto in ranges:
            out.append({
                'aid': aid, 'prod': 'db2', 'br': '',
                'vfrom': vfrom, 'vfrom_incl': 1, 'vto': vto, 'vto_incl': 1,
                'fix': '', 'mode': 'range', 'conf': 'tentative',
                'src': SOURCE_IDX['ibm_psirt'], 'url': url,
                'sev': _severity(score), 'cvss': score, 'kev': 0, 'year': year,
                'summary_zh': ('IBM PSIRT Db2 官方公告：受影响版本 %s-%s，'
                               '修复以 Fix Central 安全更新/特构包交付，请核对已安装补丁与官方公告。'
                               % (vfrom, vto)),
            })
    return out


def fetch_ibm_psirt(cache_dir, use_cache, limit=IBM_MAX_BULLETINS,
                    prefer_cache=False):
    """从 IBM Published Security Vulnerabilities for Db2 汇总页抓取最近若干公告。"""
    page = _get_text(IBM_DB2_LIST_URL, cache_dir, use_cache,
                     'ibm_db2_list.html', timeout=40, prefer_cache=prefer_cache)
    links = []
    for m in re.finditer(r'<a\s+href="(https://www\.ibm\.com/support/pages/[^"]+)"[^>]*>(.*?)</a>',
                         page, re.S | re.I):
        title = html_mod.unescape(re.sub(r'<[^>]+>', ' ', m.group(2)))
        if re.search(r'CVE-\d{4}-\d+', title) and m.group(1) not in links:
            links.append(m.group(1))
    out = []
    for idx, url in enumerate(links[:limit]):
        try:
            slug = url.rstrip('/').rsplit('/', 1)[-1]
            detail = _get_text(url, cache_dir, use_cache,
                               'ibm_db2_%d_%s.html' % (idx, slug), timeout=30,
                               prefer_cache=prefer_cache)
            rows = parse_ibm_bulletin(detail, url)
            out.extend(rows)
        except Exception as exc:  # noqa: BLE001
            print('  [vendor] ibm bulletin %d skipped: %s' % (idx, str(exc)[:100]))
    print('  [vendor] ibm_psirt: %d Db2 rules from %d bulletins'
          % (len(out), min(len(links), limit)))
    return out


REDIS_ADVISORY_URLS = (
    'https://redis.io/blog/security-advisory-cve-2025-49844/',
    ('https://redis.io/blog/security-advisory-cve202623479-cve202625243-'
     'cve-2026-25588-cve202625589-cve-2026-23631'),
    ('https://redis.ac.cn/blog/security-advisory-cve-2024-46981-'
     'cve-2024-51737-cve-2024-51480-cve-2024-55656'),
    'https://redis.ac.cn/blog/security-advisory-cve-2025-21605',
)


def parse_redis_advisory(page_html, url):
    """解析 Redis 官方公告的 OSS/CE 分支最小修复版，生成 min_fixed 规则。

    只取 OSS/CE 版本线（区分 Redis Software 的 7.22.2-20 构建号与 Stack 的 -v 后缀），
    不臆造 CVSS 分数。
    """
    cves = sorted(set(re.findall(r'CVE-\d{4}-\d+', page_html)))
    if not cves:
        return []
    text = re.sub(r'\s+', ' ', html_mod.unescape(re.sub(r'<[^>]+>', ' ', page_html)))
    fixes = set()
    for m in re.finditer(
            r'OSS/CE\s*:?\s*(.{0,420}?)'
            r'(?=\[CVE-|Stack\b|Redis(?:timeseries|Search|Bloom)\b|How can|致谢|$)',
            text, re.I):
        for vm in re.finditer(r'(?<!\d)(\d+\.\d+\.\d+)(?![\d.\-])', m.group(1)):
            ver = vm.group(1)
            # Redis OSS/CE 主从 6.x 起；1.x/2.x 属 RediSearch 等模块版本，排除
            if int(ver.split('.')[0]) >= 6:
                fixes.add(ver)
    out = []
    for aid in cves:
        for fix in sorted(fixes):
            br = '.'.join(fix.split('.')[:2])
            out.append({
                'aid': aid, 'prod': 'redis', 'br': br,
                'vfrom': '0', 'vfrom_incl': 1, 'vto': '', 'vto_incl': 0,
                'fix': fix, 'mode': 'min_fixed', 'conf': 'confirmed',
                'src': SOURCE_IDX['redis_advisory'], 'url': url,
                'sev': 0, 'cvss': None, 'kev': 0, 'year': int(aid.split('-')[1]),
                'summary_zh': ('Redis OSS/CE 官方安全公告：%s 分支低于最小修复版 %s，'
                               '请升级至 %s 或更高版本，详情见 Redis 公告。'
                               % (br, fix, fix)),
            })
    return out


def fetch_redis_advisories(cache_dir, use_cache, prefer_cache=False):
    out = []
    for url in REDIS_ADVISORY_URLS:
        try:
            slug = url.rstrip('/').rsplit('/', 1)[-1][:60]
            page = _get_text(url, cache_dir, use_cache,
                             'redis_%s.html' % slug, timeout=25,
                             prefer_cache=prefer_cache)
            rows = parse_redis_advisory(page, url)
            out.extend(rows)
            print('  [vendor] redis %s: %d min_fixed rules' % (slug[:32], len(rows)))
        except Exception as exc:  # noqa: BLE001
            print('  [vendor] redis advisory skipped: %s' % str(exc)[:100])
    return out


def fetch_vendor_advisories(cache_dir, use_cache, slugs, prefer_cache=False):
    """抓取厂商公开公告事实区间；失败单源降级不阻断整包构建。"""
    out = []
    for slug in slugs:
        url = ORACLE_CPU_URL % slug
        try:
            page = _get_text(url, cache_dir, use_cache,
                             'oracle_cpu_%s.html' % slug, timeout=30,
                             prefer_cache=prefer_cache)
            rows = parse_oracle_cpu_mysql(page, url)
            out.extend(rows)
            db_rows = parse_oracle_cpu_db(page, url)
            out.extend(db_rows)
            print('  [vendor] %s: %d MySQL Server rules, %d Oracle DB rules'
                  % (slug, len(rows), len(db_rows)))
        except Exception as exc:  # noqa: BLE001
            print('  [vendor] %s skipped: %s' % (slug, str(exc)[:120]))
    try:
        out.extend(fetch_ibm_psirt(cache_dir, use_cache, prefer_cache=prefer_cache))
    except Exception as exc:  # noqa: BLE001
        print('  [vendor] ibm_psirt skipped: %s' % str(exc)[:120])
    try:
        out.extend(fetch_redis_advisories(cache_dir, use_cache, prefer_cache=prefer_cache))
    except Exception as exc:  # noqa: BLE001
        print('  [vendor] redis_advisory skipped: %s' % str(exc)[:120])
    return out


def build_baselines(vendor_rules):
    """生成 eol_branches / lts_baselines 行；min_fixed 仅从官方 CPU 事实区间推导。"""
    eol_rows = []
    baselines = {}
    for (prod, br), (eol_date, url, note) in LTS_EOL.items():
        eol_rows.append((prod, br, eol_date, url))
        baselines[(prod, br)] = {
            'prod': prod, 'br': br, 'min_fixed': '',
            'eol_date': eol_date, 'url': url, 'note': note,
        }
    # 从 Oracle CPU 各分支最高修复版推导 MySQL LTS 最小修复版
    per_branch = {}
    for rule in vendor_rules:
        if rule.get('prod') != 'mysql' or not rule.get('fix'):
            continue
        # 分支取受影响区间起点（8.0.0-8.0.49 → 8.0；9.0.0-9.6.0 → 9.0），
        # min_fixed 则取该分支官方 CPU 推导的最高修复版
        br = '.'.join(str(rule.get('vfrom') or rule['fix']).split('.')[:2])
        fix = str(rule['fix'])
        if br not in per_branch or _ver_tuple(fix) > _ver_tuple(per_branch[br][0]):
            per_branch[br] = (fix, rule['url'])
    for br, (fix, url) in per_branch.items():
        key = ('mysql', br)
        entry = baselines.setdefault(key, {
            'prod': 'mysql', 'br': br, 'min_fixed': '', 'eol_date': '',
            'url': url, 'note': 'Oracle CPU 官方风险矩阵推导的最小修复版',
        })
        entry['min_fixed'] = fix
        entry['note'] = (
            '%s 为该分支 EOL 前最后官方修复版，建议升级至受支持版本' % fix
            if entry.get('eol_date') else
            '按 Oracle CPU 官方风险矩阵推导：低于 %s 需核对当月 CPU 公告' % fix)
        if not entry.get('eol_date'):
            entry['url'] = url
    # 无法结构化抓取的厂商给出公告入口，不臆造修复版
    for prod, note in VENDOR_BULLETIN_NOTES.items():
        baselines.setdefault((prod, ''), {
            'prod': prod, 'br': '', 'min_fixed': '', 'eol_date': '',
            'url': '', 'note': note,
        })
    return eol_rows, sorted(baselines.values(), key=lambda x: (x['prod'], x['br']))


def _ver_tuple(ver):
    return tuple(int(x) for x in re.findall(r'\d+', str(ver or '')))


def _cpe_parts(criteria):
    parts = str(criteria or '').split(':')
    if len(parts) < 6 or parts[0] != 'cpe' or parts[1] != '2.3':
        return None
    return parts[3], parts[4], parts[5]


def _iter_matches(nodes):
    for node in nodes or []:
        for match in node.get('cpeMatch') or []:
            yield match
        yield from _iter_matches(node.get('children') or [])


def _rule_from_match(match):
    """把单条 NVD cpeMatch 转为紧凑 affected 规则元组。"""
    if not match.get('vulnerable'):
        return None
    ver = (match.get('criteria') or '').split(':')[5] if ':' in str(match.get('criteria')) else '*'
    if ver not in ('*', '-', ''):
        return (ver, 1, ver, 1, '', 'range', 'confirmed')

    start_inc = match.get('versionStartIncluding')
    start_exc = match.get('versionStartExcluding')
    end_exc = match.get('versionEndExcluding')
    end_inc = match.get('versionEndIncluding')
    vfrom, incl_from = (str(start_inc), 1) if start_inc else (
        (str(start_exc), 0) if start_exc else ('0', 1))
    if end_exc:
        # end_exc 本身即修复版，vto 已表达；fix 留空由展示层 fallback 到 vto，
        # 避免每条规则重复存一份版本号（约 8 字节 × 上万条）
        vto, incl_to, fix = str(end_exc), 0, ''
    elif end_inc:
        vto, incl_to, fix = str(end_inc), 1, ''
    else:
        vto, incl_to, fix = '', 0, ''
    return (vfrom, incl_from, vto, incl_to, fix, 'range', 'confirmed')


def _cvss_score(cve):
    metrics = cve.get('metrics') or {}
    for key in ('cvssMetricV40', 'cvssMetricV31', 'cvssMetricV30', 'cvssMetricV2'):
        for item in metrics.get(key) or []:
            score = (item.get('cvssData') or {}).get('baseScore')
            if score is not None:
                return float(score)
    return None


def _severity(score):
    if score is None:
        return 0
    if score >= 9.0:
        return 3
    if score >= 7.0:
        return 2
    if score >= 4.0:
        return 1
    return 0


def _summary_zh(label, year, sev):
    """规则化短中文摘要，不臆造 NVD 未提供的技术细节（≤120 字）。"""
    return '%s %d %s（NVD 区间判定）' % (label, year, SEV_LABELS[sev])


def build_rules(datasets, kev_set, vendor_rules=None):
    advisories = {}
    affected = set()
    per_product = {}

    for prod_key, cfg in PRODUCTS.items():
        count = 0
        for item in (datasets.get(prod_key) or {}).get('vulnerabilities') or []:
            cve = item.get('cve') or {}
            aid = str(cve.get('id') or '')
            if not aid.startswith('CVE-'):
                continue
            score = _cvss_score(cve)
            sev = _severity(score)
            year = int(str(cve.get('published') or '')[:4]) if str(cve.get('published') or '')[:4].isdigit() else 0
            advisory = (aid, sev, score, 1 if aid in kev_set else 0,
                        year, _summary_zh(cfg['label'], year, sev),
                        SOURCE_IDX['nvd'], '')
            advisories.setdefault(aid, advisory)

            rule_hit = False
            for node in cve.get('configurations') or []:
                for match in _iter_matches(node.get('nodes') or []):
                    parts = _cpe_parts(match.get('criteria'))
                    if not parts or (parts[0], parts[1]) not in cfg['allowed']:
                        continue
                    rule = _rule_from_match(match)
                    if not rule:
                        continue
                    affected.add((aid, prod_key, '') + rule)
                    rule_hit = True
            if rule_hit:
                count += 1
        per_product[prod_key] = count
        print('  [rules] %-12s %d CVE (NVD)' % (prod_key, count))

    # 厂商公告事实区间：与 NVD 合并去重；同一 CVE 已存在时保留 NVD 元信息，KEV 取并集
    vendor_count = {}
    seen_vendor_rules = set()
    for vr in vendor_rules or []:
        aid = str(vr.get('aid') or '')
        prod = str(vr.get('prod') or '')
        if not aid.startswith('CVE-') or prod not in PRODUCTS:
            continue
        key = (aid, prod, vr.get('br', ''), vr.get('vfrom', ''),
               vr.get('vfrom_incl', 1), vr.get('vto', ''), vr.get('vto_incl', 0),
               vr.get('fix', ''), vr.get('mode', 'range'), vr.get('conf', 'confirmed'))
        if key in seen_vendor_rules:
            continue
        seen_vendor_rules.add(key)
        affected.add(key)
        if aid not in advisories:
            advisories[aid] = (aid, int(vr.get('sev') or 0), vr.get('cvss'),
                               1 if aid in kev_set else 0, int(vr.get('year') or 0),
                               vr.get('summary_zh', ''), int(vr.get('src') or 0),
                               str(vr.get('url') or ''))
        else:
            old = advisories[aid]
            advisories[aid] = (old[0], old[1], old[2],
                               1 if (old[3] or aid in kev_set) else 0,
                               old[4], old[5], old[6], old[7])
        vendor_count[prod] = vendor_count.get(prod, 0) + 1
    for prod, n in sorted(vendor_count.items()):
        per_product[prod] = per_product.get(prod, 0) + n
        print('  [rules] %-12s %d vendor rules' % (prod, n))

    return advisories, sorted(affected), per_product


def write_db(db_path, advisories, affected, package_id, built_at, scope,
             eol_rows=(), baselines=()):
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        # 4096 字节页 + VACUUM，配合 fix/url 去冗余，确保紧凑整包 < 2 MiB 单成员上限
        conn.execute('PRAGMA page_size = 4096')
        conn.execute('PRAGMA auto_vacuum = NONE')
        conn.executescript(SCHEMA_SQL)
        conn.executemany(
            'INSERT INTO advisories (id, sev, cvss, kev, year, src, url, summary_zh) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            [(aid, sev, cvss, kev, year, src,
              '' if src == SOURCE_IDX['nvd'] else url, summary)
             for (aid, sev, cvss, kev, year, summary, src, url)
             in sorted(advisories.values(), key=lambda x: x[0])])
        conn.executemany(
            'INSERT INTO affected '
            '(aid, prod, br, vfrom, vfrom_incl, vto, vto_incl, fix, mode, conf) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', affected)
        conn.executemany(
            'INSERT OR REPLACE INTO eol_branches (prod, br, eol_date, url) '
            'VALUES (?, ?, ?, ?)', eol_rows)
        conn.executemany(
            'INSERT OR REPLACE INTO lts_baselines '
            '(prod, br, min_fixed, eol_date, url, note) VALUES (?, ?, ?, ?, ?, ?)',
            [(b['prod'], b['br'], b['min_fixed'], b['eol_date'], b['url'], b['note'])
             for b in baselines])
        meta = {
            'schema_version': str(SCHEMA_VERSION),
            'built_at': built_at,
            'package_id': package_id,
            'package_kind': 'standard',
            'attribution_text': ATTRIBUTION,
            'sources_json': json.dumps(SOURCES, ensure_ascii=False),
            'product_scope_json': json.dumps(scope, ensure_ascii=False),
        }
        conn.executemany('INSERT OR REPLACE INTO feed_meta (key, value) VALUES (?, ?)',
                         sorted(meta.items()))
        conn.commit()
        conn.execute('VACUUM')
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser(description='构建 RaccoonX 数据库漏洞标准情报包')
    ap.add_argument('--out-dir', default=str(ROOT / 'build' / 'vuln_feed'))
    ap.add_argument('--cache-dir', default='')
    ap.add_argument('--package-id', default='')
    ap.add_argument('--manifest-url-base',
                    default='https://raccoonx.cn/raccoonx/vuln')
    ap.add_argument('--use-cache', action='store_true', help='仅用缓存离线构建')
    ap.add_argument('--prefer-cache', action='store_true',
                    help='已有缓存优先复用，仅缺失项联网（推荐增量重建）')
    ap.add_argument('--cpu-slugs', default=','.join(ORACLE_CPU_SLUGS),
                    help='Oracle CPU 期次列表，逗号分隔')
    ap.add_argument('--install-to', default='',
                    help='构建后导入到指定 DATA_DIR 的 vuln/cve.db 供本机验证')
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(args.cache_dir).resolve() if args.cache_dir else out_dir / '.cache'
    built_at = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    package_id = args.package_id or ('vuln-' + built_at[:10].replace('-', ''))
    api_key = os.environ.get('NVD_API_KEY', '').strip()
    delay = NVD_DELAY_WITH_KEY if api_key else NVD_DELAY_NO_KEY
    scope = sorted(PRODUCTS.keys())

    print('构建情报包 %s（来源：NVD API 2.0 + CISA KEV + Oracle CPU 等厂商公告）' % package_id)
    datasets = {}
    nvd_idx = 0
    for prod_key, cfg in PRODUCTS.items():
        if not cfg['cpe']:
            continue
        cached = (cache_dir / ('nvd_%s.json' % prod_key)).is_file()
        if nvd_idx and not args.use_cache and not api_key and not (args.prefer_cache and cached):
            time.sleep(delay)
        datasets[prod_key] = fetch_nvd(
            prod_key, cfg['cpe'], cache_dir, args.use_cache, api_key, delay,
            prefer_cache=args.prefer_cache)
        nvd_idx += 1

    kev_set = fetch_kev(cache_dir, args.use_cache, prefer_cache=args.prefer_cache)
    print('  [kev] CISA KEV %d 条' % len(kev_set))
    slugs = tuple(s.strip() for s in args.cpu_slugs.split(',') if s.strip())
    vendor_rules = fetch_vendor_advisories(
        cache_dir, args.use_cache, slugs, prefer_cache=args.prefer_cache)
    eol_rows, baselines = build_baselines(vendor_rules)
    print('  [baseline] eol=%d, lts_baselines=%d' % (len(eol_rows), len(baselines)))
    advisories, affected, per_product = build_rules(datasets, kev_set, vendor_rules)
    print('  [db] advisories=%d, affected=%d' % (len(advisories), len(affected)))

    db_path = out_dir / 'cve.db'
    write_db(db_path, advisories, affected, package_id, built_at, scope,
             eol_rows=eol_rows, baselines=baselines)

    manifest = {
        'schema_version': SCHEMA_VERSION,
        'package_kind': 'standard',
        'package_id': package_id,
        'built_at': built_at,
        'product_scope': scope,
        'advisory_count': len(advisories),
        'affected_count': len(affected),
        'per_product_cve': per_product,
        'vendor_rule_count': len(vendor_rules),
        'eol_branch_count': len(eol_rows),
        'baseline_count': len(baselines),
        'files': {
            'cve.db': {'sha256': sha256_file(db_path), 'bytes': db_path.stat().st_size},
        },
        'sources': SOURCES,
        'attribution_text': ATTRIBUTION,
    }
    zip_name = '%s.zip' % package_id
    zip_path = out_dir / zip_name
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as zf:
        zf.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.write(db_path, 'cve.db')
        zf.writestr('NOTICE.txt', NOTICE)

    zip_bytes = zip_path.stat().st_size
    verify_package(zip_path, expected_kind='standard')
    if zip_bytes > MAX_PACKAGE_BYTES:
        zip_path.unlink()
        raise SystemExit('情报包 %.2f KiB 超过硬上限 2 MiB，构建失败'
                         % (zip_bytes / 1024.0))
    print('  [zip] %s = %.2f KiB（上限 2048 KiB）'
          % (zip_path.name, zip_bytes / 1024.0))

    site_manifest = {
        'package_id': package_id,
        'built_at': built_at,
        'package_url': '%s/%s' % (args.manifest_url_base.rstrip('/'), zip_name),
        'sha256': sha256_file(zip_path),
        'bytes': zip_bytes,
        'advisory_count': len(advisories),
        'product_scope': scope,
        'attribution_text': ATTRIBUTION,
    }
    (out_dir / 'manifest.json').write_text(
        json.dumps(site_manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    if args.install_to:
        from modules.vulnerability.feed_store import FeedStore
        target = Path(args.install_to).resolve() / 'vuln' / 'cve.db'
        info = FeedStore(target).import_full(zip_path)
        print('  [install] %s -> %s' % (zip_path.name, target))
        print('  [install] %s' % json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
