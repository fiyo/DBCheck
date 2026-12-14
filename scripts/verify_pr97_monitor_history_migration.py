# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""#97 运行时数据目录与监控历史迁移回归断言。

覆盖四组行为（全部在临时沙箱/子进程中进行，不触碰真实数据）：
  [1] ``DBCHECK_DATA_DIR`` 两种口径（数据根 / data 目录本身）与默认落点；
  [2] 关键路径锚定 DATA_DIR、迁移入口在应用启动最早期执行；
  [3] frozen 下迁移候选按「新→旧」挑选（exe 同级优先于 _internal/data）；
  [4] 阈值配置逐候选容错（用户副本损坏 → 随包出厂默认 → 内置默认）；
  [5] 历史监控库搬迁/合并、迁移标记与幂等性。

运行：python scripts/verify_pr97_monitor_history_migration.py
"""

import atexit
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 部分业务模块导入时会触发 paths.ensure_migrated()；先把进程默认数据目录
# 钉在临时沙箱，保证本脚本绝不写真实 data/（子进程另行 pop/覆盖该变量）。
_SANDBOX = tempfile.TemporaryDirectory(prefix='verify-pr97-')
os.environ['DBCHECK_DATA_DIR'] = str(Path(_SANDBOX.name) / 'root')
atexit.register(_SANDBOX.cleanup)

FAILS = []


def check(name, cond, detail=''):
    print(('  PASS  ' if cond else '  FAIL  ') + name + (' | ' + detail if detail else ''))
    if not cond:
        FAILS.append(name)


def run_child(code, env_extra=None):
    """在子进程中跑代码（可模拟 frozen 与环境变量），返回 (stdout, rc, stderr)。"""
    env = os.environ.copy()
    env['PYTHONPATH'] = ROOT
    env.pop('DBCHECK_DATA_DIR', None)
    if env_extra:
        env.update(env_extra)
    p = subprocess.run([sys.executable, '-c', textwrap.dedent(code)],
                       capture_output=True, text=True, timeout=120, env=env,
                       cwd=ROOT)
    return p.stdout.strip(), p.returncode, p.stderr


def lines_of(out):
    return dict((k.strip(), v.strip()) for k, v in
                (l.split('=', 1) for l in out.splitlines() if '=' in l))


# ── [1] DBCHECK_DATA_DIR 语义 ──────────────────────────────────
print('[1] DBCHECK_DATA_DIR 兼容数据根与数据目录两种口径')
with tempfile.TemporaryDirectory() as base:
    root = Path(base) / 'volume'
    root.mkdir()
    data = root / 'data'
    data.mkdir()
    code = """
        import modules.core.paths as p
        print('DATA_ROOT=', p.DATA_ROOT)
        print('DATA_DIR=', p.DATA_DIR)
        print('DB_KEY_PATH=', p.DB_KEY_PATH)
    """
    out, rc, err = run_child(code, {'DBCHECK_DATA_DIR': str(root)})
    d = lines_of(out)
    check('指向数据根时数据目录 = 根/data',
          d.get('DATA_DIR') == str(data), d.get('DATA_DIR', err))
    check('指向数据根时 DATA_ROOT = 根',
          d.get('DATA_ROOT') == str(root), d.get('DATA_ROOT', ''))

    out, rc, err = run_child(code, {'DBCHECK_DATA_DIR': str(data)})
    d = lines_of(out)
    check('指向 data 目录本身时不再追加 /data',
          d.get('DATA_DIR') == str(data), d.get('DATA_DIR', err))
    check('指向 data 目录时 DATA_ROOT = 其父目录',
          d.get('DATA_ROOT') == str(root), d.get('DATA_ROOT', ''))

    # 目录名不是 data，但里面已有运行时数据文件 → 也应识别为数据目录
    legacy = Path(base) / 'legacy_volume'
    legacy.mkdir()
    (legacy / 'instances.db').write_bytes(b'FAKE')
    out, rc, err = run_child(code, {'DBCHECK_DATA_DIR': str(legacy)})
    d = lines_of(out)
    check('已有运行时数据文件的卷直接作为数据目录',
          d.get('DATA_DIR') == str(legacy), d.get('DATA_DIR', err))

    out, rc, err = run_child(code)
    d = lines_of(out)
    check('未设置时源码运行数据目录 = 项目根/data',
          d.get('DATA_DIR') == str(Path(ROOT) / 'data'), d.get('DATA_DIR', err))

# ── [2] 关键路径与启动时序 ────────────────────────────────────
print('\n[2] 关键路径锚定 DATA_DIR、迁移入口在启动最早期')
from modules.core import paths as P                       # noqa: E402
from modules.monitor import history_store, sla_store      # noqa: E402

check('SLA 库路径锚定 DATA_DIR',
      sla_store.DB_PATH == str(P.DATA_DIR / 'sla_history.db'), sla_store.DB_PATH)
check('采样历史库路径锚定 DATA_DIR',
      history_store.DB_PATH == str(P.DATA_DIR / 'monitor_history.db'),
      history_store.DB_PATH)
check('迁移标记常量与函数所用文件名一致',
      P.MONITOR_MIGRATION_MARKER == P.DATA_DIR / P.MONITOR_MIGRATION_MARKER_NAME
      and P.MONITOR_MIGRATION_MARKER_NAME == '.monitor_legacy_migration.json')
src = Path(ROOT, 'modules/web/app.py').read_text(encoding='utf-8')
check('app.py 在所有 Flask 导入前调用 ensure_migrated()',
      'paths.ensure_migrated()' in src
      and src.index('paths.ensure_migrated()') < src.index('from flask import Flask'))
check('ensure_migrated 包含监控历史迁移',
      'ensure_monitor_history_migrated()' in
      (Path(ROOT, 'modules/core/paths.py').read_text(encoding='utf-8')
       .split('def ensure_migrated():', 1)[-1].split('def ', 1)[0]))

# ── [3] frozen 迁移候选顺序 ───────────────────────────────────
print('\n[3] frozen 迁移候选按新→旧（exe 同级优先于 _internal/data）')
with tempfile.TemporaryDirectory() as base:
    exe = Path(base) / 'RaccoonX'
    internal = exe / '_internal'
    (internal / 'web_templates').mkdir(parents=True)
    (internal / 'db').mkdir()
    (internal / 'data').mkdir()
    (exe / 'data').mkdir()
    (exe / 'dbcheck.exe').write_bytes(b'MZ')
    (internal / 'data' / 'who.txt').write_text('OLD_INTERNAL', encoding='utf-8')
    (exe / 'data' / 'who.txt').write_text('NEW_SIBLING', encoding='utf-8')
    volume = Path(base) / 'volume'
    volume.mkdir()
    out, rc, err = run_child("""
        import sys, os
        sys.frozen = True
        sys.executable = {exe!r}
        import modules.core.paths as p
        moved = p.ensure_data_dir_migrated()
        print('moved=', moved)
        print('data_dir=', p.DATA_DIR)
        print('marker=', (p.DATA_DIR / 'who.txt').read_text(encoding='utf-8'))
        print('internal_left=', (p.PROJECT_ROOT / 'data' / 'who.txt').exists())
        print('sibling_left=', os.path.isdir({sib!r}))
    """.format(exe=str(exe / 'dbcheck.exe'), sib=str(exe / 'data')),
        {'DBCHECK_DATA_DIR': str(volume)})
    d = lines_of(out)
    check('显式数据根生效（DATA_DIR = volume/data）',
          d.get('data_dir') == str(volume / 'data'), d.get('data_dir', err))
    check('迁移被触发', d.get('moved') == 'True', d.get('moved', err))
    check('优先搬迁较新的 exe 同级 data',
          d.get('marker') == 'NEW_SIBLING', d.get('marker', err))
    check('exe 同级旧目录已搬空', d.get('sibling_left') == 'False')
    check('_internal/data 保留（留给监控库合并逻辑处理）',
          d.get('internal_left') == 'True')

# ── [4] 阈值候选逐候选容错 ───────────────────────────────────
print('\n[4] 阈值配置：用户副本损坏 → 随包出厂默认 → 内置默认')
from modules.monitor import screen_metrics as SM          # noqa: E402
from modules.pro import metrics_collector as MC            # noqa: E402

FACTORY = {
    'warn_conn_util': 66.0, 'crit_conn_util': 95.0,
    'warn_tbs_free': 30.0, 'crit_tbs_free': 15.0,
    'warn_repl_lag': 30.0, 'crit_repl_lag': 300.0, 'warn_locks': 10.0,
    'warn_service_mem_mb': 7777.0, 'crit_service_mem_mb': 4096.0,
    'service_stop_level': 'warn', 'custom_ext_key': 'keep',
}
USER_OK = dict(FACTORY, warn_conn_util=55.0, warn_service_mem_mb=8888.0)

_orig = (P.DATA_DIR, SM.__file__, MC.__file__)
try:
    with tempfile.TemporaryDirectory() as base:
        sb = Path(base)
        dd = sb / 'data'
        dd.mkdir()
        mon = sb / 'modules' / 'monitor'
        pro = sb / 'modules' / 'pro'
        mon.mkdir(parents=True)
        pro.mkdir(parents=True)
        factory = mon / 'monitor_thresholds.json'
        factory.write_text(json.dumps(FACTORY), encoding='utf-8')
        user_cfg = dd / 'monitor_thresholds.json'
        # 把两个模块的 __file__ 指到沙箱，使「随包出厂默认」候选落在沙箱文件；
        # paths.DATA_DIR 指向沙箱，使「用户副本」候选落在沙箱 data/。
        P.DATA_DIR = dd
        SM.__file__ = str(mon / 'screen_metrics.py')
        MC.__file__ = str(pro / 'metrics_collector.py')

        def service_cfg():
            MC._service_thresholds_cache = {'ts': 0.0, 'cfg': None}
            return MC._service_thresholds()

        # A: 用户副本损坏，出厂默认有效
        user_cfg.write_text('{ this is not json', encoding='utf-8')
        sc = SM.ScreenCollector()
        got = sc.get_thresholds()
        check('大屏阈值在用户副本损坏时回落到出厂默认',
              got['warn_conn_util'] == 66.0, str(got.get('warn_conn_util')))
        check('服务告警阈值在用户副本损坏时回落到出厂默认',
              service_cfg()['warn_service_mem_mb'] == 7777.0)
        check('出厂默认 service_stop_level 生效',
              service_cfg()['service_stop_level'] == 'warn')
        check('扩展阈值键在保存时不会丢失',
              sc._current_threshold_dict().get('custom_ext_key') == 'keep')
        check('损坏的用户副本不被自动覆盖',
              user_cfg.read_text(encoding='utf-8') == '{ this is not json')

        # B: 用户副本有效，优先于出厂默认
        user_cfg.write_text(json.dumps(USER_OK), encoding='utf-8')
        sc = SM.ScreenCollector()
        check('大屏阈值优先用户副本（55 而非 66）',
              sc.get_thresholds()['warn_conn_util'] == 55.0)
        check('服务告警阈值优先用户副本（8888 而非 7777）',
              service_cfg()['warn_service_mem_mb'] == 8888.0)

        # C: 两个候选都损坏 → 内置默认，且不抛异常
        user_cfg.write_text('{ broken', encoding='utf-8')
        factory.write_text('{ also broken', encoding='utf-8')
        sc = SM.ScreenCollector()
        check('两候选都损坏时大屏用类属性默认 80.0',
              sc.get_thresholds()['warn_conn_util'] == 80.0)
        check('两候选都损坏时服务告警用内置默认 1024.0',
              service_cfg()['warn_service_mem_mb'] == 1024.0)

        # D: 首次运行 → 以出厂默认为种子写入 DATA_DIR
        factory.write_text(json.dumps(FACTORY), encoding='utf-8')
        user_cfg.unlink()
        SM.ScreenCollector()
        check('首次运行从出厂默认播种用户副本',
              user_cfg.exists() and
              json.loads(user_cfg.read_text(encoding='utf-8'))['warn_service_mem_mb'] == 7777.0)
finally:
    P.DATA_DIR, SM.__file__, MC.__file__ = _orig
    MC._service_thresholds_cache = {'ts': 0.0, 'cfg': None}

# ── [5] 监控历史库搬迁/合并与幂等 ────────────────────────────
print('\n[5] 历史监控库搬迁/合并、标记与幂等')


def make_db(path, heartbeat, events, samples, schema_extra=False):
    c = sqlite3.connect(str(path))
    c.execute('CREATE TABLE sla_heartbeat (iid TEXT, bucket INTEGER, state TEXT, '
              'PRIMARY KEY (iid, bucket))')
    c.execute('CREATE TABLE sla_event (id INTEGER PRIMARY KEY, iid TEXT, '
              'ts INTEGER, code TEXT)')
    c.execute('CREATE TABLE samples (ts INTEGER, val REAL)')
    if schema_extra:
        c.execute('CREATE TABLE future_only (k TEXT PRIMARY KEY, v TEXT)')
    c.executemany('INSERT INTO sla_heartbeat VALUES (?,?,?)', heartbeat)
    c.executemany('INSERT INTO sla_event (id,iid,ts,code) VALUES (?,?,?,?)', events)
    c.executemany('INSERT INTO samples VALUES (?,?)', samples)
    if schema_extra:
        c.execute("INSERT INTO future_only VALUES ('k1','v1')")
    c.commit()
    c.close()


def counts(path):
    c = sqlite3.connect(str(path))
    r = {}
    for t in ('sla_heartbeat', 'sla_event', 'samples', 'future_only'):
        try:
            r[t] = c.execute('SELECT count(*) FROM [%s]' % t).fetchone()[0]
        except sqlite3.OperationalError:
            r[t] = None
    c.close()
    return r


with tempfile.TemporaryDirectory() as base:
    sb = Path(base)
    legacy = sb / 'legacy'
    new = sb / 'new'
    legacy.mkdir()
    new.mkdir()
    make_db(legacy / 'sla_history.db',
            [('i1', 1, 'OK'), ('i1', 2, 'DOWN')],
            [(1, 'i1', 100, 'DOWN'), (2, 'i1', 200, 'OK')],
            [(100, 1.0)], schema_extra=True)
    make_db(new / 'sla_history.db',
            [('i1', 2, 'MONITOR'), ('i2', 3, 'OK')],
            [(1, 'i2', 300, 'DOWN')],
            [(200, 2.0)])
    # WAL sidecar 也要随整库搬迁一起走
    (legacy / 'monitor_history.db').write_bytes(b'FAKE_HISTORY_DB')
    (legacy / 'monitor_history.db-wal').write_bytes(b'FAKE_WAL')

    r = P.ensure_monitor_history_migrated(data_dir=new, legacy_dir=legacy)
    check('sla_history.db 走合并分支', r.get('sla_history.db') == 'merged', str(r))
    check('monitor_history.db 走整库搬迁分支',
          r.get('monitor_history.db') == 'moved', str(r))
    check('WAL sidecar 随主库一起搬迁',
          (new / 'monitor_history.db-wal').read_bytes() == b'FAKE_WAL')
    c = counts(new / 'sla_history.db')
    check('复合主键表并集且冲突保留目标行', c['sla_heartbeat'] == 3, str(c))
    check('自增主键表旧事件全保留且重分配 id', c['sla_event'] == 3, str(c))
    check('无主键表并集', c['samples'] == 2, str(c))
    check('src 独有表按原 CREATE 语句重建并复制',
          c['future_only'] == 1, str(c))
    check('合并后旧库改名 .migrated_bak 保留',
          (legacy / 'sla_history.db.migrated_bak').exists())
    marker = json.loads((new / P.MONITOR_MIGRATION_MARKER_NAME).read_text(encoding='utf-8'))
    check('迁移标记记录两个库的处理结果',
          marker.get('sla_history.db') == 'merged'
          and marker.get('monitor_history.db') == 'moved', str(marker))
    r2 = P.ensure_monitor_history_migrated(data_dir=new, legacy_dir=legacy)
    check('重复调用标记命中 already_done',
          r2.get('sla_history.db') == 'already_done', str(r2))
    check('重复调用不产生重复统计', counts(new / 'sla_history.db') == c)

print('')
if FAILS:
    print('FAILED %d: %s' % (len(FAILS), '; '.join(FAILS)))
    sys.exit(1)
print('ALL PASS')
