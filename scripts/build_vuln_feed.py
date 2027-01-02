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
import json
import os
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

# 只收 P0-A 六个产品；CPE 厂商/产品白名单防止跨组件误挂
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
]
ATTRIBUTION = (
    '本情报包包含 NVD（National Vulnerability Database）与 CISA KEV 数据。'
    '本产品使用 NVD 数据，但未经 NVD 认可或认证。'
    '仅用于只读版本/补丁风险提示，未覆盖 ≠ 无漏洞。'
)
NOTICE = """RaccoonX / DBCheck 数据库漏洞风险检测情报包归属声明
========================================================

本情报包以公共领域数据源构建，按 Apache License 2.0 随社区版再分发。

1. NVD (National Vulnerability Database) — https://nvd.nist.gov/
   美国国家标准与技术研究院（NIST）构建，美国政府作品，公共领域。
   声明：本产品使用 NVD 数据，但未经 NVD 认可或认证。

2. CISA Known Exploited Vulnerabilities Catalog — https://www.cisa.gov/known-exploited-vulnerabilities-catalog
   美国网络安全与基础设施安全局（CISA）发布，美国政府作品，公共领域。
   仅用于在野利用（KEV）标签，不参与版本区间判定。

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


def fetch_nvd(product_key, cpe, cache_dir, use_cache, api_key, delay):
    cache = cache_dir / ('nvd_%s.json' % product_key)
    if use_cache and cache.is_file():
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


def fetch_kev(cache_dir, use_cache):
    cache = cache_dir / 'cisa_kev.json'
    if use_cache and cache.is_file():
        raw = json.loads(cache.read_text(encoding='utf-8'))
    else:
        raw = _get_json(KEV_URL, timeout=40)
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    return {str(v.get('cveID') or '') for v in (raw.get('vulnerabilities') or [])
            if v.get('cveID')}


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
        vto, incl_to, fix = str(end_exc), 0, str(end_exc)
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
    return ('%s 漏洞风险（NVD CPE 判定，%d 年，%s）；'
            '受影响区间见匹配依据，建议升级至修复版本，详情见 NVD 公告。'
            % (label, year, SEV_LABELS[sev]))


def build_rules(datasets, kev_set):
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
                        year, _summary_zh(cfg['label'], year, sev))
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
        print('  [rules] %-12s %d CVE' % (prod_key, count))

    return advisories, sorted(affected), per_product


def write_db(db_path, advisories, affected, package_id, built_at, scope):
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_SQL)
        conn.executemany(
            'INSERT INTO advisories (id, sev, cvss, kev, year, src, url, summary_zh) '
            'VALUES (?, ?, ?, ?, ?, 1, ?, ?)',
            [(aid, sev, cvss, kev, year,
              'https://nvd.nist.gov/vuln/detail/' + aid, summary)
             for (aid, sev, cvss, kev, year, summary) in sorted(advisories.values())])
        conn.executemany(
            'INSERT INTO affected '
            '(aid, prod, br, vfrom, vfrom_incl, vto, vto_incl, fix, mode, conf) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', affected)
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

    print('构建情报包 %s（来源：NVD API 2.0 + CISA KEV）' % package_id)
    datasets = {}
    for idx, (prod_key, cfg) in enumerate(PRODUCTS.items()):
        if idx and not args.use_cache and not api_key:
            time.sleep(delay)
        datasets[prod_key] = fetch_nvd(
            prod_key, cfg['cpe'], cache_dir, args.use_cache, api_key, delay)

    kev_set = fetch_kev(cache_dir, args.use_cache)
    print('  [kev] CISA KEV %d 条' % len(kev_set))
    advisories, affected, per_product = build_rules(datasets, kev_set)
    print('  [db] advisories=%d, affected=%d' % (len(advisories), len(affected)))

    db_path = out_dir / 'cve.db'
    write_db(db_path, advisories, affected, package_id, built_at, scope)

    manifest = {
        'schema_version': SCHEMA_VERSION,
        'package_kind': 'standard',
        'package_id': package_id,
        'built_at': built_at,
        'product_scope': scope,
        'advisory_count': len(advisories),
        'affected_count': len(affected),
        'per_product_cve': per_product,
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
