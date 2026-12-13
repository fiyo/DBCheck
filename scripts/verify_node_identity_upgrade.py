# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck

"""节点身份持久化 / 升级不覆盖 / 恢复能力回归断言（手机端订阅 P0）。

参照 scripts/verify_issue66_frozen_data_dir.py 的写法：所有断言都在**临时目录 +
子进程**中完成，通过 RACCOONX_IDENTITY_PRIMARY / RACCOONX_IDENTITY_DIR 隔离，
绝不触碰真实 data/ 或用户级身份目录；每个子进程都重新 import identity，
模拟「覆盖升级 / 重装后的一次全新启动」。

运行：python scripts/verify_node_identity_upgrade.py
"""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import uuid

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(name, cond, detail=''):
    print(('  PASS  ' if cond else '  FAIL  ') + name + (' | ' + detail if detail else ''))
    if not cond:
        FAILS.append(name)


def run(base, code):
    """在隔离子进程中执行代码片段，返回 (stdout, returncode, stderr)。"""
    env = os.environ.copy()
    env['PYTHONPATH'] = ROOT
    env['RACCOONX_IDENTITY_PRIMARY'] = os.path.join(base, 'data', 'node_identity.json')
    env['RACCOONX_IDENTITY_DIR'] = os.path.join(base, 'appdata', 'identity')
    p = subprocess.run(
        [sys.executable, '-c', textwrap.dedent(code)],
        capture_output=True, text=True, timeout=120, env=env, cwd=ROOT,
    )
    return p.stdout.strip(), p.returncode, p.stderr


def read_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


print('[1] 首次启动：生成唯一 node_id 与 26 字符可逆恢复码')
with tempfile.TemporaryDirectory() as base:
    out, rc, err = run(base, '''
        import json, uuid
        from modules.user_management import identity as I
        r = I.load_or_create(); rec = r['identity']
        code = I.recovery_code(rec)
        print(json.dumps({'source': r['source'], 'node_id': rec['node_id'],
                          'code': code, 'n': len(code.replace('-', '')),
                          'primary': str(I.primary_path()), 'replica': str(I.replica_path())}))
    ''')
    check('子进程正常', rc == 0, err[-200:])
    d = json.loads(out)
    nid, code = d['node_id'], d['code']
    check('source=created', d['source'] == 'created')
    check('node_id 为合法 UUID', str(uuid.UUID(nid)) == nid)
    check('恢复码 26 字符', d['n'] == 26)
    check('L1 与 L2 都已落盘', os.path.exists(d['primary']) and os.path.exists(d['replica']))

    print('[2] 覆盖式升级：替换程序目录但保留 data/ 与用户级身份目录')
    os.makedirs(os.path.join(base, 'program_new'), exist_ok=True)
    with open(os.path.join(base, 'program_new', 'dbcheck.exe'), 'wb') as f:
        f.write(b'MZ')
    out2, rc2, err2 = run(base, '''
        from modules.user_management import identity as I
        r = I.load_or_create()
        s = I.verify_upgrade_snapshot('v26.12.13.1')
        print(r['identity']['node_id'], r['source'], s['ok'], s['snapshot'])
    ''')
    parts = out2.split()
    check('升级子进程正常', rc2 == 0, err2[-200:])
    check('覆盖后 node_id 不变', parts and parts[0] == nid, out2)
    check('升级快照一致', len(parts) >= 4 and parts[2] == 'True', out2)

    print('[3] 误删 data/ 下的身份文件：从 L2 自动恢复，不重建身份')
    os.remove(os.path.join(base, 'data', 'node_identity.json'))
    out3, rc3, _ = run(base, '''
        from modules.user_management import identity as I
        r = I.load_or_create()
        print(r['identity']['node_id'], r['source'], I.primary_path().exists())
    ''')
    p3 = out3.split()
    check('L2 恢复 source 正确', len(p3) >= 2 and p3[1] == 'restored_from_replica', out3)
    check('恢复后 node_id 不变', p3 and p3[0] == nid, out3)
    check('L1 已自动回写', len(p3) >= 3 and p3[2] == 'True', out3)

    print('[4] 两副本冲突：按 epoch 大者裁决并回写两侧')
    out4, rc4, err4 = run(base, '''
        from modules.user_management import identity as I
        newer = I._new_identity(epoch=2)
        I._write(I.replica_path(), newer)
        r = I.load_or_create()
        print(r['identity']['epoch'], r['source'], r['conflict'])
    ''')
    p4 = out4.split()
    check('冲突裁决子进程正常', rc4 == 0, err4[-200:])
    check('取 epoch 更大者', len(p4) >= 3 and p4[0] == '2' and p4[1] == 'conflict_resolved', out4)
    check('两侧已回写一致',
          read_json(os.path.join(base, 'data', 'node_identity.json'))['epoch'] ==
          read_json(os.path.join(base, 'appdata', 'identity', 'node_identity.json'))['epoch'] == 2)

    print('[5] L1 校验和损坏：从 L2 恢复且不生成新身份')
    p1 = os.path.join(base, 'data', 'node_identity.json')
    bad = read_json(p1)
    bad['checksum'] = '0' * 64
    with open(p1, 'w', encoding='utf-8') as f:
        json.dump(bad, f)
    out5, rc5, _ = run(base, '''
        from modules.user_management import identity as I
        r = I.load_or_create()
        a = I._read(I.primary_path())[0]
        b = I._read(I.replica_path())[0]
        print(r['source'], r['identity']['epoch'], a['node_id'] == b['node_id'])
    ''')
    p5 = out5.split()
    check('损坏后从 L2 恢复', len(p5) >= 3 and p5[1] == '2' and p5[2] == 'True', out5)
    check('未静默生成新身份', not (p5 and p5[0] == 'created'), out5)

    print('[6] 恢复码可逆：干净目录凭 26 字符码重建同一 node_id')
    with tempfile.TemporaryDirectory() as base2:
        out6, rc6, err6 = run(base2, '''
            from modules.user_management import identity as I
            I.load_or_create()
            rec, src = I.restore_from_code(%r)
            print(rec['node_id'], src)
        ''' % code)
        p6 = out6.split()
        check('恢复子进程正常', rc6 == 0, err6[-200:])
        check('恢复码重建原身份', p6 and p6[0] == nid, out6)

    print('[7] 升级快照被篡改：自检明确报 changed，不覆盖身份')
    sp = os.path.join(base, 'data', '.upgrade_snapshot.json')
    snap = read_json(sp)
    snap['node_id'] = '00000000-0000-4000-8000-000000000000'
    with open(sp, 'w', encoding='utf-8') as f:
        json.dump(snap, f)
    out7, rc7, _ = run(base, '''
        from modules.user_management import identity as I
        s = I.verify_upgrade_snapshot('v26.12.13.1')
        print(s['ok'], s['changed'], I.load_or_create()['identity']['epoch'])
    ''')
    p7 = out7.split()
    check('自检报不一致', len(p7) >= 3 and p7[0] == 'False' and p7[1] == 'True', out7)
    check('身份未被自检改动', len(p7) >= 3 and p7[2] == '2', out7)

    print('[8] 订阅开关默认关闭、持久化、轮换后 epoch 递增')
    out8, rc8, err8 = run(base, '''
        from modules.user_management import identity as I
        a = I.load_state()['enabled']
        I.set_state(True, 'https://relay.example.cn')
        b = I.load_state()
        rec = I.rotate()
        print(a, b['enabled'], b['relay_url'], rec['epoch'])
    ''')
    p8 = out8.split()
    check('开关子进程正常', rc8 == 0, err8[-200:])
    check('默认关闭 / 开启持久化 / 轮换 epoch+1',
          len(p8) >= 4 and p8[0] == 'False' and p8[1] == 'True'
          and p8[2] == 'https://relay.example.cn' and p8[3] == '3', out8)

print()
if FAILS:
    print('FAILED %d 项: %s' % (len(FAILS), ', '.join(FAILS)))
    sys.exit(1)
print('ALL PASS：节点身份在覆盖升级 / 误删 / 冲突 / 损坏 / 恢复码 / 快照篡改 / 轮换 场景均符合预期')
