# -*- coding: utf-8 -*-
"""信创 JS 中文国际化：限定行号，把展示文案替换为 i18n(key) 调用。
形式随上下文：HTML文本节点用 ' + i18n('k') + '；函数参数/赋值用 i18n('k')。
"""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
IDX = ROOT / 'web_templates' / 'index.html'

# 行号 -> (中文原文, key, 模式)  模式: cat=字符串拼接 / expr=直接i18n()替换
W = [
 (13898,'信创合规评分','xc.score','cat'),
 (13901,'纳管实例总数','xc.total','expr'),
 (13902,'国产(信创)','xc.domestic','expr'),
 (13903,'国外(待替换)','xc.foreign','expr'),
 (13904,'待定(未知)','xc.neutral','expr'),
 (13916,'待定','xc.pending_short','expr'),
 (13916,'国产','xc.domestic_short','expr'),
 (13916,'国外','xc.foreign_short','expr'),
 (13928,'✓ 无国外数据库实例','xc.no_foreign','cat'),
 (13933,'暂无明确单库替代','xc.no_single','expr'),
 (13948,'暂无明确单库替代，建议结合业务读写模型评估国产分布式/多模方案。','xc.no_single_note','expr'),
 (13952,'国测','xc.guoce','cat'),
 (13959,'理由','xc.reason','cat'),
 (13960,'差异','xc.diff','cat'),
 (14028,'添加自定义库型','xc.add_type','cat'),
 (14034,'国产（信创）','xc.domestic_full','cat'),
 (14035,'国外','xc.foreign_short','cat'),
 (14036,'国测（已通过国家信创测评）','xc.guoce_cert','cat'),
 (14037,'添加库型','xc.add_btn','cat'),
 (14043,'国产','xc.domestic_short','cat'),
 (14043,'国外','xc.foreign_short','cat'),
 (14048,'国外库不适用','xc.guoce_na','cat'),
 (14050,'国测','xc.guoce','cat'),
 (14051,'取消国测','xc.guoce_unset','cat'),
 (14054,'标记国测','xc.guoce_set','cat'),
]

def main():
    lines = IDX.read_text(encoding='utf-8').split('\n')
    changed=0
    for lineno, zh, key, mode in W:
        i=lineno-1
        if i>=len(lines): continue
        line=lines[i]
        if zh not in line:
            continue
        marker="i18n('"+key+"')"
        if marker in line: continue
        if mode=='cat':
            repl="' + ("+marker+"||'"+zh+"') + '"
        elif mode=='expr':
            repl="("+marker+"||'"+zh+"')"
        elif mode=='expr_prefix':
            repl="("+marker+"||'"+zh+"') +"
        elif mode=='expr_suffix':
            repl="+ ("+marker+"||'"+zh+"')"
        else:
            continue
        lines[i]=line.replace(zh,repl,1)
        changed+=1
        print('OK L%d %r -> %s (%s)'%(lineno,zh[:18],key,mode))
    IDX.write_text('\n'.join(lines),encoding='utf-8',newline='')
    print('TOTAL',changed)

if __name__=='__main__':
    main()
