# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""升级/回滚/还原链路「用户数据零损伤」不变量专项验证。

针对 issue：用户担心一键升级会把用户库清空。本脚本用沙箱实证以下红线：

1. 发行包携带 data/ 用户数据目录 → 拒绝解压（不能覆盖用户库）；
2. 恶意/误打包把成员落进真实 DATA_DIR（即使不叫 data）→ 拒绝解压；
3. 正常官方布局（顶层目录 + 程序文件）→ 可正常解压；
4. RESERVED_TOP 覆盖 data/.git 等 → 不进程序文件交换清单；
5. 程序文件备份清单排除 data/ → 备份不含用户库；
6. 回滚（真实 manifest）→ data/ 字节不变，backup/、.db_key 等保留；
7. 交换（_copy_program_entries）→ 不删除 data/；
8. 数据还原 restore_data / _smart_restore_db → 只插不删，空备份不清空库；
9. backup_data → checkpoint 后 copy2，不修改源文件；
10. 备份结果判定读 success/errors（不是 ok）→ 失败即中止，不派生 worker。

所有操作在临时目录 + 钉死的 DBCHECK_DATA_DIR 内进行，绝不触碰真实 data/。
"""
import hashlib
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 顶层钉死沙箱：任何 imports 触发的迁移副作用都落在临时目录
os.environ['DBCHECK_DATA_DIR'] = tempfile.mkdtemp(prefix='dbcheck-datasafety-')
sys.path.insert(0, str(ROOT))

from modules.core import paths  # noqa: E402
from modules.update import upgrade_worker as w  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'  [PASS] {name}')
    else:
        FAIL += 1
        print(f'  [FAIL] {name}' + (f' :: {detail}' if detail else ''))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_zip(path, members):
    with zipfile.ZipFile(path, 'w') as z:
        for name, content in members:
            z.writestr(name, content)
    return str(path)


def main():
    tmp = Path(tempfile.mkdtemp(prefix='dbcheck-datasafety-case-'))

    print('\n[1] 发行包不得携带用户数据目录')
    # 顶层 data/ 命中 RESERVED_TOP
    root1 = tmp / 'r1'
    (root1 / 'data' / 'pro_data').mkdir(parents=True)
    udb1 = root1 / 'data' / 'pro_data' / 'pro_history.db'
    udb1.write_bytes(b'USER_REAL_379_ROWS')
    h1 = sha(udb1)
    bad1 = make_zip(tmp / 'bad1.zip', [
        ('dbcheck.exe', b'NEW'),
        ('data/pro_data/pro_history.db', b'OVERWRITTEN'),
    ])
    try:
        w._extract_package(bad1, dest_root=str(root1))
        check('顶层 data/ 成员被拒绝', False)
    except ValueError as e:
        check('顶层 data/ 成员被拒绝', '用户数据文件' in str(e))
    check('拒绝后用户库字节不变', sha(udb1) == h1)

    # 数据目录在安装根内但改了名（frozen + DBCHECK_DATA_DIR=<root>/mydata）——
    # 成员顶层不叫 data，靠 realpath 落点保护。放两个顶层条目避免 _common_top_dir
    # 把唯一顶层目录误剥离。
    root1b = tmp / 'r1b'
    root1b.mkdir()
    real_data = root1b / 'mydata'
    real_data.mkdir()
    (real_data / 'secret.db').write_bytes(b'SECRET')
    hs = sha(real_data / 'secret.db')
    bad1b = make_zip(tmp / 'bad1b.zip', [
        ('dbcheck.exe', b'NEW'),
        ('mydata/secret.db', b'OVERWRITTEN'),
    ])
    try:
        w._extract_package(bad1b, dest_root=str(root1b), data_dir=str(real_data))
        check('落入真实 DATA_DIR 的成员被拒绝', False)
    except ValueError as e:
        check('落入真实 DATA_DIR 的成员被拒绝', '数据目录' in str(e))
    check('拒绝后真实数据目录字节不变', sha(real_data / 'secret.db') == hs)

    print('\n[2] 官方布局正常解压 + 顶层目录剥离')
    root2 = tmp / 'r2'
    good = make_zip(tmp / 'good.zip', [
        ('RaccoonX-Windows-v1/dbcheck.exe', b'EXE'),
        ('RaccoonX-Windows-v1/_internal/x.py', b'print(1)'),
    ])
    w._extract_package(good, dest_root=str(root2))
    check('正常包解压成功', (root2 / 'dbcheck.exe').read_bytes() == b'EXE')
    check('顶层目录被剥离', (root2 / '_internal' / 'x.py').exists())
    check('未产生嵌套目录', not (root2 / 'RaccoonX-Windows-v1').exists())

    print('\n[3] data 与真实 DATA_DIR 不进程序文件交换清单')
    root3 = tmp / 'r3'
    for d in ['data', 'modules', '.git']:
        (root3 / d).mkdir(parents=True)
    (root3 / 'dbcheck.exe').write_bytes(b'EXE')
    old_env = os.environ.get('DBCHECK_DATA_DIR')
    try:
        # 默认 DATA_DIR 不在 root3 内 → data/ 仍靠 RESERVED_TOP 排除
        os.environ['DBCHECK_DATA_DIR'] = str(tmp / 'elsewhere')
        ents = w._program_entries(root3)
        check('data 不在交换清单（RESERVED_TOP）', 'data' not in ents)
        check('.git 不在交换清单（RESERVED_TOP）', '.git' not in ents)
        check('modules 在交换清单', 'modules' in ents)

        # 关键加固：DATA_DIR 在安装根内且改名 mydata → 必须排除。
        # 不 reload 全局 paths（避免 ensure_migrated 副作用），直接把模块的
        # DATA_DIR 常量临时指向 mydata 验证 _program_entries 的排除逻辑。
        mydata = root3 / 'mydata'
        mydata.mkdir()
        saved = paths.DATA_DIR
        try:
            paths.DATA_DIR = mydata
            check('改名 mydata 的 DATA_DIR 也被排除',
                  'mydata' not in w._program_entries(root3),
                  f'清单={w._program_entries(root3)}')
            check('DATA_DIR 改名后 modules 仍在清单',
                  'modules' in w._program_entries(root3))
        finally:
            paths.DATA_DIR = saved
    finally:
        if old_env is None:
            os.environ.pop('DBCHECK_DATA_DIR', None)
        else:
            os.environ['DBCHECK_DATA_DIR'] = old_env

    print('\n[4] 程序文件备份不含用户库')
    bk = w._backup_program_files('safety', root3)
    check('备份目录已生成', Path(bk).is_dir())
    check('备份不含 data 用户库', not (Path(bk) / 'data').exists())
    manifest = json.loads((Path(bk) / 'program_manifest.json').read_text())
    check('manifest 不含 data', 'data' not in manifest['entries'])

    print('\n[5] 回滚（真实 manifest）用户数据零损伤')
    root5 = tmp / 'r5'
    for d in ['data', 'backup', 'snapshot', 'modules']:
        (root5 / d).mkdir(parents=True)
    (root5 / 'data' / 'u.db').write_bytes(b'USER_DB')
    (root5 / 'backup' / 'b.db').write_bytes(b'BACKUP_DB')
    (root5 / '.db_key').write_bytes(b'KEY')
    (root5 / 'modules' / 'x.py').write_bytes(b'OLD_VERSION')
    bk5 = w._backup_program_files('safety5', root5)
    # 模拟升级改动：程序文件被换成新版
    (root5 / 'modules' / 'x.py').write_bytes(b'NEW_VERSION')
    hu = sha(root5 / 'data' / 'u.db')
    hb = sha(root5 / 'backup' / 'b.db')
    hk = sha(root5 / '.db_key')
    w._restore_program_files(bk5, root5)
    check('回滚后 data/u.db 字节不变', sha(root5 / 'data' / 'u.db') == hu)
    check('回滚后 backup/b.db 字节不变', sha(root5 / 'backup' / 'b.db') == hb)
    check('回滚后 .db_key 字节不变', sha(root5 / '.db_key') == hk)
    check('回滚后程序文件回到旧版',
          (root5 / 'modules' / 'x.py').read_bytes() == b'OLD_VERSION')

    print('\n[6] 交换 _copy_program_entries 不删 data')
    root6 = tmp / 'r6'
    for d in ['data', 'modules']:
        (root6 / d).mkdir(parents=True)
    (root6 / 'data' / 'u.db').write_bytes(b'KEEP_ME')
    h6 = sha(root6 / 'data' / 'u.db')
    stage6 = tmp / 'stage6'
    (stage6 / 'modules').mkdir(parents=True)
    (stage6 / 'modules' / 'x.py').write_bytes(b'NEW')
    w._copy_program_entries(str(stage6), str(root6))
    check('交换后 data/u.db 仍在且字节不变',
          (root6 / 'data' / 'u.db').exists() and sha(root6 / 'data' / 'u.db') == h6)

    print('\n[7] 数据还原只插不删（空备份不清空库）')
    # data_manager 在 import 时会调用 ensure_migrated()，其 legacy_dir 默认
    # PROJECT_ROOT/data（真实数据目录），与沙箱 DATA_DIR 不等会触发搬运真实库。
    # 临时置空以隔离副作用；_run_smart_restore 本身不依赖迁移结果。
    _orig_migrated = paths.ensure_migrated
    paths.ensure_migrated = lambda: None
    try:
        from modules.web import data_manager as dm
    finally:
        paths.ensure_migrated = _orig_migrated
    dbr = tmp / 'restore'
    dbr.mkdir()
    cur = dbr / 'cur.db'
    import sqlite3
    c = sqlite3.connect(str(cur))
    c.execute('CREATE TABLE inspection_history(id INTEGER PRIMARY KEY, v TEXT)')
    c.executemany('INSERT INTO inspection_history VALUES(?,?)',
                  [(1, 'a'), (2, 'b'), (3, 'c')])
    c.commit(); c.close()
    hcur = sha(cur)
    # 空备份：同样表结构、0 行
    bkdb = dbr / 'backup.db'
    c = sqlite3.connect(str(bkdb))
    c.execute('CREATE TABLE inspection_history(id INTEGER PRIMARY KEY, v TEXT)')
    c.commit(); c.close()
    res = dm._smart_restore_db(str(bkdb), str(cur))
    check('空备份还原不新增行', res['restored_rows'] == 0)
    check('空备份还原后库字节不变', sha(cur) == hcur)
    c = sqlite3.connect(str(cur))
    n = c.execute('SELECT COUNT(*) FROM inspection_history').fetchone()[0]
    c.close()
    check('空备份还原后仍有 3 行', n == 3, f'实际 {n}')

    print('\n[8] 数据备份 checkpoint 不修改源文件')
    dbb = tmp / 'backup_src.db'
    c = sqlite3.connect(str(dbb))
    c.execute('CREATE TABLE t(id INTEGER PRIMARY KEY)')
    c.execute('INSERT INTO t VALUES(1)'); c.commit(); c.close()
    hbb = sha(dbb)
    dm._checkpoint_sqlite_file(str(dbb))
    check('checkpoint 后源文件字节不变', sha(dbb) == hbb)

    print('\n[9] 备份失败必须中止升级（success/errors 字段判定）')
    from unittest import mock
    from modules.update import upgrader as u

    ok0, why0 = u.backup_result_ok(
        {'success': True, 'errors': [], 'copied': [{'path': 'history.db'}]})
    check('成功备份判定通过', ok0 and why0 == '', f'{ok0}/{why0}')
    for label, payload in [
        ('success=False', {'success': False, 'errors': [], 'error': '磁盘满'}),
        ('errors 非空', {'success': True, 'errors': ['history.db: 拒绝访问']}),
        ('空字典', {}),
        ('None', None),
        ('字符串 errors', {'success': True, 'errors': '拒绝访问'}),
        ('旧 ok=True 但无 success（回归）', {'ok': True}),
    ]:
        ok_bad, why_bad = u.backup_result_ok(payload)
        check(f'{label} 判定为失败', not ok_bad, f'why={why_bad}')
    check('失败原因带出 errors 明细',
          '拒绝访问' in u.backup_result_ok(
              {'success': True, 'errors': ['history.db: 拒绝访问']})[1])

    # 全链路实证：伪造失败备份，start_upgrade 必须在派生 worker 前抛错
    fake_pkg = tmp / 'fake_offline.zip'
    fake_pkg.write_bytes(b'PKG')
    fake_digest = 'a' * 64
    with mock.patch.object(u, 'acquire_lock', return_value=True), \
            mock.patch.object(u, 'release_lock') as m_release, \
            mock.patch.object(u, 'preflight', return_value={'ok': True}), \
            mock.patch.object(u, 'resolve_upload_package',
                              return_value=(str(fake_pkg), fake_digest)), \
            mock.patch.object(u, 'verify_package', return_value=fake_digest), \
            mock.patch('modules.web.data_manager.backup_data',
                       return_value={'success': False,
                                     'errors': ['history.db: 拒绝访问'],
                                     'copied': [], 'total_size': 0}), \
            mock.patch.object(u.store, 'record_start') as m_start, \
            mock.patch.object(u, '_spawn_worker') as m_spawn:
        raised = None
        try:
            u.start_upgrade(source='upload', package_path='fake_offline.zip',
                            deferred_exit=False)
        except u.UpgradePreflightError as e:
            raised = str(e)
        check('失败备份时 start_upgrade 抛出 UpgradePreflightError',
              raised is not None)
        check('中止消息指向备份未成功',
              raised is not None and '升级前一致性备份未成功' in raised,
              str(raised))
        check('中止原因包含真实错误明细',
              raised is not None and '拒绝访问' in raised, str(raised))
        check('中止后未记升级历史', not m_start.called)
        check('中止后未派生 worker', not m_spawn.called)
        check('中止后释放并发锁', m_release.called)

    # 对照：成功备份必须能走到派生 worker
    with mock.patch.object(u, 'acquire_lock', return_value=True), \
            mock.patch.object(u, 'release_lock'), \
            mock.patch.object(u, 'preflight', return_value={'ok': True}), \
            mock.patch.object(u, 'resolve_upload_package',
                              return_value=(str(fake_pkg), fake_digest)), \
            mock.patch.object(u, 'verify_package', return_value=fake_digest), \
            mock.patch('modules.web.data_manager.backup_data',
                       return_value={'success': True, 'errors': [],
                                     'copied': [{'path': 'history.db', 'size': 1}],
                                     'total_size': 1}), \
            mock.patch.object(u.store, 'record_start'), \
            mock.patch.object(u, '_spawn_worker',
                              return_value=mock.Mock(pid=4242)) as m_spawn_ok, \
            mock.patch.object(u, 'default_exit_mode', return_value='signal'):
        res = u.start_upgrade(source='upload', package_path='fake_offline.zip',
                              deferred_exit=False)
        check('成功备份时派生 worker', m_spawn_ok.called)
        check('成功备份返回 worker_pid', res.get('worker_pid') == 4242, str(res))

    print(f'\nRESULT: {PASS} PASS / {FAIL} FAIL')
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
